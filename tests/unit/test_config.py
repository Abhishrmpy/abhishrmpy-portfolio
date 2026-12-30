from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings

KNOWLEDGE_DIR = Path(__file__).resolve().parents[2] / "knowledge"


def make_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "knowledge_dir": KNOWLEDGE_DIR,
        "app_env": "test",
        "_env_file": None,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def test_defaults_are_free_only_and_chat_endpoint_gated() -> None:
    settings = make_settings()

    assert settings.openrouter_model == "openrouter/free"
    assert settings.openrouter_fallback_models == ""
    assert settings.openrouter_total_timeout == 45.0
    assert settings.chat_api_enabled is False
    assert settings.upstash_redis_timeout_seconds == 5.0
    assert settings.llm_enabled is False
    assert settings.model_chain == ["openrouter/free"]
    assert settings.fallback_models == []


@pytest.mark.parametrize(
    "model",
    [
        "openai/gpt-4o-mini",
        "anthropic/claude-3.5-sonnet",
        "openrouter/auto",
        "openrouter/free:paid",
    ],
)
def test_paid_primary_model_is_rejected(model: str) -> None:
    with pytest.raises(ValidationError, match="must be a free model"):
        make_settings(openrouter_model=model)


@pytest.mark.parametrize(
    "fallbacks",
    [
        "openai/gpt-4o-mini",
        "openrouter/free,anthropic/claude-3.5-sonnet",
        "google/gemma-4-31b-it:free,meta-llama/llama-3.3-70b-instruct",
    ],
)
def test_paid_fallback_model_is_rejected(fallbacks: str) -> None:
    with pytest.raises(ValidationError, match="must contain only"):
        make_settings(openrouter_fallback_models=fallbacks)


def test_free_model_chain_is_normalized_and_deduplicated() -> None:
    settings = make_settings(
        openrouter_model=" openrouter/free ",
        openrouter_fallback_models=(" google/gemma-4-31b-it:free , openrouter/free , z-ai/glm-5.3:free "),
    )

    assert settings.model_chain == [
        "openrouter/free",
        "google/gemma-4-31b-it:free",
        "z-ai/glm-5.3:free",
    ]
    assert settings.fallback_models == [
        "google/gemma-4-31b-it:free",
        "openrouter/free",
        "z-ai/glm-5.3:free",
    ]


def test_llm_is_enabled_only_with_key_and_free_model() -> None:
    assert make_settings(openrouter_api_key="test-key").llm_enabled is True
    assert make_settings(openrouter_api_key="").llm_enabled is False
    assert make_settings(openrouter_api_key="test-key", openrouter_model="").llm_enabled is False
