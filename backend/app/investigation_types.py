"""Typed investigation state and allowlisted tool arguments."""
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.telemetry_types import Service, TraceID, utc

ToolName = Literal["query_logs", "query_metrics", "get_trace", "get_service_dependencies",
                   "retrieve_runbooks", "search_historical_incidents", "get_service_health", "analyze_topology"]
Node = Literal["triage", "planner", "collector", "analyzer", "verifier", "report", "end"]
Cause = Literal["database_connection", "downstream_timeout", "invalid_downstream_response",
                "service_unavailable", "high_latency", "unknown"]


class Window(BaseModel):
    start: datetime
    end: datetime

    @field_validator("start", "end")
    @classmethod
    def normalize(cls, value: datetime) -> datetime:
        return utc(value)

    @model_validator(mode="after")
    def order(self):
        if self.start >= self.end or (self.end - self.start).total_seconds() > 900:
            raise ValueError("investigation window must be between zero and 15 minutes")
        return self


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: ToolName
    service: Service | None = None
    trace_id: TraceID | None = None
    limit: int = Field(default=8, ge=1, le=30)

    @model_validator(mode="after")
    def validate_arguments(self):
        service_tools = {"query_logs", "query_metrics", "get_service_health",
                         "retrieve_runbooks", "search_historical_incidents"}
        if (self.name in service_tools) != (self.service is not None):
            raise ValueError("service argument required only for service tools")
        if (self.name == "get_trace") != (self.trace_id is not None):
            raise ValueError("trace_id required only for get_trace")
        return self


class Evidence(BaseModel):
    id: UUID
    source: Literal["log", "metric", "trace", "dependency", "runbook", "historical_incident", "topology"]
    source_id: str = Field(max_length=256)
    service: Service
    timestamp: datetime | None = None
    text: str = Field(max_length=1600)
    facts: dict = Field(default_factory=dict)


class ToolRecord(BaseModel):
    call: ToolCall
    attempt: int = Field(ge=1, le=3)
    status: Literal["reserved", "ok", "failed", "timeout", "interrupted", "budget"]
    evidence_ids: list[UUID] = Field(default_factory=list)
    summary: str = Field(max_length=200)


class Hypothesis(BaseModel):
    id: str
    service: Service
    cause: Cause
    score: int
    support: list[UUID]
    contradiction: list[UUID] = Field(default_factory=list)
    direct: bool = False


class Diagnosis(BaseModel):
    cause: Cause = "unknown"
    service: Service | None = None
    summary: str = "Insufficient verified evidence."
    evidence_ids: list[UUID] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class InvestigationState(BaseModel):
    investigation_id: UUID
    incident_id: UUID
    affected_services: list[Service]
    scope_services: list[Service] = Field(default_factory=list)
    time_range: Window
    deadline: datetime
    provider: Literal["offline", "cloud", "ollama"]
    provider_used: bool = False
    max_iterations: int
    max_tools: int
    token_budget: int
    tool_timeout: int
    tool_retries: int
    tool_rows: int
    classification: str = "untriaged"
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    collected_evidence: list[Evidence] = Field(default_factory=list)
    prior_trace_ids: list[TraceID] = Field(default_factory=list, max_length=50)
    tool_history: list[ToolRecord] = Field(default_factory=list)
    plan: list[ToolCall] = Field(default_factory=list)
    iteration_count: int = 0
    tokens_used: int = 0
    diagnosis: Diagnosis = Field(default_factory=Diagnosis)
    verification_status: Literal["pending", "supported", "contradictory", "insufficient", "cancelled"] = "pending"
    next_node: Node = "triage"
    decision_summary: str = "Investigation queued."
    report: dict | None = None
