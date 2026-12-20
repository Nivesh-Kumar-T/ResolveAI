# Telemetry and detector runbook

## Missing telemetry
Check the API readiness endpoint and ingestion statistics. Inspect rejected batches through
the errors endpoint. Verify the gateway, order and payment correlation IDs and the configured
time range. Compare application log timestamps with trace span timestamps in UTC.

## Detector reports missing or incompatible model
Inspect the detector status endpoint. Verify the configured version with the ML pipeline
verification stage. Verify that the worker can read the serving bundle. Use a verified
model version and allow the configured late-arrival interval before inspecting new alerts.

## Confirm incident recovery
Compare the error and latency measurements after the suspected dependency recovers against
the healthy baseline. Review the incident window and affected services. Repeat the controlled
checkout only in the isolated local testbed. Record the timestamps, observed signals and
remaining uncertainty in the incident history.
