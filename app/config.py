from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parent.parent


def _split_csv(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def strip_wrapping_quotes(value: str) -> str:
    cleaned = value.strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in {"'", '"'}:
        return cleaned[1:-1].strip()
    return cleaned


def _is_free_model(model: str) -> bool:
    return model == "openrouter/free" or model.endswith(":free")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["development", "test", "production"] = "development"
    app_name: str = "Abhishek Sharma — AI Portfolio"
    app_version: str = "1.0.0"
    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"
    log_json: bool = True
    enable_docs: bool | None = None
    allowed_hosts: str = "localhost,127.0.0.1,testserver"

    knowledge_dir: Path = ROOT_DIR / "knowledge"
    templates_dir: Path = ROOT_DIR / "templates"
    static_dir: Path = ROOT_DIR / "static"

    openrouter_api_key: SecretStr | None = None
    openrouter_model: str = "particle-ai/particle-1:free"
    openrouter_fallback_models: str = (
        "nvidia/nemotron-3-ultra-550b-a55b:free,nvidia/nemotron-3.5-super-vl:free"
    )
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_connect_timeout: float = 5.0
    openrouter_read_timeout: float = 30.0
    openrouter_total_timeout: float = 45.0
    openrouter_max_tokens: int = Field(default=1000, ge=1, le=4096)
    openrouter_temperature: float = 0.3
    chat_api_enabled: bool = False

    github_username: str = "Abhishrmpy"
    github_token: SecretStr | None = None
    github_cache_ttl: int = Field(default=1800, ge=0)

    max_question_chars: int = 500
    max_history_messages: int = 12
    max_history_chars: int = 8000
    max_request_body_bytes: int = 16384

    upstash_redis_rest_url: str = ""
    upstash_redis_rest_token: SecretStr | None = None
    upstash_redis_timeout_seconds: float = Field(default=5.0, gt=0)
    trust_proxy_headers: bool = False

    rate_limit_per_minute: int = Field(default=3, ge=1)
    rate_limit_per_day: int = Field(default=10, ge=1)
    global_daily_call_limit: int = Field(default=40, ge=1)
    development_rate_limit_per_minute: int = Field(default=10, ge=1)
    development_rate_limit_per_day: int = Field(default=50, ge=1)
    development_global_daily_call_limit: int = Field(default=20, ge=1)
    max_concurrent_generations: int = Field(default=2, ge=1)
    concurrency_lease_seconds: int = Field(default=90, ge=1)

    cache_enabled: bool = True
    cache_ttl_seconds: int = Field(default=3600, ge=1)

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: object) -> str:
        return str(value).strip().upper()

    @field_validator("openrouter_model")
    @classmethod
    def _validate_primary_model_is_free(cls, value: str) -> str:
        model = value.strip()
        if model and not _is_free_model(model):
            raise ValueError("OPENROUTER_MODEL must be a free model: use openrouter/free or a :free model ID")
        return model

    @field_validator("openrouter_fallback_models")
    @classmethod
    def _validate_fallback_models_are_free(cls, value: str) -> str:
        models = _split_csv(value)
        for model in models:
            if not _is_free_model(model):
                raise ValueError(
                    "OPENROUTER_FALLBACK_MODELS must contain only openrouter/free or :free model IDs"
                )
        return ",".join(models)

    @field_validator("github_username", mode="before")
    @classmethod
    def _normalize_github_username(cls, value: object) -> str:
        return str(value or "").strip()

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def docs_enabled(self) -> bool:
        if self.enable_docs is not None:
            return self.enable_docs
        return not self.is_production

    @property
    def allowed_hosts_list(self) -> list[str]:
        return _split_csv(self.allowed_hosts) or ["localhost", "127.0.0.1"]

    @property
    def api_key(self) -> str:
        if self.openrouter_api_key is None:
            return ""
        return self.openrouter_api_key.get_secret_value().strip()

    @property
    def upstash_url(self) -> str:
        return strip_wrapping_quotes(self.upstash_redis_rest_url).rstrip("/")

    @property
    def upstash_token(self) -> str:
        if self.upstash_redis_rest_token is None:
            return ""
        return strip_wrapping_quotes(self.upstash_redis_rest_token.get_secret_value())

    @property
    def upstash_configured(self) -> bool:
        return bool(self.upstash_url and self.upstash_token)

    @property
    def llm_enabled(self) -> bool:
        return bool(self.api_key and self.openrouter_model.strip())

    @property
    def github_token_value(self) -> str:
        if self.github_token is None:
            return ""
        return self.github_token.get_secret_value().strip()

    @property
    def github_configured(self) -> bool:
        return bool(self.github_username and self.github_token_value)

    @property
    def fallback_models(self) -> list[str]:
        return _split_csv(self.openrouter_fallback_models)

    @property
    def model_chain(self) -> list[str]:
        models: list[str] = []
        for model in [self.openrouter_model, *self.fallback_models]:
            cleaned = model.strip()
            if cleaned and cleaned not in models:
                models.append(cleaned)
        return models
