"""Offline dataset selection, generation and episode-grouped labelling."""

import hashlib
import json
import os
import subprocess
from collections import defaultdict
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from uuid import UUID

from ml.features import Window, WindowSpec, event_from_log, extract, samples_from_rows

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "generated"
QUICK = ("healthy", "database", "timeout", "latency", "cascade")
FULL = ("healthy", "database", "timeout", "latency", "outage", "invalid", "saturation", "cascade")
PROFILES = {
    "quick": {"scenarios": QUICK, "seeds": (42, 73, 101), "requests": 8, "pace": 1.0},
    "full": {"scenarios": FULL, "seeds": (42, 73, 101, 139, 181, 227), "requests": 20, "pace": 1.5},
}


@dataclass(frozen=True)
class Episode:
    run_id: str
    seed: int
    scenario: str
    phases: tuple[dict, ...]
    fault_start_us: int | None


@dataclass(frozen=True)
class LabelledWindow:
    episode: Episode
    window: Window
    faulty: bool
    phase: str


def json_file(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def lines(path: Path):
    with path.open(encoding="utf-8") as file:
        for line in file:
            if line.strip():
                yield json.loads(line)


def files_for(dataset_id: str) -> dict[str, Path]:
    dataset_id = str(UUID(dataset_id))
    inference, truth = (DATA / name / dataset_id for name in ("inference", "ground-truth"))
    return {
        "signals": inference / "manifest.json", "logs": inference / "logs.jsonl",
        "metrics": inference / "metrics.jsonl", "labels": truth / "episodes.jsonl",
        "training_manifest": truth / "manifest.json",
    }


def dataset_manifest(dataset_id: str) -> dict:
    files = files_for(dataset_id)
    signal = json_file(files["signals"])
    labels = json_file(files["training_manifest"])
    if signal["dataset_id"] != dataset_id or labels["dataset_id"] != dataset_id:
        raise ValueError("Dataset manifests do not match their directory ID")
    return {
        "dataset_id": dataset_id, "source": "resolveai-testbed",
        "signal_manifest": signal, "training_manifest": labels,
        "sha256": {name: digest(path) for name, path in files.items()},
    }


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_episodes(dataset_id: str) -> list[Episode]:
    files = files_for(dataset_id)
    manifest = dataset_manifest(dataset_id)
    result = [
        Episode(row["run_id"], int(row["seed"]), row["scenario"], tuple(row["phases"]),
                row.get("fault", {}).get("started_ns", 0) // 1000 if row.get("fault") else None)
        for row in lines(files["labels"])
    ]
    result.sort(key=lambda episode: episode.phases[0]["start_ns"])
    if len(result) != manifest["training_manifest"]["episode_count"] or len({e.run_id for e in result}) != len(result):
        raise ValueError("Dataset episode count or identities do not match")
    for previous, current in zip(result, result[1:]):
        if previous.phases[-1]["end_ns"] >= current.phases[0]["start_ns"]:
            raise ValueError("Episode time ranges overlap")
    return result


def split_episodes(episodes: list[Episode]) -> dict[str, list[Episode]]:
    ordered = sorted(episodes, key=lambda episode: episode.phases[0]["start_ns"])
    groups = [list(group) for _, group in groupby(ordered, key=lambda episode: episode.seed)]
    if len(groups) < 3:
        raise ValueError("Training requires at least three chronological seed groups")
    if len({group[0].seed for group in groups}) != len(groups):
        raise ValueError("One seed appears in disjoint chronological groups")
    train = min(len(groups) - 2, max(1, int(len(groups) * 0.6)))
    validation = min(len(groups) - train - 1, max(1, int(len(groups) * 0.2)))
    partitions = dict(zip(("train", "validation", "test"), (
        groups[:train], groups[train:train + validation], groups[train + validation:],
    ), strict=True))
    result = {name: [episode for group in selected for episode in group] for name, selected in partitions.items()}
    for name, selected in result.items():
        if {episode.fault_start_us is not None for episode in selected} != {False, True}:
            raise ValueError(f"{name} requires both healthy controls and fault episodes")
    return result


def label(window: Window, episode: Episode) -> LabelledWindow | None:
    for phase in episode.phases:
        if phase["start_ns"] // 1000 <= window.first_request_us and window.last_request_us < phase["end_ns"] // 1000:
            return LabelledWindow(episode, window, phase["is_fault"], phase["name"])
    return None  # Keep mixed and inter-phase windows out of supervised scoring.


def prepare(dataset_id: str, spec: WindowSpec) -> dict[str, list[LabelledWindow]]:
    files = files_for(dataset_id)
    partitions = split_episodes(load_episodes(dataset_id))
    events, samples = defaultdict(list), defaultdict(list)
    for row in lines(files["logs"]):
        event = event_from_log(row)
        if event is not None:
            events[row["run_id"]].append(event)
    for row in lines(files["metrics"]):
        samples[row["run_id"]].extend(samples_from_rows([row]))
    result = {}
    for name, episodes in partitions.items():
        rows = []
        for episode in episodes:
            candidates = extract(events[episode.run_id], samples[episode.run_id], spec)
            labelled = [row for window in candidates if (row := label(window, episode)) is not None]
            if not labelled or (episode.fault_start_us is not None and not any(row.faulty for row in labelled)):
                raise ValueError(f"Episode {episode.run_id} has insufficient observations at the selected window size")
            rows.extend(labelled)
        result[name] = rows
    return result


def reusable(mode: str) -> str | None:
    profile = PROFILES[mode]
    candidates = []
    for file in (DATA / "ground-truth").glob("*/manifest.json"):
        try:
            info = json_file(file)
            if (set(info["scenarios"]) == set(profile["scenarios"]) and tuple(info["seeds"]) == profile["seeds"]
                    and info["requests_per_phase"] >= profile["requests"] and info.get("phase_seconds", 0) >= profile["pace"]):
                identifier = str(UUID(info["dataset_id"]))
                split_episodes(load_episodes(identifier))
                candidates.append((info["created_at_ns"], identifier))
        except (OSError, KeyError, TypeError, ValueError):
            continue
    return max(candidates)[1] if candidates else None


def generate(mode: str) -> str:
    profile = PROFILES[mode]
    command = ["docker", "compose"]
    if not (ROOT / ".env").is_file():
        command.extend(("--env-file", ".env.example"))
    command.extend([
        "--profile", "testbed", "run", "--build", "--rm", "scenario",
        "--mode", "quick" if mode == "quick" else "benchmark", "--scenarios", *profile["scenarios"],
        "--requests", str(profile["requests"]), "--phase-seconds", str(profile["pace"]),
    ])
    for seed in profile["seeds"]:
        command.extend(("--seed", str(seed)))
    identifier = None
    try:
        with subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, text=True, errors="replace",
                              env={**os.environ, "COMPOSE_PROGRESS": "plain"}) as process:
            assert process.stdout is not None
            for output in process.stdout:
                print(output, end="", flush=True)
                try:
                    record = json.loads(output)
                except ValueError:
                    continue
                if isinstance(record, dict) and "files" in record and "dataset_id" in record:
                    identifier = str(UUID(record["dataset_id"]))
            if process.wait() != 0 or identifier is None:
                raise RuntimeError("Testbed generation failed. Check the Docker Compose output above.")
    except FileNotFoundError as error:
        raise RuntimeError("Install and start Docker Compose to generate the testbed dataset.") from error
    return identifier
