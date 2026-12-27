"""What the hosted and the local model have in common.

Both servers accept the same kind of request, so the code that sends it is here.
This file makes one attempt and reports what went wrong. Deciding whether to try
again is the job of extractor.py.

Error messages never include the server's answer: it can repeat the customer's text.
"""

import time
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import BaseModel


class LLMError(Exception):
    """Any failed call to a model."""


class LLMTimeout(LLMError):
    """The model took too long."""


class LLMRateLimited(LLMError):
    """Too many requests. retry_after is the wait in seconds, if the server gave one."""

    def __init__(self, retry_after: float | None) -> None:
        super().__init__("rate limit reached")
        self.retry_after = retry_after


class LLMUnavailable(LLMError):
    """The server is down, cannot be reached, or gave an unusable answer."""


class LLMRejected(LLMError):
    """The server refused the request, for example because of a wrong API key."""

    def __init__(self, status: int) -> None:
        super().__init__(f"request refused with status {status}")
        self.status = status


@dataclass(frozen=True)
class LLMReply:
    text: str
    # Kept for the comparison of cost and speed.
    input_tokens: int
    output_tokens: int
    seconds: float


class LLMClient:
    """Sends one request to a server that follows the OpenAI chat format."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        timeout: float,
        api_key: str | None = None,
        options: dict[str, Any] | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model = model
        self._options = options or {}
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        # Tests pass a fake transport, so they never use the network.
        self._http = httpx.Client(
            base_url=base_url, headers=headers, timeout=timeout, transport=transport
        )

    def complete(self, system: str, user: str, output: type[BaseModel]) -> LLMReply:
        """Ask for JSON shaped like the output model. The text is not validated here."""
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            # 0 means: always take the most likely word. We want facts, not variety.
            "temperature": 0,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": output.__name__,
                    "strict": True,
                    "schema": strict_schema(output),
                },
            },
            **self._options,
        }

        started = time.perf_counter()
        response = self._post(body)
        seconds = time.perf_counter() - started

        try:
            data = response.json()
            return LLMReply(
                text=data["choices"][0]["message"]["content"] or "",
                input_tokens=data["usage"]["prompt_tokens"],
                output_tokens=data["usage"]["completion_tokens"],
                seconds=seconds,
            )
        except (ValueError, KeyError, IndexError, TypeError):
            raise LLMUnavailable("the server's answer has an unexpected shape") from None

    def _post(self, body: dict[str, Any]) -> httpx.Response:
        """Send the request and turn every failure into one of our own errors."""
        try:
            response = self._http.post("chat/completions", json=body)
        except httpx.TimeoutException:
            raise LLMTimeout("the model took too long") from None
        except httpx.RequestError:
            raise LLMUnavailable("the server cannot be reached") from None

        if response.status_code == 429:
            raise LLMRateLimited(_read_seconds(response.headers.get("retry-after")))
        if response.status_code >= 500:
            raise LLMUnavailable(f"server error {response.status_code}")
        if response.status_code != 200:
            raise LLMRejected(response.status_code)
        return response


def _read_seconds(value: str | None) -> float | None:
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return None


# The parts of a JSON schema that describe shape. Limits such as "at least 1" are
# left out because not every server accepts them. Pydantic checks those afterwards.
SHAPE_KEYS = {"type", "enum", "anyOf", "items", "properties"}


def strict_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Describe a flat Pydantic model in the way strict structured output needs."""
    return _keep_shape(model.model_json_schema())


def _keep_shape(schema: dict[str, Any]) -> dict[str, Any]:
    shape = {key: value for key, value in schema.items() if key in SHAPE_KEYS}
    if "anyOf" in shape:
        shape["anyOf"] = [_keep_shape(option) for option in shape["anyOf"]]
    if "items" in shape:
        shape["items"] = _keep_shape(shape["items"])
    if "properties" in shape:
        shape["properties"] = {
            name: _keep_shape(field) for name, field in shape["properties"].items()
        }
        # Every field must be present. "Not said" is written as null, never left out.
        shape["required"] = list(shape["properties"])
        shape["additionalProperties"] = False
    return shape
