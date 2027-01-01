"""Write the answer to a question, using only the chunks that the search found.

The model reads the question and the chunks, and gives its answer with quotes. It is
told never to guess, but a rule in a prompt can be broken. So the code checks two things:
- every quote is really in the chunks, word for word. This also gives the source;
- every number in the answer is in the chunks or in the question.
If a check fails, the model gets one more try. After that the customer is sent to the
visa office: an answer that could not be checked is never shown as true.

It is only used by the dashboard, to compare models. The customer page does not use it.
"""

import re
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from app.llm.base import LLMClient
from app.llm.retries import call_with_retries
from app.rag.language import Language, find_language
from app.rag.schemas import Chunk

PROMPT_FILE = Path(__file__).parent / "prompts" / "answer_v1.txt"

LANGUAGE_NAMES: dict[Language, str] = {"fr": "French", "en": "English", "ar": "Arabic"}

# Written here and not by the model, so that they are always the same.
NOT_FOUND: dict[Language, str] = {
    "fr": "Je ne sais pas, veuillez contacter le bureau des visas.",
    "en": "I don't know, please contact the visa office.",
    "ar": "لا أعرف، يُرجى الاتصال بمكتب التأشيرات.",
}
NOT_SETTLED: dict[Language, str] = {
    "fr": "Les documents ne permettent pas de répondre avec certitude. "
    "Veuillez contacter le bureau des visas.",
    "en": "The documents do not fully settle this. Please contact the visa office.",
    "ar": "الوثائق لا تحسم هذه المسألة بالكامل. يُرجى الاتصال بمكتب التأشيرات.",
}
# A long list is cut into chunks, and the search does not always find all of them.
LIST_CUT: dict[Language, str] = {
    "fr": "Une liste du document officiel est plus longue que la partie lue ici : il peut donc "
    "manquer des papiers. Veuillez vérifier la liste complète auprès du bureau des visas.",
    "en": "One list in the official document is longer than the part read here, so some papers "
    "may be missing. Please check the full list with the visa office.",
    "ar": "إحدى القوائم في الوثيقة الرسمية أطول من الجزء المقروء هنا، لذلك قد تنقص بعض الأوراق. "
    "يُرجى التحقق من القائمة الكاملة لدى مكتب التأشيرات.",
}


class ModelAnswer(BaseModel):
    """What the model must give.

    The evidence comes first, so that the model reads before it answers. Groq sorts the
    fields by name, so the names are also in alphabetical order.
    """

    model_config = ConfigDict(extra="forbid")

    evidence: list[str]
    language: Language
    status: Literal["answered", "incomplete", "not_found"]
    text: str


class Source(BaseModel):
    """A chunk that the answer uses, with the words that prove it."""

    chunk: Chunk
    quotes: list[str]


class Answer(BaseModel):
    # "unverified": the model answered, but twice its answer did not pass the checks.
    status: Literal["answered", "incomplete", "not_found", "unverified"]
    language: Language
    # What the customer reads.
    text: str
    # Empty when there is no answer.
    sources: list[Source]


def write_answer(
    client: LLMClient,
    question: str,
    chunks: list[Chunk],
    sleep: Callable[[float], None] = time.sleep,
    compares_visas: bool = False,
) -> Answer:
    """Answer from these chunks only, or send the customer to the visa office.

    "compares_visas" is for a question about two visas: one quote from a cut list is then
    enough to warn the customer.

    Raises LLMError if the model cannot be reached.
    """
    language = find_language(question)
    texts = [_prepare(chunk.text) for chunk in chunks]
    rules = PROMPT_FILE.read_text(encoding="utf-8")
    request = _build_request(question, texts, language)

    def finish(status: str, text: str, sources: list[Source]) -> Answer:
        return Answer(status=status, language=language or "en", text=text, sources=sources)

    correction = ""
    # Without any text there is nothing to ask.
    for _ in range(2 if texts else 0):
        system = rules + correction
        reply = call_with_retries(lambda: client.complete(system, request, ModelAnswer), sleep)
        try:
            found = ModelAnswer.model_validate_json(_without_fence(reply.text))
        except ValidationError:
            correction = _build_correction(["It was not the JSON object that was asked for."])
            continue

        # Our own detection wins. The model only helps for texts such as "Visa ?".
        language = language or found.language
        if found.status == "not_found":
            return finish("not_found", NOT_FOUND[language], [])
        problems = _find_problems(found, question, texts)
        if not problems:
            text = found.text.strip()
            if found.status == "incomplete":
                text += "\n\n" + NOT_SETTLED[language]
            sources = _find_sources(found.evidence, chunks, texts)
            if _uses_a_cut_list(sources, chunks, 1 if compares_visas else 2):
                text += "\n\n" + LIST_CUT[language]
            return finish(found.status, text, sources)
        correction = _build_correction(problems)

    return finish("unverified" if texts else "not_found", NOT_FOUND[language or "en"], [])


# ---------- What the model reads ----------

# "307,000 TND" is 307 dinars: a dinar has three decimals. Most readers, and models,
# would understand 307 thousand.
DINARS = re.compile(r"\b(\d+),(\d{3})(?=\s*TND\b)")
# The name of a picture means nothing to a customer.
IMAGE = re.compile(r" ?\[image: [^\]]*\]")


def _prepare(text: str) -> str:
    def shorten(match: re.Match[str]) -> str:
        decimals = match[2].rstrip("0")
        return f"{match[1]}.{decimals}" if decimals else match[1]

    return DINARS.sub(shorten, IMAGE.sub("", text))


def _build_request(question: str, texts: list[str], language: Language | None) -> str:
    wanted = LANGUAGE_NAMES[language] if language else "the language of the question"
    parts = [f"<text>\n{text}\n</text>" for text in texts]
    # One line, so that the question cannot look like one more text.
    parts.append(f"Question: {' '.join(question.split())}")
    parts.append(f"Write the answer in {wanted}.")
    return "\n\n".join(parts)


def _build_correction(problems: list[str]) -> str:
    return (
        "\n# Correction\nYour previous answer to this question was refused:\n"
        + "\n".join(f"- {problem}" for problem in problems)
        + "\nAnswer again and respect every rule. If the texts do not answer, use not_found.\n"
    )


def _without_fence(text: str) -> str:
    """Some models put the JSON between ``` lines, even when told not to."""
    return re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", text)


# ---------- Checks ----------


def _find_problems(found: ModelAnswer, question: str, texts: list[str]) -> list[str]:
    problems = []
    if not found.text.strip():
        problems.append("The answer is empty.")
    if not found.evidence:
        problems.append("There is no quote, so nothing proves the answer.")
    for quote in found.evidence:
        if _find_text(quote, texts) is None:
            problems.append(f'This quote is not in one of the texts, word for word: "{quote}"')

    known = _read_numbers("\n".join([question, *texts]))
    # "1." at the start of a line only counts the lines of a list.
    answer = re.sub(r"^\s*\d{1,2}[.)]\s", "", found.text, flags=re.MULTILINE)
    for number in sorted(_read_numbers(answer) - known):
        problems.append(f"The number {number} in the answer is not in the texts.")
    return problems


def _find_sources(quotes: list[str], chunks: list[Chunk], texts: list[str]) -> list[Source]:
    """Group the quotes by chunk. The chunks stay in the order of the search."""
    by_chunk: dict[int, list[str]] = {}
    for quote in quotes:
        by_chunk.setdefault(_find_text(quote, texts), []).append(quote)
    return [Source(chunk=chunks[place], quotes=by_chunk[place]) for place in sorted(by_chunk)]


# The first line of a chunk says "(part 1 of 3)" when the document had to be cut there.
PART = re.compile(r"^(.*) \(part \d+ of (\d+)\)$")


def _uses_a_cut_list(sources: list[Source], chunks: list[Chunk], quotes: int) -> bool:
    """True if the answer quotes this many lines of a cut list and the model did not get all of it.

    One line can be a single fact, such as how long a passport must be valid. Then the rest
    of the list does not matter.
    """

    def find_list(chunk: Chunk) -> tuple[str, str, str] | None:
        part = PART.match(chunk.text.split("\n", 1)[0])
        return (chunk.source, part[1], part[2]) if part else None

    given = Counter(find_list(chunk) for chunk in chunks)
    quoted: Counter = Counter()
    for source in sources:
        # Some models put several lines of a list in one quote.
        lines = sum(len(quote.splitlines()) for quote in source.quotes)
        quoted[find_list(source.chunk)] += lines
    return any(
        found and given[found] < int(found[2]) and lines >= quotes
        for found, lines in quoted.items()
    )


def _find_text(quote: str, texts: list[str]) -> int | None:
    """The place of the first text that contains the quote, or None.

    A model can shorten a long quote with "...". Then every part must be in the same text,
    word for word and in the same order.
    """
    parts = [part.strip() for part in re.split(r"\.{3,}|…", _simplify(quote))]
    # Nothing but punctuation proves nothing.
    parts = [part for part in parts if re.search(r"\w", part)]
    if not parts:
        return None
    return next(
        (place for place, text in enumerate(texts) if _has_in_order(_simplify(text), parts)), None
    )


def _has_in_order(text: str, parts: list[str]) -> bool:
    start = 0
    for part in parts:
        place = text.find(part, start)
        if place < 0:
            return False
        start = place + len(part)
    return True


# Typing differences that do not change the words.
SAME_CHARACTERS = str.maketrans(
    {"’": "'", "‘": "'", "“": '"', "”": '"', "■": " "}
    # Every kind of hyphen and dash. A model often writes another one than the document.
    | dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2212", "-")
)


def _simplify(text: str) -> str:
    return " ".join(text.translate(SAME_CHARACTERS).split()).casefold()


# "30 000", "30,000" and "30000" are one number, and so are "68,3" and "68.3".
NUMBER = re.compile(r"(\d{1,3}(?:[., \u00a0\u202f]\d{3})+|\d+)(?:[.,](\d{1,2}))?(?!\d)")
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def _read_numbers(text: str) -> set[str]:
    numbers = set()
    for whole, decimals in NUMBER.findall(text.translate(ARABIC_DIGITS)):
        whole = re.sub(r"\D", "", whole)
        decimals = decimals.rstrip("0")
        numbers.add(f"{whole}.{decimals}" if decimals else whole)
    return numbers
