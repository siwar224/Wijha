"""The hosted model, on Groq."""

import httpx

from app.config import Settings
from app.llm.base import LLMClient


def create_hosted_client(
    settings: Settings, transport: httpx.BaseTransport | None = None
) -> LLMClient:
    if settings.groq_api_key is None:
        raise ValueError("GROQ_API_KEY is missing: add it to your .env file")

    return LLMClient(
        base_url=settings.groq_base_url,
        model=settings.groq_model,
        timeout=settings.llm_timeout_seconds,
        api_key=settings.groq_api_key.get_secret_value(),
        options={
            "reasoning_effort": settings.groq_reasoning_effort,
            # Thinking counts towards this limit, so leave room for models that think.
            "max_completion_tokens": 2000,
        },
        transport=transport,
    )
