"""Ask the document search every labelled question and count how often it is right.

    python -m evals.run_search                          print the report
    python -m evals.run_search --report evals/search_report.md     also save it

The labels were written before the first run. After a run, do not change a label or
remove a question because it failed: the score would stop meaning anything.
The questions are sent to Cloudflare, which makes their vectors.
"""

import argparse
import hashlib
import json
import math
import sys
from collections.abc import Callable
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from app.config import Settings
from app.llm.base import LLMError
from app.rag.embeddings import MODEL, CloudflareEmbedder
from app.rag.search import RESULTS, Embedder, SearchResult, search
from app.rag.store import Index, IndexNotReady, load_index
from scripts.build_index import INDEX
from scripts.try_embeddings import explain

QUESTIONS_FILE = Path(__file__).parent / "search_questions.jsonl"
LABELS_FILE = Path(__file__).parent / "search_labels.json"


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    language: str
    topic: str
    question: str


class Label(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    # Chunks that answer the question, such as "cost 1". Empty: no chunk answers.
    right: list[str]
    # Chunks that someone else could also accept.
    also_possible: list[str] = []
    # Why someone could disagree with this label.
    debatable: str | None = None


class Labels(BaseModel):
    model_config = ConfigDict(extra="forbid")

    labelled_by: str
    rule: str
    chunks_fingerprint: str
    # Short name -> file name.
    documents: dict[str, str]
    labels: list[Label]


@dataclass
class Result:
    question: Question
    label: Label
    # Every chunk with its score, the best first. A customer would only get the top 5.
    found: list[tuple[str, float]]

    @property
    def best_score(self) -> float:
        return self.found[0][1]

    @property
    def position(self) -> int | None:
        """1 when a right chunk comes first."""
        return self.position_of(self.label.right)

    def position_of(self, chunks: list[str]) -> int | None:
        names = [name for name, _ in self.found]
        return next((n for n, name in enumerate(names, start=1) if name in chunks), None)


class LabelsOutdated(Exception):
    """The labels cannot be used with this index."""


def fingerprint(index: Index) -> str:
    """Changes when a chunk changes: "cost 1" could then be another text."""
    chunks = [entry.chunk for entry in index.entries]
    text = "\n".join(f"{chunk.source}|{chunk.number}|{chunk.text}" for chunk in chunks)
    return hashlib.sha256(text.encode()).hexdigest()


def load_questions(path: Path = QUESTIONS_FILE) -> list[Question]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [Question.model_validate_json(line) for line in lines if line.strip()]


def load_labels(path: Path = LABELS_FILE) -> Labels:
    return Labels.model_validate_json(path.read_text(encoding="utf-8"))


def evaluate(
    questions: list[Question], labels: Labels, embedder: Embedder, index: Index
) -> list[Result]:
    if fingerprint(index) != labels.chunks_fingerprint:
        raise LabelsOutdated("The chunks have changed: check every label before measuring again.")
    by_id = {label.id: label for label in labels.labels}
    if by_id.keys() != {question.id for question in questions}:
        raise LabelsOutdated("Every question needs one label, and every label one question.")

    short_names = {file: name for name, file in labels.documents.items()}
    results = []
    for question in questions:
        # Ask for every chunk, to see how far down a missed one is.
        found = search(question.question, embedder, index, limit=len(index.entries))
        names = [(_name(result, short_names), result.score) for result in found]
        results.append(Result(question, by_id[question.id], names))
    return results


def _name(result: SearchResult, short_names: dict[str, str]) -> str:
    return f"{short_names[result.chunk.source]} {result.chunk.number}"


def measure(positions: list[int | None]) -> tuple[int, int, int, float]:
    """Hit@1, Hit@3, Hit@5 and MRR.

    The MRR only counts the top 3, even if the search returns more: the scores of
    different dates stay comparable.
    """
    found = [position for position in positions if position]
    hit_1, hit_3, hit_5 = (sum(position <= top for position in found) for top in (1, 3, 5))
    mrr = sum(1 / p for p in found if p <= 3) / len(positions) if positions else 0.0
    return hit_1, hit_3, hit_5, mrr


def likely_range(right: int, total: int) -> tuple[float, float]:
    """Where the real rate probably is (95%), after so few questions. Wilson's formula."""
    z = 1.96
    rate = right / total
    middle = rate + z * z / (2 * total)
    margin = z * math.sqrt(rate * (1 - rate) / total + z * z / (4 * total * total))
    size = 1 + z * z / total
    return (middle - margin) / size, (middle + margin) / size


def without_searching(results: list[Result]) -> tuple[int, int, int]:
    """Hit@1, Hit@3 and Hit@5 of a fake search that gives the same answers to everybody.

    It shows how easy the test is. A good search must do clearly better.
    """
    rights = [set(result.label.right) for result in results]
    names = sorted(set().union(*rights))

    def best(size: int) -> int:
        return max(
            sum(not right.isdisjoint(same) for right in rights)
            for same in combinations(names, min(size, len(names)))
        )

    return best(1), best(3), best(5)


def build_report(results: list[Result], model: str) -> str:
    """Write the report in Markdown, which GitHub shows as tables."""
    answered = [result for result in results if result.label.right]
    unanswered = [result for result in results if not result.label.right]
    lines = [
        f"# Search evaluation: {model}",
        "",
        f"{len(answered)} questions have an answer in the chunks, {len(unanswered)} have none. "
        "The labels were written by Claude.",
        "",
        "| Questions | Hit@1 | Hit@3 | Hit@5 | MRR |",
        "| --- | --- | --- | --- | --- |",
        _row("All", answered, lambda r: r.position),
    ]
    for language in sorted({result.question.language for result in answered}):
        members = [result for result in answered if result.question.language == language]
        lines.append(_row(language, members, lambda r: r.position))
    clear = [result for result in answered if not result.label.debatable]
    lines.append(_row("Without the debatable labels", clear, lambda r: r.position))
    accepting = [r for r in results if r.label.right or r.label.also_possible]
    lines.append(
        _row(
            "Accepting the debatable chunks too",
            accepting,
            lambda r: r.position_of(r.label.right + r.label.also_possible),
        )
    )
    total = len(answered)
    same = " | ".join(_rate(count, total) for count in without_searching(answered))
    lines.append(f"| Same chunks for everybody | {same} | |")

    hit1, hit3, *_ = measure([result.position for result in answered])
    low1, high1 = likely_range(hit1, total)
    low3, high3 = likely_range(hit3, total)
    lines += [
        "",
        f"With only {total} questions, the real Hit@1 is probably between {low1:.0%} and "
        f"{high1:.0%}, and the real Hit@3 between {low3:.0%} and {high3:.0%}.",
        "",
        "## Mistakes: the right chunk is not first",
        "",
        "| Question | Right | Position | Top 5 | Debatable |",
        "| --- | --- | --- | --- | --- |",
    ]
    lines += [
        f"| {r.question.id} {_cell(r.question.question)} | {', '.join(r.label.right)} "
        f"| {r.position or 'not found'} | {_top(r)} | {'yes' if r.label.debatable else ''} |"
        for r in answered
        if r.position != 1
    ]

    lines += ["", "## Best scores", "", "| Score | Question | Group | First chunk |"]
    lines.append("| --- | --- | --- | --- |")
    for result in sorted(results, key=lambda r: r.best_score, reverse=True):
        if not result.label.right:
            topic = result.question.topic
            group = "off-topic" if topic == "off_topic" else "visa, but no answer"
        else:
            group = "right chunk first" if result.position == 1 else "wrong chunk first"
        lines.append(
            f"| {result.best_score:.3f} | {result.question.id} | {group} | {result.found[0][0]} |"
        )
    return "\n".join(lines) + "\n"


def _row(name: str, results: list[Result], position: Callable[[Result], int | None]) -> str:
    *hits, mrr = measure([position(result) for result in results])
    rates = " | ".join(_rate(count, len(results)) for count in hits)
    return f"| {name} | {rates} | {mrr:.2f} |"


def _rate(count: int, total: int) -> str:
    return f"{count / total:.0%} ({count} of {total})" if total else "none to count"


def _top(result: Result) -> str:
    return ", ".join(f"{name} ({score:.3f})" for name, score in result.found[:RESULTS])


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure the document search.")
    parser.add_argument("--report", type=Path, help="also save the report in this file")
    parser.add_argument("--details", type=Path, help="save every position and score as JSON")
    arguments = parser.parse_args()

    # Windows can use an encoding without Arabic letters.
    sys.stdout.reconfigure(encoding="utf-8")

    try:
        embedder = CloudflareEmbedder(Settings())
        results = evaluate(load_questions(), load_labels(), embedder, load_index(INDEX, MODEL))
    except LLMError as error:
        print(f"STOPPED: {explain(error)}")
        return 1
    except (ValueError, IndexNotReady, LabelsOutdated) as error:
        print(f"NOT STARTED: {error}")
        return 1

    report = build_report(results, MODEL)
    print(report)
    if arguments.report:
        arguments.report.write_text(report, encoding="utf-8")
    if arguments.details:
        details = [{"id": r.question.id, "position": r.position, "found": r.found} for r in results]
        arguments.details.write_text(json.dumps(details, indent=1), encoding="utf-8")
    # A low score is a result, not a failure.
    return 0


if __name__ == "__main__":
    sys.exit(main())
