"""The web server: three endpoints, and the page."""

import logging
import math
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.completeness import find_missing_fields
from app.config import Settings
from app.extractor import InvalidOutput, extract_brief
from app.flights.duffel import DuffelClient
from app.flights.schemas import FlightSearchRequest, FlightSearchResponse
from app.flights.search import search_flights
from app.llm.base import LLMClient, LLMError, LLMRateLimited, LLMTimeout
from app.llm.hosted import create_hosted_client
from app.llm.local import create_local_client
from app.llm.retries import call_with_retries
from app.questions import build_question
from app.schemas import TranscriptionResponse, TripRequest, TripResponse
from app.speech import FILE_ENDINGS, GroqTranscriber

STATIC_FOLDER = Path(__file__).parent / "static"

# The page stops at two minutes, which is under 1 MB. The rest is a safety margin.
MAX_RECORDING_BYTES = 5 * 1024 * 1024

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


@lru_cache
def get_transcriber() -> GroqTranscriber:
    try:
        return GroqTranscriber(Settings())
    except ValueError as error:
        raise HTTPException(500, str(error)) from None


def get_media_type(request: Request) -> str:
    """The format of the recording, without details such as ";codecs=opus"."""
    media_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if media_type not in FILE_ENDINGS:
        raise HTTPException(415, f"Send one of these formats: {', '.join(FILE_ENDINGS)}.")
    return media_type


async def read_recording(request: Request) -> bytes:
    """Read the recording piece by piece, to stop as soon as it is too big."""
    recording = bytearray()
    async for piece in request.stream():
        recording += piece
        if len(recording) > MAX_RECORDING_BYTES:
            raise HTTPException(413, "The recording is too long.")
    if not recording:
        raise HTTPException(400, "The recording is empty.")
    return bytes(recording)


# The text goes back to the page and nowhere else: the customer checks it, then sends
# it as a normal message to /trip-requests.
@app.post("/transcriptions")
def create_transcription(
    media_type: Annotated[str, Depends(get_media_type)],
    recording: Annotated[bytes, Depends(read_recording)],
    transcriber: Annotated[GroqTranscriber, Depends(get_transcriber)],
) -> TranscriptionResponse:
    try:
        text = call_with_retries(lambda: transcriber.transcribe(recording, media_type))
    except LLMError as error:
        logger.warning("Transcription failed: %s (%s)", type(error).__name__, error)
        raise _to_http_error(error) from None
    return TranscriptionResponse(text=text)


@lru_cache
def get_flight_client() -> DuffelClient:
    try:
        return DuffelClient(Settings())
    except ValueError as error:
        raise HTTPException(500, str(error)) from None


# Only searches. Nothing here can book a flight.
@app.post("/flight-searches")
def create_flight_search(
    request: FlightSearchRequest,
    client: Annotated[DuffelClient, Depends(get_flight_client)],
) -> FlightSearchResponse:
    brief = request.brief
    if find_missing_fields(brief) or len(brief.child_ages) != (brief.children or 0):
        raise HTTPException(422, "The brief is not complete.")
    try:
        return search_flights(client, request, today=date.today())
    except LLMError as error:
        logger.warning("Flight search failed: %s (%s)", type(error).__name__, error)
        raise _to_http_error(error, service="The flight search") from None


def _to_http_error(
    error: LLMError | InvalidOutput, service: str = "The model"
) -> HTTPException:
    if isinstance(error, LLMTimeout):
        return HTTPException(504, f"{service} took too long. Please try again.")
    if isinstance(error, LLMRateLimited):
        headers = None
        if error.retry_after is not None:
            headers = {"Retry-After": str(math.ceil(error.retry_after))}
        return HTTPException(503, "Too many requests. Please try again later.", headers)
    if isinstance(error, InvalidOutput):
        return HTTPException(502, "The model gave an invalid answer. Please try again.")
    return HTTPException(502, f"{service} is not available.")


@app.get("/", include_in_schema=False)
def show_test_page() -> FileResponse:
    return FileResponse(STATIC_FOLDER / "index.html")


# The files the page needs, such as the logo.
app.mount("/static", StaticFiles(directory=STATIC_FOLDER))
