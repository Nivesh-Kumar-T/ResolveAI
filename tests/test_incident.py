"""Explicit software fixtures for human review and corpus boundaries."""
import hashlib
import json
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import SecretStr, ValidationError

from app.evaluation_corpus import CANONICAL_CHECKSUMS, REVIEWED_PREFIX, canonical
from app.incident_lifecycle import Conflict, Lifecycle, TRANSITIONS, validate_transition
from app.incident_types import ReviewRequest
from app.knowledge_store import accept
from app.settings import Settings


def test_lifecycle_transition_matrix():
    for current in Lifecycle:
        for target in Lifecycle:
            if target in TRANSITIONS[current]:
                validate_transition(current, target)
            else:
                with pytest.raises(Conflict):
                    validate_transition(current, target)
    assert not TRANSITIONS[Lifecycle.CLOSED]


def test_review_requires_version_and_valid_action_fields():
    with pytest.raises(ValidationError):
        ReviewRequest(action="approve", expected_version=0, rationale="review")
    with pytest.raises(ValidationError):
        ReviewRequest(action="resolve", expected_version=0, rationale="review", recommendation_id=uuid4())
    with pytest.raises(ValidationError):
        ReviewRequest(action="acknowledge", expected_version=0, rationale="review", actor="forged")
    with pytest.raises(ValidationError):
        ReviewRequest(action="correct_diagnosis", expected_version=0, rationale="review",
                      correction={"cause": "downstream_timeout"})
    assert ReviewRequest(action="request_more_evidence", expected_version=1, rationale="Inspect new traces")


def test_reviewer_credentials_must_be_distinct():
    token = "fixture-" + "x" * 32
    with pytest.raises(ValidationError):
        Settings(_env_file=None, postgres_password="fixture", reviewer_tokens={"a": token, "b": token})
    with pytest.raises(ValidationError):
        Settings(_env_file=None, postgres_password="fixture", reviewer_tokens={"a": token},
                 telemetry_api_token=SecretStr(token))
    with pytest.raises(ValidationError):
        Settings(_env_file=None, postgres_password="fixture", reviewer_tokens={"a": "short"})


def test_frozen_corpus_hashes_and_restricted_uploads(settings):
    root = Path(__file__).resolve().parents[1] / "knowledge"
    sources = json.loads((root / "sources.json").read_text())
    assert set(CANONICAL_CHECKSUMS) == {item["source_key"] for item in sources}
    for item in sources:
        data = (root / item["path"]).read_bytes()
        assert canonical(item["source_key"], hashlib.sha256(data).hexdigest())
        assert not canonical(item["source_key"], hashlib.sha256(data + b"changed").hexdigest())
    with pytest.raises(ValueError, match="Reserved"):
        accept(None, settings, REVIEWED_PREFIX + str(uuid4()), "report.json", b'{"summary":"fixture"}',
               "fixture", None)
    with pytest.raises(ValueError, match="Training or evaluation"):
        accept(None, settings, "fixture", "labels.json", b'{"scenario":"timeout"}', "fixture", None)
    with pytest.raises(ValueError, match="frozen canonical"):
        accept(None, settings.model_copy(update={"kb_evaluation_mode": True}), "fixture", "report.md",
               b"benchmark result", "fixture", None)

def test_unconfigured_review_is_disabled(settings):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.incident_api import router
    app = FastAPI()
    app.state.settings = settings
    app.include_router(router)
    assert TestClient(app).get(f"/api/v1/incidents/{uuid4()}/report").status_code == 403
