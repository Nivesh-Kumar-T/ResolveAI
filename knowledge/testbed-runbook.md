# Checkout troubleshooting runbook

## Payment timeouts
Use the incident timestamps and correlation ID to inspect gateway, order and payment logs.
Compare the order client duration with the payment server span. A gateway timeout alone does
not identify which upstream dependency is slow. Check payment readiness and recent latency
before proposing a remedy. In the local testbed, clear the controlled fault and send a new
checkout request. Confirm the simulated payment status and verify that latency returns to baseline.

## Database connectivity
Compare database connection errors from order and payment with their readiness responses.
Check PostgreSQL availability and connection exhaustion. A failed downstream request can
propagate through the order service to the gateway. Verify recovery using a new checkout.

## Invalid responses and saturation
Look for downstream response validation errors, capacity rejections and increased latency.
Compare each affected service's logs and spans. Check that request failures subside once
the isolated testbed fault expires or is cleared. Preserve the correlation and trace IDs
as evidence for the incident record.
