"""The LLM that finds the visa of a question, with a fake Groq."""

import json
import logging

import httpx
import pytest

from app.config import Settings
from dashboard.visa import find_with_model, find_with_words, to_visas
from experiments.visa_llm import load_practice

SETTINGS = Settings(_env_file=None, groq_api_key="test")


def ask(question, content='{"visa": "study"}', status=200, error=None):
    def answer(request):
        sent.append(json.loads(request.content))
        if error:
            raise error
        usage = {"prompt_tokens": 170, "completion_tokens": 8}
        return httpx.Response(
            status, json={"choices": [{"message": {"content": content}}], "usage": usage}
        )

    sent = []
    return find_with_model(question, SETTINGS, httpx.MockTransport(answer)), sent


@pytest.mark.parametrize(
    ("answer", "visas"),
    [
        ("study", ["study"]),
        ("tourist", ["tourist"]),
        ("both", ["study", "tourist"]),
        ("unclear", ["tourist"]),
    ],
)
def test_the_model_decides(answer, visas):
    step, [request] = ask("I start a nursing degree in Genoa", json.dumps({"visa": answer}))

    assert (step.answer, step.visas, step.decided_by) == (answer, visas, "model")
    assert (step.input_tokens, step.output_tokens, step.failure) == (170, 8, None)
    assert request["messages"][1]["content"] == "I start a nursing degree in Genoa"


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        ({"status": 429}, "limit"),
        ({"status": 500}, "cannot be reached"),
        ({"status": 401}, "refused the request (401)"),
        ({"error": httpx.ReadTimeout("slow")}, "more than 5 seconds"),
        ({"content": "study"}, "cannot be used"),
        ({"content": '{"visa": "business"}'}, "cannot be used"),
    ],
)
def test_the_words_decide_when_the_call_fails(failure, reason, caplog):
    with caplog.at_level(logging.DEBUG):
        step, requests = ask("My private papers for a student visa", **failure)

    assert (step.answer, step.visas, step.decided_by) == ("study", ["study"], "words")
    assert reason in step.failure
    # Somebody is waiting: no second try.
    assert len(requests) == 1
    assert "private" not in caplog.text + step.failure


def test_without_a_key_the_words_decide():
    step = find_with_model("How many photos?", Settings(_env_file=None, groq_api_key=None))

    assert (step.answer, step.visas, step.decided_by) == ("unclear", ["tourist"], "words")
    assert "GROQ_API_KEY" in step.failure


def test_the_words_can_find_both_visas():
    assert find_with_words("Student or tourist visa?").answer == "both"


@pytest.mark.parametrize("name", ["visa_practice", "visa_practice_both"])
def test_the_practice_questions_have_known_labels(name):
    items = load_practice(name)

    assert len({item["question"] for item in items}) == len(items)
    assert all(set(to_visas(item["visa"])) <= {"tourist", "study"} for item in items)
