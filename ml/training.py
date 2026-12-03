"""Fit healthy-only preprocessing and tune candidate detectors on validation episodes."""

from collections import defaultdict, deque
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import numpy as np
import sklearn
from sklearn.ensemble import IsolationForest

from ml.artifacts import (
    ARTIFACT_FILES, FORMAT_VERSION, Forest, checksum, export_forest, fit_medians, load_bundle, read_json, transform, write_json,
)
from ml.dataset import LabelledWindow, dataset_manifest, prepare
from ml.evaluation import evaluate, plots, select_threshold
from ml.features import FEATURES, Window, WindowSpec, feature_schema

MAD_FLOORS = np.array((1, 0.05, 12, 12, 12, 0.5, 0.5, 0.05, 1_000_000, 1, 1, 1))
QUICK_GRID = ((48, 16, 1.0), (72, 32, 1.0), (96, 64, 0.75))
FULL_GRID = ((96, 32, 1.0), (128, 64, 0.75), (160, 128, 1.0), (192, 256, 0.75))
STATIC_THRESHOLD = 1.0


def static_scores(windows: list[Window]) -> np.ndarray:
    return np.array([max(window.values[1] / 0.25, window.values[3] / 300, window.values[5] / 0.5)
                     for window in windows])


def rolling_scores(windows: list[Window], reference: dict[str, list], history: int) -> np.ndarray:
    buffers = {service: deque(rows[-history:], maxlen=history) for service, rows in reference.items()}
    scores = np.empty(len(windows))
    for index in sorted(range(len(windows)), key=lambda index: (windows[index].end_us, windows[index].service)):
        window = windows[index]
        prior = buffers.setdefault(window.service, deque(maxlen=history))
        deviations = []
        for column, observed in enumerate(window.values):
            if observed is None:
                continue
            background = [row[column] for row in prior if row[column] is not None]
            if background:
                center = np.median(background)
                mad = np.median(np.abs(np.array(background) - center))
                deviations.append(abs(observed - center) / max(MAD_FLOORS[column], 1.4826 * mad))
        scores[index] = max(deviations, default=0)
        prior.append(window.values)
    return scores


def windows_of(rows: list[LabelledWindow]) -> list[Window]:
    return [row.window for row in rows]


def fit(
    dataset_id: str, partitions: dict[str, list[LabelledWindow]], mode: str, spec: WindowSpec,
    serving: Path, reports: Path, *, seed: int = 42, gap_seconds: int = 15,
) -> str:
    healthy = windows_of([row for row in partitions["train"] if row.episode.fault_start_us is None])
    validation = windows_of(partitions["validation"])
    truth = [row.faulty for row in partitions["validation"]]
    if len(healthy) < 16 or len(set(truth)) != 2:
        raise ValueError("Insufficient healthy training or labelled validation windows")
    medians = fit_medians(healthy)
    train_matrix, valid_matrix = transform(healthy, medians), transform(validation, medians)
    reference = defaultdict(list)
    for window in sorted(healthy, key=lambda item: item.end_us):
        reference[window.service].append(window.values)
    reference = {key: rows[-64:] for key, rows in reference.items()}

    rolling_candidates = []
    for history in (8, 24, 64):
        threshold, metrics = select_threshold(truth, rolling_scores(validation, reference, history))
        rolling_candidates.append((metrics["f1"], metrics["precision"], history, threshold))
    _, _, history, mad_threshold = max(rolling_candidates)

    forest_candidates = []
    forest_grid = QUICK_GRID if mode == "quick" else FULL_GRID
    for trees, size, fraction in forest_grid:
        estimator = IsolationForest(
            n_estimators=trees, max_samples=min(size, len(healthy)), max_features=fraction,
            contamination="auto", n_jobs=1, random_state=seed,
        ).fit(train_matrix)
        validation_scores = -estimator.score_samples(valid_matrix)
        threshold, metrics = select_threshold(truth, validation_scores, upper=1.0)
        exported = export_forest(estimator)
        if not np.allclose(Forest.read(exported).scores(valid_matrix), validation_scores, atol=1e-10, rtol=0):
            raise ValueError("Exported tree scorer differs from the fitted Isolation Forest")
        forest_candidates.append(((metrics["f1"], metrics["precision"], -trees), exported, threshold,
                                  {"n_estimators": trees, "max_samples": estimator.max_samples_, "max_features": fraction}))
    _, forest, forest_threshold, selected = max(forest_candidates, key=lambda item: item[0])

    now = datetime.now(UTC)
    version = now.strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:10]
    bundle, report = serving / version, reports / version
    bundle.mkdir(parents=True)
    report.mkdir(parents=True)
    write_json(bundle / "preprocessing.json", {"medians": medians, "missing_indicators": True})
    write_json(bundle / "feature_schema.json", feature_schema(spec))
    write_json(bundle / "model.json", {"algorithm": "isolation_forest", "threshold": forest_threshold, "forest": forest})
    write_json(bundle / "metadata.json", {
        "version": version, "format_version": FORMAT_VERSION, "trained_at": now.isoformat(),
        "trainer": f"scikit-learn {sklearn.__version__}",
        "sha256": {name: checksum(bundle / name) for name in ARTIFACT_FILES},
    })
    write_json(report / "dataset_manifest.json", dataset_manifest(dataset_id))
    write_json(report / "training_config.json", {
        "mode": mode, "random_state": seed, "window": asdict(spec), "group_gap_seconds": gap_seconds,
        "healthy_training_windows": len(healthy), "forest_grid": forest_grid, "chosen_forest": selected,
        "mad_histories": [8, 24, 64], "static_threshold": STATIC_THRESHOLD,
        "partitions": {
            name: {"windows": len(rows), "episodes": list(dict.fromkeys(row.episode.run_id for row in rows))}
            for name, rows in partitions.items()
        },
    })
    write_json(report / "comparison.json", {"mad_reference": reference, "mad_history": history, "mad_threshold": mad_threshold})
    return version


def evaluate_version(serving: Path, reports: Path, version: str, partitions=None) -> dict:
    bundle = load_bundle(serving, version)
    report = reports / version
    manifest = read_json(report / "dataset_manifest.json")
    config = read_json(report / "training_config.json")
    comparison = read_json(report / "comparison.json")
    if dataset_manifest(manifest["dataset_id"]) != manifest:
        raise ValueError("The training dataset changed since the model was fitted")
    if partitions is None:
        partitions = prepare(manifest["dataset_id"], bundle.window)
    output = {}
    for split in ("validation", "test"):
        rows = partitions[split]
        if list(dict.fromkeys(row.episode.run_id for row in rows)) != config["partitions"][split]["episodes"]:
            raise ValueError("Evaluation episode split differs from the training manifest")
        windows = windows_of(rows)
        scores = {
            "static": static_scores(windows).tolist(),
            "rolling_mad": rolling_scores(windows, comparison["mad_reference"], comparison["mad_history"]).tolist(),
            "isolation_forest": bundle.scores(windows).tolist(),
        }
        thresholds = {"static": STATIC_THRESHOLD, "rolling_mad": comparison["mad_threshold"],
                      "isolation_forest": bundle.threshold}
        output[split] = {
            name: evaluate(rows, values, thresholds[name], config["group_gap_seconds"])
            for name, values in scores.items()
        }
        if split == "test":
            plots(report, rows, scores, output[split])
    write_json(report / "evaluation_metrics.json", output)
    return output
