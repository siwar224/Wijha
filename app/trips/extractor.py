"""Turn a conversation into a checked trip brief, and deal with failures.

Two kinds of failure need two different answers:
- the call failed (timeout, rate limit, server down): wait, then send it again;
- the call worked but the answer breaks our schema, or the departure is in the past:
  ask again and say what was wrong.
"""

import time
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

from pydantic import ValidationError

from app.llm.base import LLMClient
from app.llm.retries import call_with_retries
from app.trips.questions import QUESTIONS
from app.trips.schemas import Message, TripBrief

PROMPT_FILE = Path(__file__).parent / "prompts" / "extract_v1.txt"

WEEKDAYS = (
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday",
)

# How far the calendar goes, in days: every day for two weeks, then two whole weeks.
CALENDAR_DAYS = (*range(1, 15), 21, 28)


class InvalidOutput(Exception):
    """The model answered twice with something that is not a valid brief."""


def extract_brief(
    client: LLMClient,
    messages: list[Message],
    today: date,
    sleep: Callable[[float], None] = time.sleep,
) -> TripBrief:
    """Return the validated brief, or raise LLMError or InvalidOutput."""
    system = _build_rules(today)
    conversation = _build_conversation(messages)

    def ask(rules: str) -> str:
        return call_with_retries(
            lambda: client.complete(rules, conversation, TripBrief).text, sleep
        )

    first = None
    answer = ask(system)
    try:
        first = TripBrief.model_validate_json(answer)
    except ValidationError as error:
        problems = _describe(error)
    else:
        if not _leaves_in_the_past(first, today):
            return first
        problems = (
            "- start_date: this day is before today. If only the year is wrong, keep "
            "the same day and month, and correct the year of every date."
        )

    answer = ask(system + _build_correction(problems))
    try:
        second = TripBrief.model_validate_json(answer)
    except ValidationError:
        # Only the date of the first answer was wrong, so the rest is still good.
        if first is not None:
            return _without_past_dates(first, today)
        # "from None" drops the Pydantic error, which quotes the customer's words.
        raise InvalidOutput("the model's answer was invalid twice") from None

    # The model often gets only the year wrong. If it now gives another day, it is
    # guessing, so the customer is asked instead.
    if first is not None and not _same_day_and_month(first, second):
        return _without_past_dates(first, today)
    return _without_past_dates(second, today)


def _same_day_and_month(first: TripBrief, second: TripBrief) -> bool:
    if first.start_date is None or second.start_date is None:
        return False
    return (first.start_date.month, first.start_date.day) == (
        second.start_date.month,
        second.start_date.day,
    )


def _leaves_in_the_past(brief: TripBrief, today: date) -> bool:
    return brief.start_date is not None and brief.start_date < today


def _without_past_dates(brief: TripBrief, today: date) -> TripBrief:
    """Empty a departure in the past, so the app asks the customer for it."""
    if not _leaves_in_the_past(brief, today):
        return brief
    changes = {"start_date": None}
    # A return in the past comes from the same mistake.
    if brief.end_date is not None and brief.end_date < today:
        changes["end_date"] = None
    return brief.model_copy(update=changes)


def _build_rules(today: date) -> str:
    rules = PROMPT_FILE.read_text(encoding="utf-8")
    # Not .format(), which would trip over the braces of the JSON examples.
    return rules.replace("{today}", _name_day(today)).replace(
        "{calendar}", _build_calendar(today)
    )


def _build_calendar(today: date) -> str:
    """List the coming days. Models understand "next Friday" but miscount the days."""
    lines = []
    for days in CALENDAR_DAYS:
        when = "tomorrow" if days == 1 else f"in {days} days"
        lines.append(f"{when}: {_name_day(today + timedelta(days=days))}")
    return "\n".join(lines)


def _name_day(day: date) -> str:
    # Not strftime("%A"), which can use the computer's language.
    return f"{WEEKDAYS[day.weekday()]} {day.isoformat()}"


def _build_conversation(messages: list[Message]) -> str:
    lines = []
    for message in messages:
        # The browser sends our questions back, so anyone could change them.
        if message.role == "app" and not _is_our_question(message.text):
            continue
        # One line per message: a line break could be used to fake an (app) line.
        text = " ".join(message.text.split())
        lines.append(f"Message {len(lines) + 1} ({message.role}): {text}")
    return "\n".join(lines)


def _is_our_question(text: str) -> bool:
    """True if the text is made only of sentences from questions.py."""
    for sentences in QUESTIONS.values():
        for sentence in sentences.values():
            text = text.replace(sentence, "")
    return not text.strip()


def _describe(error: ValidationError) -> str:
    """Say which rule was broken, without repeating the values."""
    return "\n".join(
        f"- {'.'.join(map(str, detail['loc'])) or 'the whole answer'}: {detail['msg']}"
        for detail in error.errors(include_input=False, include_url=False)
    )


def _build_correction(problems: str) -> str:
    return (
        "\n# Correction\nYour previous answer to this conversation was refused:\n"
        + problems
        + "\nAnswer again and respect every rule. If a value cannot be valid, use null.\n"
    )
