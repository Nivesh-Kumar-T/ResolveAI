"""Bounded loopback-only HTTP load check against a running ResolveAI API."""
import argparse
import asyncio
import json
import math
import os
from collections import Counter
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit

import httpx2 as httpx


async def run(args):
    semaphore = asyncio.Semaphore(args.concurrency)
    cookie = os.getenv("RESOLVEAI_SESSION_COOKIE")
    cookies = {"resolveai_session": cookie} if cookie else {}
    async with httpx.AsyncClient(base_url=args.url, cookies=cookies, timeout=10,
                                follow_redirects=False, trust_env=False) as client:
        async def request():
            async with semaphore:
                started = perf_counter()
                try:
                    status = str((await client.get(args.endpoint)).status_code)
                except httpx.HTTPError as error:
                    status = type(error).__name__
                return status, (perf_counter() - started) * 1000

        samples = await asyncio.gather(*(request() for _ in range(args.requests)))
    ordered = sorted(duration for _, duration in samples)
    return {"endpoint": args.endpoint, "requests": args.requests, "concurrency": args.concurrency,
            "statuses": dict(Counter(status for status, _ in samples)),
            "p50_ms": ordered[math.ceil(len(ordered)*.50)-1], "p95_ms": ordered[math.ceil(len(ordered)*.95)-1]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--endpoint", choices=["/health/live", "/health/ready", "/api/v1/dashboard/overview"], default="/health/live")
    parser.add_argument("--requests", type=int, default=40)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--output", type=Path, default=Path("reports/generated/performance/load.json"))
    args = parser.parse_args()
    url = urlsplit(args.url)
    if url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1", "::1"} or url.username or url.password or url.query or url.fragment or url.path not in {"", "/"}:
        parser.error("Only explicit local HTTP origins are supported")
    if not 1 <= args.requests <= 200 or not 1 <= args.concurrency <= 8:
        parser.error("Use 1–200 requests and concurrency 1–8")
    result = asyncio.run(run(args))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    return int(result["statuses"] != {"200": args.requests})


if __name__ == "__main__":
    raise SystemExit(main())
