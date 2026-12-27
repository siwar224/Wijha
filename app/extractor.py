"""Turn a conversation into a checked trip brief, and deal with failures.

Two kinds of failure need two different answers:
- the call failed (timeout, rate limit, server down): wait, then send it again;
- the call worked but the answer breaks our schema: ask again and say what was wrong.
"""

import time
from collections.abc import Callable
from datetime import date
from pathlib import Path

from pydantic import ValidationError

from app.llm.base import LLMClient
from app.llm.retries import call_with_retries
from app.questions import QUESTIONS
from app.schemas import Message, TripBrief

PROMPT_FILE = Path(__file__).parent / "prompts" / "extract_v1.txt"

WEEKDAYS = (
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday",
)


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

    answer = ask(system)
    try:
        return TripBrief.model_validate_json(answer)
    except ValidationError as error:
        correction = _describe(error)

    answer = ask(system + correction)
    try:
        return TripBrief.model_validate_json(answer)
    except ValidationError:
        # "from None" drops the Pydantic error, which quotes the customer's words.
        raise InvalidOutput("the model's answer was invalid twice") from None


def _build_rules(today: date) -> str:
    # Not strftime("%A"), which can use the computer's language.
    day = f"{WEEKDAYS[today.weekday()]} {today.isoformat()}"
    # Not .format(), which would trip over the braces of the JSON examples.
    return PROMPT_FILE.read_text(encoding="utf-8").replace("{today}", day)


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
    problems = [
        f"- {'.'.join(map(str, detail['loc'])) or 'the whole answer'}: {detail['msg']}"
        for detail in error.errors(include_input=False, include_url=False)
    ]
    return (
        "\n# Correction\nYour previous answer to this conversation was refused:\n"
        + "\n".join(problems)
        + "\nAnswer again and respect every rule. If a value cannot be valid, use null.\n"
    )
