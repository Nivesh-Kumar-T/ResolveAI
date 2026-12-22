# ADR 0004: CPU-first automated ML and retrieval

- **Status:** Accepted
- **Context:** The project should run without a GPU or manual notebook workflow and should be testable offline.
- **Decision:** Use scripted scikit-learn detectors and fixed pretrained sentence embedding/cross-encoder models loaded through supported libraries. Cache pinned model weights and use deterministic offline answer behavior for software tests.
- **Consequences:** The workflow avoids fine-tuning and manual data setup. CPU reranking can add hundreds of milliseconds, and pretrained weights increase first-run download and disk requirements. Offline deterministic answers are clearly separate from real LLM output.
