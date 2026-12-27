"""The local model, run by llama-server (part of llama.cpp)."""

import httpx

from app.config import Settings
from app.llm.base import LLMClient


def create_local_client(
    settings: Settings, transport: httpx.BaseTransport | None = None
) -> LLMClient:
    return LLMClient(
        base_url=settings.local_base_url,
        model=settings.local_model,
        timeout=settings.llm_timeout_seconds,
        # A small model can repeat itself without end. A brief needs far less than this.
        options={"max_tokens": 600},
        transport=transport,
    )
