import json
import logging
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException
from starlette.middleware.base import RequestResponseEndpoint

logger = logging.getLogger("resolveai")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "event": record.getMessage(),
        }
        payload.update(getattr(record, "fields", {}))
        return json.dumps(payload)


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
        response = await call_next(request)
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
        }
        return error_response(
            request, error.status_code, f"http_{error.status_code}",
            messages.get(error.status_code, "Request could not be completed."), headers=error.headers,
        )
