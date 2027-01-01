import json
import logging

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.llm.base import LLMRateLimited, LLMRejected, LLMReply, LLMTimeout
from app.main import app
from app.trips.api import get_client

COMPLETE = {
    "destination": "Rome",
    "departure_city": "Tunis",
    "travel_month": "2027-04",
    "nights": 7,
    "adults": 2,
    "budget_amount": 3000,
    "budget_currency": "EUR",
    "language": "fr",
}


@pytest.fixture
def post(monkeypatch):
    """Send customer messages to the app, with a model that gives a fixed result."""
    monkeypatch.setattr("app.llm.retries.RETRY_DELAYS", (0, 0))

    def send(result, *texts):
        class FakeClient:
            def complete(self, system, user, output):
                if isinstance(result, Exception):
                    raise result
                return LLMReply(json.dumps(result), 0, 0, 0)

        app.dependency_overrides[get_client] = FakeClient
        messages = [{"role": "customer", "text": text} for text in texts]
        return TestClient(app).post("/trip-requests", json={"messages": messages})

    yield send
    app.dependency_overrides.clear()


def test_complete_brief(post):
    answer = post(COMPLETE, "Bonjour").json()

    assert answer["status"] == "complete"
    assert answer["missing"] == []
    assert answer["question"] is None
    assert answer["brief"]["destination"] == "Rome"


def test_asks_for_what_is_missing_in_the_customer_language(post):
    answer = post({**COMPLETE, "adults": None}, "Bonjour").json()

    assert answer["status"] == "needs_info"
    assert answer["missing"] == ["adults"]
    assert answer["question"] == "Combien d'adultes participent au voyage ?"


@pytest.mark.parametrize("texts", [[], [""], ["   "], ["a" * 2001]])
def test_refuses_empty_and_long_messages(post, texts):
    assert post(COMPLETE, *texts).status_code == 422


def test_accepts_exactly_2000_characters(post):
    assert post(COMPLETE, "a" * 2000).status_code == 200


@pytest.mark.parametrize(
    ("failure", "status"),
    [
        (LLMTimeout(), 504),
        (LLMRateLimited(3600), 503),
        (LLMRejected(401), 502),
        ({"language": "en", "adults": 0}, 502),
    ],
)
def test_failures_become_clear_errors_without_logging_the_text(
    post, caplog, failure, status
):
    with caplog.at_level(logging.DEBUG):
        response = post(failure, "my private words")

    assert response.status_code == status
    assert response.json()["detail"]
    assert "Trip request failed" in caplog.text
    assert "my private words" not in caplog.text


def test_rate_limit_tells_the_page_how_long_to_wait(post):
    assert post(LLMRateLimited(3600), "hello").headers["retry-after"] == "3600"


def test_missing_key_is_explained(monkeypatch):
    monkeypatch.setattr("app.trips.api.Settings", lambda: Settings(_env_file=None))
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    get_client.cache_clear()

    messages = [{"role": "customer", "text": "hello"}]
    response = TestClient(app).post("/trip-requests", json={"messages": messages})

    assert response.status_code == 500
    assert "GROQ_API_KEY" in response.json()["detail"]


@pytest.mark.parametrize("address", ["/", "/static/index.html"])
def test_serves_the_test_page(address):
    response = TestClient(app).get(address)

    assert response.status_code == 200
    assert "Wijha" in response.text
