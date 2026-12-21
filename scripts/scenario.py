"""Generate local testbed datasets without mixing scenario labels into telemetry."""

import argparse
import asyncio
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from random import Random
from time import perf_counter, time_ns
from uuid import uuid4

import httpx2

from services.contracts import PRICES, ROLES
from services.dataset import INFERENCE_FILES, collect_telemetry, metric_interval, parse_metrics, publish, telemetry_offsets
from services.faults import FAULTS_BY_ROLE
from services.telemetry_upload import upload_dataset

SCENARIOS = {
    "healthy": None,
    "database": "order",
    "timeout": "payment",
    "latency": "payment",
    "outage": "payment",
    "invalid": "payment",
    "saturation": "payment",
    "cascade": "payment",
    "error": "payment",
    "multiple": "payment",
}
DEFAULT_SCENARIOS = tuple(name for name in SCENARIOS if name not in {"error", "multiple"})
AI_SCENARIOS = (*DEFAULT_SCENARIOS, "multiple")
GATEWAY = "http://gateway:8010"
FAULT_TTL = 12
INFERENCE = Path("/datasets/inference")
GROUND_TRUTH = Path("/datasets/ground-truth")
RAW = Path("/telemetry")


def progress(event: str, **fields: object) -> None:
    print(json.dumps({"event": event, **fields}), file=sys.stderr, flush=True)


@contextmanager
def exclusive_run():
    # The CLI runs inside a Linux Compose container, including on Windows hosts.
    import fcntl

    lock_path = Path(os.getenv("TESTBED_CONTROL_LOCK", str(GROUND_TRUTH / ".runner.lock")))
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError("Another testbed run is active") from error
        yield


async def verify_ready(client: httpx2.AsyncClient) -> None:
    urls = [f"http://{role}:8010/health" for role in ROLES] + ["http://prometheus:9090/-/ready"]
    for _ in range(12):
        results = await asyncio.gather(*(client.get(url, timeout=2) for url in urls), return_exceptions=True)
        if all(isinstance(result, httpx2.Response) and result.is_success for result in results):
            return
        await asyncio.sleep(0.5)
    raise RuntimeError("Testbed is not ready. Check Compose logs or run the recovery command.")


async def control(client: httpx2.AsyncClient, target: str, mode: str | None = None) -> dict:
    url = f"http://{target}:8010/local/fault"
    response = (
        await client.delete(url) if mode is None
        else await client.post(url, json={"mode": mode, "seconds": FAULT_TTL})
    )
    response.raise_for_status()
    return response.json()


async def snapshot(client: httpx2.AsyncClient) -> dict[str, dict[str, float]]:
    async def scrape(role: str) -> tuple[str, dict[str, float]]:
        response = await client.get(f"http://{role}:8010/metrics")
        response.raise_for_status()
        return role, parse_metrics(response.text)

    return dict(await asyncio.gather(*(scrape(role) for role in ROLES)))


async def generate_traffic(
    client: httpx2.AsyncClient, rng: Random, run_id: str, count: int, concurrency: int,
    phase_seconds: float = 0,
) -> list[dict]:
    slots = asyncio.Semaphore(concurrency)
    waves = (count + concurrency - 1) // concurrency

    async def submit(item: str, index: int) -> dict:
        if phase_seconds:
            await asyncio.sleep((index // concurrency) * phase_seconds / waves)
        order_id, correlation_id = str(uuid4()), str(uuid4())
        async with slots:
            started_ns, start = time_ns(), perf_counter()
            response = await client.post(
                f"{GATEWAY}/orders", headers={"x-correlation-id": correlation_id},
                json={"id": order_id, "item": item},
            )
            return {
                "run_id": run_id, "correlation_id": correlation_id, "order_id": order_id,
                "start_ns": started_ns, "end_ns": time_ns(), "status_code": response.status_code,
                "duration_ms": round((perf_counter() - start) * 1000, 3),
            }

    return await asyncio.gather(*(submit(rng.choice(tuple(PRICES)), index) for index in range(count)))


def verify_outcome(mode: str, rows: list[dict], metric_rows: list[dict], target: str | None) -> None:
    codes = {row["status_code"] for row in rows}
    expected_codes = {
        "healthy": {201}, "database": {503}, "timeout": {504}, "latency": {201},
        "outage": {503}, "invalid": {502}, "saturation": {201, 503}, "cascade": {503, 504}, "error": {502},
        "multiple": {503},
    }
    if codes != expected_codes[mode]:
        raise RuntimeError(f"{mode} produced HTTP statuses {sorted(codes)}; expected {sorted(expected_codes[mode])}")
    if mode in {"latency", "multiple"} and min(row["duration_ms"] for row in rows) < 200:
        raise RuntimeError("Injected latency was not observed")
    if mode == "database" and not any(
        row["service"] == target and row["db_connection_errors"] > 0 for row in metric_rows
    ):
        raise RuntimeError("Database connection failures were missing from the metrics")


async def run_episode(
    client: httpx2.AsyncClient, seed: int, mode: str, target: str | None,
    count: int, signals: dict[str, list[dict]], phase_seconds: float = 0, report_progress=progress,
) -> dict:
    run_id = str(uuid4())
    rng = Random(f"{seed}:{mode}")
    episode = {"run_id": run_id, "seed": seed, "scenario": mode, "fault_service": target, "phases": []}
    offsets = telemetry_offsets(RAW)
    completed_requests: list[dict] = []

    async def phase(name: str, workload: str) -> None:
        report_progress("phase_started", scenario=mode, seed=seed, phase=name, run_id=run_id)
        before = await snapshot(client)
        start_ns = time_ns()
        size = max(8, count) if workload == "cascade" else max(4, count) if workload == "saturation" else count
        concurrency = 8 if workload == "cascade" else 4 if workload == "saturation" else min(4, count)
        if phase_seconds and workload not in ("cascade", "saturation"):
            concurrency = min(concurrency, 2)
        requests = await generate_traffic(client, rng, run_id, size, concurrency, phase_seconds)
        traffic_end_ns = time_ns()
        if workload in ("timeout", "cascade"):
            # The payment handler can finish after the calling service's timeout.
            await asyncio.sleep(1.45)
        after = await snapshot(client)
        end_ns = time_ns()
        metric_rows = [
            {"run_id": run_id, "service": role, "start_ns": start_ns, "end_ns": end_ns,
             **metric_interval(before[role], after[role])}
            for role in ROLES
        ]
        verify_outcome(workload, requests, metric_rows, target)
        if next(row for row in metric_rows if row["service"] == "gateway")["requests"] != len(requests):
            raise RuntimeError("Gateway request counters did not match the generated workload")
        episode["phases"].append({
            "name": name, "start_ns": start_ns, "end_ns": end_ns, "traffic_end_ns": traffic_end_ns,
            "is_fault": name == "fault" and target is not None, "request_count": len(requests),
        })
        if name == "fault":
            failure_fraction = sum(row["status_code"] >= 500 for row in requests) / len(requests)
            episode["severity"] = ("none" if target is None else "high" if failure_fraction >= .75
                                   else "medium" if failure_fraction >= .25 else "low")
        signals["metrics"].extend(metric_rows)
        completed_requests.extend(requests)

    await phase("baseline", "healthy")
    if target is None:
        await phase("fault", "healthy")
    elif mode == "multiple":
        # Simultaneous gateway latency and payment outage. Both are observable on checkout requests.
        activated = []
        episode["faults"] = []
        try:
            for service, fault in (("gateway", "latency"), ("payment", "outage")):
                timing = await control(client, service, fault)
                activated.append(service)
                episode["faults"].append({"service": service, "mode": fault, **timing})
            episode["fault"] = {"started_ns": max(item["started_ns"] for item in episode["faults"]),
                                "expires_ns": min(item["expires_ns"] for item in episode["faults"])}
            await phase("fault", mode)
            if episode["phases"][-1]["traffic_end_ns"] >= episode["fault"]["expires_ns"]:
                raise RuntimeError("A simultaneous fault expired before traffic completed")
        finally:
            cleared = await asyncio.gather(*(control(client, service) for service in activated))
            for fault, timing in zip(episode["faults"], cleared, strict=True):
                fault.update(timing)
            if cleared and "fault" in episode:
                episode["fault"]["cleared_ns"] = max(item["cleared_ns"] for item in cleared)
    else:
        episode["fault"] = await control(client, target, mode)
        try:
            await phase("fault", mode)
            if episode["phases"][-1]["traffic_end_ns"] >= episode["fault"]["expires_ns"]:
                raise RuntimeError("The fault expired before traffic completed. Reduce --requests.")
        finally:
            episode["fault"].update(await control(client, target))
    await phase("recovery", "healthy")

    correlations = {row["correlation_id"] for row in completed_requests}
    collected = collect_telemetry(offsets, correlations)
    for signal, rows in collected.items():
        gateway_ids = {
            row["correlation_id"] if signal == "logs" else row["attributes"]["correlation_id"]
            for row in rows if row["service"] == "gateway" and (signal == "logs" or row["kind"] == "SERVER")
        }
        if gateway_ids != correlations:
            raise RuntimeError(f"Gateway {signal} did not cover every generated request")
        signals[signal].extend({"run_id": run_id, **row} for row in rows)
    signals["requests"].extend(completed_requests)
    report_progress("episode_completed", scenario=mode, seed=seed, requests=len(completed_requests), run_id=run_id)
    return episode


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("quick", "benchmark", "ai-benchmark"), default="quick")
    scenario_args = parser.add_mutually_exclusive_group()
    scenario_args.add_argument("--scenarios", choices=SCENARIOS, nargs="+")
    scenario_args.add_argument("--fault", choices=SCENARIOS, help="select a single scenario")
    parser.add_argument("--target", choices=ROLES, help="override the target for a single --fault")
    parser.add_argument("--seed", type=int, action="append", help="repeat for multiple seeds")
    parser.add_argument("--requests", type=int, help="requests per phase")
    parser.add_argument("--phase-seconds", type=float, help="spread traffic waves across this many seconds")
    parser.add_argument("--recover", action="store_true", help="clear all faults and check readiness")
    parser.add_argument("--ingest", action="store_true", help="import the published inference dataset into PostgreSQL")
    parser.add_argument("--verify", action="store_true", help="retained for existing commands; verification is automatic")
    args = parser.parse_args()
    if args.target and (not args.fault or args.fault not in FAULTS_BY_ROLE[args.target]):
        parser.error("--target must support the single requested --fault")
    args.seeds = args.seed if args.seed is not None else (list(range(1100, 1112)) if args.mode == "ai-benchmark" else [42] if args.mode == "quick" else [42, 43, 44])
    args.scenarios = [args.fault] if args.fault else list(dict.fromkeys(args.scenarios or (AI_SCENARIOS if args.mode == "ai-benchmark" else DEFAULT_SCENARIOS)))
    if args.requests is None:
        args.requests = 8 if args.mode == "ai-benchmark" else 6 if args.mode == "quick" else 24
    if args.phase_seconds is None:
        args.phase_seconds = .75 if args.mode == "ai-benchmark" else 0
    if len(set(args.seeds)) != len(args.seeds):
        parser.error("Seeds must be distinct chronological groups")
    if not 2 <= args.requests <= 48 or len(args.seeds) * len(args.scenarios) * args.requests > 2500:
        parser.error("Use 2 to 48 requests per phase and at most 2500 requests per phase across the matrix")
    if not 0 <= args.phase_seconds <= 4:
        parser.error("--phase-seconds must be between 0 and 4")
    return args


async def run(args: argparse.Namespace) -> None:
    async with httpx2.AsyncClient(timeout=5, trust_env=False) as client:
        if args.recover:
            await asyncio.gather(*(control(client, role) for role in ROLES))
            await verify_ready(client)
            progress("testbed_recovered")
            return
        await verify_ready(client)
        dataset_id = str(uuid4())
        progress("dataset_started", dataset_id=dataset_id, mode=args.mode, seeds=args.seeds)
        created_ns = time_ns()
        signals: dict[str, list[dict]] = {name: [] for name in INFERENCE_FILES}
        episodes = []
        for seed in args.seeds:
            modes = args.scenarios.copy()
            Random(seed).shuffle(modes)
            for mode in modes:
                target = args.target or SCENARIOS[mode]
                if args.mode == "ai-benchmark" and mode in {"database", "latency", "outage", "saturation"} and not args.target:
                    supported = sorted(role for role in ROLES if mode in FAULTS_BY_ROLE[role])
                    target = supported[seed % len(supported)]
                episodes.append(await run_episode(
                    client, seed, mode, target, args.requests, signals, args.phase_seconds,
                ))
        publish(INFERENCE, GROUND_TRUTH, dataset_id, signals, episodes, {
            "mode": args.mode, "seeds": args.seeds, "scenarios": args.scenarios,
            "requests_per_phase": args.requests, "fault_ttl_seconds": FAULT_TTL,
            "phase_seconds": args.phase_seconds,
        }, created_ns)
        progress("dataset_published", dataset_id=dataset_id, episodes=len(episodes))
        print(json.dumps({"dataset_id": dataset_id, "episodes": len(episodes),
                          "files": {name: len(rows) for name, rows in signals.items()}}))
        if args.ingest:
            receipt = await asyncio.to_thread(upload_dataset, dataset_id, INFERENCE)
            progress("dataset_ingested", dataset_id=dataset_id, **receipt)
            if receipt["rejected"]:
                raise RuntimeError("Some telemetry records were rejected. See the ingestion error API.")


def main() -> None:
    args = parse_args()
    GROUND_TRUTH.mkdir(parents=True, exist_ok=True)
    INFERENCE.mkdir(parents=True, exist_ok=True)
    with exclusive_run():
        asyncio.run(run(args))


if __name__ == "__main__":
    main()
