"""Show the last run on the 50 questions of ground_truth/. Running it is done by hand:

    python -m evals.run_ground_truth

These questions are the final check. Running them after every small change would slowly
fit the search to them.
"""

from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from dashboard.api import IndexFound
from evals.run_ground_truth import (
    RUN_FILE,
    TRUTH_FILE,
    Checked,
    Summary,
    TruthRun,
    check,
    load_truth,
    sha256,
    summarize,
)
from evals.run_search import fingerprint

router = APIRouter(prefix="/api")


class TruthFiles(BaseModel):
    truth: Path
    run: Path


def get_truth_files() -> TruthFiles:
    return TruthFiles(truth=TRUTH_FILE, run=RUN_FILE)


class FoundChunk(BaseModel):
    id: str
    score: float
    right: bool
    # None if the chunks changed after the run.
    text: str | None


class TruthView(BaseModel):
    id: str
    question: str
    language: str
    verdict: str
    position: int | None
    expected_answer: str
    note: str
    facts: int
    # What the first 3 chunks do not say.
    missing: list[str]
    right: list[str]
    top: list[FoundChunk]


class TruthReport(BaseModel):
    ran_at: datetime
    model: str
    # The chunks changed after this run.
    outdated: bool
    # The questions or the labels changed after this run.
    edited: bool
    summary: Summary
    questions: list[TruthView]


@router.get("/ground-truth")
def show_ground_truth(
    files: Annotated[TruthFiles, Depends(get_truth_files)], index: IndexFound
) -> TruthReport | None:
    """None if there is no ground truth on this computer, or no run yet."""
    if not files.truth.is_file() or not files.run.is_file():
        return None
    run = TruthRun.model_validate_json(files.run.read_text(encoding="utf-8"))
    checked = check(load_truth(files.truth), run)
    outdated = index is None or fingerprint(index) != run.chunks_fingerprint
    texts = {
        f"{entry.chunk.source}#{entry.chunk.number}": entry.chunk.text
        for entry in (index.entries if index and not outdated else [])
    }
    return TruthReport(
        ran_at=run.ran_at,
        model=run.model,
        outdated=outdated,
        edited=sha256(files.truth) != run.truth_sha256,
        summary=summarize(checked),
        questions=[_view(item, texts) for item in checked],
    )


def _view(item: Checked, texts: dict[str, str]) -> TruthView:
    question = item.question
    return TruthView(
        id=question.id,
        question=question.question,
        language=question.language,
        verdict=item.verdict,
        position=item.position,
        expected_answer=question.expected_answer,
        note=question.annotator_note,
        facts=len(question.required_facts),
        missing=[fact.says for fact in item.missing],
        right=question.right,
        top=[
            FoundChunk(id=id, score=score, right=id in question.right, text=texts.get(id))
            for id, score in item.top
        ],
    )
