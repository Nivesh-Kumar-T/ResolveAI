# Evaluation

The versioned comprehensive benchmark is available through `python -m evaluation.benchmark`. It orchestrates real testbed data, grouped ML evaluation, canonical-corpus retrieval and bounded diagnosis replay. See [Module 11 evaluation guide](../docs/evaluation.md) for CPU setup, local Ollama, evaluation modes, metrics, budget limits and reproducibility.

`retrieval_questions.json` contains reviewable relevance questions and `topology.py` remains the earlier topology-only evaluation entry point. `replay.py` implements typed episode-scoped read-only tools, `diagnosis.py` defines comparison systems and scoring, and `benchmark.py` handles generation, splits, reporting and the dashboard aggregate.
