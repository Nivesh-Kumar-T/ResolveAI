# Local datasets

The Compose runner writes `data/generated/inference/<dataset_id>/` and `data/generated/ground-truth/<dataset_id>/`. Git ignores both trees. Live services write raw request logs and OpenTelemetry spans to a separate Docker volume.

Inference contains four JSONL signals and a manifest with file row counts. The training-only manifest records seeds, scenario configuration and the episode file. Join episodes to telemetry using `run_id` and UTC interval timestamps for offline training and evaluation. The investigation agent may receive inference files only. Keep small synthetic test fixtures under `tests/`.

See the [testbed guide](../docs/testbed.md) for the schema and generation commands.
