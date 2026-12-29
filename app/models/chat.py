from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=8000)

    @field_validator("content")
    @classmethod
    def _reject_nul_characters(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("must not contain NUL characters")
        return value


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    message: str = Field(min_length=1, max_length=4000)
    history: list[ChatMessage] = Field(default_factory=list, max_length=50)

    @field_validator("message")
    @classmethod
    def _reject_nul_characters(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("must not contain NUL characters")
        return value


class TokenEvent(BaseModel):
    delta: str


class DoneEvent(BaseModel):
    model: str
    finish_reason: str = "stop"


class ErrorDetail(BaseModel):
    code: str
    message: str
    retryable: bool = False


class ErrorEvent(BaseModel):
    error: ErrorDetail


class LLMStatus(BaseModel):
    configured: bool
    enabled: bool
    provider: Literal["openrouter"] = "openrouter"
    model: str
    fallback_models: list[str] = Field(default_factory=list)
    free_only: bool = True
    streaming: bool = True
    zero_price_provider_restriction: bool = True


class KnowledgeStatus(BaseModel):
    loaded: bool
    last_reload_ok: bool


class SystemStatus(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    llm: LLMStatus
    knowledge: KnowledgeStatus
