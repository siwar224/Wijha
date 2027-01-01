import json
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from dashboard import exam as exams
from dashboard.answer import PROMPT_FILE
from dashboard.server import app
from evals.run_ground_truth import sha256

START = datetime(2027, 1, 1, 15, tzinfo=UTC)
FULL = {"faithful": 2, "correct": 2, "complete": 1, "dont_know": 2, "language": 1}


def question(id, language, kind):
    return {
        "id": id, "question": f"question {id}", "language": language, "kind": kind,
        "answerable_from_originals": "yes", "answerable_from_chunks": "yes",
        "expected_answer": "90", "required_facts": [], "relevant_chunks": [],
        "multiple_chunks_necessary": False, "annotator_note": "",
    }  # fmt: skip


@pytest.fixture
def show(tmp_path):
    """Save an exam of two questions, then read it as the Evaluation page does."""
    files = exams.ExamFiles(
        exam=tmp_path / "exam.json", points=tmp_path / "points.json",
        truth=tmp_path / "truth.json", index=tmp_path / "index.json",
    )  # fmt: skip
    questions = [question("GT-01", "en", "simple"), question("GT-43", "fr", "unanswerable")]
    collection = {"chunks": 1, "index_sha256": "x"}
    files.truth.write_text(json.dumps({"collection": collection, "questions": questions}), "utf-8")
    files.index.write_text("{}", "utf-8")
    answer = {"status": "answered", "text": "90 €", "quotes": [], "sources": [], "context": [],
              "requests": 1, "input_tokens": 1, "output_tokens": 1, "cost": 0, "seconds": 1}  # fmt: skip

    def show(ids=("GT-01", "GT-43"), points=None, scored_exam=START):
        made = exams.Exam(
            model="gpt-oss", started_at=START, prompt_sha256=sha256(PROMPT_FILE),
            truth_sha256=sha256(files.truth), index_sha256=sha256(files.index),
            answers=[exams.ExamAnswer(id=id, **answer) for id in ids],
        )  # fmt: skip
        exams.save_exam(made, files.exam)
        if points:
            scored = exams.PointsFile(scored_by="Claude", scored_on=START, reviewed_by=None,
                                      exam_started_at=scored_exam, points=points)  # fmt: skip
            files.points.write_text(scored.model_dump_json(), "utf-8")
        return TestClient(app).get("/api/answer-exam").json()

    app.dependency_overrides = {exams.get_exam_files: lambda: files}
    show.files = files
    yield show
    app.dependency_overrides = {}


def test_without_an_exam_the_page_still_works(show):
    assert TestClient(app).get("/api/answer-exam").json() is None


def test_there_is_no_score_before_every_answer_has_its_points(show):
    assert show()["score"] is None
    assert show(points={"GT-01": FULL})["score"] is None
    assert show(ids=["GT-01"], points={"GT-01": FULL, "GT-43": FULL})["score"] is None


def test_the_points_of_another_exam_are_not_used(show):
    other = datetime(2026, 12, 1, tzinfo=UTC)
    assert show(points={"GT-01": FULL, "GT-43": FULL}, scored_exam=other)["score"] is None


def test_the_points_add_up_by_language_and_kind(show):
    bad = {"faithful": 0, "correct": 1, "complete": 0, "dont_know": 0, "language": 1,
           "reason": "Invented", "cause": "model"}  # fmt: skip
    report = show(points={"GT-01": FULL, "GT-43": bad})

    assert report["score"] == {"questions": 2, "points": 10, "maximum": 16, "correct": 1,
                               "faithful": 1, "complete": 1, "dont_know": 1, "language": 2}  # fmt: skip
    assert report["languages"]["fr"]["points"] == 2
    assert report["kinds"]["simple"]["points"] == 8
    assert report["reviewed_by"] is None
    assert report["changed"] == []


def test_a_change_after_the_exam_is_shown(show):
    show()
    show.files.index.write_text('{"new": 1}', "utf-8")
    assert TestClient(app).get("/api/answer-exam").json()["changed"] == ["the index"]


def test_only_the_points_of_the_scale_are_accepted():
    with pytest.raises(ValidationError):
        exams.Points(**FULL | {"faithful": 1})


@pytest.mark.parametrize(
    ("tokens", "requests", "expected"),
    [(38_000, 12, True), (37_999, 50, False), (90_000, 11, False), (None, None, True)],
)
def test_the_exam_keeps_a_part_of_the_limit_free(tokens, requests, expected):
    assert exams.has_room(tokens, requests) is expected
