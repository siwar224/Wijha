"""Ask one model the 50 checked questions of ground_truth/, once, and read the points.

    python -m dashboard.exam gpt-oss

Each answer is saved at once. If a limit stops the run, the same command continues where
it stopped and never asks a question twice. The answers go through the same code as the
model pages, so the counters include them.

The points are not given by this program: someone compares each answer with the expected
one and writes POINTS. Both files are in index/, which Git ignores, because the answers
quote other people's documents.
"""

import argparse
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from app.config import Settings
from app.rag.embeddings import CloudflareEmbedder
from dashboard.answer import PROMPT_FILE
from dashboard.api import FOLDERS, SearchRequest, check_origin
from dashboard.generation import USAGE, create_answer, show_model
from dashboard.models import MODELS
from dashboard.visa import find_with_words
from evals.run_ground_truth import TRUTH_FILE, Truth, TruthQuestion, load_truth, sha256
from scripts.build_index import INDEX

EXAM = INDEX.with_name("answer_exam.json")
POINTS = INDEX.with_name("answer_exam_points.json")
# One question is about 4,500 tokens, and Groq gives 8,000 per minute.
SECONDS_BETWEEN = 35
# What stays free today for siwar's own tests.
RESERVED_TOKENS = 25_000
RESERVED_REQUESTS = 10
# The most one question can use: two requests, if the first answer fails the checks.
MOST_TOKENS = 13_000
MOST_REQUESTS = 2


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExamAnswer(StrictModel):
    id: str
    status: Literal["answered", "incomplete", "not_found", "unverified"]
    text: str
    quotes: list[str]
    # Chunk IDs, as in ground_truth/: "<file name>#<number>".
    sources: list[str]
    context: list[str]
    # 2 when the first answer did not pass the checks.
    requests: int
    input_tokens: int
    output_tokens: int
    cost: float
    seconds: float


class Exam(StrictModel):
    model: str
    started_at: datetime
    # What must stay the same during the whole exam.
    prompt_sha256: str
    truth_sha256: str
    index_sha256: str
    answers: list[ExamAnswer]


class Points(StrictModel):
    """At most 8 points for one answer."""

    # 0: it says something that the texts do not say.
    faithful: Literal[0, 2]
    correct: Literal[0, 1, 2]
    complete: Literal[0, 1]
    # "I don't know" when the documents have no answer, and only then.
    dont_know: Literal[0, 2]
    language: Literal[0, 1]
    # Why points were lost, and where the problem is ("rule": a rule of the prompt or of
    # the checks forbids the expected answer). None for 8 points.
    reason: str | None = None
    cause: Literal["search", "model", "document", "rule"] | None = None

    @property
    def total(self) -> int:
        return self.faithful + self.correct + self.complete + self.dont_know + self.language


class PointsFile(StrictModel):
    scored_by: str
    scored_on: datetime
    # None until siwar has checked the points.
    reviewed_by: str | None
    # The exam these points belong to.
    exam_started_at: datetime
    # Question ID -> points.
    points: dict[str, Points]


def load_exam(file: Path) -> Exam | None:
    return Exam.model_validate_json(file.read_text("utf-8")) if file.is_file() else None


def load_points(file: Path, exam: Exam) -> PointsFile | None:
    """None if nobody gave points yet, or if they belong to another exam."""
    if not file.is_file():
        return None
    points = PointsFile.model_validate_json(file.read_text("utf-8"))
    return points if points.exam_started_at == exam.started_at else None


def save_exam(exam: Exam, file: Path) -> None:
    new_file = file.with_name(file.name + ".new")
    new_file.write_text(exam.model_dump_json(indent=1), encoding="utf-8")
    new_file.replace(file)


# ---------- Totals ----------


class Score(BaseModel):
    questions: int
    points: int
    maximum: int
    # How many answers got everything for each measure.
    correct: int
    faithful: int
    complete: int
    dont_know: int
    language: int


def add_up(points: list[Points]) -> Score:
    return Score(
        questions=len(points),
        points=sum(item.total for item in points),
        maximum=8 * len(points),
        correct=sum(item.correct == 2 for item in points),
        faithful=sum(item.faithful == 2 for item in points),
        complete=sum(item.complete == 1 for item in points),
        dont_know=sum(item.dont_know == 2 for item in points),
        language=sum(item.language == 1 for item in points),
    )


def group(questions: list[TruthQuestion], points: dict[str, Points], field: str) -> dict[str, Score]:
    """The score of each language, or of each kind of question."""
    groups: dict[str, list[Points]] = {}
    for question in questions:
        groups.setdefault(getattr(question, field), []).append(points[question.id])
    return {name: add_up(items) for name, items in sorted(groups.items())}


# ---------- The Evaluation page ----------

router = APIRouter(prefix="/api", dependencies=[Depends(check_origin)])


class ExamFiles(BaseModel):
    exam: Path = EXAM
    points: Path = POINTS
    truth: Path = TRUTH_FILE
    index: Path = INDEX


def get_exam_files() -> ExamFiles:
    return ExamFiles()


class AnswerView(ExamAnswer):
    question: str
    language: str
    kind: str
    expected_answer: str
    points: Points | None


class ExamReport(BaseModel):
    name: str
    started_at: datetime
    questions: int
    answers: list[AnswerView]
    # What is no longer the same as during the exam.
    changed: list[str]
    # None until every answer has its points.
    score: Score | None
    languages: dict[str, Score]
    kinds: dict[str, Score]
    scored_by: str | None
    scored_on: datetime | None
    reviewed_by: str | None


@router.get("/answer-exam")
def show_exam(files: Annotated[ExamFiles, Depends(get_exam_files)]) -> ExamReport | None:
    """None if there is no exam on this computer."""
    exam = load_exam(files.exam)
    if exam is None or not files.truth.is_file():
        return None
    questions = load_truth(files.truth).questions
    saved = load_points(files.points, exam)
    points = saved.points if saved else {}
    answers = {answer.id: answer for answer in exam.answers}
    scored = all(question.id in answers and question.id in points for question in questions)
    now = {
        "the prompt": (exam.prompt_sha256, PROMPT_FILE),
        "the questions or expected answers": (exam.truth_sha256, files.truth),
        "the index": (exam.index_sha256, files.index),
    }
    return ExamReport(
        name=MODELS[exam.model].name,
        started_at=exam.started_at,
        questions=len(questions),
        answers=[
            AnswerView(
                **answers[question.id].model_dump(),
                question=question.question,
                language=question.language,
                kind=question.kind,
                expected_answer=question.expected_answer,
                points=points.get(question.id),
            )
            for question in questions
            if question.id in answers
        ],
        changed=[
            name for name, (before, file) in now.items()
            if not file.is_file() or sha256(file) != before
        ],
        score=add_up([points[question.id] for question in questions]) if scored else None,
        languages=group(questions, points, "language") if scored else {},
        kinds=group(questions, points, "kind") if scored else {},
        scored_by=saved.scored_by if saved else None,
        scored_on=saved.scored_on if saved else None,
        reviewed_by=saved.reviewed_by if saved else None,
    )


# ---------- The run ----------


def start_exam(key: str) -> Exam:
    return Exam(
        model=key,
        started_at=datetime.now(UTC),
        prompt_sha256=sha256(PROMPT_FILE),
        truth_sha256=sha256(TRUTH_FILE),
        index_sha256=sha256(INDEX),
        answers=[],
    )


def has_room(tokens_left: int | None, requests_left: int | None) -> bool:
    """False if one more question could use what is kept for siwar. None: no such limit."""
    return (tokens_left is None or tokens_left - MOST_TOKENS >= RESERVED_TOKENS) and (
        requests_left is None or requests_left - MOST_REQUESTS >= RESERVED_REQUESTS
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Ask a model the 50 checked questions, once.")
    parser.add_argument("model", choices=[key for key, model in MODELS.items() if model.active])
    key = parser.parse_args().model

    fresh = start_exam(key)
    exam = load_exam(EXAM) or fresh
    same = {"model", "prompt_sha256", "truth_sha256", "index_sha256"}
    if exam.model_dump(include=same) != fresh.model_dump(include=same):
        print(f"{EXAM} is an exam with another model, prompt, index or questions. Move it first.")
        return 1

    questions: Truth = load_truth()
    done = {answer.id for answer in exam.answers}
    waiting = [question for question in questions.questions if question.id not in done]
    embedder = CloudflareEmbedder(Settings())
    for place, question in enumerate(waiting):
        if place:
            time.sleep(SECONDS_BETWEEN)
        # Read again each time: siwar can use the model page during the exam.
        report = show_model(MODELS[key], Settings(), USAGE)
        day = report.requests_per_day
        if not has_room(report.tokens_left_today, day.remaining if day else None):
            print(
                f"Paused before {question.id}, to keep a part of today's limit free: "
                f"{report.tokens_left_today} tokens and {day.remaining if day else '?'} requests "
                "left. Run the same command tomorrow to continue."
            )
            return 0
        try:
            written = create_answer(
                SearchRequest(question=question.question),
                MODELS[key], Settings(), USAGE, FOLDERS, embedder, None,
                # The words, as in the search evaluation, and no extra request to Groq.
                find_with_words,
            )  # fmt: skip
        except HTTPException as error:
            # Not an answer of the model: nothing is saved, so it is asked again next time.
            print(f"Stopped at {question.id}: {error.detail} Run the same command to continue.")
            return 1
        answer, usage = written.answer, written.usage
        exam.answers.append(
            ExamAnswer(
                id=question.id,
                status=answer.status,
                text=answer.text,
                quotes=[quote for source in answer.sources for quote in source.quotes],
                sources=[f"{s.chunk.source}#{s.chunk.number}" for s in answer.sources],
                context=[f"{f.chunk.source}#{f.chunk.number}" for f in written.context],
                requests=usage.requests,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cost=usage.cost,
                seconds=usage.seconds,
            )
        )
        save_exam(exam, EXAM)
        # The IDs only: the questions and answers are not printed.
        print(f"{question.id}: {answer.status}, {len(exam.answers)} of {len(questions.questions)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
