from uuid import uuid4

import httpx2
import pytest
from fastapi.testclient import TestClient

from services.testbed import FaultState, create_service


@pytest.mark.parametrize(("mode", "expected"), [("error", 500), ("outage", 503)])
def test_leaf_faults_expire(mode, expected) -> None:
    now = [0.0]
    payload = {"request_id": str(uuid4()), "item_id": "book"}
    with TestClient(create_service("payment", FaultState(lambda: now[0]))) as client:
        assert client.post("/check", json=payload).status_code == 200
        assert client.post("/fault", json={"mode": mode, "seconds": 2}).status_code == 204
        assert client.post("/check", json=payload).status_code == expected
        now[0] = 2.0
        assert client.post("/check", json=payload).status_code == 200


def test_latency_is_bounded_and_checkout_calls_both_dependencies(monkeypatch) -> None:
    sleeps = []
    monkeypatch.setattr("services.testbed.sleep", sleeps.append)
    with TestClient(create_service("inventory")) as client:
        assert client.post("/fault", json={"mode": "latency", "seconds": 16}).status_code == 422
        assert client.post("/fault", json={"mode": "latency", "seconds": 2}).status_code == 204
        assert client.post("/check", json={"request_id": str(uuid4()), "item_id": "book"}).status_code == 200
    assert sleeps == [0.2]

    calls = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        calls.append(request.url.host)
        return httpx2.Response(200 if request.url.host == "inventory" else 503)

    with TestClient(create_service("checkout", transport=httpx2.MockTransport(respond))) as client:
        result = client.post("/checkout", json={"request_id": str(uuid4()), "item_id": "book"})
    assert result.status_code == 502
    assert result.json()["detail"] == "payment check failed"
    assert calls == ["inventory", "payment"]
