import json
import logging
import asyncio
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.middleware.base import RequestResponseEndpoint

logger = logging.getLogger("resolveai")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        from app.telemetry_types import redact, scrub
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "event": redact(record.getMessage()),
        }
        fields = getattr(record, "fields", {})
        payload.update(scrub(fields))
        for key in ("input_tokens", "output_tokens", "token_upper_bound_used"):
            if type(fields.get(key)) is int:
                payload[key] = fields[key]
        return json.dumps(payload, default=lambda _: "[unsupported]")


def configure_logging(level: str) -> None:
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    logger.setLevel(level)
    logger.propagate = False


async def log_request(request: Request, call_next: RequestResponseEndpoint) -> Response:
    request.state.request_id = uuid4().hex
    started_at = perf_counter()
    try:
        from app.security import limited
        settings = request.app.state.settings
        path = request.url.path
        if (settings.strict_auth or settings.rate_limit_enabled or path == "/api/v1/auth/login") and (path.startswith("/api/") or path.startswith("/v1/")):
            address = request.client.host if request.client else "unknown"
            await run_in_threadpool(limited, request, "api", settings.api_rate_per_minute, address)
            if path == "/api/v1/auth/login":
                await run_in_threadpool(limited, request, "login-ip", settings.login_rate_per_minute, address)
            elif path.startswith("/api/v1/rag/") and request.method == "POST":
                await run_in_threadpool(limited, request, "llm-ip", settings.llm_rate_per_minute, address)
        response = await call_next(request)
    except HTTPException as error:
        response = error_response(request, error.status_code, f"http_{error.status_code}",
                                  "Request limit reached." if error.status_code == 429 else "Request unavailable.", headers=error.headers)
    except Exception as error:
        logger.error(
            "unhandled_exception",
            extra={"fields": {
                "request_id": request.state.request_id,
                "exception_type": type(error).__name__,
            }},
        )
        response = error_response(request, 500, "internal_error", "An unexpected error occurred.")
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith(("/api/", "/v1/")):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        from app.security import audit
        await run_in_threadpool(audit, request, response.status_code)
    route = request.scope.get("route")
    logger.info(
        "request_completed",
        extra={"fields": {
            "request_id": request.state.request_id,
            "method": request.method,
            "route": getattr(route, "path", None),
            "status_code": response.status_code,
            "duration_ms": round((perf_counter() - started_at) * 1000, 2),
        }},
    )
    return response


def error_response(
    request: Request, status_code: int, code: str, message: str,
    headers: dict[str, str] | None = None, **details: object,
) -> JSONResponse:
    request_id = request.state.request_id
    return JSONResponse(
        status_code=status_code,
        content={"code": code, "message": message, "request_id": request_id, **details},
        headers={**(headers or {}), "X-Request-ID": request_id},
    )


def configure_http(app: FastAPI) -> None:
    app.add_middleware(BodyGuard)
    app.middleware("http")(log_request)

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, error: RequestValidationError) -> JSONResponse:
        fields = [{"location": item["loc"], "type": item["type"]} for item in error.errors()]
        return error_response(
            request, 422, "validation_error", "Request validation failed.", fields=fields,
        )

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        messages = {
            400: "Invalid request payload.", 401: "Authentication required.",
            404: "Resource not found.", 405: "Method not allowed.",
            413: "Payload or record limit exceeded.", 415: "Unsupported payload encoding or media type.",
            422: "Invalid request parameters.", 503: "Service temporarily unavailable.",
            403: "Access denied.", 429: "Request limit reached.",
        }
        return error_response(
            request, error.status_code, f"http_{error.status_code}",
            messages.get(error.status_code, "Request could not be completed."), headers=error.headers,
        )


class BodyGuard:
    """Cap both declared and chunked mutation bodies before JSON parsing."""
    def __init__(self, app):
        self.app = app
        self.slots = asyncio.Semaphore(8)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH"}:
            return await self.app(scope, receive, send)
        if self.slots.locked():
            return await JSONResponse({"code": "http_503", "message": "Request capacity reached."}, status_code=503)(scope, receive, send)
        async with self.slots:
            await self.bounded_body(scope, receive, send)

    async def bounded_body(self, scope, receive, send):
        path = scope["path"]
        limit = (scope["app"].state.settings.kb_max_upload_bytes if path.startswith("/api/v1/documents") else
                 1024 * 1024 if path.startswith(("/api/v1/telemetry/ingest/", "/v1/")) else 65536)
        from starlette.datastructures import Headers
        length = Headers(scope=scope).get("content-length")
        if length is not None and (not length.isascii() or not length.isdecimal() or len(length) > 12):
            return await JSONResponse({"code": "http_400", "message": "Invalid content length."}, status_code=400)(scope, receive, send)
        if length is not None and int(length) > limit:
            return await JSONResponse({"code": "http_413", "message": "Payload limit exceeded."}, status_code=413)(scope, receive, send)
        body = bytearray()
        try:
            async with asyncio.timeout(15):
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    block = message.get("body", b"")
                    if len(body) + len(block) > limit:
                        return await JSONResponse({"code": "http_413", "message": "Payload limit exceeded."}, status_code=413)(scope, receive, send)
                    body.extend(block)
                    if not message.get("more_body"):
                        break
        except TimeoutError:
            return await JSONResponse({"code": "http_408", "message": "Request body timed out."}, status_code=408)(scope, receive, send)
        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()
        await self.app(scope, replay, send)
