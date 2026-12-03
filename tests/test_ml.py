"""Explicit synthetic fixtures for causal features, telemetry models and evaluation."""

import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sklearn.ensemble import IsolationForest

from app.main import create_app
from ml.artifacts import ARTIFACT_FILES, ArtifactError, Forest, checksum, export_forest, load_bundle, promote, write_json
from ml.dataset import Episode, LabelledWindow, label, split_episodes
from ml.evaluation import evaluate
from ml.features import FEATURES, Event, Sample, Window, WindowSpec, extract, feature_schema
from ml.training import rolling_scores


def fixture_window(end: int, rate: float = 0) -> Window:
    values = (1, rate, 10, 10, 10, 0, 0, None, None, None, None, None)
    return Window("gateway", end - 500_000, end, end - 300_000, end - 200_000, values)


def fixture_bundle(directory: Path) -> Path:
    version = directory / "fixture-model"
    version.mkdir()
    tree = {"left": [-1], "right": [-1], "feature": [-1], "threshold": [-2], "samples": [1]}
    write_json(version / "model.json", {
        "algorithm": "isolation_forest", "threshold": 0.9, "forest": {"max_samples": 2, "trees": [tree]},
    })
    write_json(version / "preprocessing.json", {"medians": [0] * len(FEATURES), "missing_indicators": True})
    write_json(version / "feature_schema.json", feature_schema(WindowSpec()))
    write_json(version / "metadata.json", {
        "version": version.name, "format_version": 1,
        "sha256": {name: checksum(version / name) for name in ARTIFACT_FILES},
    })
    return version


def test_sliding_features_only_use_completed_signals_before_window_end() -> None:
    events = [Event(100_000, "gateway", 201, 10, "INFO"), Event(200_000, "gateway", 504, 50, "ERROR"),
              Event(250_000, "gateway", 201, 900, "INFO"), Event(200_000, "order", 201, 2, "INFO")]
    gauges = [Sample(100_000, "gateway", "db_connections_idle", 3),
              Sample(250_000, "gateway", "db_connections_idle", 99)]
    windows = extract(events, gauges, WindowSpec(), until_us=250_000)
    gateway, order = windows
    assert gateway.service == "gateway" and order.service == "order"
    assert gateway.values[:7] == pytest.approx((2, 0.5, 30, 48, 49.6, 2, 2))
    assert gateway.values[7:] == (None, None, None, 3, None)
    assert order.values[0] == 1 and order.values[10] is None


def test_splits_keep_seed_groups_and_exclude_mixed_fault_boundaries() -> None:
    episodes = []
    for seed in (7, 8, 9):
        for fault in (False, True):
            start = (seed * 10 + fault * 2) * 10**9
            phases = ({"name": "baseline", "start_ns": start, "end_ns": start + 10**8, "is_fault": False},
                      {"name": "fault", "start_ns": start + 10**8, "end_ns": start + 10**9, "is_fault": fault})
            episodes.append(Episode(f"{seed}-{fault}", seed, "timeout" if fault else "healthy",
                                    phases, (start + 10**8) // 1000 if fault else None))
    split = split_episodes(list(reversed(episodes)))
    assert {key: {episode.seed for episode in rows} for key, rows in split.items()} == {
        "train": {7}, "validation": {8}, "test": {9},
    }
    faulty = split["test"][1]
    start = faulty.phases[0]["start_ns"] // 1000
    mixed = Window("gateway", start, start + 500_000, start + 90_000, start + 120_000, fixture_window(1).values)
    assert label(mixed, faulty) is None


def test_rolling_model_never_uses_a_future_window() -> None:
    early, late = fixture_window(500_000), fixture_window(750_000, 1)
    reference = {"gateway": [early.values] * 4}
    first = rolling_scores([early], reference, 8)
    both = rolling_scores([late, early], reference, 8)
    assert both[1] == first[0] and both[0] > both[1]


def test_neutral_tree_export_agrees_with_sklearn() -> None:
    random = np.random.default_rng(123)
    training = random.normal(size=(32, 2 * len(FEATURES))).astype(np.float32)
    held_out = random.normal(size=(8, 2 * len(FEATURES))).astype(np.float32)
    model = IsolationForest(n_estimators=8, max_features=0.75, max_samples=16, random_state=123).fit(training)
    portable = Forest.read(export_forest(model))
    np.testing.assert_allclose(portable.scores(held_out), -model.score_samples(held_out), atol=1e-10, rtol=0)


def test_verified_bundle_and_api_distinguish_missing_and_corrupt(tmp_path, settings) -> None:
    with pytest.raises(ArtifactError, match="Train a model"):
        load_bundle(tmp_path)
    configured = settings.model_copy(update={"ml_artifact_root": tmp_path, "ml_model_version": None})
    with TestClient(create_app(configured)) as client:
        assert client.get("/api/v1/detector/status").json()["status"] == "missing"
        path = fixture_bundle(tmp_path)
        promote(tmp_path, path.name)
        assert client.get("/api/v1/detector/status").json()["model_version"] == path.name
    model = json.loads((path / "model.json").read_text())
    write_json(path / "model.json", {**model, "threshold": 0.99})
    with TestClient(create_app(configured)) as client:
        assert client.get("/api/v1/detector/status").json()["status"] == "incompatible"


def test_evaluation_counts_episodes_and_detection_delay() -> None:
    phases = ({"name": "fault", "start_ns": 0, "end_ns": 3_000_000_000, "is_fault": True},)
    faulty = Episode("synthetic-fault", 1, "timeout", phases, 500_000)
    healthy = Episode("synthetic-healthy", 1, "healthy", phases, None)
    rows = [LabelledWindow(faulty, fixture_window(1_000_000), True, "fault"),
            LabelledWindow(healthy, fixture_window(1_000_000), False, "fault"),
            LabelledWindow(healthy, fixture_window(1_250_000), False, "fault")]
    results = evaluate(rows, [0.9, 0.8, 0.8], 0.5, 15)
    assert results["window"]["confusion_matrix"] == [[0, 2], [0, 1]]
    assert results["incident"]["confusion_matrix"] == [[0, 1], [0, 1]]
    assert results["incident"]["detection_delay_seconds"] == [0.5]
    assert results["incident"]["false_alert_groups"] == 1
