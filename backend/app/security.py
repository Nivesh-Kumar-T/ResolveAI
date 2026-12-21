"""Account authentication, scoped session permissions and distributed rate limits."""
import base64
import hashlib
import json
import re
import secrets
from datetime import UTC, datetime
from threading import BoundedSemaphore
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from redis.exceptions import RedisError
from sqlalchemy import select, insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError

from app.security_models import accounts, audit_events
from app.observability import logger

COOKIE = "resolveai_session"
ROLES = {"viewer", "operator", "reviewer", "admin"}
USERNAME = re.compile(r"[a-zA-Z0-9_.-]{1,64}\Z")
HASH_SLOTS = BoundedSemaphore(2)
RATE_SCRIPT = "local n=redis.call('INCR',KEYS[1]); if n==1 then redis.call('EXPIRE',KEYS[1],ARGV[1]) end; return n"
router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])


def password_hash(password: str, salt: bytes | None = None) -> str:
    if not 12 <= len(password) <= 256:
        raise ValueError("Password must contain 12 to 256 characters")
    salt = salt if salt is not None else secrets.token_bytes(16)
    with HASH_SLOTS:
        digest = hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=3, maxmem=64*1024*1024, dklen=32)
    return "scrypt$" + base64.urlsafe_b64encode(salt + digest).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, encoded = stored.split("$", 1)
        value = base64.urlsafe_b64decode(encoded)
        if algorithm != "scrypt" or len(value) != 48:
            return False
        return secrets.compare_digest(password_hash(password, value[:16]), stored)
    except (ValueError, TypeError):
        return False


def set_account(engine, username: str, password: str, role: str, enabled: bool = True):
    if not USERNAME.fullmatch(username) or role not in ROLES:
        raise ValueError("Invalid username or role")
    hashed = password_hash(password)
    with engine.begin() as connection:
        connection.execute(pg_insert(accounts).values(username=username, password_hash=hashed, role=role, enabled=enabled, session_epoch=1)
            .on_conflict_do_update(index_elements=[accounts.c.username], set_={"password_hash": hashed, "role": role,
                "enabled": enabled, "session_epoch": accounts.c.session_epoch + 1}))


def session_key(token: str) -> str:
    return "resolveai:session:" + hashlib.sha256(token.encode()).hexdigest()


def origin_check(request: Request):
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        if request.headers.get("origin") not in request.app.state.settings.auth_origins:
            raise HTTPException(403, "Origin rejected")


def limited(request: Request, bucket: str, maximum: int, identifier: str):
    key = "resolveai:rate:" + bucket + ":" + hashlib.sha256(identifier.encode()).hexdigest()
    try:
        count = request.app.state.redis.eval(RATE_SCRIPT, 1, key, 60)
    except RedisError as error:
        raise HTTPException(503, "Rate limiter unavailable") from error
    if count > maximum:
        raise HTTPException(429, "Rate limit exceeded", headers={"Retry-After": "60"})


def identity(request: Request) -> dict:
    token = request.cookies.get(COOKIE, "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise HTTPException(401, "Authentication required")
    origin_check(request)
    try:
        value = request.app.state.redis.get(session_key(token))
        if not value:
            raise HTTPException(401, "Session expired")
        session = json.loads(value)
        with request.app.state.engine.connect() as connection:
            account = connection.execute(select(accounts.c.username, accounts.c.role, accounts.c.enabled, accounts.c.session_epoch)
                .where(accounts.c.username == session["username"])).mappings().first()
    except (RedisError, SQLAlchemyError, ValueError, KeyError) as error:
        raise HTTPException(503) from error
    if not account or not account["enabled"] or account["session_epoch"] != session["epoch"]:
        raise HTTPException(401, "Session revoked")
    request.state.actor = "user:" + account["username"]
    return {"username": account["username"], "role": account["role"]}


def machine_token(request: Request) -> bool:
    token = request.app.state.settings.telemetry_api_token
    scheme, _, supplied = request.headers.get("authorization", "").partition(" ")
    return bool(token and scheme.lower() == "bearer" and secrets.compare_digest(supplied.encode(), token.get_secret_value().encode()))


def ingestion_path(path: str) -> bool:
    return path.startswith("/api/v1/telemetry/ingest/") or path in {"/v1/logs", "/v1/metrics", "/v1/traces"}


def role_for_request(request: Request) -> set[str]:
    path = request.url.path
    if request.method in {"GET", "HEAD"} or path in {"/api/v1/rag/retrieve", "/api/v1/rag/chat", "/api/v1/rag/chat/stream"}:
        return ROLES
    return {"operator", "admin"}


def authorize_session(request: Request, roles: set[str] | None = None) -> dict | None:
    settings = request.app.state.settings
    path = request.url.path
    if ingestion_path(path):
        if machine_token(request):
            request.state.actor = "collector"
            return None
        if settings.strict_auth:
            raise HTTPException(401, "Collector authorization required")
    if settings.dashboard_read_only and request.method not in {"GET", "HEAD"} and path not in {
        "/api/v1/rag/retrieve", "/api/v1/rag/chat", "/api/v1/rag/chat/stream"} and not ingestion_path(path):
        raise HTTPException(403, "Dashboard is read-only")
    if settings.strict_auth:
        principal = identity(request)
        if principal["role"] not in (roles if roles is not None else role_for_request(request)):
            raise HTTPException(403, "Role not authorized")
        return principal
    return None


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=12, max_length=256)


@router.post("/login")
def login(command: Login, request: Request, response: Response):
    origin_check(request)
    settings = request.app.state.settings
    limited(request, "login-account", settings.login_rate_per_minute, command.username.lower())
    try:
        with request.app.state.engine.connect() as connection:
            account = connection.execute(select(accounts).where(accounts.c.username == command.username)).mappings().first()
        # Spend equivalent hashing work for unknown accounts to limit username enumeration.
        dummy = "scrypt$" + base64.urlsafe_b64encode(b"\0" * 48).decode()
        valid = verify_password(command.password, account["password_hash"] if account else dummy)
        if not account or not account["enabled"] or not valid:
            raise HTTPException(401, "Invalid credentials")
        token = secrets.token_urlsafe(32)
        old = request.cookies.get(COOKIE)
        if old and re.fullmatch(r"[A-Za-z0-9_-]{43}", old):
            request.app.state.redis.delete(session_key(old))
        request.app.state.redis.setex(session_key(token), settings.session_ttl_seconds,
            json.dumps({"username": account["username"], "epoch": account["session_epoch"]}))
    except (RedisError, SQLAlchemyError) as error:
        raise HTTPException(503) from error
    response.set_cookie(COOKIE, token, max_age=settings.session_ttl_seconds, httponly=True,
        secure=settings.session_secure_cookie or settings.app_env == "production", samesite="strict", path="/")
    response.headers["Cache-Control"] = "no-store"
    request.state.actor = "user:" + account["username"]
    return {"username": account["username"], "role": account["role"]}


@router.get("/me")
def me(request: Request):
    return identity(request)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response):
    origin_check(request)
    token = request.cookies.get(COOKIE, "")
    try:
        identity(request)
    except HTTPException as error:
        if error.status_code != 401:
            raise
    try:
        if re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            request.app.state.redis.delete(session_key(token))
    except RedisError as error:
        raise HTTPException(503) from error
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict",
        secure=request.app.state.settings.session_secure_cookie or request.app.state.settings.app_env == "production")


def audit(request: Request, status_code: int):
    if not (request.app.state.settings.strict_auth or request.url.path.startswith("/api/v1/auth/")):
        return
    if request.method in {"GET", "HEAD"} and status_code < 400:
        return
    if status_code == 429:
        return  # The request logger records rate-limited traffic without writing to PostgreSQL for every rejected request.
    route = getattr(request.scope.get("route"), "path", None) or "unmatched"
    event = {"id": uuid4().hex, "timestamp": datetime.now(UTC), "actor": getattr(request.state, "actor", "anonymous"),
             "action": (request.method + " " + route)[:100], "status_code": status_code,
             "request_id": request.state.request_id}
    try:
        with request.app.state.engine.begin() as connection:
            connection.execute(insert(audit_events).values(**event))
    except SQLAlchemyError:
        logger.warning("security_audit_unavailable", extra={"fields": {"action": event["action"], "status_code": status_code}})
