"""Settings read from environment variables, or from the .env file."""

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).parent.parent / ".env"


class Settings(BaseSettings):
    # An empty line such as GROQ_API_KEY= counts as "not set".
    model_config = SettingsConfigDict(
        env_file=ENV_FILE, env_file_encoding="utf-8", env_ignore_empty=True, extra="ignore"
    )

    # Which of the two models answers the customers.
    llm_provider: Literal["hosted", "local"] = "hosted"

    # SecretStr prints as ********, so the key cannot end up in a log by accident.
    # Optional, because the local model and the tests work without it.
    groq_api_key: SecretStr | None = None
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "qwen/qwen3.8-27b"
    groq_reasoning_effort: str = "none"
    # Turns voice messages into text, whichever model answers the customers.
    groq_whisper_model: str = "whisper-large-v3"

    local_base_url: str = "http://127.0.0.1:8080/v1"
    local_model: str = "qwen2.5-1.5b"

    # Turns texts into vectors for the document search. Optional: the rest works without it.
    cloudflare_account_id: str | None = None
    cloudflare_api_token: SecretStr | None = None
    cloudflare_base_url: str = "https://api.cloudflare.com/client/v4"

    # Finds flights. Optional: everything else works without it.
    duffel_token: SecretStr | None = None

    llm_timeout_seconds: float = Field(default=20, gt=0)
