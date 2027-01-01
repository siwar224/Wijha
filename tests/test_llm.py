import json

import httpx
import pytest

from app.config import Settings
from app.llm.base import (
    LLMRateLimited,
    LLMRejected,
    LLMTimeout,
    LLMUnavailable,
    strict_schema,
)
from app.llm.hosted import create_hosted_client
from app.llm.local import create_local_client
from app.trips.schemas import TripBrief

GOOD_ANSWER = {
    "choices": [{"message": {"content": '{"language": "en"}'}}],
    "usage": {"prompt_tokens": 900, "completion_tokens": 80},
}


def ask(handler, create=create_hosted_client):
    """Call a client whose network is replaced by the handler function."""
    settings = Settings(_env_file=None, groq_api_key="not-a-real-key")
    client = create(settings, transport=httpx.MockTransport(handler))
    return client.complete("the rules", "Message 1: hello", TripBrief)


def test_returns_the_text_and_token_counts():
    reply = ask(lambda request: httpx.Response(200, json=GOOD_ANSWER))

    assert reply.text == '{"language": "en"}'
    assert (reply.input_tokens, reply.output_tokens) == (900, 80)


@pytest.mark.parametrize(
    ("create", "url", "key"),
    [
        (
            create_hosted_client,
            "https://api.groq.com/openai/v1/chat/completions",
            "Bearer not-a-real-key",
        ),
        # The Groq key must never be sent to another server.
        (create_local_client, "http://127.0.0.1:8080/v1/chat/completions", None),
    ],
)
def test_sends_the_request_to_the_right_server(create, url, key):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=GOOD_ANSWER)

    ask(handler, create)

    assert str(seen[0].url) == url
    assert seen[0].headers.get("authorization") == key
    messages = json.loads(seen[0].content)["messages"]
    assert [message["role"] for message in messages] == ["system", "user"]


@pytest.mark.parametrize(
    ("headers", "expected"),
    [({"retry-after": "7"}, 7), ({}, None), ({"retry-after": "soon"}, None)],
)
def test_rate_limit_passes_on_the_wait(headers, expected):
    with pytest.raises(LLMRateLimited) as error:
        ask(lambda request: httpx.Response(429, headers=headers))

    assert error.value.retry_after == expected


def test_timeout():
    def handler(request):
        raise httpx.ReadTimeout("too slow", request=request)

    with pytest.raises(LLMTimeout):
        ask(handler)


def test_server_cannot_be_reached():
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(LLMUnavailable):
        ask(handler, create_local_client)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(503),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"choices": []}),
    ],
)
def test_unusable_answers(response):
    with pytest.raises(LLMUnavailable):
        ask(lambda request: response)


def test_refusal_does_not_repeat_the_customer_text():
    with pytest.raises(LLMRejected) as error:
        ask(lambda request: httpx.Response(400, text="private words"))

    assert error.value.status == 400
    assert "private words" not in str(error.value)


def test_hosted_client_needs_a_key():
    with pytest.raises(ValueError, match="GROQ_API_KEY"):
        create_hosted_client(Settings(_env_file=None, groq_api_key=None))


def test_schema_requires_every_field_and_allows_null():
    schema = strict_schema(TripBrief)

    assert schema["required"] == list(TripBrief.model_fields)
    assert schema["additionalProperties"] is False
    assert schema["properties"]["adults"] == {
        "anyOf": [{"type": "integer"}, {"type": "null"}]
    }
