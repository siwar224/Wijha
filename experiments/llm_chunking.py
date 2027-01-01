"""Experiment: an LLM decides where to cut one document, and the code does the cutting.

    python -m experiments.llm_chunking student enrolment

The model only gives line numbers and titles. The code copies the lines, so the model
cannot change a word. Nothing in chunks/, index/ or app/ is changed: the results go to
experiments/results/, which Git ignores.
"""

import re
import sys
import time
from pathlib import Path
from typing import Any, NamedTuple

from pydantic import BaseModel, ConfigDict, ValidationError

from app.config import Settings
from dashboard.models import MODELS, create_client
from dashboard.usage import Recorder

ROOT = Path(__file__).parent.parent
RESULTS = Path(__file__).parent / "results"
PROMPT_FILE = Path(__file__).parent / "llm_chunking_prompt.txt"
DOCUMENTS = {
    "enrolment": "scheda_informativa_visto_studio_immatricolazione_ENG_FRA_"
    "Study University Enrolment.pdf",
    "student": "scheda_informativa_visto_studio_ENG_FRA_student.pdf",
    "tourism": "scheda_informativa_visto_turismo-ENG-FRA.pdf",
    "photo": "Annex_A-Photograph_Guidelines.pdf",
    "contacts": "Contacts – Ambasciata d'Italia Tunisi.html",
    "cost": "Cost for a visa and how to pay – Ambasciata d'Italia Tunisi.html",
}

PAGE_MARK = re.compile(r"===== .+?(?:, page (\d+))? =====")
RUNS = 2
# The limit is 8,000 tokens per minute. Wait if less than this is left.
TOKENS_NEEDED = 6000


class Line(NamedTuple):
    number: int
    page: int
    text: str


class Cut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first_line: int
    last_line: int
    title: str


class Cuts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunks: list[Cut]

    @classmethod
    def model_json_schema(cls, *args: Any, **kwargs: Any) -> dict[str, Any]:
        # The client only understands flat models, so Cut is written inside.
        return {
            "type": "object",
            "properties": {"chunks": {"type": "array", "items": Cut.model_json_schema()}},
        }


class Run(BaseModel):
    """One complete run, with its real numbers."""

    chunks: list[Cut]
    # The problems of each refused answer. Empty if the first answer was valid.
    refused: list[list[str]]
    requests: int
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    seconds: float
    cost: float


def parsed_file(key: str) -> Path:
    return ROOT / "parsed" / "italy" / f"{DOCUMENTS[key]}.txt"


def results_folder(key: str) -> Path:
    return RESULTS / key


def read_lines(file: Path) -> list[Line]:
    lines: list[Line] = []
    page = 0
    for text in file.read_text(encoding="utf-8").split("\n"):
        if mark := PAGE_MARK.fullmatch(text):
            page = int(mark[1] or 0)
        elif text.strip():
            lines.append(Line(len(lines) + 1, page, text))
    return lines


def number_lines(lines: list[Line]) -> str:
    parts = []
    page = 0
    for line in lines:
        if line.page != page:
            page = line.page
            parts.append(f"--- page {page} ---")
        parts.append(f"{line.number} [{len(line.text)}] {line.text}")
    return "\n".join(parts)


def find_problems(cuts: list[Cut], total: int) -> list[str]:
    """A line that is missing or repeated makes the answer invalid."""
    problems = []
    expected = 1
    for cut in cuts:
        if cut.first_line != expected:
            problems.append(f"A chunk starts at line {cut.first_line} instead of {expected}.")
        if cut.last_line < cut.first_line:
            problems.append(f"A chunk ends at line {cut.last_line}, before its start.")
        if not cut.title.strip():
            problems.append(f"The chunk that starts at line {cut.first_line} has no title.")
        expected = cut.last_line + 1
    if expected != total + 1:
        problems.append(f"The last chunk ends at line {expected - 1} instead of {total}.")
    return problems


def wait_for_tokens(recorder: Recorder) -> None:
    window = recorder.tokens_per_minute
    if window and window.remaining < TOKENS_NEEDED:
        # Only until enough is free again: the count goes up little by little.
        missing = (TOKENS_NEEDED - window.remaining) / window.limit * 60
        time.sleep(missing + 1)


def run_once(lines: list[Line]) -> Run:
    model = MODELS["qwen"]
    recorder = Recorder()
    client = create_client(model, Settings(), recorder)
    rules = PROMPT_FILE.read_text(encoding="utf-8")
    refused: list[list[str]] = []
    system = rules
    # One more try if the answer is invalid.
    for attempt in range(2):
        if attempt:
            wait_for_tokens(recorder)
        reply = client.complete(system, number_lines(lines), Cuts)
        try:
            chunks = Cuts.model_validate_json(reply.text).chunks
            problems = find_problems(chunks, len(lines))
        except ValidationError:
            problems = ["It was not the JSON object that was asked for."]
        if not problems:
            wait_for_tokens(recorder)
            return Run(
                chunks=chunks,
                refused=refused,
                requests=recorder.requests,
                input_tokens=recorder.input_tokens,
                output_tokens=recorder.output_tokens,
                cached_tokens=recorder.cached_tokens,
                seconds=recorder.seconds,
                cost=model.cost(
                    recorder.input_tokens, recorder.output_tokens, recorder.cached_tokens
                ),
            )
        refused.append(problems)
        print("REFUSED ", *problems)
        system = rules + "\nYour previous answer was refused:\n- " + "\n- ".join(problems)
    raise SystemExit("The model gave two invalid answers: no result for this run.")


def main() -> None:
    for key in sys.argv[1:]:
        lines = read_lines(parsed_file(key))
        folder = results_folder(key)
        folder.mkdir(parents=True, exist_ok=True)
        for number in range(1, RUNS + 1):
            file = folder / f"run_{number}.json"
            if file.exists():
                print(f"KEPT     {key} {file.name}: already done, no new call")
                continue
            run = run_once(lines)
            file.write_text(run.model_dump_json(indent=1), encoding="utf-8")
            print(
                f"OK       {key} {file.name}: {len(run.chunks)} chunks, {run.requests} "
                f"request(s), {run.input_tokens} + {run.output_tokens} tokens"
            )


if __name__ == "__main__":
    main()
