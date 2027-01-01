"""The endpoints of the "Models generation" pages: ask one model, and count its use."""

from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.config import Settings
from app.llm.base import LLMError, LLMRateLimited, LLMRejected, LLMTimeout
from app.rag.embeddings import MODEL, CloudflareEmbedder
from app.rag.search import RESULTS, RESULTS_PER_VISA, SearchResult, choose_best, search
from app.rag.store import IndexNotReady, load_index
from dashboard.answer import Answer, write_answer
from dashboard.api import (
    FoldersNeeded,
    SearchRequest,
    VisaNeeded,
    check_origin,
    get_embedder,
)
from dashboard.models import (
    MAX_OUTPUT_TOKENS,
    MODELS,
    READ_ON,
    AnswerModel,
    create_client,
    find_missing_keys,
)
from dashboard.usage import (
    Entry,
    Recorder,
    Total,
    Window,
    add_up,
    keep_today,
    load_entries,
    save_entry,
)
from dashboard.visa import VisaStep
from scripts.build_index import INDEX
from scripts.try_embeddings import explain

# Next to the index, in a folder that Git ignores.
USAGE = INDEX.with_name("model_usage.jsonl")
# How many questions the page lists. The totals always count all of them.
LISTED = 50

router = APIRouter(prefix="/api/models", dependencies=[Depends(check_origin)])


def get_usage_file() -> Path:
    return USAGE


def get_settings() -> Settings:
    return Settings()


def get_transport() -> httpx.BaseTransport | None:
    """None is the real network. The tests put a fake one here."""
    return None


def get_model(key: str) -> AnswerModel:
    if key not in MODELS:
        raise HTTPException(404, "This model does not exist.")
    return MODELS[key]


ModelNeeded = Annotated[AnswerModel, Depends(get_model)]
SettingsNeeded = Annotated[Settings, Depends(get_settings)]
UsageFile = Annotated[Path, Depends(get_usage_file)]


class CountedEntry(Entry):
    # Estimates, as in Total.
    cost: float
    neurons: float | None


class ModelReport(BaseModel):
    model: AnswerModel
    # The three models, for the comparison table.
    compared: list[AnswerModel]
    read_on: date
    missing_keys: list[str]
    texts: int
    # For each visa, when the question is about several.
    texts_per_visa: int
    max_output_tokens: int
    today: Total
    total: Total
    # What the provider said last. None before the first answer.
    requests_per_day: Window | None
    tokens_per_minute: Window | None
    # Estimates: the daily limit less what was counted here today.
    tokens_left_today: int | None
    neurons_left_today: float | None
    # The newest first.
    questions: list[CountedEntry]
    unreadable_lines: int


def count_entry(entry: Entry, model: AnswerModel) -> CountedEntry:
    total = add_up([entry], model)
    return CountedEntry(**entry.model_dump(), cost=total.cost, neurons=total.neurons)


def find_window(entries: list[Entry], name: str) -> Window | None:
    windows = [window for entry in entries if (window := getattr(entry, name))]
    return windows[-1] if windows else None


@router.get("/{key}")
def show_model(model: ModelNeeded, settings: SettingsNeeded, file: UsageFile) -> ModelReport:
    now = datetime.now(UTC)
    every, unreadable = load_entries(file)
    entries = [entry for entry in every if entry.model == model.key]
    todays = keep_today(entries, now)
    today = add_up(todays, model)
    # Groq does not count the cached tokens in its limits.
    counted = (
        today.input_tokens + today.output_tokens - sum(entry.cached_tokens for entry in todays)
    )
    return ModelReport(
        model=model,
        compared=list(MODELS.values()),
        read_on=READ_ON,
        missing_keys=find_missing_keys(model, settings),
        texts=RESULTS,
        texts_per_visa=RESULTS_PER_VISA,
        max_output_tokens=MAX_OUTPUT_TOKENS,
        today=today,
        total=add_up(entries, model),
        requests_per_day=find_window(entries, "requests_per_day"),
        tokens_per_minute=find_window(entries, "tokens_per_minute"),
        tokens_left_today=max(0, model.tokens_per_day - counted) if model.tokens_per_day else None,
        neurons_left_today=max(0, model.neurons_per_day - (today.neurons or 0))
        if model.neurons_per_day
        else None,
        questions=[count_entry(entry, model) for entry in reversed(entries[-LISTED:])],
        unreadable_lines=unreadable,
    )


class WrittenAnswer(BaseModel):
    visa_step: VisaStep
    answer: Answer
    # The texts that the model received, in order.
    context: list[SearchResult]
    usage: CountedEntry


# POST, so that the question is never in an address. It is neither saved nor logged.
@router.post("/{key}/answers")
def create_answer(
    request: SearchRequest,
    model: ModelNeeded,
    settings: SettingsNeeded,
    file: UsageFile,
    folders: FoldersNeeded,
    embedder: Annotated[CloudflareEmbedder, Depends(get_embedder)],
    transport: Annotated[httpx.BaseTransport | None, Depends(get_transport)],
    find_visa: VisaNeeded,
) -> WrittenAnswer:
    if not model.active:
        raise HTTPException(409, f"{model.name} is turned off: it was not chosen.")
    if missing := find_missing_keys(model, settings):
        raise HTTPException(503, f"Add {' and '.join(missing)} to .env, then restart.")
    try:
        index = load_index(folders.index, MODEL)
        step = find_visa(request.question)
        visas = set(step.visas)
        # The whole ranking, so that each visa can have its own best texts.
        found = search(request.question, embedder, index, len(index.entries), visas)
        context = choose_best(found, visas)
    except IndexNotReady as error:
        raise HTTPException(503, str(error)) from None
    except LLMError as error:
        raise HTTPException(
            502, f"The search failed, so the model was not asked. Cloudflare: {explain(error)}"
        ) from None

    recorder = Recorder(transport)
    client = create_client(model, settings, recorder)
    result = "failed"
    try:
        answer = write_answer(
            client,
            request.question,
            [item.chunk for item in context],
            compares_visas=len(visas) > 1,
        )
        result = answer.status
    except LLMError as error:
        raise HTTPException(
            429 if isinstance(error, LLMRateLimited) else 502,
            explain_failure(error, model, recorder),
        ) from None
    finally:
        # A failed question counts too: it can use up a limit.
        entry = recorder.to_entry(model, result)
        save_entry(entry, file)
    return WrittenAnswer(
        visa_step=step, answer=answer, context=context, usage=count_entry(entry, model)
    )


def explain_failure(error: LLMError, model: AnswerModel, recorder: Recorder) -> str:
    """Say what happened and what to do. The provider's own text is never repeated."""
    if isinstance(error, LLMRateLimited):
        wait = f" {model.provider} asks to wait {error.retry_after:.0f} seconds." if (
            error.retry_after is not None
        ) else ""
        if model.provider == "Cloudflare":
            if recorder.error_code == 3036:
                return "Today's 10,000 free neurons are used up. They start again at 00:00 UTC."
            if recorder.error_code == 3040:
                return "Cloudflare has no free place for this model now. Try again later."
            return f"Cloudflare refused: too many requests.{wait}"
        day = recorder.requests_per_day
        if day and day.remaining == 0:
            return f"Today's {day.limit} requests for this model are used up.{wait}"
        return (
            "A Groq limit is reached: requests or tokens per minute, or tokens per day."
            f"{wait or ' Wait a minute, then try again.'}"
        )
    if isinstance(error, LLMRejected):
        if error.status in (401, 403):
            names = "GROQ_API_KEY" if model.provider == "Groq" else (
                "CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID, and that the token may use "
                "Workers AI"
            )
            return f"{model.provider} refused the key ({error.status}). Check {names} in .env."
        if error.status in (404, 410):
            return f"{model.provider} does not offer {model.id} any more ({error.status})."
        code = f", code {recorder.error_code}" if recorder.error_code else ""
        return (
            f"{model.provider} refused the request ({error.status}{code}). This is a problem in "
            "the code and not in your question: copy this message to get it fixed."
        )
    if isinstance(error, LLMTimeout):
        return f"{model.provider} took too long, after {recorder.requests} tries."
    return f"{model.provider}: {error}."
