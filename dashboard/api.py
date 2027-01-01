"""The endpoints of the dashboard. They read the real pipeline and never invent a value."""

import mimetypes
import re
from dataclasses import asdict
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.config import Settings
from app.llm.base import LLMError
from app.rag import chunking
from app.rag.embeddings import MODEL, VECTOR_SIZE, CloudflareEmbedder
from app.rag.language import find_language
from app.rag.loaders import LOADERS
from app.rag.schemas import Chunk, Text
from app.rag.search import RESULTS, SAME_CONTENT
from app.rag.store import Index, IndexNotReady, load_index
from app.rag.visas import DOCUMENT_VISAS, find_label_problem
from dashboard import documents as docs
from dashboard import evaluation as evals
from dashboard.documents import Folders, Status, UploadRefused
from dashboard.retrieval import SearchReport, explain_search
from dashboard.tokens import TokenCounter, get_token_counter
from dashboard.visa import VisaFinder, VisaStep, get_visa_finder
from evals.run_search import LABELS_FILE, Label, LabelsOutdated, Question, Result, load_labels, load_questions
from scripts.build_index import INDEX
from scripts.chunk_documents import CHUNKS
from scripts.parse_documents import DOCUMENTS, PARSED
from scripts.try_embeddings import explain

FOLDERS = Folders(documents=DOCUMENTS, parsed=PARSED, chunks=CHUNKS, index=INDEX)
# Next to the index, in a folder that Git ignores.
LAST_RUN = INDEX.with_name("search_run.json")
# One line of scores for each version of the chunks. It has no text, so Git can keep it.
HISTORY = LABELS_FILE.with_name("search_history.json")
# The first line of a chunk can end with a note: "Title (part 2 of 3)".
NOTE = re.compile(r"\((part) (\d+) of (\d+)\)$")
# The saved web pages are shown without their code, and cannot load anything.
ORIGINAL_POLICY = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:"


def check_origin(request: Request) -> None:
    """Refuse a request that another website would send through the browser."""
    origin = request.headers.get("origin")
    if origin and origin.split("://")[-1] != request.headers.get("host"):
        raise HTTPException(403, "This request comes from another site.")


router = APIRouter(prefix="/api", dependencies=[Depends(check_origin)])


def get_folders() -> Folders:
    return FOLDERS


def get_run_file() -> Path:
    return LAST_RUN


def get_history_file() -> Path:
    return HISTORY


@lru_cache
def get_embedder() -> CloudflareEmbedder:
    try:
        return CloudflareEmbedder(Settings())
    except ValueError as error:
        raise HTTPException(503, str(error)) from None


FoldersNeeded = Annotated[Folders, Depends(get_folders)]
VisaNeeded = Annotated[VisaFinder, Depends(get_visa_finder)]


def read_index(folders: FoldersNeeded) -> Index | None:
    """None if there is no usable index: the other pages still work without it."""
    try:
        return load_index(folders.index, MODEL)
    except IndexNotReady:
        return None


def get_file(document_id: str, folders: FoldersNeeded) -> Path:
    file = docs.list_files(folders).get(document_id)
    if file is None:
        raise HTTPException(404, "This document does not exist.")
    return file


FileNeeded = Annotated[Path, Depends(get_file)]
IndexFound = Annotated[Index | None, Depends(read_index)]
CounterNeeded = Annotated[TokenCounter, Depends(get_token_counter)]


# ---------- Documents ----------


class DocumentSummary(BaseModel):
    id: str
    name: str
    # The folder inside documents/, or "" at the top.
    folder: str
    format: str
    size: int
    added_at: datetime
    status: Status
    # None for formats without fixed pages.
    pages: int | None
    chunks: int
    error: str | None
    # None if the document has no visa label. The problem then says what to do.
    visa: str | None
    visa_problem: str | None


class Step(BaseModel):
    step: str
    at: datetime


class DocumentDetails(DocumentSummary):
    history: list[Step]


def summarize(file: Path, folders: Folders, index: Index | None) -> DocumentSummary:
    parsed = docs.parse(file) if docs.is_supported(file) else None
    numbered = [page for page in parsed.pages if page.number] if parsed else []
    folder = file.parent.relative_to(folders.documents).as_posix()
    return DocumentSummary(
        id=docs.document_id(file, folders),
        name=file.name,
        folder="" if folder == "." else folder,
        format=file.suffix.lower().lstrip("."),
        size=file.stat().st_size,
        added_at=docs.added_at(file),
        status=docs.find_status(file, [entry.chunk for entry in index.entries] if index else []),
        pages=len(numbered) or None,
        chunks=len(parsed.chunks) if parsed else 0,
        error=parsed.error if parsed else None,
        visa=DOCUMENT_VISAS.get(file.name),
        visa_problem=find_label_problem(file.name),
    )


@router.get("/documents")
def list_documents(folders: FoldersNeeded, index: IndexFound) -> list[DocumentSummary]:
    return [summarize(file, folders, index) for file in docs.list_files(folders).values()]


async def read_upload(request: Request) -> bytes:
    """Read the file piece by piece, to stop as soon as it is too big."""
    content = bytearray()
    async for piece in request.stream():
        content += piece
        if len(content) > docs.MAX_UPLOAD_BYTES:
            raise HTTPException(413, "The file is larger than 20 MB.")
    if not content:
        raise HTTPException(400, "The file is empty.")
    return bytes(content)


# The body is the file itself. A form would need one more library.
@router.post("/documents", status_code=201)
def upload_document(
    request: Request,
    content: Annotated[bytes, Depends(read_upload)],
    folders: FoldersNeeded,
    index: IndexFound,
) -> DocumentSummary:
    # A header can only hold simple letters, so the page encodes the name.
    name = unquote(request.headers.get("x-file-name", ""))
    try:
        return summarize(docs.add_document(name, content, folders), folders, index)
    except UploadRefused as error:
        raise HTTPException(422, str(error)) from None


@router.get("/documents/{document_id}")
def show_document(file: FileNeeded, folders: FoldersNeeded, index: IndexFound) -> DocumentDetails:
    summary = summarize(file, folders, index)
    history = [
        Step(step=step, at=at) for step, at in docs.find_history(file, folders, summary.status)
    ]
    return DocumentDetails(**summary.model_dump(), history=history)


# ---------- Parsing ----------


class PictureView(BaseModel):
    name: str
    caption: str
    verdict: str | None


class PageView(BaseModel):
    number: int | None
    text: str
    characters: int
    words: int
    language: str | None
    pictures: list[PictureView]


class ParsingReport(BaseModel):
    document: DocumentSummary
    parsed_at: datetime | None
    duration_ms: float | None
    pages: list[PageView]
    errors: list[str]
    warnings: list[str]


@router.get("/documents/{document_id}/parsing")
def show_parsing(file: FileNeeded, folders: FoldersNeeded, index: IndexFound) -> ParsingReport:
    document = summarize(file, folders, index)
    if document.status == "unsupported":
        return ParsingReport(
            document=document, parsed_at=None, duration_ms=None, pages=[],
            errors=[f"{file.name}: this format is not supported"], warnings=[],
        )  # fmt: skip
    parsed = docs.parse(file)
    # The same check as scripts/parse_documents.py.
    unknown = [
        example.file_name
        for page in parsed.pages
        for example in page.examples
        if not example.caption and not example.verdict
    ]
    return ParsingReport(
        document=document,
        parsed_at=parsed.parsed_at,
        duration_ms=parsed.parsing_ms,
        pages=[
            PageView(
                number=page.number,
                text=page.text,
                characters=len(page.text),
                words=len(page.text.split()),
                language=find_language(page.text),
                pictures=[
                    PictureView(name=e.file_name, caption=e.caption, verdict=e.verdict)
                    for e in page.examples
                ],
            )
            for page in parsed.pages
        ],
        errors=[parsed.error] if parsed.error else [],
        warnings=[f"No caption found for this picture: {name}" for name in unknown],
    )


@router.get("/documents/{document_id}/pages/{number}/image")
def show_page_image(file: FileNeeded, number: int) -> Response:
    """The original page, to compare with the text."""
    if file.suffix.lower() != ".pdf" or docs.parse(file).error:
        raise HTTPException(404, "There is no picture of this page.")
    image = docs.draw_page(file, number)
    if image is None:
        raise HTTPException(404, "This page does not exist.")
    return Response(image, media_type="image/jpeg")


@router.get("/documents/{document_id}/pictures/{name}")
def show_picture(file: FileNeeded, name: str) -> Response:
    """A picture found by the parsing."""
    for page in docs.parse(file).pages if docs.is_supported(file) else []:
        for example in page.examples:
            if example.file_name == name:
                return Response(example.image, media_type="image/jpeg")
    raise HTTPException(404, "This picture does not exist.")


@router.get("/documents/{document_id}/original")
def show_original(file: FileNeeded) -> FileResponse:
    web_page = file.suffix.lower() in (".html", ".htm")
    return FileResponse(
        file,
        media_type=mimetypes.guess_type(file.name)[0] or "application/octet-stream",
        filename=file.name,
        # A Word file can only be downloaded.
        content_disposition_type="inline" if web_page or file.suffix == ".pdf" else "attachment",
        headers={"Content-Security-Policy": ORIGINAL_POLICY} if web_page else None,
    )


# ---------- Chunking ----------


class ChunkView(BaseModel):
    id: str
    document_id: str | None
    chunk: Chunk
    characters: int
    # For the embedding model. None if its tokenizer could not be loaded.
    tokens: int | None
    # "whole", or "part" for a piece of a long text or list.
    kind: str
    position: int | None
    of: int | None


class Strategy(BaseModel):
    rules: list[str]
    max_characters: int
    short_characters: int


class ChunkingReport(BaseModel):
    document: DocumentSummary
    strategy: Strategy
    duration_ms: float | None
    chunks: list[ChunkView]


def view_chunk(chunk: Chunk, document_id: str | None, count: TokenCounter) -> ChunkView:
    note = NOTE.search(chunk.text.split("\n", 1)[0])
    return ChunkView(
        id=f"{document_id or 'removed'}-{chunk.number}",
        document_id=document_id,
        chunk=chunk,
        characters=len(chunk.text),
        tokens=count(chunk.text),
        kind=note[1] if note else "whole",
        position=int(note[2]) if note else None,
        of=int(note[3]) if note else None,
    )


def read_strategy() -> Strategy:
    # The rules are the numbered lines at the top of chunking.py, so they stay true.
    rules = re.split(r"^\d\. ", chunking.__doc__ or "", flags=re.MULTILINE)[1:]
    return Strategy(
        rules=[" ".join(rule.split()) for rule in rules],
        max_characters=chunking.MAX_CHARACTERS,
        short_characters=chunking.SHORT,
    )


@router.get("/documents/{document_id}/chunks")
def show_chunks(
    file: FileNeeded, folders: FoldersNeeded, index: IndexFound, count: CounterNeeded
) -> ChunkingReport:
    document = summarize(file, folders, index)
    parsed = docs.parse(file) if docs.is_supported(file) else None
    return ChunkingReport(
        document=document,
        strategy=read_strategy(),
        duration_ms=parsed.chunking_ms if parsed and not parsed.error else None,
        chunks=[view_chunk(chunk, document.id, count) for chunk in parsed.chunks]
        if parsed
        else [],
    )


# ---------- Retrieval ----------


class SearchRequest(BaseModel):
    # The same limit as a customer message.
    question: Annotated[Text, Field(max_length=2000)]


class SearchAnswer(SearchReport):
    visa_step: VisaStep
    # File name -> document ID, to open the document of a chunk.
    documents: dict[str, str]
    question_tokens: int | None
    # One count for each result, in the same order.
    tokens: list[int | None]


def find_ids(folders: Folders) -> dict[str, str]:
    return {file.name: document_id for document_id, file in docs.list_files(folders).items()}


# POST and not GET: with GET, the question would be in the address, and the server
# prints every address. The question is neither saved nor logged.
@router.post("/searches")
def create_search(
    request: SearchRequest,
    embedder: Annotated[CloudflareEmbedder, Depends(get_embedder)],
    folders: FoldersNeeded,
    count: CounterNeeded,
    find_visa: VisaNeeded,
) -> SearchAnswer:
    try:
        index = load_index(folders.index, MODEL)
        step = find_visa(request.question)
        report = explain_search(request.question, embedder, index, set(step.visas))
    except IndexNotReady as error:
        raise HTTPException(503, str(error)) from None
    except LLMError as error:
        raise HTTPException(502, f"Cloudflare: {explain(error)}") from None
    return SearchAnswer(
        **report.model_dump(),
        visa_step=step,
        documents=find_ids(folders),
        question_tokens=count(report.question),
        tokens=[count(result.chunk.text) for result in report.results],
    )


# ---------- Evaluation ----------


class FoundChunk(BaseModel):
    # The short name used by the labels, such as "cost 1".
    name: str
    score: float
    label: str | None
    # None if the chunk is no longer in the index.
    view: ChunkView | None


class QuestionView(BaseModel):
    id: str
    language: str
    topic: str
    question: str
    # None before the first run.
    verdict: str | None
    position: int | None
    best_score: float | None
    # Short names, such as "cost 1". Empty: no chunk answers.
    right: list[str]
    also_possible: list[str]
    debatable: str | None
    top: list[str]


class QuestionDetails(QuestionView):
    found: list[FoundChunk]
    previous: str | None
    next: str | None


class EvaluationReport(BaseModel):
    summary: evals.Summary | None
    history: evals.Comparison
    # Short name -> file name.
    documents: dict[str, str]
    labelled_by: str
    rule: str
    questions: list[QuestionView]


def view_question(
    question: Question, label: Label, result: Result | None
) -> QuestionView:
    return QuestionView(
        **question.model_dump(),
        verdict=evals.find_verdict(result) if result else None,
        position=result.position if result else None,
        best_score=result.best_score if result else None,
        right=label.right,
        also_possible=label.also_possible,
        debatable=label.debatable,
        top=[name for name, _ in result.found[:RESULTS]] if result else [],
    )


RunFile = Annotated[Path, Depends(get_run_file)]
HistoryFile = Annotated[Path, Depends(get_history_file)]


@router.get("/evaluation")
def show_evaluation(
    index: IndexFound, run_file: RunFile, history_file: HistoryFile
) -> EvaluationReport:
    questions, labels, run = load_questions(), load_labels(), evals.load_run(run_file)
    results = evals.rebuild_results(questions, labels, run)
    by_id = {label.id: label for label in labels.labels}
    return EvaluationReport(
        summary=evals.summarize(list(results.values()), run, index) if run else None,
        history=evals.compare(evals.load_history(history_file), questions),
        documents=labels.documents,
        labelled_by=labels.labelled_by,
        rule=labels.rule,
        questions=[
            view_question(question, by_id[question.id], results.get(question.id))
            for question in questions
            if question.id in by_id
        ],
    )


@router.get("/evaluation/{question_id}")
def show_question(
    question_id: str,
    index: IndexFound,
    folders: FoldersNeeded,
    run_file: RunFile,
    count: CounterNeeded,
) -> QuestionDetails:
    questions, labels = load_questions(), load_labels()
    ids = [question.id for question in questions]
    label = next((label for label in labels.labels if label.id == question_id), None)
    if question_id not in ids or label is None:
        raise HTTPException(404, "This question does not exist.")
    place = ids.index(question_id)
    result = evals.rebuild_results(questions, labels, evals.load_run(run_file)).get(question_id)

    document_ids = find_ids(folders)
    same_chunks = index is not None and evals.fingerprint(index) == labels.chunks_fingerprint
    chunks = {
        (entry.chunk.source, entry.chunk.number): entry.chunk
        for entry in (index.entries if index and same_chunks else [])
    }

    def view(name: str, score: float) -> FoundChunk:
        short, number = name.rsplit(" ", 1)
        source = labels.documents[short]
        chunk = chunks.get((source, int(number)))
        kind = "right" if name in label.right else None
        return FoundChunk(
            name=name,
            score=score,
            label=kind or ("also_possible" if name in label.also_possible else None),
            view=view_chunk(chunk, document_ids.get(source), count) if chunk else None,
        )

    return QuestionDetails(
        **view_question(questions[place], label, result).model_dump(),
        found=[view(name, score) for name, score in result.found[:RESULTS]] if result else [],
        previous=ids[place - 1] if place else None,
        next=ids[place + 1] if place + 1 < len(ids) else None,
    )


@router.post("/evaluation/runs", status_code=204)
def run_evaluation(
    embedder: Annotated[CloudflareEmbedder, Depends(get_embedder)],
    folders: FoldersNeeded,
    run_file: RunFile,
    history_file: HistoryFile,
) -> None:
    try:
        index = load_index(folders.index, MODEL)
        evals.run_evaluation(
            load_questions(), load_labels(), embedder, index, run_file, history_file
        )
    except LabelsOutdated as error:
        raise HTTPException(409, str(error)) from None
    except IndexNotReady as error:
        raise HTTPException(503, str(error)) from None
    except LLMError as error:
        raise HTTPException(502, f"Cloudflare: {explain(error)}") from None


# ---------- Settings ----------


@router.get("/settings")
def show_settings(folders: FoldersNeeded, index: IndexFound) -> dict[str, Any]:
    """The values the pipeline uses. Keys are never sent, only whether they are there."""
    settings = Settings()
    return {
        "embedding_model": MODEL,
        "vector_size": VECTOR_SIZE,
        "cloudflare_ready": bool(settings.cloudflare_account_id and settings.cloudflare_api_token),
        "results": RESULTS,
        "same_content": SAME_CONTENT,
        "formats": [ending.lstrip(".") for ending in LOADERS],
        "max_upload_bytes": docs.MAX_UPLOAD_BYTES,
        "strategy": read_strategy(),
        "index_chunks": len(index.entries) if index else None,
        "folders": {name: str(path) for name, path in asdict(folders).items()},
    }
