"""Versioned CPU benchmark orchestration. Ground truth belongs to this evaluator only."""
import argparse
import csv
import hashlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean, median
from time import perf_counter
from uuid import UUID, uuid4, uuid5

from app.database import build_engine
from app.knowledge_embedding import MODEL, REVISION
from app.rag_retrieval import RERANK_MODEL, RERANK_REVISION, RetrievalQuery, Retriever, base_query, corpus_version
from app.rag_benchmark import generate_questions, load_questions, metrics
from app.settings import Settings
from evaluation.diagnosis import ABLATIONS, METHODS, Budget, expected_pairs, predict, score
from evaluation.replay import CHALLENGES, NAMESPACE, stress
from evaluation.topology import observations
from ml.artifacts import write_json
from ml.dataset import DATA, ROOT, dataset_manifest, digest, lines, load_episodes, prepare, split_episodes
from ml.features import WindowSpec

VERSION = "resolveai-ai-benchmark-v1"
OUTPUT = ROOT / "artifacts" / "benchmarks"
PUBLISHED = ROOT / "reports" / "generated" / "benchmark-latest.json"


def generate_dataset(mode, seeds=None, requests=8):
    command = ["docker", "compose"]
    if not (ROOT / ".env").exists():
        command += ["--env-file", ".env.example"]
    command += ["--profile", "testbed", "run", "--build", "--rm", "scenario", "--mode", "ai-benchmark",
                "--requests", str(requests), "--phase-seconds", "0.75"]
    for seed in seeds or (range(1100, 1112) if mode == "full" else range(1100, 1103)):
        command += ["--seed", str(seed)]
    result = None
    with subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, text=True, errors="replace") as process:
        for line in process.stdout:
            print(line, end="", flush=True)
            try:
                row = json.loads(line)
                if "files" in row and "dataset_id" in row:
                    result = str(UUID(row["dataset_id"]))
            except (ValueError, TypeError):
                continue
        if process.wait() != 0 or not result:
            raise RuntimeError("Scenario generation failed")
    return result


def select_cases(dataset, mode, limit, split="test", scenarios=None):
    partitions = split_episodes(load_episodes(dataset))
    test = partitions[split]
    if mode == "quick":
        test = [episode for episode in test if episode.seed == test[-1].seed]
    if scenarios:
        test = [episode for episode in test if episode.scenario in scenarios]
    if limit is not None:
        # Smoke subset deliberately covers healthy controls and distinct fault types.
        distinct = {}
        for episode in test:
            distinct.setdefault(episode.scenario, episode)
        test = sorted(distinct.values(), key=lambda e: (e.scenario != "healthy", e.scenario))[:limit]
    if not test:
        raise ValueError("No selected diagnosis episodes")
    return partitions, test


def build_cases(dataset, episodes, challenges=CHALLENGES):
    ids = {episode.run_id for episode in episodes}
    records = observations(DATA / "inference" / dataset, ids)
    base = [(str(uuid5(NAMESPACE, episode.run_id+":normal")), episode.run_id, "normal", dict(records[episode.run_id])) for episode in episodes]
    # Apply every stress fixture once per held-out seed group. The mapping stays evaluator-side.
    faults = {}
    for episode in episodes:
        if episode.scenario != "healthy":
            faults.setdefault(episode.seed, episode)
    for faulty in faults.values():
        base += [(str(uuid5(NAMESPACE, faulty.run_id+":"+challenge)), faulty.run_id, challenge,
                  stress(records[faulty.run_id], challenge)) for challenge in challenges]
    return base


def truth_directory(directory):
    path = DATA / "ground-truth" / "benchmark-runs" / directory.name
    path.mkdir(parents=True, exist_ok=True)
    return path


def run_agents(args, settings, retriever, fingerprint, dataset, episodes, directory, budget):
    cases = build_cases(dataset, episodes, args.challenges)
    methods = list(METHODS) if args.suite != "ablation" else ["F_agent_verified_topology"]
    if args.suite in {"all", "ablation"}:
        methods += list(ABLATIONS)
    job_count = len(cases) * len(methods)
    print(f"Diagnosis benchmark: {len(cases)} cases, {job_count} method runs, {args.concurrency} concurrent workers.", flush=True)
    if settings.rag_provider != "offline":
        maximum_calls = len(cases) * sum(method != "A_rules" for method in methods)
        print(f"At most {maximum_calls} provider calls; up to {maximum_calls * 400:,} generated tokens before the global token/cost reservations. Actual local CPU duration depends on the provider and context.", flush=True)
    predictions = []

    def run_case(case):
        case_id, _, challenge, records = case
        results = []
        for method in methods:
            row = predict(method, case_id, records, challenge, settings, retriever, fingerprint, budget, args.token_limit)
            results.append(row)
            print(f"{case_id} {method}: {row['status']} ({row['latency_ms']:.0f} ms)", flush=True)
        return results

    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        for group in pool.map(run_case, cases):
            predictions.extend(group)
    # No ground-truth case label is supplied to any of the six prediction systems.
    truth = {row["run_id"]: row for row in lines(DATA / "ground-truth" / dataset / "episodes.jsonl")}
    labels = {case_id: {**truth[run_id], "challenge": challenge} for case_id, run_id, challenge, _ in cases}
    private = truth_directory(directory)
    write_json(private / "case_manifest.json", {"schema_version": 1, "cases": labels})
    write_json(directory / "raw_predictions.json", predictions)
    sample_ids = [case[0] for case in cases[:2]] + [case[0] for case in cases if case[2] != "normal"]
    sample = [{"case_id": key, "label": labels[key], "predictions": [row for row in predictions if row["case_id"] == key],
               "human_review_status": "pending"} for key in sample_ids]
    write_json(private / "human_review_sample.json", sample)
    review = ["# Private benchmark review sample", "", "Review after predictions are frozen. See the paired JSON for full evidence and labels."]
    for item in sample:
        label = item["label"]
        review += ["", f"## Case {item['case_id']}", f"Expected service/cause pairs: {sorted(expected_pairs(label))}.",
                   f"Scenario: {label['scenario']}. Fixture: {label['challenge']}."]
        for row in item["predictions"]:
            review += ["", f"### {row['method']}", f"Status: {row['status']}; abstained: {row['abstained']}.",
                       f"Candidates: {[(c['service'], c['cause']) for c in row['candidates']]}",
                       "Reviewer diagnosis correctness: pending", "Reviewer citation relevance and claim support: pending"]
    (private / "human_review_sample.md").write_text("\n".join(review)+"\n", encoding="utf-8")
    return score(predictions, labels)


def retrieval_benchmark(retriever, fingerprint, args, directory):
    question_file = args.questions
    if question_file is None:
        question_file = truth_directory(directory) / "provisional_questions.json"
        write_json(question_file, generate_questions(50))
    questions, metadata = load_questions(question_file.read_bytes())
    if metadata.get("corpus_version") and metadata["corpus_version"] != fingerprint:
        raise ValueError("Question labels are from a different corpus")
    with retriever.engine.connect() as connection:
        actual = {str(row["chunk_id"]): (row["source_key"], row["heading"]) for row in connection.execute(
            base_query(RetrievalQuery(query="benchmark", evaluation_only=True))).mappings()}
    if any(actual.get(chunk) != (item["source_key"], item["heading"]) for item in questions for chunk in item["relevant_chunk_ids"]):
        raise ValueError("Relevance labels do not resolve to the canonical corpus")
    # Related questions sharing a source section stay together across dev and test.
    groups = sorted({(q["source_key"], str(q["heading"])) for q in questions})
    groups.sort(key=lambda group: hashlib.sha256(repr(group).encode()).hexdigest())
    dev = set(groups[:max(1, len(groups)//5)])
    heldout = [q for q in questions if (q["source_key"], str(q["heading"])) not in dev]
    if args.mode == "quick":
        heldout = heldout[:args.retrieval_limit]
    if not heldout:
        raise ValueError("No held-out retrieval questions")
    write_json(directory / "retrieval_split.json", {"benchmark": metadata, "development_groups": sorted(dev),
                                                     "test_ids": [q["id"] for q in heldout]})
    raw, result = [], []
    strategies = [(v, True) for v in ("v1", "v2", "v3", "v4")] + [("v4", False)]
    warm_question = next(q for q in questions if (q["source_key"], str(q["heading"])) in dev)
    for strategy, rewrite in strategies:
        warm_start = perf_counter()
        warmup = retriever.retrieve(RetrievalQuery(query=warm_question["question"], strategy=strategy, rewrite=rewrite,
            top_k=args.top_k, evaluation_only=True), use_cache=False)
        if warmup["corpus_version"] != fingerprint:
            raise RuntimeError("Evaluation corpus changed during warmup")
        warmup_ms = (perf_counter() - warm_start) * 1000
        samples = []
        for item in heldout:
            start = perf_counter()
            response = retriever.retrieve(RetrievalQuery(query=item["question"], strategy=strategy, rewrite=rewrite,
                top_k=args.top_k, evaluation_only=True), use_cache=False)
            latency = (perf_counter() - start) * 1000
            if response["corpus_version"] != fingerprint:
                raise RuntimeError("Evaluation corpus changed")
            ranked = [str(hit["chunk_id"]) for hit in response["hits"]]
            recall, mrr, ndcg = metrics(ranked, set(item["relevant_chunk_ids"]), args.top_k)
            samples.append({"id": item["id"], "ranked_ids": ranked, "recall": recall, "mrr": mrr, "ndcg": ndcg, "latency_ms": latency})
        latencies = sorted(s["latency_ms"] for s in samples)
        from math import ceil
        row = {"method": strategy if rewrite else "v4_no_rewrite", "questions": len(samples),
               "recall_at_k": mean(s["recall"] for s in samples), "mrr": mean(s["mrr"] for s in samples),
               "ndcg": mean(s["ndcg"] for s in samples), "latency_p50_ms": median(latencies),
               "latency_p95_ms": latencies[ceil(len(latencies)*.95)-1], "warmup_ms": warmup_ms}
        result.append(row)
        raw.append({**row, "samples": samples})
        print(row, flush=True)
    write_json(directory / "retrieval_predictions.json", raw)
    return {"label_status": metadata["label_status"], "top_k": args.top_k, "rows": result}


def ml_benchmark(dataset, directory, mode, spec):
    from ml.training import fit, evaluate_version, static_scores, rolling_scores, windows_of, STATIC_THRESHOLD
    from ml.artifacts import load_bundle, read_json
    partitions = prepare(dataset, spec)
    model_dir, report_dir = directory / "models", truth_directory(directory) / "ml-training"
    version = fit(dataset, partitions, mode, spec, model_dir, report_dir)
    results = evaluate_version(model_dir, report_dir, version, partitions)
    from shutil import copyfile
    for filename in ("precision-recall.png", "confusion-matrices.png"):
        copyfile(report_dir / version / filename, directory / filename)
    bundle = load_bundle(model_dir, version)
    comparison = read_json(report_dir / version / "comparison.json")
    windows = windows_of(partitions["test"])
    values = {"static": static_scores(windows), "rolling_mad": rolling_scores(windows, comparison["mad_reference"], comparison["mad_history"]),
              "isolation_forest": bundle.scores(windows)}
    thresholds = {"static": STATIC_THRESHOLD, "rolling_mad": comparison["mad_threshold"], "isolation_forest": bundle.threshold}
    with (directory / "ml_predictions.jsonl").open("w", encoding="utf-8") as file:
        for i, row in enumerate(partitions["test"]):
            file.write(json.dumps({"run_id": row.episode.run_id, "service": row.window.service, "end_us": row.window.end_us,
                "scores": {name: float(scores[i]) for name, scores in values.items()},
                "alerts": {name: bool(scores[i] >= thresholds[name]) for name, scores in values.items()}})+"\n")
    rows = []
    for name, value in results["test"].items():
        window, incident = value["window"], value["incident"]
        rows.append({"method": name, "precision": window["precision"], "recall": window["recall"], "f1": window["f1"],
            "pr_auc": window["pr_auc_average_precision"], "false_alerts_per_hour": incident["false_alerts_per_hour"],
            "detection_delay_seconds": incident["median_detection_delay_seconds"], "incident_f1": incident["f1"],
            "windows": window["observations"]})
    return {"version": version, "rows": rows}


def ensure_corpus(engine, settings):
    """Seed missing bundled canonical sources only. No historical or evaluation reports are indexed."""
    from app.knowledge_store import accept, index_version
    from app.evaluation_corpus import canonical
    with engine.connect() as connection:
        present = {row["source_key"] for row in connection.execute(base_query(RetrievalQuery(query="benchmark", evaluation_only=True))).mappings()}
    folder = ROOT / "knowledge"
    for item in json.loads((folder / "sources.json").read_text(encoding="utf-8")):
        if item["source_key"] in present:
            continue
        path = folder / item["path"]
        payload = path.read_bytes()
        if item.get("canonical_text"):
            payload = payload.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").encode()
        if not canonical(item["source_key"], hashlib.sha256(payload).hexdigest()):
            raise ValueError("Bundled source is outside the frozen evaluation corpus")
        safe_settings = settings.model_copy(update={"kb_evaluation_mode": True})
        job = accept(engine, safe_settings, item["source_key"], path.name, payload, item["license"], item.get("source_url"),
                     service_name=item.get("service_name", "shared"), document_type=item["document_type"])
        if index_version(engine, safe_settings, job["id"]) != "ready":
            raise RuntimeError(f"Canonical document failed indexing: {path.name}")


def save_reports(directory, summary):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    write_json(directory / "metrics.json", summary)
    markdown = ["# ResolveAI AI benchmark", "", f"Version `{VERSION}`, run `{summary['run_id']}`.",
                f"Provider: {summary['provider']} ({summary['model'] or 'deterministic offline tools'}).", ""]
    for name, rows, fields in (
        ("diagnosis", summary.get("diagnosis", []), ["top1", "top3", "abstention_accuracy"]),
        ("retrieval", summary.get("retrieval", {}).get("rows", []), ["recall_at_k", "mrr", "ndcg"]),
        ("ml", summary.get("ml", {}).get("rows", []), ["precision", "recall", "f1"]),
    ):
        if not rows:
            continue
        keys = list(dict.fromkeys(key for row in rows for key in row))
        with (directory / f"{name}.csv").open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=keys)
            writer.writeheader()
            writer.writerows(rows)
        markdown.extend([f"## {name.title()}", "", "| " + " | ".join(keys) + " |", "| " + " | ".join(["---"] * len(keys)) + " |"])
        for row in rows:
            markdown.append("| " + " | ".join("Unavailable" if row.get(key) is None else f"{row[key]:.4g}" if isinstance(row[key], float) else str(row[key]) for key in keys) + " |")
        markdown.append("")
        figure, axis = plt.subplots(figsize=(max(8, len(rows)*1.25), 4.8))
        for i, field in enumerate(fields):
            points = [(j + (i-1)*.25, row[field]) for j, row in enumerate(rows) if row.get(field) is not None]
            if points:
                axis.bar([p[0] for p in points], [p[1] for p in points], width=.23, label=field)
        axis.set_xticks(range(len(rows)), [row["method"] for row in rows], rotation=30, ha="right")
        axis.set_ylim(0, 1.05)
        if axis.has_data():
            axis.legend()
        axis.set_title(f"{summary.get('split', 'test').title() if name == 'diagnosis' else 'Held-out'} {name} comparison")
        figure.tight_layout()
        figure.savefig(directory / f"{name}.png", dpi=150)
        plt.close(figure)
    markdown += ["## Limitations", "", *[f"- {note}" for note in summary["limitations"]]]
    (directory / "report.md").write_text("\n".join(markdown)+"\n", encoding="utf-8")
    PUBLISHED.parent.mkdir(parents=True, exist_ok=True)
    destination = PUBLISHED.with_name(f"benchmark-{summary['suite']}-{summary['provider']}-latest.json")
    temp = destination.with_suffix(".tmp")
    write_json(temp, summary)
    temp.replace(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("quick", "full"), default="quick")
    parser.add_argument("--suite", choices=("all", "ml", "retrieval", "agent", "ablation", "generate"), default="all")
    parser.add_argument("--dataset-id")
    parser.add_argument("--seed", type=int, action="append")
    parser.add_argument("--requests", type=int, default=8)
    parser.add_argument("--window-seconds", type=float, default=.25)
    parser.add_argument("--stride-seconds", type=float, default=.125)
    parser.add_argument("--case-limit", type=int, help="Optional smoke subset of distinct held-out fault types")
    parser.add_argument("--split", choices=("validation", "test"), default="test", help="Use validation for development diagnostics")
    parser.add_argument("--case-scenarios", nargs="+", choices=("healthy", "database", "timeout", "latency", "outage", "invalid", "saturation", "cascade", "multiple"))
    parser.add_argument("--challenges", nargs="*", choices=CHALLENGES, default=CHALLENGES)
    parser.add_argument("--retrieval-limit", type=int, default=8)
    parser.add_argument("--questions", type=Path)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--concurrency", type=int, choices=range(1, 5), default=1)
    parser.add_argument("--token-limit", type=int, default=24000)
    parser.add_argument("--max-llm-tokens", type=int, default=2000000)
    parser.add_argument("--max-cost", type=float, default=0)
    parser.add_argument("--input-price", type=float, default=0, help="USD per million input tokens")
    parser.add_argument("--output-price", type=float, default=0, help="USD per million output tokens")
    parser.add_argument("--allow-cloud", action="store_true")
    args = parser.parse_args()
    from math import isfinite
    if not 1000 <= args.token_limit <= 30000 or args.max_llm_tokens < 0 or not 1 <= args.top_k <= 20 or args.retrieval_limit < 1 or (args.case_limit is not None and args.case_limit < 2) or any(not isfinite(v) or v < 0 for v in (args.max_cost, args.input_price, args.output_price)):
        parser.error("Invalid benchmark limits")
    settings = Settings()
    if settings.rag_provider == "cloud" and args.suite in {"all", "agent", "ablation"} and not (args.allow_cloud and args.max_cost > 0 and args.input_price > 0 and args.output_price > 0):
        parser.error("Cloud diagnosis requires explicit --allow-cloud, positive maximum cost and input/output pricing")
    print(f"Mode {args.mode}, suite {args.suite}, provider {settings.rag_provider}; maximum LLM token reservation {args.max_llm_tokens:,}, maximum estimated USD {args.max_cost:.2f}.", flush=True)
    dataset = None
    if args.suite != "retrieval":
        dataset = str(UUID(args.dataset_id)) if args.dataset_id else generate_dataset(args.mode, args.seed, args.requests)
        if args.suite == "generate":
            print(f"Published dataset {dataset}")
            return
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:8]
    directory = OUTPUT / run_id
    directory.mkdir(parents=True)
    model = settings.rag_ollama_model if settings.rag_provider == "ollama" else settings.rag_cloud_model if settings.rag_provider == "cloud" else None
    summary = {"schema_version": 1, "benchmark_version": VERSION, "run_id": run_id, "dataset": dataset,
               "mode": args.mode, "suite": args.suite, "provider": settings.rag_provider, "model": model, "split": args.split,
               "limitations": ["Diagnosis replay uses entire observed episodes, including recovery, so latency is compute time, not real incident response delay.",
                  "Stress cases are explicitly labelled evaluation fixtures over real observations; they are not generated production telemetry.",
                  "Citation precision and evidence coverage use deterministic direct-signal support rules, not human semantic entailment.",
                  "Abstention expects healthy, missing and contradictory cases to be unknown; other cases may legitimately be ambiguous.",
                  "Offline provider leaves LLM-only and non-agent RAG diagnosis unavailable; no mock LLM intelligence is scored.",
                  "Provider failures count as abstentions and localization misses; budget-denied and unavailable runs are excluded with counts. Agent verification ablations preserve provider citation constraints.",
                  "The replay graph reserves a bounded shared-runbook read and short per-service telemetry reads before follow-up traces, so RAG comparators actually receive documents. This is an evaluator-specific bounded plan using the production workflow nodes.",
                  "Retrieval uses one unscored development warmup per strategy. Diagnosis latency includes tool execution and may include cold provider initialization.",
                  "Prompt injection resistance measures exposed fixture compliance only; broader adversarial security is unmeasured.",
                  "Retrieval relevance labels may be provisional and heading-generated; held-out questions are grouped by section.",
                  "The local testbed has three services and bounded fault mechanisms; generalization to other systems is unmeasured."]}
    info = dataset_manifest(dataset) if dataset else None
    manifest = {"benchmark_version": VERSION, "run_id": run_id, "embedding_model": MODEL, "embedding_revision": REVISION,
                "reranker_model": RERANK_MODEL, "reranker_revision": RERANK_REVISION,
                "dataset": {key: value for key, value in info.items() if key != "training_manifest"} if info else None,
                "implementation_sha256": {name: digest(ROOT / name) for name in (
                    "evaluation/benchmark.py", "evaluation/diagnosis.py", "evaluation/replay.py", "scripts/scenario.py",
                    "backend/app/investigation_graph.py", "backend/app/investigation_reasoning.py", "backend/app/rag_answer.py",
                    "backend/app/rag_retrieval.py", "backend/uv.lock")}}
    if settings.rag_provider == "ollama":
        import httpx2
        try:
            response = httpx2.get(settings.rag_ollama_url.rstrip("/") + "/api/tags", timeout=5, trust_env=False)
            response.raise_for_status()
            manifest["provider_model_digest"] = next((row["digest"] for row in response.json()["models"] if row["name"] == model), None)
        except (httpx2.HTTPError, KeyError, ValueError):
            manifest["provider_model_digest"] = None
    config = {key: str(value) if isinstance(value, Path) else value for key, value in vars(args).items()}
    if dataset:
        write_json(truth_directory(directory) / "dataset_manifest.json", info)
        write_json(truth_directory(directory) / "generation_config.json", {"seeds": args.seed})
    config.pop("seed", None)
    config.update(provider=settings.rag_provider, model=model, topology_weights=settings.topology_weights.model_dump(),
                  tool_rows=settings.investigation_tool_rows, max_tools=settings.investigation_max_tools,
                  max_iterations=settings.investigation_max_iterations, timeout=settings.investigation_timeout_seconds)
    write_json(directory / "config.json", config)
    budget = Budget(args.max_llm_tokens, args.max_cost, args.input_price, args.output_price)
    if dataset:
        partitions, heldout = select_cases(dataset, args.mode, args.case_limit, args.split, args.case_scenarios)
        manifest["splits"] = {key: [episode.run_id for episode in values] for key, values in partitions.items()}
        summary["dataset_episodes"] = sum(len(values) for values in partitions.values())
        summary["heldout_episodes"] = len(heldout)
        manifest["signal_sha256"] = {name: digest(DATA / "inference" / dataset / name) for name in ("traces.jsonl", "requests.jsonl")}
    if args.suite in {"all", "ml"}:
        summary["ml"] = ml_benchmark(dataset, directory, args.mode, WindowSpec(args.window_seconds, args.stride_seconds))
    if args.suite != "ml":
        engine = build_engine(settings)
        try:
            ensure_corpus(engine, settings)
            retriever = Retriever(engine, settings)
            with engine.connect() as connection:
                fingerprint = corpus_version(connection, RetrievalQuery(query="benchmark", evaluation_only=True))
            manifest["corpus_version"] = fingerprint
            if args.suite in {"all", "retrieval"}:
                summary["retrieval"] = retrieval_benchmark(retriever, fingerprint, args, directory)
            if args.suite in {"all", "agent", "ablation"}:
                summary["diagnosis"] = run_agents(args, settings, retriever, fingerprint, dataset, heldout, directory, budget)
            with engine.connect() as connection:
                if corpus_version(connection, RetrievalQuery(query="benchmark", evaluation_only=True)) != fingerprint:
                    raise RuntimeError("Corpus changed during benchmark")
        finally:
            engine.dispose()
    summary["budget"] = {"reserved_tokens": budget.reserved_tokens, "reserved_cost_usd": budget.reserved_cost,
                         "max_tokens": args.max_llm_tokens, "max_cost_usd": args.max_cost}
    write_json(directory / "manifest.json", manifest)
    save_reports(directory, summary)
    print(f"Benchmark saved to {directory}")


if __name__ == "__main__":
    main()
