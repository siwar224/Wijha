"""The web server: one endpoint, and the test page."""

import logging
import math
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.completeness import find_missing_fields
from app.config import Settings
from app.extractor import InvalidOutput, extract_brief
from app.llm.base import LLMClient, LLMError, LLMRateLimited, LLMTimeout
from app.llm.hosted import create_hosted_client
from app.llm.local import create_local_client
from app.questions import build_question
from app.schemas import TripRequest, TripResponse

STATIC_FOLDER = Path(__file__).parent / "static"

logger = logging.getLogger(__name__)

app = FastAPI(title="Wijha")


# Created on the first request and then reused, so the app starts without a key.
@lru_cache
def get_client() -> LLMClient:
    settings = Settings()
    if settings.llm_provider == "local":
        return create_local_client(settings)
    try:
        return create_hosted_client(settings)
    except ValueError as error:
        # Show the reason on the page: the key is missing from .env.
        raise HTTPException(500, str(error)) from None


# "def" and not "async def": FastAPI then runs each request in its own thread, so
# one customer waiting for the model does not block the others.
@app.post("/trip-requests")
def create_trip_request(
    request: TripRequest, client: Annotated[LLMClient, Depends(get_client)]
) -> TripResponse:
    try:
        brief = extract_brief(client, request.messages, today=date.today())
    except (LLMError, InvalidOutput) as error:
        # Only the kind of failure is logged, never what the customer wrote.
        logger.warning("Trip request failed: %s (%s)", type(error).__name__, error)
        raise _to_http_error(error) from None

    missing = find_missing_fields(brief)
    return TripResponse(
        status="needs_info" if missing else "complete",
        brief=brief,
        missing=missing,
        question=build_question(missing, brief.language),
    )


def _to_http_error(error: LLMError | InvalidOutput) -> HTTPException:
    if isinstance(error, LLMTimeout):
        return HTTPException(504, "The model took too long. Please try again.")
    if isinstance(error, LLMRateLimited):
        headers = None
        if error.retry_after is not None:
            headers = {"Retry-After": str(math.ceil(error.retry_after))}
        return HTTPException(503, "Too many requests. Please try again later.", headers)
    if isinstance(error, InvalidOutput):
        return HTTPException(502, "The model gave an invalid answer. Please try again.")
    return HTTPException(502, "The model is not available.")


@app.get("/", include_in_schema=False)
def show_test_page() -> FileResponse:
    return FileResponse(STATIC_FOLDER / "index.html")


# The files the page needs, such as the logo.
app.mount("/static", StaticFiles(directory=STATIC_FOLDER))
