"""Three private FastAPI applications sharing development tooling."""

import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TypeVar
from uuid import UUID

import httpx2
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from opentelemetry.trace import SpanKind, StatusCode
from prometheus_client import CONTENT_TYPE_LATEST
from pydantic import BaseModel

from app.settings import Settings
from services.contracts import ROLES, CreateOrder, OrderState, PaymentRequest, PaymentState, Role
from services.faults import FAULTS_BY_ROLE, Capacity, FaultMode, FaultRequest, FaultState, apply_fault
from services.store import DATABASE_ERRORS, Store, connect_to_unavailable_test_socket, create_testbed_engine
from services.telemetry import TRACE_CONTEXT, Telemetry

Model = TypeVar("Model", bound=BaseModel)
Value = TypeVar("Value")
PAYMENT_TIMEOUT = 0.8


def create_service(
    role: Role, *, settings: Settings | None = None, local_mode: bool = False,
    directory: Path | None = None, faults: FaultState | None = None,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> FastAPI:
    fault_state = faults if faults is not None else FaultState()
    capacity = Capacity(4 if role == "order" else 24)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if directory is not None:
            directory.mkdir(parents=True, exist_ok=True)
        telemetry = Telemetry(role, directory)
        engine = None
        try:
            engine = create_testbed_engine(settings or Settings()) if role != "gateway" else None
            app.state.store = Store(engine) if engine is not None else None
            app.state.telemetry = telemetry
            async with httpx2.AsyncClient(
                transport=transport, trust_env=False, limits=httpx2.Limits(max_connections=24),
            ) as client:
                app.state.client = client
                yield
        finally:
            if engine is not None:
                engine.dispose()
            telemetry.close()

    app = FastAPI(title=f"ResolveAI {role}", lifespan=lifespan)

    @app.middleware("http")
    async def observe(request: Request, call_next) -> Response:
        return await app.state.telemetry.observe(request, call_next)

    async def db_call(request: Request, mode: FaultMode | None, operation: str, fn: Callable[[], Value]) -> Value:
        telemetry: Telemetry = app.state.telemetry
        with telemetry.tracer.start_as_current_span(
            operation, kind=SpanKind.CLIENT, attributes={
                "db.system.name": "postgresql", "correlation_id": request.state.correlation_id,
            }, record_exception=False, set_status_on_exception=False,
        ) as span:
            try:
                if mode == "database":
                    await run_in_threadpool(connect_to_unavailable_test_socket)
                return await run_in_threadpool(fn)
            except DATABASE_ERRORS as error:
                telemetry.db_errors.add(1)
                span.set_status(StatusCode.ERROR)
                span.set_attribute("error.type", type(error).__name__)
                raise HTTPException(503, "Database operation unavailable") from error

    async def downstream(
        request: Request, service: Role, method: str, path: str, model: type[Model],
        body: BaseModel | None = None, expected_id: UUID | None = None,
    ) -> Model:
        headers = {"x-correlation-id": request.state.correlation_id}
        with app.state.telemetry.tracer.start_as_current_span(
            f"{method} {service}", kind=SpanKind.CLIENT,
            attributes={"server.address": service, "correlation_id": request.state.correlation_id},
            record_exception=False, set_status_on_exception=False,
        ) as span:
            TRACE_CONTEXT.inject(headers)
            try:
                response = await app.state.client.request(
                    method, f"http://{service}:8010{path}", headers=headers,
                    timeout=PAYMENT_TIMEOUT if service == "payment" else 2.8,
                    **({"json": body.model_dump(mode="json")} if body else {}),
                )
                span.set_attribute("http.response.status_code", response.status_code)
                if response.status_code >= 400:
                    code = response.status_code if response.status_code in (404, 409, 503, 504) else 502
                    raise HTTPException(code, f"{service} request failed")
                result = model.model_validate_json(response.content)
                if isinstance(result, OrderState) and result.id != expected_id:
                    raise ValueError("Order response did not match the request")
                if isinstance(result, PaymentState) and (
                    not isinstance(body, PaymentRequest)
                    or result.order_id != body.order_id
                    or result.amount_cents != body.amount_cents
                ):
                    raise ValueError("Payment response did not match the request")
                return result
            except HTTPException:
                span.set_status(StatusCode.ERROR)
                raise
            except (httpx2.HTTPError, ValueError) as error:
                span.set_status(StatusCode.ERROR)
                span.set_attribute("error.type", type(error).__name__)
                code = 504 if isinstance(error, httpx2.TimeoutException) else 502
                raise HTTPException(code, f"{service} request failed") from error

    @asynccontextmanager
    async def admit() -> AsyncIterator[FaultMode | None]:
        mode = fault_state.active()
        capacity.enter(2 if mode == "saturation" else None)
        try:
            await apply_fault(mode)
            yield mode
        finally:
            capacity.leave()

    async def healthy() -> bool:
        mode = fault_state.active()
        if mode in ("database", "outage"):
            return False
        store: Store | None = app.state.store
        try:
            return store is None or await run_in_threadpool(store.healthy)
        except DATABASE_ERRORS:
            return False

    @app.get("/health")
    async def health(response: Response) -> dict[str, str]:
        ready = await healthy()
        response.status_code = 200 if ready else 503
        return {"service": role, "status": "ready" if ready else "unavailable"}

    @app.get("/metrics")
    async def metrics() -> Response:
        telemetry: Telemetry = app.state.telemetry
        telemetry.health.set(int(await healthy()))
        store: Store | None = app.state.store
        if store is not None:
            in_use, idle = store.pool_usage()
            telemetry.pool_used.set(in_use)
            telemetry.pool_idle.set(idle)
        return Response(telemetry.render_metrics(), headers={"content-type": CONTENT_TYPE_LATEST})

    if local_mode:
        @app.post("/local/fault")
        async def activate(fault: FaultRequest) -> dict[str, int]:
            if fault.mode not in FAULTS_BY_ROLE[role]:
                raise HTTPException(422, "Fault is unsupported by this service")
            return fault_state.set(fault)

        @app.delete("/local/fault")
        async def clear() -> dict[str, int]:
            return fault_state.clear()

    if role == "gateway":
        @app.post("/orders", status_code=201)
        async def submit(request: Request, order: CreateOrder) -> OrderState:
            async with admit():
                return await downstream(request, "order", "POST", "/orders", OrderState, order, order.id)

        @app.get("/orders/{order_id}")
        async def read(request: Request, order_id: UUID) -> OrderState:
            async with admit():
                return await downstream(request, "order", "GET", f"/orders/{order_id}", OrderState, expected_id=order_id)

    if role == "order":
        @app.post("/orders", status_code=201)
        async def process(request: Request, order: CreateOrder) -> OrderState:
            store: Store = app.state.store
            async with admit() as mode:
                existing = await db_call(request, mode, "db.create_order", lambda: store.create_order(order))
                if existing.item != order.item:
                    raise HTTPException(409, "Order ID already used for another item")
                if existing.state == "paid":
                    return existing
                payment = PaymentRequest(order_id=order.id, amount_cents=existing.amount_cents)
                result = await downstream(request, "payment", "POST", "/payments", PaymentState, payment)
                return await db_call(request, mode, "db.mark_paid", lambda: store.mark_paid(order.id, result.id))

        @app.get("/orders/{order_id}")
        async def fetch(request: Request, order_id: UUID) -> OrderState:
            async with admit() as mode:
                result = await db_call(request, mode, "db.read_order", lambda: app.state.store.read_order(order_id))
                if result is None:
                    raise HTTPException(404, "Order not found")
                return result

    if role == "payment":
        @app.post("/payments", response_model=PaymentState, status_code=201)
        async def pay(request: Request, payment: PaymentRequest) -> PaymentState | JSONResponse:
            async with admit() as mode:
                if mode == "invalid":
                    return JSONResponse({"accepted": True}, status_code=201)
                result = await db_call(
                    request, mode, "db.simulate_payment", lambda: app.state.store.simulate_payment(payment),
                )
                if result.amount_cents != payment.amount_cents:
                    raise HTTPException(409, "Payment amount does not match the existing order")
                return result

    return app


def create_testbed_app() -> FastAPI:
    role = os.environ.get("TESTBED_ROLE")
    if role not in ROLES:
        raise ValueError("TESTBED_ROLE must select gateway, order or payment")
    local_mode = (os.environ.get("APP_ENV") == "test" and os.environ.get("TESTBED_LOCAL") == "1"
                  and os.environ.get("DEPLOYMENT_ENV", "development") != "production"
                  and os.environ.get("DASHBOARD_READ_ONLY", "false").lower() != "true")
    directory = os.environ.get("TESTBED_TELEMETRY_DIR")
    return create_service(role, local_mode=local_mode, directory=Path(directory) if directory else None)
