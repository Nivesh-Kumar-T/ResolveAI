# LLM observability

ResolveAI uses Langfuse Python SDK 5.3.0, pinned in `backend/uv.lock`. External export is disabled by default. Local structured observations record retrieval and reranking duration, cache hits, result counts, LLM calls, model and prompt versions, tool calls, and investigation latency. Prompt versions are hashes of prompt templates. Provider token counts are recorded when the provider returns valid usage. Estimated USD cost uses explicitly configured input/output prices per million tokens; absent usage or pricing leaves cost unmeasured. Offline responses are deterministic software fixtures.

To enable optional remote observability, configure these values in the ignored `.env` and recreate the API and investigation worker.

```dotenv
LLMOPS_EXPORT_ENABLED=true
LANGFUSE_PUBLIC_KEY=<your-project-public-key>
LANGFUSE_SECRET_KEY=<your-project-secret-key>
LANGFUSE_BASE_URL=https://cloud.langfuse.com
```

Set `LLM_INPUT_PRICE_PER_MILLION` and `LLM_OUTPUT_PRICE_PER_MILLION` according to the configured model's actual pricing if cost estimation is wanted. The local Ollama provider can continue running without a cloud LLM key or Langfuse credentials. Export uses a dedicated tracer provider and a prefix filter. Only allowlisted, bounded, redacted scalar metadata is exported. Raw prompts, query text, evidence, tool arguments/results, generated answers, credentials and exception text are excluded. Export failures are logged and do not block the application workflow. No external export was performed in module testing. The real SDK was tested using OpenTelemetry's in-memory span exporter, including token metadata and absence of fixture private text.

References: [Langfuse Python SDK](https://python.reference.langfuse.com/langfuse), [instrumentation](https://langfuse.com/docs/observability/sdk/instrumentation), [token and cost tracking](https://langfuse.com/docs/observability/features/token-and-cost-tracking).
