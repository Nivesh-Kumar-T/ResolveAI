"""Local-only, isolated testbed demo controls. No shell or arbitrary target execution."""
import asyncio
import os
from contextlib import asynccontextmanager
from hmac import compare_digest
from pathlib import Path
from secrets import randbelow
from tempfile import TemporaryDirectory
from typing import Literal

import httpx2
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from services.contracts import ROLES
from services.dataset import INFERENCE_FILES, write_jsonl
from services.telemetry_upload import FILE_SOURCES, chunks, make_client, send

Scenario = Literal["healthy", "database", "timeout", "latency", "outage", "invalid", "saturation", "cascade", "error"]


class DemoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Scenario
    requests: int = Field(default=8, ge=4, le=12)


def enabled():
    return (os.getenv("APP_ENV", "development") in ("development", "test")
            and os.getenv("DEMO_ENABLED", "").lower() == "true"
            and os.getenv("DASHBOARD_READ_ONLY", "false").lower() == "false")


def authorize_demo(request):
    # FastAPI supplies the Authorization header through the typed dependency below.
    if not enabled():
        raise HTTPException(403, "Local demo is disabled")
    token = os.getenv("DEMO_TOKEN", "")
    if len(token) < 32:
        raise HTTPException(403, "Configure a local demo credential")
    scheme, _, supplied = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not compare_digest(token.encode(), supplied.encode()):
        raise HTTPException(401, "Demo authorization required")


def import_signals(signals):
    totals = {"inserted": 0, "duplicates": 0, "rejected": 0}
    with TemporaryDirectory() as directory, make_client() as client:
        for filename, source in FILE_SOURCES.items():
            name = filename.removesuffix(".jsonl")
            rows = signals[name]
            for row in rows:
                row["attributes"] = {**row.get("attributes", {}), "data_origin": "local_demo"}
            path = Path(directory) / filename
            write_jsonl(path, rows)
            for payload in chunks(path):
                receipt = send(client, source, payload)
                for key in totals:
                    totals[key] += receipt[key]
    return totals


def create_app():
    from fastapi import Request
    # This module is copied as run_scenario.py by the image; import only in the controller.
    from run_scenario import SCENARIOS, control, exclusive_run, run_episode, verify_ready

    state = {"status": "idle", "scenario": None, "requests": None, "receipt": None, "message": ""}
    task = None
    guard = asyncio.Lock()

    async def clear_all(client):
        outcomes = await asyncio.gather(*(control(client, role) for role in ROLES), return_exceptions=True)
        if any(isinstance(outcome, BaseException) for outcome in outcomes):
            raise RuntimeError("One or more services could not be recovered")

    async def execute(command):
        try:
            with exclusive_run():
                async with httpx2.AsyncClient(timeout=5, trust_env=False) as client:
                    await verify_ready(client)
                    signals = {name: [] for name in INFERENCE_FILES}
                    try:
                        await run_episode(client, randbelow(2**31), command.scenario,
                                          SCENARIOS[command.scenario], command.requests, signals, 1,
                                          report_progress=lambda event, **fields: None)
                    finally:
                        await clear_all(client)
                receipt = await asyncio.to_thread(import_signals, signals)
                state.update(status="completed" if not receipt["rejected"] else "failed",
                             requests=len(signals["requests"]), receipt=receipt,
                             message="Telemetry imported" if not receipt["rejected"] else "Some records were rejected")
        except asyncio.CancelledError:
            state.update(status="idle", message="Demo cancelled; recovery requested")
            raise
        except Exception as error:
            state.update(status="failed", message=f"Demo failed ({type(error).__name__}). Check service readiness.")

    @asynccontextmanager
    async def lifespan(_app):
        yield
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    app = FastAPI(title="ResolveAI isolated local demo", lifespan=lifespan, docs_url=None, redoc_url=None)

    @app.get("/health")
    async def health():
        return {"status": "alive"}

    def auth(request: Request):
        authorize_demo(request)

    @app.get("/status", dependencies=[Depends(auth)])
    async def status():
        return dict(state)

    @app.post("/run", status_code=202, dependencies=[Depends(auth)])
    async def run(command: DemoRequest):
        nonlocal task
        async with guard:
            if task and not task.done():
                raise HTTPException(409, "A demo is already running")
            state.update(status="running", scenario=command.scenario, requests=None, receipt=None, message="")
            task = asyncio.create_task(execute(command))
            return dict(state)

    @app.post("/recover", dependencies=[Depends(auth)])
    async def recover():
        async with guard:
            if task and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            try:
                with exclusive_run():
                    async with httpx2.AsyncClient(timeout=5, trust_env=False) as client:
                        await clear_all(client)
                        await verify_ready(client)
                state.update(status="idle", scenario=None, message="All testbed services recovered")
            except RuntimeError:
                raise HTTPException(409, "Testbed unavailable or another workload is active")
            except httpx2.HTTPError:
                raise HTTPException(503, "Testbed recovery failed")
            return dict(state)

    return app
