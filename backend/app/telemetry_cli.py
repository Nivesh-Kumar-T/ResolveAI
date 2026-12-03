"""Apply configured PostgreSQL telemetry retention policies."""

import argparse
import json

from app.database import build_engine
from app.settings import Settings
from app.telemetry_store import prune


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["prune"])
    parser.add_argument("--max-chunks", type=int, default=100, choices=range(1, 101), metavar="1..100")
    args = parser.parse_args()
    settings = Settings()
    engine = build_engine(settings)
    try:
        print(json.dumps(prune(engine, settings, max_chunks=args.max_chunks)))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
