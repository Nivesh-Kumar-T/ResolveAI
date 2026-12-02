"""Isolated checkout, inventory and payment simulators."""

import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from threading import Lock
from time import monotonic, sleep
from typing import Literal
from uuid import UUID

import httpx2
from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, Field

ServiceRole = Literal["checkout", "inventory", "payment"]
FaultMode = Literal["latency", "error", "outage"]


class FaultRequest(BaseModel):
    mode: FaultMode
    seconds: float = Field(ge=0.1, le=15)


class CheckRequest(BaseModel):
    request_id: UUID
    item_id: Literal["book", "cable", "mouse"]


class FaultState:
    def __init__(self, clock: Callable[[], float] = monotonic):
        self._clock = clock
        self._lock = Lock()
        self._fault: FaultRequest | None = None
        self._expires = 0.0

    def set(self, fault: FaultRequest) -> None:
        with self._lock:
            self._fault = fault
            self._expires = self._clock() + fault.seconds

    def active_mode(self) -> FaultMode | None:
        with self._lock:
            if self._fault is None or self._clock() >= self._expires:
                return None
            return self._fault.mode


def create_service(
    role: ServiceRole,
    fault_state: FaultState | None = None,
    transport: httpx2.BaseTransport | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        with httpx2.Client(timeout=1.0, transport=transport, trust_env=False) as client:
            app.state.client = client
            yield

    app = FastAPI(title=f"ResolveAI {role} simulator", lifespan=lifespan)
    faults = fault_state if fault_state is not None else FaultState()

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"service": role, "status": "alive"}

    if role == "checkout":
        @app.post("/checkout")
        def checkout(check: CheckRequest) -> dict[str, str]:
            for dependency in ("inventory", "payment"):
                try:
                    response = app.state.client.post(
                        f"http://{dependency}:8010/check",
                        json=check.model_dump(mode="json"),
                    )
                    response.raise_for_status()
                except httpx2.HTTPError as error:
                    raise HTTPException(502, detail=f"{dependency} check failed") from error
            return {"status": "accepted", "request_id": str(check.request_id)}
    else:
        @app.post("/fault", status_code=204, response_class=Response)
        def set_fault(fault: FaultRequest) -> Response:
            faults.set(fault)
            return Response(status_code=204)

        @app.post("/check")
        def check_dependency(check: CheckRequest) -> dict[str, str]:
            mode = faults.active_mode()
            if mode == "latency":
                sleep(0.2)
            elif mode == "error":
                raise HTTPException(500, detail="Simulated dependency error")
            elif mode == "outage":
                raise HTTPException(503, detail="Simulated dependency unavailable")
            return {"service": role, "request_id": str(check.request_id), "status": "accepted"}

    return app


def create_testbed_app() -> FastAPI:
    role = os.environ.get("TESTBED_ROLE")
    if role not in ("checkout", "inventory", "payment"):
        raise ValueError("TESTBED_ROLE must select checkout, inventory or payment")
    return create_service(role)
