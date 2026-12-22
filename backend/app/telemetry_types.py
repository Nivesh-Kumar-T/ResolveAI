import re
from datetime import UTC, datetime, timedelta
from math import isfinite
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

Service = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_][a-zA-Z0-9_.:-]{0,127}$")]
MetricName = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z_:][a-zA-Z0-9_.:-]{0,199}$")]
TraceID = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
SpanID = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{16}$")]
CorrelationID = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_.:-]{1,128}$")]
Severity = Literal["TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL", "UNKNOWN"]
Source = Literal["logs-jsonl", "traces-jsonl", "intervals-jsonl", "prometheus-json",
                 "otlp-logs", "otlp-metrics", "otlp-traces"]

GROUND_TRUTH = {"seed", "seeds", "scenario", "scenarios", "fault", "faultservice", "isfault", "phase",
                "faultttlseconds", "faultstartedat", "faultendedat", "faultactivatedat", "faultclearedat",
                "phases", "groundtruth", "startedns", "expiresns", "clearedns"}
PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)")
URI_AUTH = re.compile(r"([a-z][a-z+.-]*://)[^\s/?#@]+@", re.IGNORECASE)
BEARER = re.compile(r"\b(?:Bearer|Basic)\s+[a-z0-9+/._=~-]+", re.IGNORECASE)
SECRET_ASSIGNMENT = re.compile(
    r"""\b(password|passwd|pwd|secret|[\w-]*token|api[_-]?key|authorization|cookie|session[_-]?id)["']?\s*[:=]\s*(?:"[^"]*"|'[^']*'|\[REDACTED\]|[^\s,&;}\]]+)""",
    re.IGNORECASE,
)
TOKEN = re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9_]+|github_pat_[A-Za-z0-9_]+|sk-[A-Za-z0-9_-]{12,}|"
                   r"AKIA[A-Z0-9]{16}|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)\b")
EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
REDACTED = "[REDACTED]"
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def utc(value: object) -> datetime:
    result = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    if result.utcoffset() is None:
        raise ValueError("A time zone is required")
    return result.astimezone(UTC)


def from_ns(value: object) -> datetime:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError("Expected integral Unix nanoseconds")
    count = int(value)
    if not 0 < count <= 18_446_744_073_709_551_615:
        raise ValueError("Timestamp out of range")
    return EPOCH + timedelta(microseconds=count // 1000)


def redact(text: str) -> str:
    text = text.replace("\x00", "").encode("utf-8", errors="replace").decode("utf-8")
    text = PRIVATE_KEY.sub(REDACTED, text)
    text = URI_AUTH.sub(r"\1[REDACTED]@", text)
    text = BEARER.sub(REDACTED, text)
    text = SECRET_ASSIGNMENT.sub(r"\1=[REDACTED]", text)
    return EMAIL.sub(REDACTED, TOKEN.sub(REDACTED, text))


def redact_strings(value):
    """Redact text in trusted response schemas without changing identifiers or pagination."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {key: redact_strings(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_strings(item) for item in value]
    return value


def scrub(value, depth: int = 0):
    if depth >= 6:
        return "[TRUNCATED]"
    if isinstance(value, dict):
        result = {}
        for key, nested in list(value.items())[:64]:
            if not isinstance(key, str):
                continue
            name = re.sub(r"[^a-z0-9]", "", key.lower())
            parts = {re.sub(r"[^a-z0-9]", "", part) for part in key.lower().split(".")}
            if name in GROUND_TRUTH or parts & GROUND_TRUTH:
                continue
            safe_key = redact(key[:100])
            private = any(mark in name for mark in (
                "authorization", "password", "passwd", "secret", "apikey", "token", "cookie",
                "privatekey", "sessionid", "connectionstring", "creditcard", "cardnumber", "email",
                "credential", "accesskey",
            ))
            result[safe_key] = REDACTED if private else scrub(nested, depth + 1)
        return result
    if isinstance(value, list):
        return [scrub(entry, depth + 1) for entry in value[:32]]
    if isinstance(value, str):
        return redact(value)[:512]
    if isinstance(value, float) and not isfinite(value):
        return None
    return value


class Signal(BaseModel):
    timestamp: datetime
    service_name: Service
    correlation_id: CorrelationID | None = None
    attributes: dict = Field(default_factory=dict)
    source: Source

    @field_validator("timestamp")
    @classmethod
    def canonical_time(cls, value: datetime) -> datetime:
        return utc(value)


class Log(Signal):
    severity: Severity
    message: str = Field(min_length=1, max_length=4096)
    trace_id: TraceID | None = None
    span_id: SpanID | None = None


class Metric(Signal):
    metric_name: MetricName
    metric_value: float = Field(allow_inf_nan=False)

    @field_validator("metric_name")
    @classmethod
    def safe_metric_name(cls, value: str) -> str:
        if redact(value) != value:
            raise ValueError("Invalid metric name")
        return value


class Trace(Signal):
    trace_id: TraceID
    span_id: SpanID
    parent_span_id: SpanID | None = None
    name: str = Field(min_length=1, max_length=300)
    span_kind: Literal["UNSPECIFIED", "INTERNAL", "SERVER", "CLIENT", "PRODUCER", "CONSUMER"]
    end_timestamp: datetime
    status: Literal["UNSET", "OK", "ERROR"]

    @model_validator(mode="after")
    def validate_duration(self):
        self.end_timestamp = utc(self.end_timestamp)
        if self.end_timestamp < self.timestamp:
            raise ValueError("Span ended before it started")
        return self


class Receipt(BaseModel):
    batch_id: str
    inserted: int
    duplicates: int
    rejected: int
    replayed: bool = False
