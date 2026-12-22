"""Bootstrap and deployment policy regression fixtures."""
from types import SimpleNamespace

from app import training_init
from ml.artifacts import ArtifactError
from scripts.bootstrap import initialize_env
from services.testbed import create_testbed_app


def test_bootstrap_creates_unique_credentials_and_preserves_existing(tmp_path, capsys):
    first, second = tmp_path / ".env", tmp_path / ".env.second"
    initialize_env(first)
    initialize_env(second)
    initial = first.read_text()
    values = dict(line.split("=", 1) for line in initial.splitlines() if "=" in line and not line.startswith("#"))
    assert len(values["POSTGRES_PASSWORD"]) >= 32
    assert len(values["TELEMETRY_API_TOKEN"]) >= 24
    assert initial != second.read_text()
    initialize_env(first)
    assert first.read_text() == initial
    assert values["POSTGRES_PASSWORD"] not in capsys.readouterr().out


def test_training_job_reuses_model_or_signals_missing(monkeypatch):
    monkeypatch.setattr("sys.argv", ["training_init", "verify"])
    monkeypatch.delenv("ML_MODEL_VERSION", raising=False)
    monkeypatch.setattr(training_init, "load_bundle", lambda *args: SimpleNamespace(version="fixture-v1"))
    assert training_init.main() == 0

    def unavailable(*args):
        raise ArtifactError("missing", "fixture")

    monkeypatch.setattr(training_init, "load_bundle", unavailable)
    assert training_init.main() == 3
    monkeypatch.setenv("ML_MODEL_VERSION", "explicit-version")
    assert training_init.main() == 1


def test_training_job_requires_existing_data(monkeypatch):
    monkeypatch.setattr("sys.argv", ["training_init", "dataset"])
    monkeypatch.setattr(training_init, "reusable", lambda mode: None)
    assert training_init.main() == 3
    monkeypatch.setattr(training_init, "reusable", lambda mode: "fixture-dataset")
    assert training_init.main() == 0


def test_public_gateway_never_installs_fault_routes(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DEPLOYMENT_ENV", "development")
    monkeypatch.setenv("DASHBOARD_READ_ONLY", "true")
    monkeypatch.setenv("TESTBED_ROLE", "gateway")
    monkeypatch.setenv("TESTBED_LOCAL", "1")
    app = create_testbed_app()
    assert not any(getattr(route, "path", "").startswith("/local/") for route in app.routes)
