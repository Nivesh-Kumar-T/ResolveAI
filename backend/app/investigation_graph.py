"""Bounded LangGraph execution with durable application-level checkpoint hooks."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from contextvars import copy_context
from threading import BoundedSemaphore
from datetime import UTC, datetime
from typing import Callable

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from app.investigation_reasoning import contradictory_evidence, rank_hypotheses, verify_hypothesis
from app.investigation_tools import EvidenceTools, scope_for, size, validate_call
from app.investigation_types import Diagnosis, InvestigationState, ToolCall, ToolRecord
from app.rag_answer import Draft, HTTPProvider, SYSTEM
from app.llmops import observe


READ_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="investigation-read")
READ_SLOTS = BoundedSemaphore(4)


def bounded(fn, seconds):
    if not READ_SLOTS.acquire(blocking=False):
        raise TimeoutError("Read capacity reached")
    try:
        future = READ_EXECUTOR.submit(copy_context().run, fn)
    except BaseException:
        READ_SLOTS.release()
        raise
    future.add_done_callback(lambda _: READ_SLOTS.release())
    try:
        return future.result(timeout=seconds)
    except TimeoutError:
        future.cancel()
        raise


def trace_plan(state):
    prior = {item.call.trace_id for item in state.tool_history if item.call.name == "get_trace"}
    ids = list(dict.fromkeys(item.facts.get("trace_id") for item in state.collected_evidence
                              if item.source == "log" and item.facts.get("trace_id")
                              and (item.facts.get("severity") in ("ERROR", "FATAL")
                                   or (item.facts.get("duration_ms") or 0) >= 500)))
    ids += [item.facts["trace_id"] for item in state.collected_evidence
            if item.source == "log" and item.facts.get("trace_id") and item.facts["trace_id"] not in ids]
    ordered = sorted(dict.fromkeys(ids), key=lambda trace: trace in state.prior_trace_ids)
    return [ToolCall(name="get_trace", trace_id=trace, limit=state.tool_rows)
            for trace in ordered if trace not in prior][:4]


def finish_unknown(state, reason, cancelled=False):
    state.diagnosis = Diagnosis(limitations=[reason])
    state.verification_status = "cancelled" if cancelled else "insufficient"
    state.plan = []
    state.next_node = "report"
    state.decision_summary = reason


def render_report(state):
    ids = set(state.diagnosis.evidence_ids)
    return {"incident_id": str(state.incident_id), "classification": state.classification,
            "affected_services": state.affected_services, "diagnosis": state.diagnosis.model_dump(mode="json"),
            "verification_status": state.verification_status,
            "supporting_evidence": [item.model_dump(mode="json") for item in state.collected_evidence if item.id in ids],
            "topology_candidates": [item.model_dump(mode="json") for item in state.collected_evidence
                                    if item.source == "topology"],
            "provider": state.provider, "provider_used": state.provider_used, "iterations": state.iteration_count,
            "tool_calls": len(state.tool_history), "token_upper_bound_used": state.tokens_used,
            "provider_mode_note": "Deterministic offline rules." if state.provider == "offline" else
            ("Configured LLM hypothesis selection with independent evidence checks." if state.provider_used
             else "Provider selection was unnecessary or could not be supported by the available evidence.")}


class Workflow:
    def __init__(self, tools: EvidenceTools, settings, checkpoint: Callable, cancelled: Callable,
                 provider_factory=HTTPProvider):
        self.tools, self.settings = tools, settings
        self.checkpoint, self.cancelled = checkpoint, cancelled
        self.provider_factory = provider_factory

    def remaining(self, state):
        return max(0, (state.deadline - datetime.now(UTC)).total_seconds())

    def triage(self, state):
        state.scope_services = scope_for(state.affected_services)
        state.classification = "multi_service" if len(state.affected_services) > 1 else "single_service"
        state.decision_summary = f"Classified incident as {state.classification}; bounded dependency scope."
        state.next_node = "planner"

    def planner(self, state):
        if state.iteration_count >= state.max_iterations:
            finish_unknown(state, "Maximum investigation iterations reached.")
            return
        state.iteration_count += 1
        if state.iteration_count == 1:
            plan = [ToolCall(name=name, service=service, limit=state.tool_rows)
                    for name in ("query_logs", "query_metrics", "get_service_health")
                    for service in state.scope_services]
            plan += [ToolCall(name="get_service_dependencies", limit=state.tool_rows)]
            plan.insert(0, ToolCall(name="analyze_topology", limit=state.tool_rows))
            plan += [ToolCall(name=name, service="shared", limit=min(4, state.tool_rows))
                     for name in ("retrieve_runbooks", "search_historical_incidents")]
            plan += [ToolCall(name=name, service=service, limit=min(4, state.tool_rows))
                     for service in state.affected_services if service != "shared"
                     for name in ("retrieve_runbooks", "search_historical_incidents")]
            # Leave room for targeted traces discovered during collection.
            state.plan = plan[:max(1, state.max_tools - len(state.tool_history) - 2)]
        else:
            state.plan = trace_plan(state)[:state.max_tools - len(state.tool_history)]
        state.decision_summary = f"Planned {len(state.plan)} scoped reads for iteration {state.iteration_count}."
        state.next_node = "collector" if state.plan else "analyzer"

    def collector(self, state):
        if not state.plan or len(state.tool_history) >= state.max_tools:
            state.plan = []
            state.next_node = "analyzer"
            state.decision_summary = "Evidence collection limit reached."
            return
        call = state.plan.pop(0)
        validate_call(call, state)
        accepted = {item.id for item in state.collected_evidence}
        evidence_budget = state.token_budget if state.provider == "offline" else state.token_budget // 2
        if state.iteration_count == 1:
            evidence_budget = int(evidence_budget * .70)
        if state.tokens_used >= evidence_budget:
            state.plan = []
            state.next_node = "analyzer"
            state.decision_summary = "Evidence token budget reached."
            return
        for attempt in range(1, state.tool_retries + 2):
            if len(state.tool_history) >= state.max_tools or self.cancelled() or self.remaining(state) <= 0:
                break
            record = ToolRecord(call=call, attempt=attempt, status="reserved", summary="Reserved read attempt.")
            state.tool_history.append(record)
            # Persist the reservation before the read; a killed worker cannot reset its call budget.
            self.checkpoint(state, "tool_reserved")
            if self.cancelled() or self.remaining(state) <= 0:
                record.status, record.summary = "interrupted", "Read cancelled before execution."
                break
            try:
                with observe(self.settings, "tool_call", kind="tool", tool=call.name) as observation:
                    rows = bounded(lambda: self.tools.execute(call, state),
                                   min(state.tool_timeout, self.remaining(state)))
                    observation.fields["result_count"] = len(rows)
                for row in rows:
                    cost = size(row.model_dump(mode="json"))
                    if row.id in accepted:
                        record.evidence_ids.append(row.id)
                        continue
                    if state.tokens_used + cost > evidence_budget:
                        continue
                    state.tokens_used += cost
                    state.collected_evidence.append(row)
                    accepted.add(row.id)
                    record.evidence_ids.append(row.id)
                record.status = "ok"
                record.summary = f"Accepted {len(record.evidence_ids)} scoped evidence references."
                break
            except TimeoutError:
                record.status, record.summary = "timeout", "Read exceeded its timeout."
                # No overlapping retry after a timeout; the old read may still be unwinding.
                break
            except Exception:
                record.status, record.summary = "failed", "Read failed."
                self.checkpoint(state, "tool_failed")
        state.decision_summary = f"{call.name}: bounded collection complete."
        state.next_node = "collector" if state.plan and len(state.tool_history) < state.max_tools else "analyzer"

    def analyzer(self, state):
        state.hypotheses = rank_hypotheses(state)
        state.decision_summary = f"Ranked {len(state.hypotheses)} evidence-derived hypotheses."
        state.next_node = "verifier"

    def supplemental_context(self, state):
        """Optional already-collected evidence for controlled evaluation variants."""
        return []

    def provider_choice(self, state, candidate):
        if state.provider == "offline":
            return candidate
        if not candidate or not candidate.direct:
            return None
        if state.provider_used:
            state.diagnosis = Diagnosis(limitations=["Previous provider attempt was interrupted; reusing it is unsafe."])
            return None
        candidates = [h for h in state.hypotheses if h.direct][:3]
        records = {item.id: item for item in state.collected_evidence}
        support_ids = list(dict.fromkeys(item for hypothesis in candidates for item in hypothesis.support[:3]))
        context = []
        available_budget = max(0, min(3000, state.token_budget - state.tokens_used - 3500))
        for identifier in support_ids:
            item = records[identifier]
            entry = {"chunk_id": item.id, "heading": item.source, "source_key": item.source_id, "text": item.text}
            if size([*context, entry]) <= available_budget:
                context.append(entry)
        for item in self.supplemental_context(state):
            entry = {"chunk_id": item.id, "heading": item.source, "source_key": item.source_id, "text": item.text}
            if size([*context, entry]) <= available_budget:
                context.append(entry)
        question = ("Choose the strongest supported root-cause hypothesis. Return exactly one candidate ID as answer, "
                    "or set insufficient=true. Use exact evidence excerpts and cite only supporting IDs. "
                    "Candidates: " + ", ".join(h.id for h in candidates))
        cost = size(context) + size(question) + 2500  # bounded output and system framing
        if not context or state.tokens_used + cost > state.token_budget:
            state.diagnosis = Diagnosis(limitations=["Provider token budget exhausted."])
            return None
        state.tokens_used += cost
        self.checkpoint(state, "provider_reserved")
        if self.cancelled() or self.remaining(state) <= 0:
            state.diagnosis = Diagnosis(limitations=["Provider call cancelled or deadline reached."])
            return None
        try:
            state.provider_used = True
            self.checkpoint(state, "provider_started")
            configuration = self.settings.model_copy(update={"rag_provider": state.provider,
                "rag_provider_timeout": max(1, min(self.settings.rag_provider_timeout, int(self.remaining(state))))})
            schema = Draft.model_json_schema()
            schema["properties"]["answer"] = {"type": "string", "enum": ["", *[h.id for h in candidates]]}
            schema["$defs"]["CitationClaim"]["properties"]["chunk_id"] = {
                "type": "string", "enum": [str(item["chunk_id"]) for item in context]}
            schema["$defs"]["CitationClaim"]["properties"]["excerpt"] = {
                "type": "string", "enum": [item["text"][:120] for item in context]}
            schema["properties"]["citations"]["maxItems"] = 1
            schema["properties"]["limitations"]["maxItems"] = 1
            schema["properties"]["limitations"]["items"]["maxLength"] = 160
            draft = bounded(lambda: self.provider_factory(configuration).generate(question, context,
                            schema=schema, system=SYSTEM + " The answer field must be exactly one candidate ID "
                            "or an empty string. Cite one short exact excerpt, with at most one concise limitation.",
                            max_tokens=300, temperature=0.0),
                            self.remaining(state))
            selected = next((h for h in candidates if h.id == draft.answer.strip()), None)
            by_id = {entry["chunk_id"]: records[entry["chunk_id"]] for entry in context}
            if draft.insufficient or selected is None or not draft.citations or any(
                claim.chunk_id not in selected.support or claim.chunk_id not in by_id
                or not claim.excerpt.strip() or claim.excerpt not in by_id[claim.chunk_id].text
                for claim in draft.citations):
                state.diagnosis = Diagnosis(limitations=["Provider returned unsupported or insufficient evidence."])
                return None
            return selected
        except Exception:
            state.diagnosis = Diagnosis(limitations=["Configured LLM provider failed or timed out."])
            return None

    def verifier(self, state):
        candidate = state.hypotheses[0] if state.hypotheses else None
        preliminary = verify_hypothesis(state, candidate)
        followup = trace_plan(state)
        if (followup and state.iteration_count < state.max_iterations and len(state.tool_history) < state.max_tools
                and self.remaining(state) > 0 and (state.iteration_count == 1 or preliminary.cause == "unknown")):
            state.decision_summary = "Verification requested scoped traces for additional evidence."
            state.next_node = "planner"
            return
        if preliminary.cause != "unknown":
            selected = self.provider_choice(state, candidate)
            if selected is not None:
                state.diagnosis = verify_hypothesis(state, selected)
            elif not state.diagnosis.limitations:
                state.diagnosis = Diagnosis(limitations=["Provider could not support the leading hypothesis."])
        else:
            state.diagnosis = preliminary
        state.verification_status = ("contradictory" if contradictory_evidence(state) else
                                     "supported" if state.diagnosis.cause != "unknown" else "insufficient")
        state.decision_summary = f"Verification status: {state.verification_status}."
        state.next_node = "report"

    def report(self, state):
        state.report = render_report(state)
        state.next_node = "end"
        state.decision_summary = "Structured incident report persisted."

    def compile(self):
        graph = StateGraph(InvestigationState)
        nodes = {name: getattr(self, name) for name in ("triage", "planner", "collector", "analyzer", "verifier", "report")}

        def wrap(name, node):
            def execute(state: InvestigationState):
                if self.cancelled():
                    finish_unknown(state, "Investigation cancelled by operator.", cancelled=True)
                elif self.remaining(state) <= 0:
                    finish_unknown(state, "Investigation execution deadline reached.")
                if state.next_node == "report" and name != "report":
                    self.checkpoint(state, "interrupted")
                    return state.model_dump()
                node(state)
                self.checkpoint(state, name)
                return state.model_dump()
            return execute

        targets = {**{name: name for name in nodes}, "end": END}
        def route(state: InvestigationState):
            return state.next_node
        graph.add_conditional_edges(START, route, targets)
        for name, node in nodes.items():
            graph.add_node(name, wrap(name, node))
            graph.add_conditional_edges(name, route, targets)
        return graph.compile()

    def run(self, state):
        with tracing_context(enabled=False), observe(self.settings, "investigation", kind="agent", provider=state.provider) as observation:
            result = InvestigationState.model_validate(self.compile().invoke(
                state.model_dump(), config={"recursion_limit": state.max_tools + 6 * state.max_iterations + 20}))
            observation.fields.update(tool_calls=len(result.tool_history), iterations=result.iteration_count)
            return result
