import json
import logging

import httpx
import pytest

from app.config import Settings
from app.llm.base import LLMError, LLMRateLimited, LLMRejected, LLMTimeout, LLMUnavailable
from app.rag.embeddings import BATCH_SIZE, VECTOR_SIZE, CloudflareEmbedder


@pytest.fixture
def embed(monkeypatch):
    """Embed texts, with Cloudflare replaced by the handler function."""
    monkeypatch.setattr("app.llm.retries.RETRY_DELAYS", (0, 0))

    def embed(handler, texts):
        settings = Settings(
            _env_file=None,
            cloudflare_account_id="my-account",
            cloudflare_api_token="not-a-real-token",
        )
        return CloudflareEmbedder(settings, httpx.MockTransport(handler)).embed(texts)

    return embed


def answer(vectors):
    return httpx.Response(200, json={"result": {"data": vectors}, "success": True})


def length_vectors(request):
    """A fake model: each vector holds the length of its text, so the order is visible."""
    texts = json.loads(request.content)["text"]
    return answer([[len(text)] * VECTOR_SIZE for text in texts])


def test_sends_the_texts_to_bge_m3_with_the_token(embed):
    seen = []

    def handler(request):
        seen.append(request)
        return length_vectors(request)

    embed(handler, ["bagages", "أمتعة"])

    assert str(seen[0].url) == (
        "https://api.cloudflare.com/client/v4/accounts/my-account/ai/run/@cf/baai/bge-m3"
    )
    assert seen[0].headers["authorization"] == "Bearer not-a-real-token"
    assert json.loads(seen[0].content) == {"text": ["bagages", "أمتعة"]}


def test_many_texts_go_in_batches_and_keep_their_order(embed):
    sizes = []

    def handler(request):
        sizes.append(len(json.loads(request.content)["text"]))
        return length_vectors(request)

    texts = ["a" * length for length in range(1, BATCH_SIZE + 4)]
    vectors = embed(handler, texts)

    assert sizes == [BATCH_SIZE, 3]
    assert [vector[0] for vector in vectors] == [len(text) for text in texts]


def test_no_text_means_no_request(embed):
    def handler(request):
        raise AssertionError("Cloudflare was called")

    assert embed(handler, []) == []


def test_tries_again_after_a_short_failure(embed):
    answers = [httpx.Response(503), answer([[0.5] * VECTOR_SIZE])]

    assert embed(lambda request: answers.pop(0), ["hello"]) == [[0.5] * VECTOR_SIZE]


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"result": None}),
        answer([]),
        answer([[0.5] * VECTOR_SIZE] * 2),
        answer([[0.5] * (VECTOR_SIZE - 1)]),
        answer([[None] * VECTOR_SIZE]),
    ],
    ids=["not json", "no result", "too few", "too many", "wrong size", "not numbers"],
)
def test_refuses_an_answer_that_does_not_fit(embed, response):
    with pytest.raises(LLMUnavailable):
        embed(lambda request: response, ["hello"])


@pytest.mark.parametrize(
    ("failure", "expected", "calls"),
    [
        (httpx.Response(401, text="private words"), LLMRejected, 1),
        (httpx.Response(429), LLMRateLimited, 3),
        (httpx.ReadTimeout("too slow"), LLMTimeout, 3),
    ],
)
def test_failures_are_clear_and_never_show_the_text(embed, caplog, failure, expected, calls):
    seen = []

    def handler(request):
        seen.append(request)
        if isinstance(failure, Exception):
            raise failure
        return failure

    with caplog.at_level(logging.DEBUG), pytest.raises(LLMError) as error:
        embed(handler, ["my question"])

    assert type(error.value) is expected
    assert len(seen) == calls
    for secret in ("my question", "private words", "not-a-real-token"):
        assert secret not in caplog.text + str(error.value)


@pytest.mark.parametrize("missing", ["CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN"])
def test_a_missing_setting_is_named(missing, monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "my-account")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "not-a-real-token")
    monkeypatch.setenv(missing, "")

    with pytest.raises(ValueError, match=missing):
        CloudflareEmbedder(Settings(_env_file=None))
