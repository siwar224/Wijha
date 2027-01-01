"""Turn texts into vectors, with BGE-M3 on Cloudflare Workers AI.

A vector is a list of numbers that stands for the meaning of a text. Two texts that
say nearly the same thing get vectors that are close, even in different languages.

This is the only file that knows which service does it. The saved vectors only work
with the model that made them: after a change of model, every chunk must be done again.
"""

import httpx
from pydantic import BaseModel, FiniteFloat, ValidationError

from app.config import Settings
from app.llm.base import LLMUnavailable, send_request
from app.llm.retries import call_with_retries

# Fixed here and not in .env, because the model and the saved vectors go together.
MODEL = "@cf/baai/bge-m3"
VECTOR_SIZE = 1024
# Texts per request. Cloudflare gives no maximum for this model, so we stay low.
BATCH_SIZE = 10

Vector = list[float]


class _Result(BaseModel):
    # One vector for each text, in the same order.
    data: list[list[FiniteFloat]]


class _Answer(BaseModel):
    result: _Result


class CloudflareEmbedder:
    def __init__(
        self, settings: Settings, transport: httpx.BaseTransport | None = None
    ) -> None:
        if settings.cloudflare_account_id is None:
            raise ValueError("CLOUDFLARE_ACCOUNT_ID is missing: add it to your .env file")
        if settings.cloudflare_api_token is None:
            raise ValueError("CLOUDFLARE_API_TOKEN is missing: add it to your .env file")

        token = settings.cloudflare_api_token.get_secret_value()
        # Tests pass a fake transport, so they never use the network.
        self._http = httpx.Client(
            base_url=f"{settings.cloudflare_base_url}/accounts/{settings.cloudflare_account_id}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=settings.llm_timeout_seconds,
            transport=transport,
        )

    def embed(self, texts: list[str]) -> list[Vector]:
        """Give one vector per text, in the same order.

        Chunks and questions both go through here. They can only be compared because
        the same model made their vectors.
        """
        vectors: list[Vector] = []
        for start in range(0, len(texts), BATCH_SIZE):
            batch = texts[start : start + BATCH_SIZE]
            # Only the batch that failed is sent again, not the whole list.
            vectors += call_with_retries(lambda: self._embed_batch(batch))
        return vectors

    def _embed_batch(self, texts: list[str]) -> list[Vector]:
        response = send_request(self._http, f"ai/run/{MODEL}", json={"text": texts})
        try:
            vectors = _Answer.model_validate_json(response.content).result.data
        except ValidationError:
            raise LLMUnavailable("the server's answer has an unexpected shape") from None

        # A missing vector would link the next texts to the wrong vectors, and nobody
        # would notice: the search would just be bad. So we stop here instead.
        if len(vectors) != len(texts):
            raise LLMUnavailable("the server did not give one vector per text")
        if any(len(vector) != VECTOR_SIZE for vector in vectors):
            raise LLMUnavailable("a vector does not have the expected size")
        return vectors
