"""Versioned, data-only Isolation Forest bundles for CPU inference."""

import hashlib
import json
import re
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from uuid import uuid4

import numpy as np

from ml.features import FEATURES, Window, WindowSpec, feature_schema

VERSION = re.compile(r"[a-zA-Z0-9_-]{1,80}\Z")
FORMAT_VERSION = 1
ARTIFACT_FILES = ("model.json", "preprocessing.json", "feature_schema.json")


class ArtifactError(ValueError):
    def __init__(self, status: str, message: str):
        super().__init__(message)
        self.status = status


def write_json(path: Path, payload) -> None:
    path.write_text(json.dumps(payload, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def read_json(path: Path, limit: int = 32 * 1024 * 1024):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Artifact exceeds the size limit")
    return json.loads(data)


def checksum(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def fit_medians(windows: list[Window]) -> list[float]:
    columns = zip(*(window.values for window in windows), strict=True)
    medians = []
    for values in columns:
        observed = [value for value in values if value is not None]
        medians.append(float(np.median(observed)) if observed else 0.0)
    if len(medians) != len(FEATURES):
        raise ValueError("No compatible healthy training windows")
    return medians


def transform(windows: list[Window], medians: list[float]) -> np.ndarray:
    values = np.array([window.values for window in windows], dtype=np.float64).reshape((-1, len(FEATURES)))
    mask = np.isnan(values)
    return np.concatenate((np.where(mask, medians, values), mask), axis=1).astype(np.float32)


def average_path_length(samples: np.ndarray) -> np.ndarray:
    return np.where(samples <= 1, 0.0, np.where(samples == 2, 1.0,
                    2 * (np.log(np.maximum(samples - 1, 1)) + np.euler_gamma) - 2 * (samples - 1) / samples))


def export_forest(forest) -> dict:
    trees = []
    for estimator, features in zip(forest.estimators_, forest.estimators_features_, strict=True):
        tree = estimator.tree_
        trees.append({
            "left": tree.children_left.tolist(), "right": tree.children_right.tolist(),
            "feature": [int(features[index]) if index >= 0 else -1 for index in tree.feature],
            "threshold": tree.threshold.tolist(), "samples": tree.n_node_samples.tolist(),
        })
    return {"max_samples": forest.max_samples_, "trees": trees}


@dataclass(frozen=True)
class Tree:
    left: np.ndarray
    right: np.ndarray
    feature: np.ndarray
    threshold: np.ndarray
    adjustment: np.ndarray

    @classmethod
    def read(cls, data: dict):
        keys = ("left", "right", "feature", "threshold", "samples")
        columns = [data[key] for key in keys]
        count = len(columns[0])
        if not 1 <= count <= 4096 or any(len(column) != count for column in columns):
            raise ValueError("Invalid tree layout")
        left, right, features, thresholds, samples = columns
        if any(type(item) is not int for column in (left, right, features, samples) for item in column):
            raise ValueError("Invalid tree index")
        for index, (a, b, feature, threshold, size) in enumerate(zip(*columns, strict=True)):
            leaf = a == b == -1 and feature == -1
            if (not leaf and not (index < a < count and index < b < count and 0 <= feature < 2 * len(FEATURES))
                    or not isfinite(threshold) or not 1 <= size <= 2048):
                raise ValueError("Invalid tree node")
        return cls(np.array(left), np.array(right), np.array(features), np.array(thresholds),
                   average_path_length(np.array(samples)))

    def depth(self, matrix: np.ndarray) -> np.ndarray:
        node = np.zeros(len(matrix), dtype=int)
        depth = np.zeros(len(matrix))
        while (active := np.flatnonzero(self.left[node] >= 0)).size:
            current = node[active]
            go_left = matrix[active, self.feature[current]] <= self.threshold[current]
            node[active] = np.where(go_left, self.left[current], self.right[current])
            depth[active] += 1
        return depth + self.adjustment[node]


@dataclass(frozen=True)
class Forest:
    trees: tuple[Tree, ...]
    max_samples: int

    @classmethod
    def read(cls, data: dict):
        size, trees = data["max_samples"], data["trees"]
        if type(size) is not int or not 2 <= size <= 2048 or not 1 <= len(trees) <= 256:
            raise ValueError("Invalid forest size")
        return cls(tuple(Tree.read(tree) for tree in trees), size)

    def scores(self, matrix: np.ndarray) -> np.ndarray:
        if not len(matrix):
            return np.empty(0)
        depths = sum(tree.depth(matrix) for tree in self.trees)
        divisor = len(self.trees) * average_path_length(np.array([self.max_samples]))[0]
        return np.exp2(-depths / divisor)


@dataclass(frozen=True)
class Bundle:
    version: str
    window: WindowSpec
    medians: list[float]
    forest: Forest
    threshold: float

    def scores(self, windows: list[Window]) -> np.ndarray:
        return self.forest.scores(transform(windows, self.medians))


def bundle_version(root: Path, configured: str | None) -> str:
    version = configured if configured else read_json(root / "current.json", 4096)["version"]
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise ValueError("Invalid model version")
    return version


def load_bundle(root: Path, configured: str | None = None) -> Bundle:
    try:
        version = bundle_version(root, configured)
        directory = (root / version).resolve()
        if directory.parent != root.resolve():
            raise ValueError("Model is outside the serving directory")
        metadata = read_json(directory / "metadata.json", 65536)
        if metadata["format_version"] != FORMAT_VERSION or metadata["version"] != version:
            raise ValueError("Model format version is incompatible")
        artifacts = {}
        for name in ARTIFACT_FILES:
            path = directory / name
            artifacts[name] = read_json(path)
            if checksum(path) != metadata["sha256"][name]:
                raise ValueError(f"Checksum mismatch for {name}")
        schema = artifacts["feature_schema.json"]
        window = WindowSpec(**schema["window"])
        if schema != feature_schema(window):
            raise ValueError("Feature schema is incompatible")
        preprocessor = artifacts["preprocessing.json"]
        medians = preprocessor["medians"]
        if preprocessor["missing_indicators"] is not True:
            raise ValueError("Missing indicators are required")
        if len(medians) != len(FEATURES) or any(not isfinite(value) for value in medians):
            raise ValueError("Invalid preprocessing artifact")
        model = artifacts["model.json"]
        if model["algorithm"] != "isolation_forest":
            raise ValueError("Unsupported anomaly model")
        threshold = model["threshold"]
        if not 0 <= threshold <= 1:
            raise ValueError("Invalid detection threshold")
        return Bundle(version, window, medians, Forest.read(model["forest"]), threshold)
    except FileNotFoundError as error:
        raise ArtifactError("missing", "Train a model or configure an existing serving bundle.") from error
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError) as error:
        raise ArtifactError("incompatible", "The configured bundle failed schema, format or checksum verification.") from error


class Registry:
    def __init__(self, root: Path, version: str | None = None):
        self.root, self.version = root, version
        self.cached: Bundle | None = None

    def get(self) -> Bundle:
        # Published versions are immutable. A changed release pointer triggers verification and reload.
        try:
            current = bundle_version(self.root, self.version)
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            return load_bundle(self.root, self.version)
        if self.cached is None or self.cached.version != current:
            self.cached = load_bundle(self.root, current)
        return self.cached


def promote(root: Path, version: str) -> None:
    verified = load_bundle(root, version)
    path = root / f".current-{uuid4().hex}.json"
    write_json(path, {"version": verified.version})
    path.replace(root / "current.json")
