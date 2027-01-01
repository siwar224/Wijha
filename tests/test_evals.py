"""Checks the labels and the scoring. No model is called."""

import json
from datetime import date

import pytest

from app.llm.base import LLMRateLimited, LLMReply, LLMTimeout
from app.trips.extractor import _is_our_question
from app.trips.schemas import TripBrief
from evals.run import (
    SCORED_FIELDS,
    Example,
    PacedClient,
    SavedRun,
    build_report,
    compare,
    evaluate,
    load_examples,
)

EXAMPLES = load_examples()


class FakeClient:
    model = "fake"

    def __init__(self, *results):
        self.results = list(results)

    def complete(self, system, user, output):
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return LLMReply(text=result, input_tokens=3000, output_tokens=1000, seconds=2)


def example(as_written=None, **expected):
    return Example(
        id="en-99",
        type="test",
        today=date(2026, 12, 27),
        messages=[{"role": "customer", "text": "Rome"}],
        expected={"language": "en", **expected},
        as_written=as_written or {},
    )


def kinds(labelled, **got):
    brief = TripBrief(language="en", **got)
    return {m.field: m.kind for m in compare(labelled, brief, SCORED_FIELDS)}


def run(client, *examples):
    paced = PacedClient(client, sleep=lambda seconds: None)
    return evaluate(paced, list(examples), sleep=lambda seconds: None)


# The labels


def test_ids_are_unique():
    assert len({e.id for e in EXAMPLES}) == len(EXAMPLES)


@pytest.mark.parametrize("labelled", EXAMPLES, ids=lambda e: e.id)
def test_label_is_consistent(labelled):
    assert labelled.id.startswith(labelled.expected.language)
    # The app drops lines that are not its own questions.
    for message in labelled.messages:
        assert message.role == "customer" or _is_our_question(message.text)
    # A place listed in as_written must be a customer's word, and have a label.
    customer = " ".join(m.text for m in labelled.messages if m.role == "customer")
    for name, written in labelled.as_written.items():
        assert written in customer
        assert getattr(labelled.expected, name)


# The scoring


def test_a_perfect_model_gets_100_percent():
    answers = [e.expected.model_dump_json() for e in EXAMPLES]

    results, stopped = run(FakeClient(*answers), *EXAMPLES)

    assert stopped is None
    assert all(not r.mistakes and not r.extra_mistakes for r in results)
    assert "| Field accuracy | 100.0%" in build_report("fake", results, len(EXAMPLES))


def test_kinds_of_mistakes():
    labelled = example(destination="Rome", adults=2, children=0)

    assert kinds(labelled, destination="Paris", nights=7, children=0) == {
        "destination": "wrong value",
        "nights": "invented",
        "adults": "missed",
    }


def test_zero_children_is_not_the_same_as_not_said():
    assert kinds(example(), children=0) == {"children": "invented"}
    assert kinds(example(children=0)) == {"children": "missed"}


def test_capitals_and_accents_do_not_count():
    assert kinds(example(destination="Malaga"), destination="málaga ") == {}


def test_a_place_in_the_customers_language_has_its_own_group():
    labelled = example(as_written={"destination": "Lisbonne"}, destination="Lisbon")

    assert kinds(labelled, destination="Lisbonne") == {
        "destination": "right place, customer's spelling"
    }


def test_two_invalid_answers_count_as_ten_mistakes():
    results, stopped = run(FakeClient("not json", "not json"), example())

    assert stopped is None
    assert len(results[0].mistakes) == 10
    # The time and the tokens of both attempts are kept.
    assert results[0].seconds == 4


def test_a_failed_call_stops_the_run_and_is_shown():
    client = FakeClient('{"language": "en"}', LLMTimeout(), LLMTimeout(), LLMTimeout())

    results, stopped = run(client, example(), example())

    assert len(results) == 1
    assert "Incomplete run: 1 of 2" in build_report("fake", results, 2, stopped)


def test_a_rate_limit_says_how_long_to_wait():
    _, stopped = run(FakeClient(LLMRateLimited(3000)), example())

    assert "wait 50 min" in stopped


def test_resume_asks_only_for_the_missing_answers(tmp_path):
    path = tmp_path / "last_run.json"
    first, second = EXAMPLES[:2]
    good = [e.expected.model_dump_json() for e in (first, second)]
    stopping = PacedClient(FakeClient(good[0], LLMRateLimited(3600)))
    _, stopped = evaluate(stopping, [first, second], saved=SavedRun("fake", path))
    assert stopped

    # Only one answer is prepared: a second request would fail.
    client = PacedClient(FakeClient(good[1]))
    saved = SavedRun("fake", path, resume=True)
    results, stopped = evaluate(client, [first, second], saved=saved)

    assert stopped is None
    assert [r.mistakes for r in results] == [[], []]
    # The time and tokens of the first run still count.
    assert [r.seconds for r in results] == [2, 2]


def test_answers_are_not_reused_when_something_changed(tmp_path, monkeypatch):
    path = tmp_path / "last_run.json"
    labelled = EXAMPLES[0]
    SavedRun("fake", path).add(labelled, labelled.expected, [])

    assert SavedRun("fake", path, resume=True).find(labelled)
    assert not SavedRun("fake", path).find(labelled)
    assert not SavedRun("other model", path, resume=True).find(labelled)

    new_prompt = tmp_path / "prompt.txt"
    new_prompt.write_text("new rules", encoding="utf-8")
    monkeypatch.setattr("app.trips.extractor.PROMPT_FILE", new_prompt)
    assert not SavedRun("fake", path, resume=True).find(labelled)


def test_numbers_in_the_report():
    # 1 mistake in 10 fields; 9 fields should be empty and 1 of them is not.
    answer = json.dumps({"language": "en", "destination": "Rome", "nights": 7})

    results, _ = run(FakeClient(answer), example(destination="Rome"))
    report = build_report("fake", results, 1)

    assert "| Field accuracy | 90.0% (9 of 10)" in report
    assert "| Invented values | 11.1% (1 of 9)" in report
    assert "| en-99 | test | nights | empty | 7 |" in report


# The pace


def test_waits_according_to_the_tokens_used():
    waits = []
    client = PacedClient(
        FakeClient("a", "b"), 10, 8000, sleep=waits.append, clock=lambda: 100.0
    )

    client.complete("", "", TripBrief)
    client.complete("", "", TripBrief)

    # 4,000 tokens are half of the 8,000 allowed in one minute.
    assert waits == [0, 30]


def test_waits_out_a_short_rate_limit_but_not_a_long_one():
    waits = []
    client = PacedClient(
        FakeClient(LLMRateLimited(45), "ok", LLMRateLimited(3600)), sleep=waits.append
    )

    assert client.complete("", "", TripBrief).text == "ok"
    assert 45 in waits
    with pytest.raises(LLMRateLimited):
        client.complete("", "", TripBrief)
