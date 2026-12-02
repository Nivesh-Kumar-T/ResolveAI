"""Run a bounded, seeded scenario on the private Compose testbed."""

import argparse
import json
from datetime import UTC, datetime
from random import Random
from time import perf_counter, sleep
from uuid import uuid4

import httpx2


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fault", choices=["latency", "error", "outage"], default="latency")
    parser.add_argument("--target", choices=["inventory", "payment"], default="payment")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--verify", action="store_true", help="fail unless the fault and recovery are observed")
    args = parser.parse_args()
    random = Random(args.seed)
    run_id = str(uuid4())
    fault_seconds = 3
    observations = []

    with httpx2.Client(timeout=3.0, trust_env=False) as client:
        for phase in ("baseline", "fault", "recovery"):
            if phase == "fault":
                client.post(
                    f"http://{args.target}:8010/fault",
                    json={"mode": args.fault, "seconds": fault_seconds},
                ).raise_for_status()
            elif phase == "recovery":
                sleep(fault_seconds)

            for _ in range(3):
                item_id = random.choice(("book", "cable", "mouse"))
                request_id = str(uuid4())
                started_at = perf_counter()
                response = client.post(
                    "http://checkout:8010/checkout",
                    json={"item_id": item_id, "request_id": request_id},
                )
                observations.append({
                    "phase": phase,
                    "item_id": item_id,
                    "request_id": request_id,
                    "occurred_at": datetime.now(UTC).isoformat(),
                    "status_code": response.status_code,
                    "duration_ms": round((perf_counter() - started_at) * 1000, 2),
                })

    print(json.dumps({
        "run_id": run_id,
        "seed": args.seed,
        "fault": args.fault,
        "target": args.target,
        "observations": observations,
    }, indent=2))
    if args.verify:
        for observation in observations:
            is_fault = observation["phase"] == "fault"
            expected = 502 if is_fault and args.fault != "latency" else 200
            if observation["status_code"] != expected:
                raise SystemExit(f"Unexpected HTTP status during {observation['phase']}")
            if is_fault and args.fault == "latency" and observation["duration_ms"] < 180:
                raise SystemExit("Expected injected latency during fault phase")


if __name__ == "__main__":
    main()
