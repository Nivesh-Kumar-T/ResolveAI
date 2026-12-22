# ResolveAI anomaly detector model card

## Identity

- Model family: scikit-learn Isolation Forest.
- Artifact format: versioned JSON model, preprocessing and feature-schema files with SHA-256 checksums.
- Latest locally verified artifact from the Module 14 review: `20261222T041551-b1a422afec`.
- Runtime: CPU; no external research corpus or GPU is needed.
- Related baselines: static threshold and rolling median absolute deviation (MAD).

## Intended use

The model scores fixed telemetry windows grouped by service in the ResolveAI synthetic microservice testbed. It is an educational anomaly signal and must be reviewed with actual logs, metrics, traces and service context. It is not a clinical, financial, safety-critical or production paging model.

## Training and evaluation

Features include request/error behavior, latency percentiles, timeout/error log frequency and available CPU, memory and database signals. Absent telemetry is represented explicitly. Preprocessing and the Isolation Forest are fitted using healthy windows from chronological training seed groups. Related windows from an episode stay in one partition. Validation data selects the operating threshold. The held-out test partition is used once for reported metrics. Full methodology and caveats are in [ML](ml.md) and [evaluation](evaluation.md).

The latest verified Module 14 quick run used dataset `2e71a2d4-a671-4954-8f55-5ba8fe57f4e6`, with 15 episodes and 172/178/178 train/validation/test windows. This is a smoke training run, not a replacement for the larger saved benchmark.

## Saved benchmark snapshot

The larger run `20261221T120713-5db29a4d` evaluated 1,233 held-out windows. Isolation Forest had precision 1.000, recall 0.535, F1 0.697 and average precision 0.710; median detection delay was 0.349 seconds. Static and rolling MAD comparisons are in the README and evaluation guide. Zero false alert groups in a short healthy exposure does not establish a reliable long-run false-alert rate.

## Limitations and risks

- Synthetic failures and three services poorly represent the range of production faults.
- The detector depends on the testbed's instrumentation and available feature coverage.
- A threshold trades missed incidents against false alerts; the measured perfect precision with lower Isolation Forest recall shows that trade-off.
- CPU timing depends on host and container load.
- Anomaly score is not a calibrated probability or causal explanation.
- Reports must be checked against evidence, and unknown diagnosis is an acceptable outcome.

## Reproduction

```powershell
python scripts/bootstrap.py
docker compose --profile testbed --profile tools run --rm trainer python -m ml.pipeline --mode quick
docker compose --profile testbed --profile tools run --rm trainer python -m ml.pipeline --stage verify
```

Generated model files and datasets are intentionally excluded from normal Git history. The artifact manifest, code, locked dependencies and evaluation configuration are versioned.
