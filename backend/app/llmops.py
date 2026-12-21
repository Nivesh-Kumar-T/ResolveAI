"""Metadata-only local and opt-in Langfuse observations."""
from contextlib import contextmanager
from functools import lru_cache
from hashlib import sha256
from time import perf_counter

from app.observability import logger
from app.telemetry_types import redact


def prompt_version(prompt: str) -> str:
    return sha256(prompt.encode()).hexdigest()[:16]


@lru_cache(maxsize=4)
def client(public_key, secret_key, base_url, environment):
    from langfuse import Langfuse
    from opentelemetry.sdk.trace import TracerProvider
    return Langfuse(public_key=public_key.get_secret_value(), secret_key=secret_key.get_secret_value(),
        base_url=base_url, environment=environment, timeout=5, tracing_enabled=True,
        tracer_provider=TracerProvider(), should_export_span=lambda span: span.name.startswith("resolveai."))


class Observation:
    def __init__(self, fields):
        self.fields = fields
        self.usage = None
        self.cost = None

    def tokens(self, settings, input_tokens, output_tokens):
        if type(input_tokens) is not int or type(output_tokens) is not int or min(input_tokens, output_tokens) < 0:
            return
        self.usage = {"input": input_tokens, "output": output_tokens}
        self.fields.update(input_tokens=input_tokens, output_tokens=output_tokens)
        if settings.llm_input_price_per_million is not None and settings.llm_output_price_per_million is not None:
            input_cost = input_tokens * settings.llm_input_price_per_million / 1_000_000
            output_cost = output_tokens * settings.llm_output_price_per_million / 1_000_000
            self.cost = {"input": input_cost, "output": output_cost}
            self.fields["estimated_cost_usd"] = input_cost + output_cost


def safe_fields(fields):
    allowed = {"strategy", "model", "model_revision", "prompt_version", "provider", "cache_hit", "embedding_cache_hit",
               "top_k", "candidate_count", "result_count", "tool", "tool_calls", "iterations", "duration_ms", "status",
               "input_tokens", "output_tokens", "estimated_cost_usd", "error_type"}
    return {key: redact(value)[:128] if isinstance(value, str) else value for key, value in fields.items()
            if key in allowed and isinstance(value, (str, int, float, bool))}


@contextmanager
def observe(settings, name, *, kind="span", **fields):
    started = perf_counter()
    record = Observation(fields)
    manager = span = None
    if settings.llmops_export_enabled:
        try:
            exporter = client(settings.langfuse_public_key, settings.langfuse_secret_key, settings.langfuse_base_url, settings.app_env)
            kwargs = {"model": redact(fields.get("model", ""))[:128]} if kind == "generation" else {}
            manager = exporter.start_as_current_observation(name="resolveai." + name, as_type=kind,
                metadata=safe_fields(fields), **kwargs)
            span = manager.__enter__()
        except Exception as error:
            manager = span = None
            logger.warning("llmops_export_unavailable", extra={"fields": {"error_type": type(error).__name__}})
    try:
        yield record
        record.fields["status"] = "ok"
    except BaseException as error:
        record.fields.update(status="error", error_type=type(error).__name__)
        raise
    finally:
        record.fields["duration_ms"] = round((perf_counter()-started)*1000, 3)
        metadata = safe_fields(record.fields)
        logger.info("llmops_" + name, extra={"fields": metadata})
        if span is not None:
            try:
                extras = {}
                if kind == "generation" and record.usage is not None:
                    extras["usage_details"] = record.usage
                if kind == "generation" and record.cost is not None:
                    extras["cost_details"] = record.cost
                span.update(metadata=metadata, level="ERROR" if record.fields["status"] == "error" else "DEFAULT", **extras)
            except Exception:
                logger.warning("llmops_observation_update_failed")
            finally:
                # Suppress automatic exception content export. Error categories above are sufficient.
                try:
                    manager.__exit__(None, None, None)
                except Exception:
                    logger.warning("llmops_observation_close_failed")
