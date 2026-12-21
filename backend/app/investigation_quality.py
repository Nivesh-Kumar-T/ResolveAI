"""Replay a real incident using a configured LLM and read-only evidence."""
import argparse
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

from app.database import build_engine
from app.investigation_graph import Workflow
from app.investigation_store import get_for_incident
from app.investigation_tools import EvidenceTools
from app.investigation_types import InvestigationState
from app.settings import Settings

ROOT = Path(__file__).resolve().parents[2]


def quality_state(prior: InvestigationState, settings: Settings) -> InvestigationState:
    if settings.rag_provider == "offline":
        raise ValueError("Configure an Ollama or cloud provider for a real LLM quality run.")
    return InvestigationState(investigation_id=uuid4(), incident_id=prior.incident_id,
        affected_services=prior.affected_services, time_range=prior.time_range,
        deadline=datetime.now(UTC) + timedelta(seconds=settings.investigation_timeout_seconds),
        provider=settings.rag_provider, max_iterations=settings.investigation_max_iterations,
        max_tools=settings.investigation_max_tools, token_budget=settings.investigation_token_budget,
        tool_timeout=settings.investigation_tool_timeout_seconds, tool_retries=settings.investigation_tool_retries,
        tool_rows=settings.investigation_tool_rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--incident-id", required=True, type=UUID)
    parser.add_argument("--expected-service", help="Optional operator evaluation label; never supplied to the workflow")
    parser.add_argument("--expected-cause", help="Optional operator evaluation label; never supplied to the workflow")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/investigation/quality.json")
    args = parser.parse_args()
    settings = Settings().model_copy(update={"kb_evaluation_mode": True})
    engine = build_engine(settings)
    try:
        row = get_for_incident(engine, args.incident_id)
        if row is None:
            raise ValueError("Run a persisted investigation for the incident first.")
        state = quality_state(InvestigationState.model_validate(row["state"]), settings)
        events = []

        def checkpoint(snapshot, event):
            events.append({"event": event, "summary": snapshot.decision_summary})

        final = Workflow(EvidenceTools(engine, settings), settings, checkpoint, lambda: False).run(state)
        expected = {"service": args.expected_service, "cause": args.expected_cause}
        actual = final.diagnosis
        matched = (all(value is None or getattr(actual, name) == value for name, value in expected.items())
                   if any(value is not None for value in expected.values()) else None)
        result = {"incident_id": str(args.incident_id), "provider": settings.rag_provider,
                  "provider_used": final.provider_used,
                  "model": settings.rag_ollama_model if settings.rag_provider == "ollama" else settings.rag_cloud_model,
                  "expected": expected, "matched": matched, "report": final.report, "events": events}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"path": str(args.output), "provider_used": final.provider_used,
                          "diagnosis": actual.model_dump(mode="json"), "matched": matched}), flush=True)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
