"""The visa step of the pipeline: an LLM reads the question and says which visa it is about.

It comes before the search, which then skips the documents about another visa. If the call
fails, the words of the question decide (app/rag/visas.py), as in the evaluations. The
question goes to Groq. It is neither saved nor logged.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from app.config import Settings
from app.llm.base import LLMError, LLMRateLimited, LLMRejected, LLMTimeout
from app.rag.visas import DEFAULT_VISA, VISA_WORDS, find_named_visas
from dashboard.models import MODELS, create_client
from dashboard.usage import Recorder

PROMPT = (Path(__file__).parent / "prompts" / "visa_v1.txt").read_text(encoding="utf-8")
QWEN = MODELS["qwen"]
# The person waits for this, so there is one try, and after 5 seconds the words decide.
TIMEOUT = 5

Visa = Literal["study", "tourist", "both", "unclear"]


class VisaAnswer(BaseModel):
    """What the model must send back."""

    model_config = ConfigDict(extra="forbid")

    visa: Visa


class VisaStep(BaseModel):
    answer: Visa
    # The visas that the search uses.
    visas: list[str]
    decided_by: Literal["model", "words"]
    # Why the model did not decide. None if it did, or if it was not asked.
    failure: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0
    # What Groq said with this answer.
    requests_left: int | None = None


VisaFinder = Callable[[str], VisaStep]


def to_visas(answer: Visa) -> list[str]:
    if answer == "both":
        return sorted(VISA_WORDS)
    return [DEFAULT_VISA if answer == "unclear" else answer]


def find_with_words(question: str) -> VisaStep:
    named = find_named_visas(question)
    answer = "both" if len(named) > 1 else next(iter(named), "unclear")
    return VisaStep(answer=answer, visas=to_visas(answer), decided_by="words")


def find_with_model(
    question: str, settings: Settings, transport: httpx.BaseTransport | None = None
) -> VisaStep:
    if settings.groq_api_key is None:
        failure = "GROQ_API_KEY is missing in .env"
        return find_with_words(question).model_copy(update={"failure": failure})

    recorder = Recorder(transport)
    settings = settings.model_copy(update={"llm_timeout_seconds": TIMEOUT})
    try:
        reply = create_client(QWEN, settings, recorder).complete(PROMPT, question, VisaAnswer)
        answer = VisaAnswer.model_validate_json(reply.text).visa
        step = VisaStep(answer=answer, visas=to_visas(answer), decided_by="model")
    except (LLMError, ValidationError) as error:
        step = find_with_words(question).model_copy(update={"failure": _explain(error)})
    day = recorder.requests_per_day
    return step.model_copy(
        update={
            "input_tokens": recorder.input_tokens,
            "output_tokens": recorder.output_tokens,
            "seconds": recorder.seconds,
            "requests_left": day.remaining if day else None,
        }
    )


def _explain(error: Exception) -> str:
    """Never the error's own text: a ValidationError can repeat what the model wrote."""
    if isinstance(error, LLMRateLimited):
        return "a Groq limit is reached"
    if isinstance(error, LLMTimeout):
        return f"{QWEN.name} took more than {TIMEOUT} seconds"
    if isinstance(error, LLMRejected):
        return f"Groq refused the request ({error.status})"
    if isinstance(error, LLMError):
        return "Groq cannot be reached or has a problem"
    return f"{QWEN.name} gave an answer that cannot be used"


def get_visa_finder() -> VisaFinder:
    """The tests put another one here, so that they never use the network."""
    return lambda question: find_with_model(question, Settings())
