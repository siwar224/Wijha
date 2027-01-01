"""Checks the labels and the counting. Nothing is sent to Cloudflare."""

import pytest

from app.rag.embeddings import MODEL
from app.rag.schemas import Chunk
from app.rag.store import Entry, Index
from evals.run_search import (
    Label,
    Labels,
    LabelsOutdated,
    Question,
    Result,
    build_report,
    evaluate,
    fingerprint,
    likely_range,
    load_labels,
    load_questions,
    measure,
    without_searching,
)


class FakeEmbedder:
    def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]


def entry(number, vector):
    chunk = Chunk(source="visa.pdf", number=number, title="", text=f"text {number}", language="en")
    return Entry(chunk=chunk, vector=vector)


INDEX = Index(model=MODEL, entries=[entry(1, [0.0, 1.0]), entry(2, [1.0, 0.1])])
QUESTION = Question(id="q1", language="en", topic="visa", question="What is the price?")


def labels(**changes):
    values = {
        "labelled_by": "test",
        "rule": "test",
        "chunks_fingerprint": fingerprint(INDEX),
        "documents": {"visa": "visa.pdf"},
        "labels": [Label(id="q1", right=["visa 1"])],
    }
    return Labels(**(values | changes))


def result(right, *found, **label):
    pairs = [(name, 0.9 - n / 10) for n, name in enumerate(found)]
    return Result(QUESTION, Label(id="q1", right=right, **label), pairs)


def test_every_question_has_one_label_and_known_chunks():
    questions, saved = load_questions(), load_labels()

    assert [label.id for label in saved.labels] == [question.id for question in questions]
    for label in saved.labels:
        for name in label.right + label.also_possible:
            assert name.split()[0] in saved.documents


def test_finds_the_position_of_the_right_chunk():
    [found] = evaluate([QUESTION], labels(), FakeEmbedder(), INDEX)

    assert [name for name, _ in found.found] == ["visa 2", "visa 1"]
    assert found.position == 2


def test_stops_when_the_chunks_have_changed():
    changed = Index(model=MODEL, entries=[entry(1, [0.0, 1.0])])

    with pytest.raises(LabelsOutdated):
        evaluate([QUESTION], labels(), FakeEmbedder(), changed)


def test_stops_when_a_question_has_no_label():
    with pytest.raises(LabelsOutdated):
        evaluate([QUESTION], labels(labels=[]), FakeEmbedder(), INDEX)


def test_counts_like_the_example_in_the_explanation():
    # First, first, third, and not in the top 3.
    *hits, mrr = measure([1, 1, 3, 7])

    assert hits == [2, 3, 3]
    assert mrr == pytest.approx(7 / 12)


def test_the_fourth_place_counts_for_hit_5_only():
    assert measure([4, None]) == (0, 0, 1, 0.0)


def test_one_of_two_right_chunks_is_enough():
    assert result(["a", "b"], "c", "b", "a").position == 2


def test_few_questions_give_a_wide_range():
    low, high = likely_range(8, 10)

    assert low == pytest.approx(0.490, abs=0.001)
    assert high == pytest.approx(0.943, abs=0.001)


def test_the_same_chunks_for_everybody_is_the_score_to_beat():
    results = [result([name], name) for name in ("a", "a", "a", "b", "c", "d")]

    assert without_searching(results) == (3, 5, 6)


def test_a_question_without_answer_is_not_in_the_score():
    report = build_report([result(["a"], "a"), result([], "a")], MODEL)

    assert "| All | 100% (1 of 1) | 100% (1 of 1) | 100% (1 of 1) | 1.00 |" in report
    assert "visa, but no answer" in report
