"""Run CPU dataset generation, feature extraction, fitting, evaluation and verification."""

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from ml.artifacts import ArtifactError, bundle_version, load_bundle, promote, write_json
from ml.dataset import ROOT, generate, prepare, reusable
from ml.features import WindowSpec, feature_schema

SERVING = ROOT / "artifacts" / "models"
REPORTS = ROOT / "artifacts" / "training"


def export_features(dataset_id: str, spec: WindowSpec, partitions: dict) -> Path:
    directory = REPORTS / "features" / dataset_id / f"{spec.width_us}-{spec.stride_us}"
    directory.mkdir(parents=True, exist_ok=True)
    write_json(directory / "feature_schema.json", feature_schema(spec))
    for split, rows in partitions.items():
        with (directory / f"{split}.jsonl").open("w", encoding="utf-8", newline="\n") as file:
            for row in rows:
                file.write(json.dumps({
                    "run_id": row.episode.run_id, "faulty": row.faulty, "phase": row.phase, **asdict(row.window),
                }, allow_nan=False) + "\n")
    return directory


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("quick", "full"), default="quick")
    parser.add_argument("--stage", choices=("run", "generate", "features", "train", "evaluate", "verify"), default="run")
    parser.add_argument("--dataset-id", help="use a particular published labelled testbed dataset")
    parser.add_argument("--force-data", action="store_true", help="generate a new dataset even if one is reusable")
    parser.add_argument("--version", help="serving version to evaluate or verify")
    parser.add_argument("--window-seconds", type=float, default=0.5)
    parser.add_argument("--stride-seconds", type=float, default=0.25)
    parser.add_argument("--random-state", type=int, default=42)
    args = parser.parse_args()
    if args.dataset_id and args.force_data:
        parser.error("--dataset-id and --force-data cannot be combined")
    try:
        if args.stage == "verify":
            bundle = load_bundle(SERVING, args.version)
            print(json.dumps({"status": "verified", "version": bundle.version, "threshold": bundle.threshold}))
            return

        if args.stage == "evaluate":
            from ml.training import evaluate_version

            version = bundle_version(SERVING, args.version)
            evaluate_version(SERVING, REPORTS, version)
            promote(SERVING, version)
            print(json.dumps({"status": "evaluated", "version": version, "report": str(REPORTS / version)}))
            return

        spec = WindowSpec(args.window_seconds, args.stride_seconds)
        dataset_id = args.dataset_id
        if dataset_id is None and args.stage != "generate" and not args.force_data:
            dataset_id = reusable(args.mode)
        if dataset_id is None:
            print(f"Generating {args.mode} telemetry using the private Compose testbed.", flush=True)
            dataset_id = generate(args.mode)
        print(json.dumps({"dataset_id": dataset_id, "mode": args.mode, "stage": args.stage}), flush=True)
        if args.stage == "generate":
            return

        partitions = prepare(dataset_id, spec)
        print(json.dumps({"windows": {name: len(rows) for name, rows in partitions.items()}}), flush=True)
        if args.stage == "features":
            print(export_features(dataset_id, spec, partitions))
            return

        from ml.training import evaluate_version, fit

        version = fit(dataset_id, partitions, args.mode, spec, SERVING, REPORTS, seed=args.random_state)
        if args.stage == "run":
            evaluate_version(SERVING, REPORTS, version, partitions)
            promote(SERVING, version)
        print(json.dumps({"version": version, "model": str(SERVING / version), "report": str(REPORTS / version)}))
    except (ArtifactError, OSError, RuntimeError, ValueError, KeyError) as error:
        parser.exit(1, f"Pipeline failed: {error}\n")


if __name__ == "__main__":
    main()
