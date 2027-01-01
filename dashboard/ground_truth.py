"""Run the 50 questions of ground_truth/ and show the last run beside the one before."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.llm.base import LLMError
from app.rag.embeddings import CloudflareEmbedder
from app.rag.store import IndexNotReady
from dashboard.api import FoldersNeeded, IndexFound, check_origin, get_embedder
from evals.run_ground_truth import (
    FILES,
    Checked,
    Comparison,
    Summary,
    TruthFiles,
    TruthRun,
    check,
    compare,
    load_truth,
    run,
    save,
    sha256,
    summarize,
)
from evals.run_search import LabelsOutdated, fingerprint
from scripts.try_embeddings import explain

router = APIRouter(prefix="/api", dependencies=[Depends(check_origin)])


def get_truth_files() -> TruthFiles:
    return FILES


FilesNeeded = Annotated[TruthFiles, Depends(get_truth_files)]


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
    # What the chunks given back do not say.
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
    # None before the chunks or the search change for the first time.
    history: Comparison | None
    questions: list[TruthView]


@router.get("/ground-truth")
def show_ground_truth(files: FilesNeeded, index: IndexFound) -> TruthReport | None:
    """None if there is no run on this computer yet."""
    if not files.used.is_file() or not files.run.is_file():
        return None
    last = TruthRun.model_validate_json(files.run.read_text(encoding="utf-8"))
    checked = check(load_truth(files.used), last)
    outdated = index is None or fingerprint(index) != last.chunks_fingerprint
    texts = {
        f"{entry.chunk.source}#{entry.chunk.number}": entry.chunk.text
        for entry in (index.entries if index and not outdated else [])
    }
    return TruthReport(
        ran_at=last.ran_at,
        model=last.model,
        outdated=outdated,
        edited=not files.truth.is_file() or sha256(files.truth) != last.truth_sha256,
        summary=summarize(checked),
        history=compare(files),
        questions=[_view(item, texts) for item in checked],
    )


@router.post("/ground-truth/runs", status_code=204)
def run_ground_truth(
    embedder: Annotated[CloudflareEmbedder, Depends(get_embedder)],
    folders: FoldersNeeded,
    files: FilesNeeded,
) -> None:
    if not files.truth.is_file():
        raise HTTPException(404, "The questions are missing: ground_truth/ground_truth.json.")
    try:
        save(run(embedder, files.truth, folders.index), files)
    except LabelsOutdated as error:
        raise HTTPException(409, str(error)) from None
    except IndexNotReady as error:
        raise HTTPException(503, str(error)) from None
    except LLMError as error:
        raise HTTPException(502, f"Cloudflare: {explain(error)}") from None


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
