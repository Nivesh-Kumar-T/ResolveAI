from asyncio import sleep
from time import monotonic, time_ns
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from services.contracts import Role

FaultMode = Literal["database", "timeout", "latency", "error", "outage", "invalid", "saturation", "cascade"]
FAULTS_BY_ROLE: dict[Role, set[FaultMode]] = {
    "gateway": {"latency", "error", "outage", "saturation"},
    "order": {"database", "latency", "error", "outage", "saturation"},
    "payment": {"database", "timeout", "latency", "error", "outage", "invalid", "saturation", "cascade"},
}


class FaultRequest(BaseModel):
    mode: FaultMode
    seconds: float = Field(ge=0.1, le=15, allow_inf_nan=False)


class FaultState:
    def __init__(self, clock=monotonic):
        self.clock = clock
        self.mode: FaultMode | None = None
        self.expires = 0.0

    def set(self, fault: FaultRequest) -> dict[str, int]:
        if self.active() is not None:
            raise HTTPException(409, "Fault already active")
        started = time_ns()
        self.expires = self.clock() + fault.seconds
        self.mode = fault.mode
        return {"started_ns": started, "expires_ns": started + int(fault.seconds * 1_000_000_000)}

    def active(self) -> FaultMode | None:
        return self.mode if self.clock() < self.expires else None

    def clear(self) -> dict[str, int]:
        self.mode = None
        return {"cleared_ns": time_ns()}


class Capacity:
    """Per-event-loop admission control with no waiting queue."""

    def __init__(self, limit: int):
        self.limit = limit
        self.active = 0

    def enter(self, limit: int | None = None) -> None:
        if self.active >= (self.limit if limit is None else limit):
            raise HTTPException(503, "Service capacity exceeded")
        self.active += 1

    def leave(self) -> None:
        self.active -= 1


async def apply_fault(mode: FaultMode | None) -> None:
    if mode == "error":
        raise HTTPException(500, "Dependency request failed")
    if mode == "outage":
        raise HTTPException(503, "Service unavailable")
    if mode in ("timeout", "cascade"):
        await sleep(1.35)
    if mode in ("latency", "saturation"):
        await sleep(0.25)
