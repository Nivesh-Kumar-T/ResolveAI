"""Typed human review commands; no executable remediation payloads."""
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.investigation_types import Cause
from app.telemetry_types import Service

ReviewAction = Literal["approve", "reject", "request_more_evidence", "correct_diagnosis",
                       "acknowledge", "resolve", "close"]


class Correction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cause: Cause
    service: Service | None = None
    evidence_ids: list[UUID] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def validate_service(self):
        if (self.cause == "unknown") != (self.service is None):
            raise ValueError("Unknown diagnoses have no root service; other causes require one")
        return self


class VersionedRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_version: int = Field(ge=0)
    rationale: str = Field(min_length=3, max_length=2000)


class ReviewRequest(VersionedRequest):
    action: ReviewAction
    recommendation_id: UUID | None = None
    correction: Correction | None = None

    @model_validator(mode="after")
    def validate_fields(self):
        if (self.action in ("approve", "reject")) != (self.recommendation_id is not None):
            raise ValueError("Recommendation ID is required only for approval or rejection")
        if (self.action == "correct_diagnosis") != (self.correction is not None):
            raise ValueError("Correction payload is required only for diagnosis correction")
        return self
