"""Model wiring: the LiteLLM aliases only, never a model ID.

The application talks to the OpenAI-compatible LiteLLM gateway endpoint;
which concrete model answers is decided by litellm/config.yaml, not here.
"""

from __future__ import annotations

from pydantic_ai import ModelSettings
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from app.config import settings


def make_model(alias: str) -> OpenAIChatModel:
    """Builds a chat model for a LiteLLM alias (sonnet, haiku, ...)."""
    provider = OpenAIProvider(
        base_url=settings.litellm_base_url,
        api_key=settings.litellm_api_key,
    )
    return OpenAIChatModel(alias, provider=provider)


def make_model_settings() -> ModelSettings:
    """Request LiteLLM SSE keepalive pings during silent stream periods."""
    return ModelSettings(
        extra_headers={
            "x-litellm-keepalive-seconds": str(settings.litellm_keepalive_seconds)
        }
    )
