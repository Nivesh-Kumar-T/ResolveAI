import re
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, RedisDsn, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL
from app.topology import Weights

ROOT_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_env: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    postgres_host: str = Field(default="127.0.0.1", min_length=1)
    postgres_port: int = Field(default=5432, ge=1, le=65535)
    postgres_db: str = Field(default="resolveai", min_length=1)
    postgres_user: str = Field(default="resolveai", min_length=1)
    postgres_password: SecretStr = Field(min_length=1)
    redis_url: RedisDsn = Field(default=RedisDsn("redis://127.0.0.1:6379/0"), repr=False)
    telemetry_api_token: SecretStr | None = Field(default=None, min_length=24)
    telemetry_log_retention_days: int = Field(default=14, ge=1, le=3650)
    telemetry_metric_retention_days: int = Field(default=30, ge=1, le=3650)
    telemetry_trace_retention_days: int = Field(default=14, ge=1, le=3650)
    telemetry_receipt_retention_days: int = Field(default=30, ge=1, le=3650)
    telemetry_error_retention_days: int = Field(default=7, ge=1, le=3650)
    ml_artifact_root: Path = ROOT_ENV_FILE.parent / "artifacts" / "models"
    ml_model_version: str | None = None
    ml_inference_interval_seconds: int = Field(default=15, ge=5, le=3600)
    ml_late_arrival_seconds: int = Field(default=30, ge=0, le=600)
    ml_lookback_seconds: int = Field(default=600, ge=15, le=86400)
    ml_incident_gap_seconds: int = Field(default=15, ge=1, le=3600)

    reviewer_tokens: dict[str, SecretStr] = Field(default_factory=dict, repr=False)
    kb_evaluation_mode: bool = False
    auth_required: bool = False
    dashboard_read_only: bool = False
    session_ttl_seconds: int = Field(default=28800, ge=300, le=86400)
    session_secure_cookie: bool = False
    auth_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"])
    rate_limit_enabled: bool = False
    api_rate_per_minute: int = Field(default=600, ge=1, le=10000)
    login_rate_per_minute: int = Field(default=10, ge=1, le=100)
    llm_rate_per_minute: int = Field(default=30, ge=1, le=600)
    db_statement_timeout_ms: int = Field(default=15000, ge=100, le=120000)

    kb_max_upload_bytes: int = Field(default=5_000_000, ge=1024, le=20_000_000)
    kb_chunk_size: int = Field(default=384, ge=32, le=510)
    kb_overlap: int = Field(default=64, ge=0, le=509)

    rag_default_top_k: int = Field(default=5, ge=1, le=20)
    rag_candidate_k: int = Field(default=30, ge=20, le=100)
    rag_context_tokens: int = Field(default=1800, ge=128, le=8000)
    rag_cache_entries: int = Field(default=128, ge=0, le=512)
    rag_embedding_cache_entries: int = Field(default=256, ge=0, le=2048)
    rag_max_concurrency: int = Field(default=4, ge=1, le=16)
    rag_min_dense_similarity: float = Field(default=0.55, ge=0, le=1)
    rag_min_rerank_score: float = Field(default=0.0, ge=-20, le=20)
    rag_provider: Literal["offline", "cloud", "ollama"] = "offline"
    rag_cloud_url: str = "https://api.openai.com/v1"
    rag_cloud_model: str = ""
    rag_cloud_api_key: SecretStr | None = None
    rag_ollama_url: str = "http://localhost:11434"
    rag_ollama_model: str = ""
    rag_provider_timeout: int = Field(default=90, ge=1, le=180)
    rag_cloud_allowed_hosts: list[str] = Field(default_factory=lambda: ["api.openai.com", "generativelanguage.googleapis.com"])
    rag_ollama_allowed_hosts: list[str] = Field(default_factory=lambda: ["localhost", "127.0.0.1", "::1", "host.docker.internal", "ollama"])
    llmops_export_enabled: bool = False
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_base_url: str = "https://cloud.langfuse.com"
    langfuse_allowed_hosts: list[str] = Field(default_factory=lambda: ["cloud.langfuse.com", "us.cloud.langfuse.com"])
    llm_input_price_per_million: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    llm_output_price_per_million: float | None = Field(default=None, ge=0, allow_inf_nan=False)

    topology_weights: Weights = Field(default_factory=Weights)

    investigation_auto_trigger: bool = False
    investigation_max_iterations: int = Field(default=3, ge=1, le=5)
    investigation_max_tools: int = Field(default=24, ge=4, le=50)
    investigation_token_budget: int = Field(default=24000, ge=1000, le=30000)
    investigation_timeout_seconds: int = Field(default=240, ge=10, le=600)
    investigation_tool_timeout_seconds: int = Field(default=30, ge=1, le=90)
    investigation_tool_retries: int = Field(default=1, ge=0, le=2)
    investigation_tool_rows: int = Field(default=12, ge=1, le=30)

    @field_validator("telemetry_api_token", mode="before")
    @classmethod
    def unset_empty_token(cls, value):
        return None if value == "" else value

    @field_validator("llm_input_price_per_million", "llm_output_price_per_million", mode="before")
    @classmethod
    def unset_empty_price(cls, value):
        return None if value == "" else value

    @model_validator(mode="after")
    def validate_environment(self) -> Self:
        if self.app_env == "production" and self.postgres_password.get_secret_value() == "change-me-local":
            raise ValueError("Set a PostgreSQL password for production")
        if self.kb_overlap >= self.kb_chunk_size:
            raise ValueError("KB overlap must be smaller than chunk size")
        secrets = [token.get_secret_value() for token in self.reviewer_tokens.values()]
        if len(secrets) > 50 or any(not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", name)
                                   for name in self.reviewer_tokens):
            raise ValueError("Invalid reviewer identity configuration")
        if any(len(token) < 32 or not token.isascii() or any(c.isspace() for c in token)
               for token in secrets) or len(set(secrets)) != len(secrets):
            raise ValueError("Reviewer tokens must be distinct and contain at least 32 ASCII characters")
        if self.telemetry_api_token and self.telemetry_api_token.get_secret_value() in secrets:
            raise ValueError("Reviewer credentials must differ from telemetry credentials")
        from app.network_policy import validate_endpoint
        validate_endpoint(self.rag_cloud_url, self.rag_cloud_allowed_hosts, https=True)
        validate_endpoint(self.rag_ollama_url, self.rag_ollama_allowed_hosts, https=False)
        if self.llmops_export_enabled:
            validate_endpoint(self.langfuse_base_url, self.langfuse_allowed_hosts, https=True)
            if not all(key and key.get_secret_value() for key in (self.langfuse_public_key, self.langfuse_secret_key)):
                raise ValueError("Opt-in Langfuse export requires configured keys")
        if self.app_env == "production" and len(self.postgres_password.get_secret_value()) < 16:
            raise ValueError("Production PostgreSQL password must contain at least 16 characters")
        return self

    @property
    def strict_auth(self) -> bool:
        return self.app_env == "production" or self.auth_required

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )
