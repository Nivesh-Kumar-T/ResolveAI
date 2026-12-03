"""Window and incident scoring on labelled, held-out episodes."""

from collections import defaultdict
from math import isfinite
from pathlib import Path

import matplotlib
import numpy as np
from sklearn.metrics import average_precision_score, confusion_matrix, precision_recall_curve

matplotlib.use("Agg")
from matplotlib import pyplot as plt

from ml.dataset import LabelledWindow
from ml.features import US, group_for


def counts(truth: list[bool], scores: list[float], threshold: float) -> dict:
    predicted = [value >= threshold for value in scores]
    tn, fp, fn, tp = (int(value) for value in confusion_matrix(truth, predicted, labels=[False, True]).ravel())
    return {
        "precision": tp / (tp + fp) if tp + fp else 0.0,
        "recall": tp / (tp + fn) if tp + fn else 0.0,
        "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0,
        "pr_auc_average_precision": float(average_precision_score(truth, scores)) if len(set(truth)) == 2 else None,
        "confusion_matrix": [[tn, fp], [fn, tp]], "observations": len(truth),
    }


def select_threshold(truth: list[bool], scores: np.ndarray, upper: float | None = None) -> tuple[float, dict]:
    candidates = np.unique(np.quantile(scores, np.linspace(0, 1, 31))).tolist()
    candidates.append(upper if upper is not None else float(np.nextafter(max(candidates), np.inf)))
    valid = [(float(value), counts(truth, scores.tolist(), float(value))) for value in candidates if isfinite(value)]
    return max(valid, key=lambda item: (item[1]["f1"], item[1]["precision"], item[0]))


def union_duration(intervals: list[tuple[int, int]]) -> int:
    total = 0
    right = 0
    for start, end in sorted(intervals):
        total += max(0, end - max(start, right))
        right = max(right, end)
    return total


def incident_vectors(rows: list[LabelledWindow], scores: list[float], threshold: float):
    episodes = defaultdict(list)
    for row, score in zip(rows, scores, strict=True):
        episodes[row.episode.run_id].append((row, score))
    truth, maxima, delays = [], [], []
    for entries in episodes.values():
        episode = entries[0][0].episode
        positive = episode.fault_start_us is not None
        candidates = [(row, score) for row, score in entries if row.faulty or not positive]
        truth.append(positive)
        maxima.append(max(score for _, score in candidates))
        detected = [row.window.end_us for row, score in candidates if score >= threshold]
        if positive and detected:
            delays.append(max(0.0, (min(detected) - episode.fault_start_us) / US))
    return truth, maxima, delays


def evaluate(rows: list[LabelledWindow], scores: list[float], threshold: float, gap_seconds: int) -> dict:
    truth = [row.faulty for row in rows]
    window = counts(truth, scores, threshold)
    incident_truth, incident_scores, delays = incident_vectors(rows, scores, threshold)
    incident = counts(incident_truth, incident_scores, threshold)
    # Per-service observed healthy exposure, with overlapping windows counted only once.
    exposure, false_windows = defaultdict(list), defaultdict(list)
    for row, score in zip(rows, scores, strict=True):
        if row.faulty:
            continue
        window_row = row.window
        phase = next(phase for phase in row.episode.phases if phase["name"] == row.phase)
        bounds = (max(window_row.start_us, phase["start_ns"] // 1000),
                  min(window_row.end_us, phase["end_ns"] // 1000))
        exposure[(row.episode.run_id, window_row.service)].append(bounds)
        if score >= threshold:
            false_windows[(row.episode.run_id, group_for(window_row.service), row.phase)].append(window_row.end_us)
    service_hours = sum(union_duration(ranges) for ranges in exposure.values()) / (US * 3600)
    systems = defaultdict(list)
    for (run, _), ranges in exposure.items():
        systems[run].extend(ranges)
    system_hours = sum(union_duration(ranges) for ranges in systems.values()) / (US * 3600)
    bursts = 0
    for ends in false_windows.values():
        ordered = sorted(ends)
        bursts += 1 + sum(right - left > gap_seconds * US for left, right in zip(ordered, ordered[1:]))
    window.update(healthy_observed_hours=service_hours,
                  false_alerts_per_hour=window["confusion_matrix"][0][1] / service_hours if service_hours else None)
    incident.update(
        healthy_observed_hours=system_hours, false_alerts_per_hour=bursts / system_hours if system_hours else None,
        false_alert_groups=bursts, detected_faults=len(delays), missed_faults=sum(incident_truth) - len(delays),
        detection_delay_seconds=delays, median_detection_delay_seconds=float(np.median(delays)) if delays else None,
    )
    return {"threshold": threshold, "window": window, "incident": incident}


def plots(directory: Path, rows: list[LabelledWindow], scores: dict, measurements: dict) -> None:
    figure, axes = plt.subplots(1, 2, figsize=(10, 4))
    for name, values in scores.items():
        threshold = measurements[name]["threshold"]
        incident_truth, incident_scores, _ = incident_vectors(rows, values, threshold)
        for axis, truth, ranking in zip(axes, ([row.faulty for row in rows], incident_truth),
                                       (values, incident_scores), strict=True):
            if len(set(truth)) == 2:
                precision, recall, _ = precision_recall_curve(truth, ranking)
                axis.step(recall, precision, where="post", label=name)
    for axis, title in zip(axes, ("Held-out windows", "Held-out incidents"), strict=True):
        axis.set(title=title, xlabel="Recall", ylabel="Precision", xlim=(0, 1.02), ylim=(0, 1.02))
        if axis.lines:
            axis.legend(loc="lower left")
    figure.tight_layout()
    figure.savefig(directory / "precision-recall.png", dpi=150)
    plt.close(figure)

    figure, axes = plt.subplots(2, len(scores), figsize=(12, 6), squeeze=False)
    for column, name in enumerate(scores):
        for row_index, level in enumerate(("window", "incident")):
            axis = axes[row_index][column]
            matrix = measurements[name][level]["confusion_matrix"]
            axis.imshow(matrix, cmap="Blues")
            for y in range(2):
                for x in range(2):
                    axis.text(x, y, str(matrix[y][x]), ha="center", va="center",
                              color="white" if matrix[y][x] > max(map(max, matrix)) / 2 else "black")
            axis.set(title=f"{name} · {level}", xlabel="Predicted", ylabel="Observed",
                     xticks=[0, 1], yticks=[0, 1], xticklabels=["Healthy", "Fault"], yticklabels=["Healthy", "Fault"])
    figure.tight_layout()
    figure.savefig(directory / "confusion-matrices.png", dpi=150)
    plt.close(figure)
