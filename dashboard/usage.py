"""Count what each question costs, from the numbers that the provider sends.

Recorder sits between the client and the network, so it sees every request, also the ones
that fail or are sent again. One line per question is saved, so the counters survive a
restart. The question and the answer are never saved: only numbers, a time and a result.
"""

import re
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from dashboard.models import AnswerModel


class Window(BaseModel):
    """One limit, as the provider sent it with its last answer."""

    limit: int
    remaining: int
    resets_at: datetime


class Entry(BaseModel):
    """One question to one model."""

    model_config = ConfigDict(extra="forbid")

    model: str
    asked_at: datetime
    # The status of the answer, or "failed".
    result: str
    # More than one if the answer was refused by our checks, or if a request failed.
    requests: int
    failed_requests: int
    input_tokens: int
    output_tokens: int
    # Part of the input that the provider already knew, when it says so.
    cached_tokens: int
    # The time the model took, without our own waits between two tries.
    seconds: float
    requests_per_day: Window | None = None
    tokens_per_minute: Window | None = None


class Recorder(httpx.BaseTransport):
    """Passes each request on and keeps the numbers of the response."""

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._transport = transport or httpx.HTTPTransport()
        self._started = datetime.now(UTC)
        self.requests = self.failed = 0
        self.input_tokens = self.output_tokens = self.cached_tokens = 0
        self.seconds = 0.0
        self.requests_per_day: Window | None = None
        self.tokens_per_minute: Window | None = None
        # Cloudflare's own number for an error, such as 3036.
        self.error_code: int | None = None

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.requests += 1
        started = time.perf_counter()
        try:
            response = self._transport.handle_request(request)
            response.read()
        except Exception:
            self.failed += 1
            raise
        finally:
            self.seconds += time.perf_counter() - started

        # Groq: "requests" is always per day, and "tokens" always per minute.
        self.requests_per_day = _read_window(response, "requests") or self.requests_per_day
        self.tokens_per_minute = _read_window(response, "tokens") or self.tokens_per_minute
        body = _read_json(response)
        if response.status_code != 200:
            self.failed += 1
            self.error_code = _dig(body, "errors", 0, "code")
            return response
        self.input_tokens += _dig(body, "usage", "prompt_tokens") or 0
        self.output_tokens += _dig(body, "usage", "completion_tokens") or 0
        self.cached_tokens += (
            _dig(body, "usage", "prompt_tokens_details", "cached_tokens") or 0
        )
        return response

    def to_entry(self, model: AnswerModel, result: str) -> Entry:
        return Entry(
            model=model.key,
            asked_at=self._started,
            result=result,
            requests=self.requests,
            failed_requests=self.failed,
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            cached_tokens=self.cached_tokens,
            seconds=self.seconds,
            requests_per_day=self.requests_per_day,
            tokens_per_minute=self.tokens_per_minute,
        )


def _read_json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def _dig(value: Any, *path: str | int) -> int | None:
    """Follow the path. None if something is missing or is not a whole number."""
    for step in path:
        try:
            value = value[step]
        except (KeyError, IndexError, TypeError):
            return None
    return value if isinstance(value, int) else None


def _read_window(response: httpx.Response, name: str) -> Window | None:
    headers = response.headers
    wait = _read_duration(headers.get(f"x-ratelimit-reset-{name}", ""))
    try:
        return Window(
            limit=int(headers[f"x-ratelimit-limit-{name}"]),
            remaining=int(headers[f"x-ratelimit-remaining-{name}"]),
            resets_at=datetime.now(UTC) + wait,
        )
    except (KeyError, ValueError, TypeError):
        return None


UNITS = {"d": 86_400, "h": 3_600, "m": 60, "s": 1, "ms": 0.001}


def _read_duration(text: str) -> timedelta | None:
    """Read Groq's format, such as "2m59.56s" or "120ms"."""
    parts = re.findall(r"(\d+(?:\.\d+)?)(ms|[dhms])", text)
    if not parts or "".join(number + unit for number, unit in parts) != text:
        return None
    return timedelta(seconds=sum(float(number) * UNITS[unit] for number, unit in parts))


# ---------- The file ----------

_LOCK = threading.Lock()


def save_entry(entry: Entry, file: Path) -> None:
    with _LOCK:
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open("a", encoding="utf-8") as lines:
            lines.write(entry.model_dump_json() + "\n")


def load_entries(file: Path) -> tuple[list[Entry], int]:
    """Every question so far, and the number of lines that cannot be read."""
    try:
        lines = file.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return [], 0
    entries, unreadable = [], 0
    for line in lines:
        try:
            entries.append(Entry.model_validate_json(line))
        except ValidationError:
            unreadable += 1
    return entries, unreadable


# ---------- Totals ----------


class Total(BaseModel):
    questions: int
    # Those with a token count. Averages use only these: a failed question has none.
    measured: int
    requests: int
    input_tokens: int
    output_tokens: int
    # Estimates: the tokens are real, the price is the one of the official page.
    cost: float
    neurons: float | None


def add_up(entries: list[Entry], model: AnswerModel) -> Total:
    read = sum(entry.input_tokens for entry in entries)
    written = sum(entry.output_tokens for entry in entries)
    return Total(
        questions=len(entries),
        measured=sum(entry.input_tokens > 0 for entry in entries),
        requests=sum(entry.requests for entry in entries),
        input_tokens=read,
        output_tokens=written,
        cost=model.cost(read, written, sum(entry.cached_tokens for entry in entries)),
        neurons=model.neurons(read, written),
    )


def keep_today(entries: list[Entry], now: datetime) -> list[Entry]:
    """The day starts at 00:00 UTC, as for Cloudflare's free neurons."""
    return [entry for entry in entries if entry.asked_at.astimezone(UTC).date() == now.date()]
