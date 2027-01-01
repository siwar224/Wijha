"""Send the labelled messages to a model and count its mistakes.

    python -m evals.run                      all the messages, on the model from .env
    python -m evals.run --provider local     the same messages, on the local model
    python -m evals.run --only fr-01 ar-02   a cheap trial on two messages
    python -m evals.run --resume             finish a run that stopped early

Only invented messages belong in messages.jsonl: the report shows their values.
"""

import argparse
import hashlib
import json
import math
import sys
import time
import unicodedata
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from statistics import median
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.config import Settings
from app.llm.base import LLMClient, LLMError, LLMRateLimited, LLMRejected, LLMReply
from app.llm.hosted import create_hosted_client
from app.llm.local import create_local_client
from app.trips import extractor, schemas
from app.trips.extractor import InvalidOutput, extract_brief
from app.trips.schemas import Message, TripBrief

MESSAGES_FILE = Path(__file__).parent / "messages.jsonl"
# The answers of the last run, so that --resume does not pay for them again.
SAVED_FILE = Path(__file__).parent / "last_run.json"

# The ten fields that make up the score.
SCORED_FIELDS = (
    "destination", "departure_city", "start_date", "end_date", "travel_month",
    "nights", "adults", "children", "budget_amount", "budget_currency",
)
# Reported on their own, outside the score. Constraints are free text, so comparing
# them word for word would be unfair: read those yourself.
EXTRA_FIELDS = ("one_way", "children_mentioned", "child_ages", "language")
PLACES = ("destination", "departure_city")

TARGET_ACCURACY = 0.90
TARGET_INVENTED = 0.02

# Limits of Groq's free plan, for one minute.
HOSTED_REQUESTS = 10
# A little under the real 8,000, because the limit counts more precisely than we do.
HOSTED_TOKENS = 7500
# A longer wait means that the limit for the day is reached.
MAX_WAIT_SECONDS = 90


class Example(BaseModel):
    """One line of messages.jsonl."""

    model_config = ConfigDict(extra="forbid")

    id: str
    type: str
    # "Next month" depends on the day the customer writes.
    today: date
    messages: list[Message]
    # A field that is not listed in the file is expected to be empty.
    expected: TripBrief
    # The customer's spelling of a place, when it differs from the English name.
    as_written: dict[str, str] = {}
    # Why someone could disagree with this label.
    debatable: str | None = None


@dataclass
class Mistake:
    field: str
    kind: str
    expected: Any
    got: Any


@dataclass
class Result:
    example: Example
    # None when the model gave no usable answer.
    brief: TripBrief | None
    mistakes: list[Mistake]
    extra_mistakes: list[Mistake]
    replies: list[LLMReply] = field(default_factory=list)

    @property
    def seconds(self) -> float:
        return sum(reply.seconds for reply in self.replies)


class PacedClient:
    """Wraps the real client: stays under the limits and remembers every reply."""

    def __init__(
        self,
        client: LLMClient,
        requests_per_minute: int = 0,
        tokens_per_minute: int = 0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.model = client.model
        self.replies: list[LLMReply] = []
        self._client = client
        self._pause = 60 / requests_per_minute if requests_per_minute else 0
        self._tokens_per_minute = tokens_per_minute
        self._sleep = sleep
        self._clock = clock
        self._next_start = 0.0

    def complete(self, system: str, user: str, output: type[BaseModel]) -> LLMReply:
        self._sleep(max(0.0, self._next_start - self._clock()))
        try:
            reply = self._send(system, user, output)
        except LLMRateLimited as error:
            # The app refuses to keep a customer waiting this long. A test can wait.
            if error.retry_after is None or error.retry_after > MAX_WAIT_SECONDS:
                raise
            self._sleep(error.retry_after)
            reply = self._send(system, user, output)
        self.replies.append(reply)
        return reply

    def _send(self, system: str, user: str, output: type[BaseModel]) -> LLMReply:
        started = self._clock()
        self._next_start = started + self._pause
        reply = self._client.complete(system, user, output)
        if self._tokens_per_minute:
            # A request that used half of the minute's tokens is followed by a pause
            # of half a minute.
            tokens = reply.input_tokens + reply.output_tokens
            pause = max(self._pause, 60 * tokens / self._tokens_per_minute)
            self._next_start = started + pause
        return reply


def load_examples(path: Path = MESSAGES_FILE) -> list[Example]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [Example.model_validate_json(line) for line in lines if line.strip()]


class SavedRun:
    """Keeps every answer in a file, so that a stopped run can continue.

    An answer is used again only for the same model, message, date, prompt and code.
    The labels are not part of that: correcting one needs no new answer.
    """

    def __init__(self, model: str, path: Path = SAVED_FILE, resume: bool = False) -> None:
        self._path = path
        self._model = model
        self._answers: dict[str, Any] = {}
        if resume and path.exists():
            self._answers = json.loads(path.read_text(encoding="utf-8"))

    def find(self, example: Example) -> tuple[TripBrief | None, list[LLMReply]] | None:
        answer = self._answers.get(self._key(example))
        if answer is None:
            return None
        brief = answer["brief"]
        return (
            None if brief is None else TripBrief.model_validate(brief),
            [LLMReply(**reply) for reply in answer["replies"]],
        )

    def add(
        self, example: Example, brief: TripBrief | None, replies: list[LLMReply]
    ) -> None:
        self._answers[self._key(example)] = {
            "brief": None if brief is None else brief.model_dump(mode="json"),
            "replies": [asdict(reply) for reply in replies],
        }
        text = json.dumps(self._answers, ensure_ascii=False)
        self._path.write_text(text, encoding="utf-8")

    def _key(self, example: Example) -> str:
        messages = [message.model_dump() for message in example.messages]
        parts = [self._model, example.today.isoformat(), json.dumps(messages)]
        for file in (extractor.PROMPT_FILE, extractor.__file__, schemas.__file__):
            parts.append(Path(file).read_text(encoding="utf-8"))
        return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def evaluate(
    client: PacedClient,
    examples: list[Example],
    sleep: Callable[[float], None] = time.sleep,
    saved: SavedRun | None = None,
) -> tuple[list[Result], str | None]:
    """Return the results, and the reason if the run stopped early."""
    results = []
    for number, example in enumerate(examples, start=1):
        known = saved.find(example) if saved else None
        if known:
            brief, replies = known
            results.append(_score(example, brief, replies))
            print(f"[{number}/{len(examples)}] {example.id}: kept", file=sys.stderr)
            continue

        already = len(client.replies)
        try:
            brief = extract_brief(client, example.messages, example.today, sleep=sleep)
        except InvalidOutput:
            # The customer would get an error, so every scored field counts as wrong.
            brief = None
        except LLMRateLimited as error:
            # The next message would fail in the same way.
            return results, f"{example.id}: {error}{_describe_wait(error.retry_after)}"
        except LLMRejected as error:
            return results, f"{example.id}: {error}"
        except LLMError as error:
            return results, f"{example.id}: {error}, after three attempts"

        replies = client.replies[already:]
        if saved:
            saved.add(example, brief, replies)
        results.append(_score(example, brief, replies))
        wrong = len(results[-1].mistakes)
        print(f"[{number}/{len(examples)}] {example.id}: {wrong} wrong", file=sys.stderr)
    return results, None


def _score(example: Example, brief: TripBrief | None, replies: list[LLMReply]) -> Result:
    return Result(
        example,
        brief,
        compare(example, brief, SCORED_FIELDS),
        compare(example, brief, EXTRA_FIELDS),
        replies,
    )


def _describe_wait(seconds: float | None) -> str:
    if seconds is None:
        return ", and the provider did not say how long to wait"
    return f", and the provider asks to wait {math.ceil(seconds / 60)} min"


def compare(
    example: Example, brief: TripBrief | None, fields: tuple[str, ...]
) -> list[Mistake]:
    mistakes = []
    for name in fields:
        expected = getattr(example.expected, name)
        if brief is None:
            mistakes.append(Mistake(name, "no valid answer", expected, None))
            continue
        got = getattr(brief, name)
        if _same(name, expected, got):
            continue
        written = example.as_written.get(name)
        # "is None" and not "not expected": 0 children is a real value.
        if expected is None or expected == []:
            kind = "invented"
        elif got is None or got == []:
            kind = "missed"
        elif written and _same(name, written, got):
            kind = "right place, customer's spelling"
        else:
            kind = "wrong value"
        mistakes.append(Mistake(name, kind, expected, got))
    return mistakes


def _same(name: str, expected: Any, got: Any) -> bool:
    if name in PLACES and expected is not None and got is not None:
        return _simplify(expected) == _simplify(got)
    if name == "child_ages":
        return sorted(expected) == sorted(got)
    return expected == got


def _simplify(place: str) -> str:
    """Ignore capitals, accents and extra spaces."""
    letters = unicodedata.normalize("NFD", place.casefold())
    return " ".join("".join(c for c in letters if not unicodedata.combining(c)).split())


def build_report(
    model: str, results: list[Result], total: int, stopped: str | None = None
) -> str:
    """Write the report in Markdown, which GitHub shows as tables."""
    lines = [f"# Wijha evaluation: {model}", ""]
    if stopped:
        lines += [
            f"**Incomplete run: {len(results)} of {total} messages.** "
            f"It stopped at {stopped}. Do not use these numbers as a score. "
            "To finish it later, run the same command with --resume.",
            "",
        ]
    if not results:
        return "\n".join(lines)

    fields = len(results) * len(SCORED_FIELDS)
    wrong = sum(len(result.mistakes) for result in results)
    empty = sum(
        getattr(result.example.expected, name) is None
        for result in results
        for name in SCORED_FIELDS
    )
    invented = sum(m.kind == "invented" for r in results for m in r.mistakes)
    accuracy = (fields - wrong) / fields
    seconds = sorted(result.seconds for result in results)
    # 19th of 20 in order: only the slowest 5% are above it.
    slowest = seconds[math.ceil(0.95 * len(seconds)) - 1]
    replies = [reply for result in results for reply in result.replies]

    lines += [
        "| Number | Result | Target |",
        "| --- | --- | --- |",
        f"| Field accuracy | {accuracy:.1%} ({fields - wrong} of {fields}) "
        f"| at least {TARGET_ACCURACY:.0%} |",
        f"| Invented values | {_rate(invented, empty)} | under {TARGET_INVENTED:.0%} |",
        # An empty brief gets this score without reading anything.
        f"| Accuracy of a brief left empty | {empty / fields:.1%} | for comparison |",
        f"| Time per message, median | {median(seconds):.1f} s | |",
        f"| Time per message, 95th percentile | {slowest:.1f} s | |",
        f"| Tokens read | {sum(r.input_tokens for r in replies)} | |",
        f"| Tokens written | {sum(r.output_tokens for r in replies)} | |",
        f"| Requests | {len(replies)} | |",
        "",
    ]
    lines += _accuracy_table("Language", results, lambda r: r.example.expected.language)
    lines += _accuracy_table("Type of message", results, lambda r: r.example.type)

    lines += ["| Field | Mistakes |", "| --- | --- |"]
    for name in SCORED_FIELDS:
        count = sum(m.field == name for r in results for m in r.mistakes)
        lines.append(f"| {name} | {count} of {len(results)} |")
    for name in EXTRA_FIELDS:
        count = sum(m.field == name for r in results for m in r.extra_mistakes)
        lines.append(f"| {name} (not in the score) | {count} of {len(results)} |")

    lines += ["", "## Mistakes, grouped by kind", ""]
    found = [
        (result.example, mistake)
        for result in results
        for mistake in result.mistakes + result.extra_mistakes
    ]
    if not found:
        lines.append("None.")
    for kind in sorted({mistake.kind for _, mistake in found}):
        lines += [f"### {kind.capitalize()}", ""]
        lines += ["| Message | Type | Field | Expected | Model |", "| --- | --- | --- | --- | --- |"]
        lines += [
            f"| {example.id} | {example.type} | {m.field} | {_show(m.expected)} | {_show(m.got)} |"
            for example, m in found
            if m.kind == kind
        ]
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _accuracy_table(
    title: str, results: list[Result], group_of: Callable[[Result], str]
) -> list[str]:
    lines = [f"| {title} | Messages | Accuracy |", "| --- | --- | --- |"]
    for group in sorted({group_of(result) for result in results}):
        members = [result for result in results if group_of(result) == group]
        fields = len(members) * len(SCORED_FIELDS)
        right = fields - sum(len(result.mistakes) for result in members)
        lines.append(f"| {group} | {len(members)} | {_rate(right, fields)} |")
    return lines + [""]


def _rate(count: int, total: int) -> str:
    return f"{count / total:.1%} ({count} of {total})" if total else "none to count"


def _show(value: Any) -> str:
    if value is None or value == []:
        return "empty"
    # A | or a line break written by the model would break the table.
    return " ".join(str(value).split()).replace("|", "\\|")


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure a model on labelled messages.")
    parser.add_argument("--provider", choices=["hosted", "local"], help="default: .env")
    parser.add_argument("--only", nargs="+", metavar="ID", help="use only these messages")
    parser.add_argument(
        "--resume", action="store_true", help="keep the answers of the last run"
    )
    parser.add_argument("--report", type=Path, help="also save the report in this file")
    arguments = parser.parse_args()

    # Windows can use an encoding without Arabic letters.
    sys.stdout.reconfigure(encoding="utf-8")

    examples = load_examples()
    if arguments.only:
        unknown = set(arguments.only) - {example.id for example in examples}
        if unknown:
            parser.error(f"unknown message: {', '.join(sorted(unknown))}")
        examples = [example for example in examples if example.id in arguments.only]

    settings = Settings()
    if (arguments.provider or settings.llm_provider) == "local":
        client = PacedClient(create_local_client(settings))
    else:
        try:
            hosted = create_hosted_client(settings)
        except ValueError as error:
            parser.error(str(error))
        client = PacedClient(hosted, HOSTED_REQUESTS, HOSTED_TOKENS)

    saved = SavedRun(client.model, resume=arguments.resume)
    results, stopped = evaluate(client, examples, saved=saved)
    report = build_report(client.model, results, len(examples), stopped)
    print(report)
    if arguments.report:
        arguments.report.write_text(report, encoding="utf-8")

    # A low score is a result, not a failure. Only an unfinished run is an error.
    return 1 if stopped else 0


if __name__ == "__main__":
    sys.exit(main())
