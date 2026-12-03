"""Import published inference files or a live Prometheus snapshot."""

import argparse
import json
import os
from collections.abc import Iterator
from pathlib import Path
from time import sleep
from uuid import UUID

import httpx2

FILE_SOURCES = {"logs.jsonl": "logs-jsonl", "traces.jsonl": "traces-jsonl", "metrics.jsonl": "intervals-jsonl"}
INFERENCE_ROOT = Path("/datasets/inference")
MAX_CHUNK = 512 * 1024
MAX_LINE = 64 * 1024
LINES_PER_CHUNK = 32


def make_client() -> httpx2.Client:
    token = os.environ.get("TELEMETRY_API_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return httpx2.Client(
        base_url=os.environ.get("TELEMETRY_API_URL", "http://api:8000"),
        headers=headers, timeout=12, trust_env=False,
    )


def chunks(path: Path) -> Iterator[bytes]:
    buffer = bytearray()
    lines = 0
    with path.open("rb") as stream:
        while line := stream.readline(MAX_LINE + 1):
            if len(line) > MAX_LINE:
                raise ValueError("An inference file contains an oversized line")
            if buffer and (lines == LINES_PER_CHUNK or len(buffer) + len(line) > MAX_CHUNK):
                yield bytes(buffer)
                buffer.clear()
                lines = 0
            if line.strip():
                buffer.extend(line)
                lines += 1
    if buffer:
        yield bytes(buffer)


def send(client: httpx2.Client, source: str, payload: bytes) -> dict:
    for attempt in range(3):
        try:
            response = client.post(f"/api/v1/telemetry/ingest/{source}", content=payload)
            if response.status_code not in (429, 502, 503, 504):
                response.raise_for_status()
                return response.json()
            if attempt == 2:
                response.raise_for_status()
        except httpx2.TransportError:
            if attempt == 2:
                raise
        sleep(0.25 * (2 ** attempt))
    raise AssertionError("Retry attempts exhausted")


def upload_dataset(dataset_id: UUID | str, root: Path = INFERENCE_ROOT) -> dict:
    root = root.resolve(strict=True)
    directory = (root / str(UUID(str(dataset_id)))).resolve(strict=True)
    if not directory.is_relative_to(root):
        raise ValueError("Inference directory is outside the configured root")

    def inference_file(name: str) -> Path:
        path = (directory / name).resolve(strict=True)
        if not path.is_relative_to(directory):
            raise ValueError("Inference file is outside the selected dataset")
        return path

    if not inference_file("manifest.json").is_file():
        raise ValueError("The dataset has not been published")
    totals = {"inserted": 0, "duplicates": 0, "rejected": 0, "replayed_batches": 0}
    with make_client() as client:
        for filename, source in FILE_SOURCES.items():
            for payload in chunks(inference_file(filename)):
                receipt = send(client, source, payload)
                if receipt["replayed"]:
                    totals["replayed_batches"] += 1
                    totals["rejected"] += receipt["rejected"]
                else:
                    for key in ("inserted", "duplicates", "rejected"):
                        totals[key] += receipt[key]
                print(json.dumps({"event": "telemetry_batch", "source": source, **receipt}), flush=True)
    return totals


def upload_prometheus() -> dict:
    with httpx2.Client(timeout=8, trust_env=False) as prometheus:
        with prometheus.stream(
            "GET", "http://prometheus:9090/api/v1/query", params={"query": '{__name__=~"resolveai_.+"}'},
        ) as response:
            response.raise_for_status()
            payload = bytearray()
            for chunk in response.iter_bytes():
                if len(payload) + len(chunk) > 1024 * 1024:
                    raise ValueError("Prometheus snapshot exceeded the payload limit")
                payload.extend(chunk)
    with make_client() as client:
        return send(client, "prometheus-json", bytes(payload))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    choices = parser.add_mutually_exclusive_group(required=True)
    choices.add_argument("--dataset-id", type=UUID)
    choices.add_argument("--prometheus", action="store_true")
    args = parser.parse_args()
    result = upload_prometheus() if args.prometheus else upload_dataset(args.dataset_id)
    print(json.dumps(result), flush=True)
    if result["rejected"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
