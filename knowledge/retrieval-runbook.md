# Request correlation
Find the gateway request correlation ID in the structured application log. Search order and payment logs using that same identifier and compare timestamps. Trace and span identifiers show parent-child relationships for a single checkout. Keep the identifier with the evidence record so another operator can reproduce the search.

# Payment timeout
When order waits too long for a simulated payment, inspect the client span in order and the server span in payment. Compare the configured timeout with observed durations. A gateway 504 is a symptom and may reflect the downstream payment delay. After recovery, verify a fresh checkout completes.

# Database connectivity
For connection-refused and database-unavailable errors, check PostgreSQL readiness, connection metrics and error logs from the affected service. Determine whether the database is unreachable or connections are exhausted. Confirm readiness and successful database-backed requests after the dependency recovers.

# Invalid downstream payload
If the gateway or order service reports a response validation error, inspect the downstream response status and trace. A malformed payment response can cause upstream failures even when the payment endpoint is reachable. Compare the response schema with the expected contract.

# Resource saturation
During bounded saturation, compare concurrent request load, capacity rejections, response latency and error trends. Check whether queued requests clear during recovery. A slow service with saturation may have rising tail latency before its availability health check fails.

# Telemetry ingestion
Inspect ingestion statistics, rejected records and dead-letter errors when application telemetry is missing. Compare source timestamps with stored UTC timestamps. Retry the same batch identifier after a transient failure and verify record counts remain stable.

# Anomaly detection
Inspect the detector status before interpreting anomaly scores. A missing or incompatible serving bundle prevents inference. Confirm the model version, configured threshold, window schema and worker availability. Do not infer an operational fault from the model status alone.

# Incident grouping
Related anomalies in gateway, order and payment can be grouped into one checkout incident when they occur within the configured incident gap. Check affected services, anomaly count, first and last timestamps. Replaying the inference task should not create duplicate alerts.

# Evidence review
Before recommending remediation, link the relevant log, metric, trace and runbook locations. Compare competing explanations and state any missing observations. An authorized human reviews proposed action; the investigation records evidence and uncertainty without automatically changing infrastructure.

# Recovery checks
After a controlled testbed fault ends, verify the affected dependency reports readiness, a fresh checkout succeeds and recent latency and error measurements return toward healthy baseline. Record the recovery time and observed evidence. Use only the isolated local testbed for deliberate fault injection.
