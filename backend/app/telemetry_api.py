import base64
import binascii
import json
import zlib
from datetime import UTC, datetime, timedelta
from hmac import compare_digest
from typing import Annotated, Literal, Self

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceResponse
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import ExportMetricsServiceResponse
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import Table, select

from app import telemetry_models as tables
from app.telemetry_adapters import MAX_PAYLOAD, BatchLimit, decode
from app.telemetry_store import DatabaseUnavailable, ingest, read_page, statistics
from app.telemetry_types import CorrelationID, Log, Metric, MetricName, Receipt, Service, Severity, Source, Trace, TraceID, utc

FileSource = Literal["logs-jsonl", "traces-jsonl", "intervals-jsonl", "prometheus-json"]
PROTOBUF = "application/x-protobuf"
OTLP_RESPONSES = {
    "logs": (ExportLogsServiceResponse, "rejected_log_records", "rejectedLogRecords"),
    "metrics": (ExportMetricsServiceResponse, "rejected_data_points", "rejectedDataPoints"),
    "traces": (ExportTraceServiceResponse, "rejected_spans", "rejectedSpans"),
}


def authorize(request: Request) -> None:
    settings = request.app.state.settings
    from app.security import authorize_session
    authorize_session(request)
    if settings.strict_auth:
        return
    token = settings.telemetry_api_token
    if token is None:
        if settings.app_env == "production":
            raise HTTPException(503)
        return
    scheme, _, supplied = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not compare_digest(supplied.encode(), token.get_secret_value().encode()):
        raise HTTPException(401, headers={"WWW-Authenticate": "Bearer"})


router = APIRouter(prefix="/api/v1/telemetry", tags=["telemetry"], dependencies=[Depends(authorize)])
otlp = APIRouter(prefix="/v1", tags=["OTLP"], dependencies=[Depends(authorize)])


async def read_body(request: Request) -> bytes:
    encoding = request.headers.get("content-encoding", "identity").lower()
    if encoding not in ("identity", "gzip"):
        raise HTTPException(415)
    length = request.headers.get("content-length")
    if length is not None:
        if not length.isascii() or not length.isdecimal() or len(length) > 12:
            raise HTTPException(400)
        if int(length) > MAX_PAYLOAD:
            raise HTTPException(413)
    buffer = bytearray()
    async for chunk in request.stream():
        if len(chunk) + len(buffer) > MAX_PAYLOAD:
            raise HTTPException(413)
        buffer.extend(chunk)
    if encoding == "identity":
        return bytes(buffer)
    try:
        gzip = zlib.decompressobj(wbits=31)
        body = gzip.decompress(buffer, MAX_PAYLOAD + 1)
        if len(body) > MAX_PAYLOAD or gzip.unconsumed_tail:
            raise HTTPException(413)
        if not gzip.eof or gzip.unused_data:
            raise HTTPException(400)
        return body
    except zlib.error as error:
        raise HTTPException(400) from error


def process(request: Request, source: Source, body: bytes, binary: bool) -> tuple[Receipt, bool]:
    data = decode(source, body, binary=binary)
    return ingest(request.app.state.engine, source, body, data, binary=binary), data.invalid_envelope


async def process_request(request: Request, source: Source, *, binary: bool = False) -> tuple[Receipt, bool]:
    body = await read_body(request)
    try:
        return await run_in_threadpool(process, request, source, body, binary)
    except BatchLimit as error:
        raise HTTPException(413) from error
    except DatabaseUnavailable as error:
        raise HTTPException(503, headers={"Retry-After": "1"}) from error


@router.post("/ingest/{source}", response_model=Receipt)
async def ingest_file(request: Request, source: FileSource, response: Response) -> Receipt:
    receipt, invalid = await process_request(request, source)
    if invalid:
        response.status_code = 400
    return receipt


@otlp.post("/logs")
@otlp.post("/metrics")
@otlp.post("/traces")
async def export_otlp(request: Request) -> Response:
    kind = request.url.path.rsplit("/", 1)[-1]
    media = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media not in ("application/json", PROTOBUF):
        raise HTTPException(415)
    binary = media == PROTOBUF
    receipt, invalid = await process_request(request, f"otlp-{kind}", binary=binary)
    if invalid:
        raise HTTPException(400)
    if binary:
        message_type, field, _ = OTLP_RESPONSES[kind]
        message = message_type()
        if receipt.rejected:
            setattr(message.partial_success, field, receipt.rejected)
            message.partial_success.error_message = "Invalid records were dead-lettered"
        return Response(message.SerializeToString(), media_type=media)
    _, _, field = OTLP_RESPONSES[kind]
    result = {"partialSuccess": {field: str(receipt.rejected), "errorMessage": "Invalid records were dead-lettered"}}
    return Response(json.dumps(result if receipt.rejected else {}), media_type=media)


class PageFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: datetime | None = None
    end: datetime | None = None
    limit: int = Field(default=100, ge=1, le=250)
    cursor: str | None = Field(default=None, max_length=256)

    @field_validator("start", "end")
    @classmethod
    def normalize_time(cls, value: datetime | None) -> datetime | None:
        return utc(value) if value is not None else None

    @model_validator(mode="after")
    def check_range(self) -> Self:
        if self.start is not None and self.end is not None and self.start >= self.end:
            raise ValueError("start must be before end")
        return self


class SignalFilters(PageFilters):
    service_name: Service | None = None
    correlation_id: CorrelationID | None = None


class LogFilters(SignalFilters):
    severity: Severity | None = None
    q: str | None = Field(default=None, min_length=1, max_length=200)


class MetricFilters(SignalFilters):
    metric_name: MetricName | None = None


class TraceFilters(SignalFilters):
    trace_id: TraceID | None = None


class StoredLog(Log):
    id: str


class StoredMetric(Metric):
    id: str


class StoredTrace(Trace):
    id: str


class DeadLetter(BaseModel):
    id: int
    batch_id: str
    record_number: int
    code: str
    received_at: datetime


class TelemetryPage[Item](BaseModel):
    items: list[Item]
    next_cursor: str | None


class SourceStatistics(BaseModel):
    source: Source
    batches: int
    inserted: int
    duplicates: int
    rejected: int


class Statistics(BaseModel):
    start: datetime
    sources: list[SourceStatistics]


def cursor_for(timestamp: datetime, identifier: str | int) -> str:
    return base64.urlsafe_b64encode(json.dumps([timestamp.isoformat(), identifier]).encode()).decode()


def parse_cursor(value: str, integer_id: bool) -> tuple[datetime, int | str]:
    try:
        instant, identifier = json.loads(base64.b64decode(value, altchars=b"-_", validate=True))
        if integer_id:
            if type(identifier) is not int or not 0 < identifier < 2**63:
                raise ValueError
        elif not isinstance(identifier, str) or len(identifier) != 64:
            raise ValueError
        return utc(instant), identifier
    except (ValueError, TypeError, OverflowError, binascii.Error) as error:
        raise HTTPException(422) from error


def page(request: Request, table: Table, filters: PageFilters) -> dict:
    received = table is tables.errors
    before = parse_cursor(filters.cursor, received) if filters.cursor is not None else None
    rows = read_page(request.app.state.engine, table, filters.model_dump(exclude={"cursor", "limit"}),
                     filters.limit, before)
    items = rows[:filters.limit]
    timestamp = "received_at" if received else "timestamp"
    for row in items:
        for field in (timestamp, "end_timestamp"):
            if field in row:
                row[field] = row[field].astimezone(UTC)
    cursor = cursor_for(items[-1][timestamp], items[-1]["id"]) if len(rows) > filters.limit else None
    return {"items": items, "next_cursor": cursor}


@router.get("/logs", response_model=TelemetryPage[StoredLog])
def query_logs(request: Request, filters: Annotated[LogFilters, Query()]) -> dict:
    return page(request, tables.logs, filters)


@router.get("/metrics", response_model=TelemetryPage[StoredMetric])
def query_metrics(request: Request, filters: Annotated[MetricFilters, Query()]) -> dict:
    return page(request, tables.metrics, filters)


@router.get("/traces", response_model=TelemetryPage[StoredTrace])
def query_traces(request: Request, filters: Annotated[TraceFilters, Query()]) -> dict:
    return page(request, tables.traces, filters)


@router.get("/errors", response_model=TelemetryPage[DeadLetter])
def query_errors(request: Request, filters: Annotated[PageFilters, Query()]) -> dict:
    return page(request, tables.errors, filters)


@router.get("/stats", response_model=Statistics)
def query_statistics(request: Request, hours: Annotated[int, Query(ge=1, le=720)] = 24) -> dict:
    start = datetime.now(UTC) - timedelta(hours=hours)
    return {"start": start, "sources": statistics(request.app.state.engine, start)}

@router.get("/{signal}/{record_id}")
def signal_detail(request: Request, signal: Literal["logs", "metrics", "traces"],
                  record_id: Annotated[str, Path(pattern=r"^[a-f0-9]{64}$")]):
    table = {"logs": tables.logs, "metrics": tables.metrics, "traces": tables.traces}[signal]
    with request.app.state.engine.connect() as connection:
        row = connection.execute(select(table).where(table.c.id == record_id)).mappings().first()
        if row is None:
            raise HTTPException(404)
        return dict(row)
