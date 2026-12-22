# ADR 0003: Keep evaluation ground truth outside inference

- **Status:** Accepted
- **Context:** Fault labels are necessary for reproducible offline evaluation, but an investigation agent that can see those labels would leak answers and inflate scores.
- **Decision:** Publish inference signals and training labels in distinct directories. Mount label files only in runner/training/evaluation contexts; keep labels out of backend, dashboard and investigation tool APIs. Benchmark code joins labels after predictions are produced.
- **Consequences:** Evaluation comparisons are more credible and API exposure is reduced. Operators must preserve mount and copy boundaries as Compose profiles and data tooling evolve. Ground-truth data remains private local generated output rather than normal Git history.
