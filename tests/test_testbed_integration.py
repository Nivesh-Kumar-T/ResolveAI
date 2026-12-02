import os
from time import sleep
from uuid import uuid4

import httpx2
import pytest

pytestmark = [
    pytest.mark.testbed,
    pytest.mark.skipif(os.getenv("RESOLVEAI_RUN_TESTBED") != "1", reason="Run inside the private testbed"),
]


def test_order_and_payment_are_persistent_and_idempotent() -> None:
    order_id = str(uuid4())
    correlation_id = str(uuid4())
    with httpx2.Client(base_url="http://gateway:8010", timeout=5, trust_env=False) as client:
        body = {"id": order_id, "item": "book"}
        created = client.post("/orders", json=body, headers={"x-correlation-id": correlation_id})
        assert created.status_code == 201
        assert created.headers["x-correlation-id"] == correlation_id
        entity = created.json()
        assert entity["id"] == order_id and entity["payment_id"] and entity["state"] == "paid"
        assert client.get(f"/orders/{order_id}").json() == entity
        assert client.post("/orders", json=body).json() == entity
        assert client.post("/orders", json={**body, "item": "mouse"}).status_code == 409

    with httpx2.Client(base_url="http://payment:8010", timeout=5, trust_env=False) as client:
        payment = {"order_id": order_id, "amount_cents": entity["amount_cents"]}
        assert client.post("/payments", json=payment).json()["id"] == entity["payment_id"]
        assert client.post("/payments", json={**payment, "amount_cents": 1}).status_code == 409


def test_prometheus_scrapes_all_three_services() -> None:
    services: set[str] = set()
    with httpx2.Client(base_url="http://prometheus:9090", timeout=5, trust_env=False) as client:
        for _ in range(10):
            result = client.get("/api/v1/query", params={"query": 'up{job="resolveai-testbed"} == 1'})
            result.raise_for_status()
            services = {row["metric"]["service"] for row in result.json()["data"]["result"]}
            if services == {"gateway", "order", "payment"}:
                break
            sleep(1)
    assert services == {"gateway", "order", "payment"}
