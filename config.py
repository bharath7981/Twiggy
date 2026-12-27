"""Centralized typed application configuration (Phase 1).

Preserves all existing environment variable names for backward compatibility.
Secrets (LLM_API_KEY, DATABASE_URL) are never included in repr/logs.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["development", "testing", "production"] = Field(
        default="development", alias="APP_ENV"
    )
    db: str = Field(default="twiggy.db", alias="DB")
    database_url: str = Field(default="", alias="DATABASE_URL", repr=False)
    db_pool_size: int = Field(default=5, ge=1, le=50, alias="DB_POOL_SIZE")
    db_max_overflow: int = Field(default=10, ge=0, le=100, alias="DB_MAX_OVERFLOW")

    llm_provider: str = Field(default="gemini", alias="LLM_PROVIDER")
    llm_api_key: str = Field(default="", alias="LLM_API_KEY", repr=False)
    llm_model: str = Field(default="", alias="LLM_MODEL")
    llm_base_url: str = Field(default="", alias="LLM_BASE_URL")

    # Phase 6 Genie Agent settings
    genie_agent_mode: Literal["auto", "llm", "deterministic"] = Field(
        default="auto", alias="GENIE_AGENT_MODE"
    )
    genie_history_turns: int = Field(default=8, ge=1, le=50, alias="GENIE_HISTORY_TURNS")
    genie_max_context_tokens: int = Field(
        default=6000, ge=500, le=100000, alias="GENIE_MAX_CONTEXT_TOKENS"
    )
    genie_max_tool_rounds: int = Field(default=6, ge=1, le=20, alias="GENIE_MAX_TOOL_ROUNDS")
    genie_max_tool_calls: int = Field(default=10, ge=1, le=30, alias="GENIE_MAX_TOOL_CALLS")
    genie_provider_timeout_seconds: float = Field(
        default=20.0, gt=0, le=120, alias="GENIE_PROVIDER_TIMEOUT_SECONDS"
    )
    genie_max_retries: int = Field(default=2, ge=0, le=5, alias="GENIE_MAX_RETRIES")
    genie_temperature: float = Field(default=0.1, ge=0.0, le=2.0, alias="GENIE_TEMPERATURE")

    mcp_url: str = Field(default="http://127.0.0.1:8000/mcp", alias="MCP_URL")
    public_origin: str = Field(default="", alias="PUBLIC_ORIGIN")
    mcp_allowed_hosts: str = Field(default="", alias="MCP_ALLOWED_HOSTS")

    step_seconds: float = Field(default=20.0, gt=0, le=3600, alias="STEP_SECONDS")
    delivery_speed_kmph: float = Field(default=20.0, gt=0, le=120, alias="DELIVERY_SPEED_KMPH")
    weather_enabled: bool = Field(default=True, alias="WEATHER_ENABLED")
    rate_limit_per_min: int = Field(default=120, ge=0, le=100000, alias="RATE_LIMIT_PER_MIN")

    @field_validator("weather_enabled", mode="before")
    @classmethod
    def _parse_bool(cls, v):
        if isinstance(v, bool):
            return v
        if isinstance(v, (int, float)):
            return bool(v)
        s = str(v).strip().lower()
        if s in ("1", "true", "yes", "on"):
            return True
        if s in ("0", "false", "no", "off", ""):
            return False
        raise ValueError(f"Invalid boolean value for WEATHER_ENABLED: {v!r}")

    @field_validator("mcp_url")
    @classmethod
    def _validate_mcp_url(cls, v: str) -> str:
        s = v.strip()
        if not s.startswith(("http://", "https://")):
            raise ValueError("MCP_URL must start with http:// or https://")
        return s.rstrip("/")

    @field_validator("llm_provider")
    @classmethod
    def _normalize_provider(cls, v: str) -> str:
        return v.strip().lower() or "gemini"

    def resolve_database_url(self) -> str:
        """Resolve SQLAlchemy database URL: DATABASE_URL -> DB (SQLite) -> twiggy.db."""
        url = self.database_url.strip()
        if url:
            if url.startswith("postgres://"):
                return "postgresql+psycopg://" + url[len("postgres://") :]
            if url.startswith("postgresql://"):
                return "postgresql+psycopg://" + url[len("postgresql://") :]
            return url
        db_path = self.db.strip() or "twiggy.db"
        if db_path == ":memory:":
            return "sqlite:///:memory:"
        p = Path(db_path)
        if p.parent and str(p.parent) not in ("", "."):
            p.parent.mkdir(parents=True, exist_ok=True)
        return "sqlite:///" + p.as_posix()

    def safe_summary(self) -> dict[str, object]:
        """Non-sensitive configuration summary safe for logs/diagnostics."""
        return {
            "app_env": self.app_env,
            "db_backend": "postgresql" if self.database_url.strip() else "sqlite",
            "llm_configured": bool(self.llm_api_key.strip()),
            "llm_provider": self.llm_provider,
            "weather_enabled": self.weather_enabled,
            "step_seconds": self.step_seconds,
            "rate_limit_per_min": self.rate_limit_per_min,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reload_settings() -> Settings:
    get_settings.cache_clear()
    return get_settings()
