from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parent.parent


def _split_csv(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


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
    openrouter_model: str = "openrouter/free"
    openrouter_fallback_models: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_connect_timeout: float = 5.0
    openrouter_read_timeout: float = 30.0
    openrouter_total_timeout: float = 60.0
    openrouter_max_tokens: int = 500
    openrouter_temperature: float = 0.3

    github_username: str = "Abhishrmpy"
    github_token: SecretStr | None = None
    github_cache_ttl: int = Field(default=1800, ge=0)

    max_question_chars: int = 500
    max_history_messages: int = 12
    max_history_chars: int = 8000
    max_request_body_bytes: int = 16384

    rate_limit_per_minute: int = 10
    rate_limit_per_hour: int = 60
    rate_limit_per_day: int = 150
    global_daily_call_limit: int = 500
    max_concurrent_generations: int = 8
    max_tracked_clients: int = 10000

    cache_enabled: bool = True
    cache_ttl_seconds: int = 3600
    cache_max_entries: int = 256

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: object) -> str:
        return str(value).strip().upper()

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
    def model_chain(self) -> list[str]:
        models: list[str] = []
        for model in [self.openrouter_model, *_split_csv(self.openrouter_fallback_models)]:
            cleaned = model.strip()
            if cleaned and cleaned not in models:
                models.append(cleaned)
        return models
