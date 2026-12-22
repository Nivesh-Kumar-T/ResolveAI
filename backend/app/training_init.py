"""Offline training job. Exit 3 indicates missing reusable data or model."""
import argparse
import os
from pathlib import Path

from ml.artifacts import ArtifactError, load_bundle
from ml.dataset import reusable
from ml.pipeline import SERVING


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["verify", "dataset", "train"])
    args = parser.parse_args()
    if args.stage == "verify":
        version = os.getenv("ML_MODEL_VERSION") or None
        try:
            bundle = load_bundle(SERVING, version)
            print(f"Compatible serving bundle: {bundle.version}")
            return 0
        except ArtifactError as error:
            print(f"Model unavailable: {error.status}")
            return 1 if version else 3
    dataset = reusable("quick")
    if not dataset:
        print("No reusable quick training dataset")
        return 3
    print(f"Reusable training dataset: {dataset}")
    if args.stage == "train":
        import subprocess
        import sys
        subprocess.run([sys.executable, "-m", "ml.pipeline", "--mode", "quick", "--dataset-id", dataset], check=True,
                       cwd=Path(__file__).resolve().parents[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
