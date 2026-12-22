# Three-minute ResolveAI demo script

## 0:00–0:25 — Problem and overview

“ResolveAI is a local incident investigation system. A normal alert shows a symptom; this project collects correlated logs, metrics and traces, compares an anomaly signal, retrieves runbooks and gives the operator inspectable evidence. I’ll show the system using its own generated service telemetry.”

Open **Overview**. Point out the API readiness card and the selected time range. Explain that every chart reflects the backend response; empty states mean the selected range has no corresponding records.

## 0:25–0:55 — Generate and inspect a fault

In a local writable deployment, open **Local demo control**, start healthy traffic and trigger a timeout or database scenario. Mention that the scenario runs only in the isolated testbed, and that a public read-only deployment disables this control.

Open **Live monitoring**. Filter to an affected service and error severity. Select a trace and explain how the correlation ID connects the gateway, order and payment spans.

## 0:55–1:35 — Investigation and evidence

Open the matching incident and start an investigation. Walk through the bounded workflow: triage, plan, read-only evidence collection, ranked hypotheses, structural verification and report. Click one citation and show the stored source, timestamp and excerpt. Call out contradictory or missing evidence and the explicit unknown outcome when the system cannot support a diagnosis.

## 1:35–2:00 — Topology and knowledge

Open **Service topology**. Explain that caller/callee edges come from observed parent-child spans. Candidate scores are evidence weights, not probabilities and not proof of cause. Open **Knowledge base** to show versioned runbooks and indexing status.

## 2:00–2:30 — Human review and safety

Return to the report. Show a reviewer action and audit record. Explain that approval records human intent and never executes a shell command or production change. Mention that documents and logs are treated as untrusted input and investigation tools are read-only.

## 2:30–3:00 — Evaluation and limits

Open **Model evaluation** and show a saved run ID, sample counts and one comparison. State that the offline benchmark uses a three-service testbed, provisional retrieval relevance labels and deterministic support proxies. Mention one measured limitation, such as the verified agent's 50% Top-1 localization on 24 ordinary failures in the saved run, and that the ablation without verification scored higher. Finish with the automated Docker bootstrap and no-manual-dataset workflow.

## Recording notes

Use a seeded local dataset and show its run ID. Verify screenshots contain no credentials or ground-truth labels. Do not claim that fixture-based prompt-injection resistance demonstrates general security, or that the testbed metrics generalize to production.
