import json
import logging
import math
import re
from datetime import UTC, datetime, timedelta
from functools import partial

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.llm.base import LLMRejected
from app.rag.embeddings import MODEL
from app.rag.schemas import Chunk
from app.rag.store import save_index
from app.rag.visas import DOCUMENT_VISAS
from dashboard import api, generation
from dashboard.answer import write_answer
from dashboard.documents import Folders
from dashboard.models import MODELS
from dashboard.server import app
from dashboard.usage import Entry, _read_duration, save_entry
from dashboard.visa import VisaStep, find_with_words, get_visa_finder
from scripts.parse_documents import ROOT

QUESTION = "What is my private price?"
CONTENT = json.dumps({"evidence": ["text 1"], "language": "en", "status": "answered",
                      "text": "My secret answer"})  # fmt: skip
GROQ_HEADERS = {
    "x-ratelimit-limit-requests": "100", "x-ratelimit-remaining-requests": "97",
    "x-ratelimit-reset-requests": "43m12s", "x-ratelimit-limit-tokens": "8000",
    "x-ratelimit-remaining-tokens": "5000", "x-ratelimit-reset-tokens": "22.5s",
}  # fmt: skip


def good(content=CONTENT, **usage):
    usage = {"prompt_tokens": 2000, "completion_tokens": 100} | usage
    body = {"choices": [{"message": {"content": content}}], "usage": usage}
    return httpx.Response(200, json=body, headers=GROQ_HEADERS)


class FakeEmbedder:
    def __init__(self, error=None):
        self.error = error

    def embed(self, texts):
        if self.error:
            raise self.error
        return [[1.0, 0.0] for _ in texts]


class Page:
    """One model page, with a fake provider that gives these responses in order."""

    def __init__(self, folder):
        self.folders = Folders(folder, folder, folder, folder / "index.json")
        self.file = folder / "usage.jsonl"
        self.sent = []
        self.responses = []
        self.settings = Settings(
            _env_file=None, groq_api_key="groq-secret",
            cloudflare_account_id="my-account", cloudflare_api_token="cloudflare-secret",
        )  # fmt: skip
        self.embedder = FakeEmbedder()
        chunks = [Chunk(source="a.html", number=n, title="", text=f"text {n}") for n in range(1, 8)]
        vectors = [[math.cos(n / 10), math.sin(n / 10)] for n in range(1, 8)]
        save_index(chunks, vectors, MODEL, self.folders.index)
        self.client = TestClient(app)

    def handle(self, request):
        self.sent.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def ask(self, key, *responses):
        self.responses = list(responses)
        return self.client.post(f"/api/models/{key}/answers", json={"question": QUESTION})

    def report(self, key):
        return self.client.get(f"/api/models/{key}").json()


@pytest.fixture
def page(tmp_path, monkeypatch):
    # No real wait between two tries.
    monkeypatch.setattr(generation, "write_answer", partial(write_answer, sleep=lambda _: None))
    made = Page(tmp_path)
    app.dependency_overrides = {
        api.get_folders: lambda: made.folders,
        api.get_embedder: lambda: made.embedder,
        get_visa_finder: lambda: find_with_words,
        generation.get_settings: lambda: made.settings,
        generation.get_usage_file: lambda: made.file,
        generation.get_transport: lambda: httpx.MockTransport(made.handle),
    }
    yield made
    app.dependency_overrides = {}


@pytest.mark.parametrize("key", MODELS)
def test_each_page_opens_without_a_request(page, key):
    assert page.client.get(f"/models/{key}").status_code == 200
    report = page.report(key)
    assert report["total"]["questions"] == 0
    assert report["requests_per_day"] is None
    assert page.sent == []


@pytest.fixture
def gemma_on(monkeypatch):
    """Gemma is turned off, but its code must still work if siwar turns it on again."""
    monkeypatch.setitem(MODELS, "gemma", MODELS["gemma"].model_copy(update={"active": True}))


def test_the_three_models_get_the_same_request(page, gemma_on):
    for key in MODELS:
        assert page.ask(key, good()).status_code == 200
    bodies = [json.loads(request.content) for request in page.sent]

    assert [str(request.url) for request in page.sent] == [
        "https://api.groq.com/openai/v1/chat/completions",
        "https://api.groq.com/openai/v1/chat/completions",
        "https://api.cloudflare.com/client/v4/accounts/my-account/ai/v1/chat/completions",
    ]
    keys = [request.headers["authorization"] for request in page.sent]
    assert keys == ["Bearer groq-secret", "Bearer groq-secret", "Bearer cloudflare-secret"]
    assert [body["model"] for body in bodies] == [model.id for model in MODELS.values()]
    for same in ("messages", "temperature", "response_format", "max_completion_tokens"):
        assert bodies[0][same] == bodies[1][same] == bodies[2][same]
    assert [body.get("reasoning_effort") for body in bodies] == ["none", "low", None]
    assert bodies[2]["chat_template_kwargs"] == {"enable_thinking": False}
    assert bodies[0]["messages"][1]["content"].count("<text>") == 5


def test_an_answer_shows_its_source_texts_and_cost(page):
    written = page.ask("qwen", good()).json()

    assert written["answer"]["text"] == "My secret answer"
    assert [found["chunk"]["number"] for found in written["context"]] == [1, 2, 3, 4, 5]
    assert written["usage"]["cost"] == pytest.approx((2000 * 0.80 + 100 * 4.00) / 1e6)


def test_the_answer_uses_only_the_texts_for_the_visa_that_was_found(page, monkeypatch):
    monkeypatch.setitem(DOCUMENT_VISAS, "a.html", "tourist")
    study = VisaStep(answer="study", visas=["study"], decided_by="model")
    app.dependency_overrides[get_visa_finder] = lambda: lambda question: study

    written = page.ask("qwen", good()).json()

    assert written["visa_step"]["answer"] == "study"
    assert written["context"] == []


def test_a_question_about_both_visas_gets_texts_for_each(page, monkeypatch):
    chunks = [
        Chunk(source="study.html" if n < 8 else "tour.html", number=n, title="", text=f"text {n}")
        for n in range(1, 13)
    ]
    monkeypatch.setitem(DOCUMENT_VISAS, "study.html", "study")
    monkeypatch.setitem(DOCUMENT_VISAS, "tour.html", "tourist")
    vectors = [[math.cos(n / 10), math.sin(n / 10)] for n in range(1, 13)]
    save_index(chunks, vectors, MODEL, page.folders.index)
    both = VisaStep(answer="both", visas=["study", "tourist"], decided_by="model")
    app.dependency_overrides[get_visa_finder] = lambda: lambda question: both

    written = page.ask("qwen", good()).json()
    searched = page.client.post("/api/searches", json={"question": QUESTION}).json()

    expected = [1, 2, 3, 4, 8, 9, 10, 11]
    assert [found["chunk"]["number"] for found in written["context"]] == expected
    # The Retrieval page shows the same texts.
    returned = [item["chunk"]["number"] for item in searched["results"] if item["returned"]]
    assert returned == expected


def test_the_counters_add_up_and_each_model_has_its_own(page, gemma_on):
    page.ask("gpt-oss", good(prompt_tokens_details={"cached_tokens": 500}))
    page.ask("gpt-oss", good())
    page.ask("gemma", good())
    groq, cloudflare = page.report("gpt-oss"), page.report("gemma")

    assert groq["today"] == groq["total"]
    assert (groq["total"]["questions"], groq["total"]["input_tokens"]) == (2, 4000)
    assert groq["total"]["cost"] == pytest.approx((3500 * 0.33 + 500 * 0.17 + 200 * 0.71) / 1e6)
    assert groq["requests_per_day"]["remaining"] == 97
    assert groq["tokens_left_today"] == 200_000 - 3700
    used = (2000 * 9091 + 100 * 27273) / 1e6
    assert cloudflare["total"]["neurons"] == pytest.approx(used)
    assert cloudflare["neurons_left_today"] == pytest.approx(10_000 - used)
    assert page.report("qwen")["total"]["questions"] == 0


def test_an_answer_asked_twice_counts_both_requests(page):
    page.ask("qwen", good("not json"), good())
    [item] = page.report("qwen")["questions"]

    assert (item["requests"], item["failed_requests"], item["input_tokens"]) == (2, 0, 4000)


def test_yesterday_counts_in_the_total_but_not_today(page):
    old = Entry(model="qwen", asked_at=datetime.now(UTC) - timedelta(days=1), result="answered",
                requests=1, failed_requests=0, input_tokens=10, output_tokens=5,
                cached_tokens=0, seconds=1)  # fmt: skip
    save_entry(old, page.file)
    report = page.report("qwen")

    assert (report["today"]["questions"], report["total"]["questions"]) == (0, 1)


def test_a_line_that_cannot_be_read_is_reported(page):
    page.ask("qwen", good())
    with page.file.open("a") as lines:
        lines.write('{"cut')
    report = page.report("qwen")

    assert (report["total"]["questions"], report["unreadable_lines"]) == (1, 1)


def test_neither_the_question_nor_the_answer_is_saved_or_logged(page, caplog):
    with caplog.at_level(logging.DEBUG):
        page.ask("qwen", good())
        page.ask("qwen", httpx.Response(400, text=QUESTION))

    kept = page.file.read_text("utf-8") + caplog.text
    assert "private" not in kept
    assert "secret" not in kept


def refused(status, code=None, **headers):
    return httpx.Response(status, json={"errors": [{"code": code}]}, headers=headers)


NO_REQUEST_LEFT = GROQ_HEADERS | {"x-ratelimit-remaining-requests": "0", "retry-after": "864"}


@pytest.mark.parametrize(
    ("key", "responses", "status", "words"),
    [
        ("qwen", [httpx.Response(429, headers=NO_REQUEST_LEFT)], 429, "100 requests .* used up"),
        ("qwen", [httpx.Response(429, headers={"retry-after": "60"})], 429, "wait 60 seconds"),
        ("gemma", [refused(429, 3036)] * 3, 429, "free neurons are used up"),
        ("gemma", [refused(429, 3040)] * 3, 429, "no free place"),
        ("qwen", [refused(401)], 502, "GROQ_API_KEY"),
        ("gemma", [refused(403)], 502, "CLOUDFLARE_API_TOKEN"),
        ("gemma", [refused(400, 5006)], 502, "400, code 5006"),
        ("gpt-oss", [refused(404)], 502, "does not offer"),
        ("qwen", [httpx.ReadTimeout("slow")] * 3, 502, "too long, after 3 tries"),
        ("qwen", [httpx.Response(503)] * 3, 502, "server error 503"),
    ],
)
def test_a_failure_says_what_to_do_and_is_counted(page, gemma_on, key, responses, status, words):
    answer = page.ask(key, *responses)
    [item] = page.report(key)["questions"]

    assert answer.status_code == status
    assert re.search(words, answer.json()["detail"])
    assert (item["result"], item["failed_requests"]) == ("failed", len(responses))
    # It must not lower the average cost of a question.
    assert page.report(key)["total"]["measured"] == 0


def test_a_missing_key_is_named_and_nothing_is_sent(page):
    page.settings = Settings(_env_file=None, groq_api_key=None, cloudflare_api_token=None,
                             cloudflare_account_id=None)  # fmt: skip

    assert "GROQ_API_KEY" in page.ask("qwen").json()["detail"]
    assert page.report("gemma")["missing_keys"] == ["CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN"]
    assert page.sent == []


def test_a_failed_search_does_not_use_the_model(page):
    page.embedder = FakeEmbedder(LLMRejected(401))

    answer = page.ask("qwen")

    assert answer.status_code == 502
    assert "the model was not asked" in answer.json()["detail"]
    assert page.report("qwen")["total"]["questions"] == 0


def test_an_unknown_model_and_another_site_are_refused(page):
    assert page.client.get("/api/models/other").status_code == 404
    answer = page.client.post("/api/models/qwen/answers", json={"question": QUESTION},
                              headers={"Origin": "https://evil.example"})  # fmt: skip
    assert answer.status_code == 403


@pytest.mark.parametrize(
    ("text", "seconds"), [("2m59.56s", 179.56), ("120ms", 0.12), ("1h2m3s", 3723), ("7.66s", 7.66)]
)
def test_reads_groq_durations(text, seconds):
    assert _read_duration(text) == timedelta(seconds=seconds)


@pytest.mark.parametrize("text", ["", "soon", "5", "5s later"])
def test_an_unknown_duration_is_not_guessed(text):
    assert _read_duration(text) is None


def test_a_model_that_was_not_chosen_keeps_its_page_but_takes_no_question(page):
    old = Entry(model="gemma", asked_at=datetime.now(UTC), result="answered", requests=1,
                failed_requests=0, input_tokens=10, output_tokens=5, cached_tokens=0, seconds=1)  # fmt: skip
    save_entry(old, page.file)

    answer = page.ask("gemma")
    report = page.report("gemma")

    assert answer.status_code == 409
    assert page.sent == []
    assert report["total"]["questions"] == 1
    assert report["model"]["choice"] == "not chosen"
    assert [model["first_test"]["points"] for model in report["compared"]] == [46, 46, 43]


def test_the_sidebar_shows_the_same_choices():
    script = (ROOT / "dashboard" / "assets" / "common.js").read_text("utf-8")
    states = {"chosen": "Chosen", "not chosen": "Off", "kept": ""}
    for model in MODELS.values():
        assert f'["{model.key}", "{model.name}", "{states[model.choice]}"]' in script
        assert model.active == (model.choice != "not chosen")
