"""Generate provisional relevance labels and evaluate retrieval strategies."""
import argparse
import hashlib
import json
import math
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path
from uuid import UUID

from app.database import build_engine
from app.knowledge_embedding import MODEL, REVISION
from app.knowledge_models import chunks
from app.rag_retrieval import (
    RERANK_MODEL, RERANK_REVISION, STOP_WORDS, RetrievalQuery, Retriever, base_query, corpus_version,
)
from app.settings import Settings

ROOT = Path(__file__).resolve().parents[2]
STRATEGIES = ("v1", "v2", "v3", "v4")
GENERATOR_VERSION = "heading-templates-v1"
QUESTION_TEMPLATES = (
    "What does the knowledge base say about {topic}?",
    "What information should an operator review for {topic}?",
    "Where can I find guidance on {topic}?",
    "What should I know when investigating {topic}?",
    "Which evidence or instructions are documented for {topic}?",
    "What is the documented procedure or explanation for {topic}?",
    "Can you locate the relevant documentation about {topic}?",
    "What details are available in the knowledge base for {topic}?",
)


def provisional_questions(rows: list[dict], count: int, fingerprint: str) -> dict:
    """Draft reproducible questions from actual indexed sections, for human review."""
    if not 50 <= count <= 500:
        raise ValueError("A benchmark requires 50 to 500 questions")
    sections = {}
    for row in sorted(rows, key=lambda item: (item["source_key"], str(item["version_id"]), item["ordinal"])):
        heading = row["heading"]
        # Unheaded text has no natural section title; use a short set of meaningful
        # terms from the actual chunk, while keeping each such chunk independently labelled.
        words = re.findall(r"[A-Za-z0-9]+", row["text"].lower())
        topic = heading or " ".join(dict.fromkeys(word for word in words
                                               if word not in STOP_WORDS and len(word) > 2))[:100]
        if not topic:
            continue
        key = (row["source_key"], heading, None if heading else row["chunk_id"])
        group = sections.setdefault(key, {"topic": topic[:180], "source_key": row["source_key"],
            "filename": row["filename"], "heading": heading, "relevant_chunk_ids": []})
        group["relevant_chunk_ids"].append(str(row["chunk_id"]))
    questions, seen = [], set()
    for template in QUESTION_TEMPLATES:
        for group in sections.values():
            question = template.format(topic=group["topic"])
            if question in seen:
                # A source hint distinguishes two sections with identical headings.
                question = template.format(topic=f'{group["topic"]} in {group["filename"]}')
            if question in seen:
                continue
            seen.add(question)
            questions.append({"id": f"g{len(questions) + 1:03d}", "question": question,
                "relevant_chunk_ids": group["relevant_chunk_ids"], "source_key": group["source_key"],
                "heading": group["heading"], "review_status": "provisional"})
            if len(questions) == count:
                metadata = {"schema_version": 1, "generator_version": GENERATOR_VERSION,
                            "label_status": "provisional", "corpus_version": fingerprint,
                            "questions": questions}
                metadata["benchmark_version"] = hashlib.sha256(
                    json.dumps(metadata, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
                return metadata
    raise ValueError("Insufficient distinct indexed sections for the requested benchmark size")


def generate_questions(count: int) -> dict:
    engine = build_engine(Settings())
    query = RetrievalQuery(query="benchmark", evaluation_only=True)
    try:
        with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection, connection.begin():
            fingerprint = corpus_version(connection, query)
            rows = [dict(row) for row in connection.execute(base_query(query)).mappings()]
            return provisional_questions(rows, count, fingerprint)
    finally:
        engine.dispose()


def load_questions(raw: bytes) -> tuple[list[dict], dict]:
    data = json.loads(raw)
    if isinstance(data, list):
        questions = data
        metadata = {"schema_version": 1, "label_status": "manually_authored_pending_review",
                    "benchmark_version": hashlib.sha256(raw).hexdigest()}
    elif isinstance(data, dict) and data.get("schema_version") == 1:
        questions = data["questions"]
        metadata = {key: value for key, value in data.items() if key != "questions"}
        if any(row.get("review_status") != "reviewed" for row in questions):
            metadata["label_status"] = "provisional"
        metadata["benchmark_version"] = hashlib.sha256(json.dumps(
            {**{key: value for key, value in metadata.items() if key != "benchmark_version"},
             "questions": questions}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    else:
        raise ValueError("Unrecognized benchmark format")
    if len(questions) < 50 or len({row["id"] for row in questions}) != len(questions):
        raise ValueError("Expected at least 50 uniquely identified questions")
    if any(not row["relevant_chunk_ids"] or not row["question"].strip() for row in questions):
        raise ValueError("Each benchmark question requires a relevance label")
    return questions, metadata


def metrics(ranked: list[str], relevant: set[str], k: int) -> tuple[float, float, float]:
    if not relevant or k < 1:
        raise ValueError("metric requires relevance labels and positive k")
    seen = set()
    gains = []
    for item in ranked[:k]:
        gains.append(int(item in relevant and item not in seen))
        seen.add(item)
    recall = sum(gains) / len(relevant)
    reciprocal = next((1 / rank for rank, gain in enumerate(gains, 1) if gain), 0.0)
    dcg = sum(gain / math.log2(rank + 1) for rank, gain in enumerate(gains, 1))
    ideal = sum(1 / math.log2(rank + 1) for rank in range(1, min(k, len(relevant)) + 1))
    return recall, reciprocal, dcg / ideal


def peak_rss_mib() -> float:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                (field, ctypes.c_size_t) for field in ("PeakWorkingSetSize", "WorkingSetSize",
                 "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                 "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
        data = Counters()
        data.cb = ctypes.sizeof(data)
        ctypes.windll.kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        if not ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(),
                                                      ctypes.byref(data), data.cb):
            raise OSError("GetProcessMemoryInfo failed")
        return data.PeakWorkingSetSize / 1024 ** 2
    import resource
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return value / (1024 ** 2 if sys.platform == "darwin" else 1024)


def evaluate(strategy: str, questions: list[dict], k: int) -> dict:
    engine = build_engine(Settings())
    retriever = Retriever(engine, Settings())
    try:
        labels = {UUID(chunk) for item in questions for chunk in item["relevant_chunk_ids"]}
        with engine.connect() as connection:
            rows = connection.execute(base_query(RetrievalQuery(query="benchmark", evaluation_only=True)).where(
                chunks.c.id.in_(labels))).mappings()
            actual = {row["chunk_id"]: (row["source_key"], row["heading"]) for row in rows}
        if any(actual.get(UUID(chunk)) != (item["source_key"], item["heading"])
               for item in questions for chunk in item["relevant_chunk_ids"]):
            raise ValueError("Benchmark labels do not resolve to the seeded corpus. Import the canonical sources first.")
        start = time.perf_counter()
        warmup = retriever.retrieve(RetrievalQuery(query=questions[0]["question"], strategy=strategy, top_k=k, evaluation_only=True),
                                     use_cache=False)
        warmup_ms = (time.perf_counter() - start) * 1000
        fingerprint = warmup["corpus_version"]
        cpu_start = time.process_time()
        samples = []
        for item in questions:
            start = time.perf_counter()
            response = retriever.retrieve(RetrievalQuery(query=item["question"], strategy=strategy, top_k=k, evaluation_only=True),
                                          use_cache=False)
            elapsed = (time.perf_counter() - start) * 1000
            if response["corpus_version"] != fingerprint:
                raise RuntimeError("Corpus changed during evaluation")
            ranked = [str(hit["chunk_id"]) for hit in response["hits"]]
            recall, mrr, ndcg = metrics(ranked, set(item["relevant_chunk_ids"]), k)
            samples.append({"id": item["id"], "ranked_ids": ranked, "recall": recall, "mrr": mrr,
                            "ndcg": ndcg, "latency_ms": elapsed})
        latency = sorted(sample["latency_ms"] for sample in samples)
        return {"strategy": strategy, "corpus_version": fingerprint, "questions": len(samples),
                "recall_at_k": statistics.mean(s["recall"] for s in samples),
                "mrr_at_k": statistics.mean(s["mrr"] for s in samples),
                "ndcg_at_k": statistics.mean(s["ndcg"] for s in samples),
                "latency_mean_ms": statistics.mean(latency), "latency_p50_ms": statistics.median(latency),
                "latency_p95_ms": latency[math.ceil(len(latency) * .95) - 1], "warmup_ms": warmup_ms,
                "cpu_seconds": time.process_time() - cpu_start, "peak_process_rss_mib": peak_rss_mib(),
                "samples": samples}
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", type=Path, default=ROOT / "evaluation/retrieval_questions.json")
    parser.add_argument("--top-k", type=int, choices=range(1, 21), default=5)
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/retrieval/evaluation.json")
    parser.add_argument("--generate-questions", nargs="?", const=ROOT / "artifacts/retrieval/generated_questions.json",
                        type=Path, help="generate a versioned provisional question set from indexed documents")
    parser.add_argument("--count", type=int, default=50, help="number of provisional questions to generate")
    parser.add_argument("--strategy", choices=STRATEGIES, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.generate_questions is not None:
        artifact = generate_questions(args.count)
        args.generate_questions.parent.mkdir(parents=True, exist_ok=True)
        args.generate_questions.write_text(json.dumps(artifact, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps({"path": str(args.generate_questions), "questions": len(artifact["questions"]),
                          "benchmark_version": artifact["benchmark_version"], "label_status": "provisional"}))
        return
    raw = args.questions.read_bytes()
    questions, metadata = load_questions(raw)
    if args.strategy:
        print(json.dumps(evaluate(args.strategy, questions, args.top_k)), flush=True)
        return
    results = []
    for strategy in STRATEGIES:
        process = subprocess.run([sys.executable, "-m", "app.rag_benchmark", "--strategy", strategy,
                                  "--questions", str(args.questions.resolve()), "--top-k", str(args.top_k)],
                                 check=True, capture_output=True, text=True)
        result = json.loads(process.stdout.strip().splitlines()[-1])
        results.append(result)
        print(json.dumps({key: value for key, value in result.items() if key != "samples"}), flush=True)
    if len({result["corpus_version"] for result in results}) != 1:
        raise RuntimeError("Corpus changed between strategies")
    if metadata.get("corpus_version") and metadata["corpus_version"] != results[0]["corpus_version"]:
        raise RuntimeError("Generated benchmark corpus changed; regenerate or review the labels")
    report = {"top_k": args.top_k, "question_sha256": hashlib.sha256(raw).hexdigest(),
              "benchmark": metadata,
              "embedding_model": MODEL, "embedding_revision": REVISION, "rerank_model": RERANK_MODEL,
              "rerank_revision": RERANK_REVISION, "cache": "disabled", "results": results}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(args.output)


if __name__ == "__main__":
    main()
