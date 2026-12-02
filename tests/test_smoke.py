import os

import httpx2
import pytest

pytestmark = [
    pytest.mark.smoke,
    pytest.mark.skipif(
        os.getenv("RESOLVEAI_RUN_SMOKE") != "1", reason="Run from the Compose smoke service",
    ),
]


def test_api_serves_healthy_dependencies_and_versioned_contract() -> None:
    with httpx2.Client(base_url="http://api:8000", timeout=8, trust_env=False) as client:
        live = client.get("/health/live")
        assert live.json() == {"status": "alive"}
        assert live.headers["x-request-id"]

        ready = client.get("/health/ready")
        assert ready.status_code == 200
        assert ready.json()["components"] == {"postgres": "up", "redis": "up"}

        api = client.get("/api/v1/status")
        assert api.status_code == 200
        assert api.json()["api_version"] == "v1"


@pytest.mark.parametrize("path", ["/", "/system"])
def test_dashboard_renders_the_real_api_status(path: str) -> None:
    response = httpx2.get(f"http://frontend:3000{path}", timeout=15, trust_env=False)
    assert response.status_code == 200
    assert all(name in response.text for name in ("API readiness", "PostgreSQL", "Redis"))
    assert ">Ready<" in response.text
    assert response.text.count(">Connected<") == 2
