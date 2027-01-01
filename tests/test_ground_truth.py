"""The questions here are invented: ground_truth/ is not in Git. Nothing goes to Cloudflare."""

import json

import pytest

from app.rag.embeddings import MODEL
from app.rag.schemas import Chunk
from app.rag.store import save_index
from evals.run_ground_truth import (
    TruthFiles,
    build_report,
    check,
    compare,
    load_truth,
    run,
    save,
    sha256,
    summarize,
)
from evals.run_search import LabelsOutdated


class FakeEmbedder:
    def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]


def question(id, right=(), helpful=(), facts=None, **changes):
    chunks = [("answers", n) for n in right] + [("helpful", n) for n in helpful]
    values = {
        "id": id,
        "question": f"secret {id}?",
        "language": "en",
        "kind": "simple",
        "answerable_from_originals": "yes",
        "answerable_from_chunks": "yes",
        "expected_answer": "90",
        "required_facts": [
            {"says": "a fact", "any_of_chunk_ids": [f"visa.pdf#{n}" for n in numbers]}
            for numbers in (facts or [right])
        ],
        "relevant_chunks": [{"chunk_id": f"visa.pdf#{n}", "role": role} for role, n in chunks],
        "multiple_chunks_necessary": False,
        "annotator_note": "",
    }
    return values | changes


@pytest.fixture
def files(tmp_path):
    """Five chunks. Every question finds them in the order 1, 2, 3, 4, 5."""

    def make(*questions):
        chunks = [
            Chunk(source="visa.pdf", number=n, title="", text=f"text {n}", language="en")
            for n in range(1, 6)
        ]
        index, truth = tmp_path / "index.json", tmp_path / "truth.json"
        save_index(chunks, [[1.0, n / 10] for n in range(1, 6)], MODEL, index)
        content = {"collection": {"chunks": 5, "index_sha256": sha256(index)}, "questions": questions}
        truth.write_text(json.dumps(content), encoding="utf-8")
        return truth, index

    return make


def checked(files, *questions):
    truth, index = files(*questions)
    done = run(FakeEmbedder(), truth, index)
    return check(load_truth(truth), done), done


def test_a_helpful_chunk_is_not_a_hit(files):
    [item], _ = checked(files, question("a", right=[3], helpful=[1]))

    assert (item.position, item.verdict) == (3, "in_top")


def test_every_fact_must_be_in_the_first_three(files):
    items, _ = checked(
        files,
        question("a", right=[1, 3], facts=[[1], [3]], multiple_chunks_necessary=True),
        question("b", right=[1, 4], facts=[[1], [4]]),
        question("c", right=[5]),
    )
    summary = summarize(items)

    assert [len(item.missing_in(3)) for item in items] == [0, 1, 1]
    assert [len(item.missing) for item in items] == [0, 0, 0]
    assert summary.every_question.complete_5 == 3
    assert (summary.every_question.complete, summary.every_question.questions) == (1, 3)
    assert (summary.several_facts.complete, summary.several_facts.questions) == (1, 2)
    assert (summary.several_chunks.complete, summary.several_chunks.questions) == (1, 1)
    assert (summary.all.hit_1, summary.all.hit_3, summary.all.hit_5) == (2, 2, 3)


def test_questions_without_a_chunk_are_not_in_the_score(files):
    items, _ = checked(
        files,
        question("a", right=[1]),
        question("b", answerable_from_chunks="no"),
        question("c", answerable_from_chunks="no", answerable_from_originals="no", facts=[]),
    )

    assert [item.verdict for item in items] == ["first", "not_in_chunks", "no_answer"]
    assert summarize(items).all.questions == 1


def test_another_index_stops_the_run(files):
    truth, index = files(question("a", right=[1]))
    index.write_text(index.read_text("utf-8") + " ", "utf-8")

    with pytest.raises(LabelsOutdated):
        run(FakeEmbedder(), truth, index)


def test_running_twice_keeps_the_run_before_the_change(files, tmp_path):
    truth, index = files(
        question("a", right=[1]), question("b", right=[2]), question("c", answerable_from_chunks="no")
    )
    saved = TruthFiles.in_folder(truth, tmp_path)
    old = run(FakeEmbedder(), truth, index).model_copy(update={"chunks_fingerprint": "old"})
    save(old, saved)
    assert compare(saved) is None

    # After the change, b is found first and c has an answer.
    files(question("a", right=[1]), question("b", right=[1]), question("c", right=[1]))
    for _ in range(2):
        save(run(FakeEmbedder(), truth, index), saved)
    comparison = compare(saved)

    assert [view.all.hit_1 for view in comparison.runs] == [1, 2]
    assert [view.all.questions for view in comparison.runs] == [2, 2]
    assert [(c.id, c.before, c.after) for c in comparison.changes] == [("b", 2, 1)]


def test_another_order_of_the_results_is_a_new_version(files, tmp_path):
    truth, index = files(question("a", right=[1]))
    saved = TruthFiles.in_folder(truth, tmp_path)
    done = run(FakeEmbedder(), truth, index)
    other = done.model_copy(update={"found": {"a": done.found["a"][::-1]}})
    save(other, saved)
    save(done, saved)

    assert [(c.before, c.after) for c in compare(saved).changes] == [(5, 1)]


def test_the_report_has_no_text_of_the_questions(files):
    items, done = checked(files, question("a", right=[2]))

    report = build_report(items, summarize(items), done)

    assert "| a | en | 2 | 1 of 1 |" in report
    assert "secret" not in report
