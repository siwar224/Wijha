"""Ask the document search the 50 questions of ground_truth/ and count how often it is right.

    python -m evals.run_ground_truth
    python -m evals.run_ground_truth --report evals/ground_truth_report.md     also save it

The questions were written without looking at the search, and siwar reviewed the answers.
This file only reads them. ground_truth/ is not in Git because it quotes other people's
documents, so the report has question IDs and scores, but no text.
The questions are sent to Cloudflare, which makes their vectors.
"""

import argparse
import hashlib
import sys
from datetime import UTC, date, datetime
from pathlib import Path

from pydantic import BaseModel

from app.config import Settings
from app.llm.base import LLMError
from app.rag.embeddings import MODEL, CloudflareEmbedder
from app.rag.search import RESULTS, Embedder
from app.rag.store import IndexNotReady, load_index
from evals.run_search import (
    Label,
    Labels,
    LabelsOutdated,
    Question,
    Result,
    evaluate,
    fingerprint,
    likely_range,
    load_labels,
    measure,
    without_searching,
)
from scripts.build_index import INDEX
from scripts.parse_documents import ROOT
from scripts.try_embeddings import explain

TRUTH_FILE = ROOT / "ground_truth" / "ground_truth.json"

class TruthFiles(BaseModel):
    truth: Path
    # The last run, with a copy of the questions and labels it used: the chunk IDs change
    # when the chunks do, so old scores need the old labels.
    run: Path
    used: Path
    # The same for the last run made with other chunks or another search.
    previous_run: Path
    previous_used: Path

    @classmethod
    def in_folder(cls, truth: Path, folder: Path) -> "TruthFiles":
        return cls(
            truth=truth,
            run=folder / "ground_truth_run.json",
            used=folder / "ground_truth_used.json",
            previous_run=folder / "ground_truth_previous_run.json",
            previous_used=folder / "ground_truth_previous_used.json",
        )


# Next to the index, in a folder that Git ignores.
FILES = TruthFiles.in_folder(TRUTH_FILE, INDEX.parent)


class Fact(BaseModel):
    says: str
    # One of these chunks is enough to know this fact.
    any_of_chunk_ids: list[str]


class RelevantChunk(BaseModel):
    chunk_id: str
    # "answers", or "helpful" when the chunk does not answer alone.
    role: str


class TruthQuestion(BaseModel):
    """The part of a question that is needed here. The file has more."""

    id: str
    question: str
    language: str
    kind: str
    answerable_from_originals: str
    answerable_from_chunks: str
    expected_answer: str
    required_facts: list[Fact]
    relevant_chunks: list[RelevantChunk]
    multiple_chunks_necessary: bool
    annotator_note: str

    @property
    def group(self) -> str:
        """searchable, not_in_chunks (the documents know, the chunks do not) or no_answer."""
        if self.answerable_from_chunks != "no":
            return "searchable"
        return "no_answer" if self.answerable_from_originals == "no" else "not_in_chunks"

    @property
    def right(self) -> list[str]:
        return [chunk.chunk_id for chunk in self.relevant_chunks if chunk.role == "answers"]


class Collection(BaseModel):
    chunks: int
    index_sha256: str


class Truth(BaseModel):
    collection: Collection
    questions: list[TruthQuestion]


class TruthRun(BaseModel):
    ran_at: datetime
    model: str
    chunks_fingerprint: str
    # To see later if the questions or the labels changed after the run.
    truth_sha256: str
    # Question ID -> every chunk with its score, the best first.
    found: dict[str, list[tuple[str, float]]]


class Score(BaseModel):
    questions: int
    hit_1: int
    hit_3: int
    hit_5: int
    # None for the comparison without a search, which has no order.
    mrr: float | None


class Complete(BaseModel):
    """How often the first chunks together hold every fact of the answer."""

    questions: int
    # With the first 3 chunks, then with the first 5.
    complete: int
    complete_5: int


class Summary(BaseModel):
    all: Score
    hit_1_range: tuple[float, float]
    hit_3_range: tuple[float, float]
    languages: dict[str, Score]
    same_for_everybody: Score
    every_question: Complete
    several_facts: Complete
    # The facts are in different chunks, so one chunk can never be enough.
    several_chunks: Complete


class Checked:
    """A question with what the search found for it."""

    def __init__(self, question: TruthQuestion, found: list[tuple[str, float]]) -> None:
        self.question = question
        self.result = Result(_question(question), _label(question), found)

    @property
    def top(self) -> list[tuple[str, float]]:
        return self.result.found[:RESULTS]

    @property
    def position(self) -> int | None:
        return self.result.position

    @property
    def missing(self) -> list[Fact]:
        """The facts that are in none of the chunks that the search returns."""
        return self.missing_in(RESULTS)

    def missing_in(self, limit: int) -> list[Fact]:
        names = {name for name, _ in self.result.found[:limit]}
        return [f for f in self.question.required_facts if names.isdisjoint(f.any_of_chunk_ids)]

    @property
    def verdict(self) -> str:
        if self.question.group != "searchable":
            return self.question.group
        if self.position == 1:
            return "first"
        return "in_top" if self.position and self.position <= RESULTS else "missed"


class RunView(BaseModel):
    ran_on: date
    chunks: int
    # Which questions are compared.
    change: str
    all: Score
    languages: dict[str, Score]


class Change(BaseModel):
    id: str
    question: str
    before: int | None
    after: int | None


class Comparison(BaseModel):
    """The last two versions, on the questions that both can answer."""

    runs: list[RunView]
    changes: list[Change]


def sha256(file: Path) -> str:
    return hashlib.sha256(file.read_bytes()).hexdigest()


def load_truth(file: Path = TRUTH_FILE) -> Truth:
    return Truth.model_validate_json(file.read_text(encoding="utf-8"))


def _question(question: TruthQuestion) -> Question:
    return Question(
        id=question.id,
        language=question.language,
        topic=question.kind,
        question=question.question,
    )


def _label(question: TruthQuestion) -> Label:
    return Label(id=question.id, right=question.right)


def run(embedder: Embedder, truth_file: Path, index_file: Path) -> TruthRun:
    truth = load_truth(truth_file)
    index = load_index(index_file, MODEL)
    if sha256(index_file) != truth.collection.index_sha256:
        raise LabelsOutdated("The index changed: the chunk IDs of ground_truth/ must be mapped again.")

    # The IDs are "<file>#<number>", and the search evaluation writes "<name> <number>".
    sources = {entry.chunk.source for entry in index.entries}
    labels = Labels(
        labelled_by="ground_truth",
        rule="",
        chunks_fingerprint=fingerprint(index),
        documents={source: source for source in sources},
        labels=[_label(question) for question in truth.questions],
    )
    results = evaluate([_question(q) for q in truth.questions], labels, embedder, index)
    return TruthRun(
        ran_at=datetime.now(UTC),
        model=index.model,
        chunks_fingerprint=labels.chunks_fingerprint,
        truth_sha256=sha256(truth_file),
        found={
            result.question.id: [(_chunk_id(name), score) for name, score in result.found]
            for result in results
        },
    )


def save(done: TruthRun, files: TruthFiles) -> None:
    """Replace the last run. It becomes the previous one only if the chunks or the order of
    the results changed since, so running twice never erases what "before" was."""
    if files.run.is_file() and files.used.is_file():
        last = TruthRun.model_validate_json(files.run.read_text(encoding="utf-8"))
        if _version(last) != _version(done):
            files.previous_used.write_bytes(files.used.read_bytes())
            files.previous_run.write_bytes(files.run.read_bytes())
    files.used.write_bytes(files.truth.read_bytes())
    files.run.write_text(done.model_dump_json(), encoding="utf-8")


def _version(run: TruthRun) -> tuple[str, str, dict[str, list[str]]]:
    order = {id: [name for name, _ in found] for id, found in run.found.items()}
    return run.model, run.chunks_fingerprint, order


def compare(files: TruthFiles) -> Comparison | None:
    """None if there is no previous run."""
    if not files.previous_run.is_file() or not files.run.is_file():
        return None
    versions = []
    for run_file, used_file in [
        (files.previous_run, files.previous_used),
        (files.run, files.used),
    ]:
        truth = load_truth(used_file)
        done = TruthRun.model_validate_json(run_file.read_text(encoding="utf-8"))
        found = {i.question.id: i for i in check(truth, done) if i.question.group == "searchable"}
        versions.append((truth, done, found))

    before, after = versions[0][2], versions[1][2]
    shared = [id for id in after if id in before]
    runs = []
    for truth, done, found in versions:
        summary = summarize([found[id] for id in shared])
        runs.append(
            RunView(
                ran_on=done.ran_at.date(),
                chunks=truth.collection.chunks,
                change=f"Only the {len(shared)} questions that both versions can answer",
                all=summary.all,
                languages=summary.languages,
            )
        )
    changes = [
        Change(
            id=id,
            question=after[id].question.question,
            before=before[id].position,
            after=after[id].position,
        )
        for id in shared
        if before[id].position != after[id].position
    ]
    return Comparison(runs=runs, changes=changes)


def _chunk_id(name: str) -> str:
    source, number = name.rsplit(" ", 1)
    return f"{source}#{number}"


def check(truth: Truth, run: TruthRun) -> list[Checked]:
    return [Checked(question, run.found[question.id]) for question in truth.questions]


def summarize(checked: list[Checked]) -> Summary:
    searchable = [item for item in checked if item.question.group == "searchable"]
    score = _score(searchable)
    first, three, five = without_searching([item.result for item in searchable])
    return Summary(
        all=score,
        hit_1_range=likely_range(score.hit_1, score.questions),
        hit_3_range=likely_range(score.hit_3, score.questions),
        languages={
            language: _score([i for i in searchable if i.question.language == language])
            for language in sorted({item.question.language for item in searchable})
        },
        same_for_everybody=Score(
            questions=len(searchable), hit_1=first, hit_3=three, hit_5=five, mrr=None
        ),
        every_question=_complete(searchable),
        several_facts=_complete([i for i in searchable if len(i.question.required_facts) > 1]),
        several_chunks=_complete([i for i in searchable if i.question.multiple_chunks_necessary]),
    )


def _score(items: list[Checked]) -> Score:
    hit_1, hit_3, hit_5, mrr = measure([item.position for item in items])
    return Score(questions=len(items), hit_1=hit_1, hit_3=hit_3, hit_5=hit_5, mrr=mrr)


def _complete(items: list[Checked]) -> Complete:
    return Complete(
        questions=len(items),
        complete=sum(not item.missing_in(3) for item in items),
        complete_5=sum(not item.missing_in(5) for item in items),
    )


def build_report(
    checked: list[Checked], summary: Summary, run: TruthRun, comparison: Comparison | None = None
) -> str:
    """Write the report in Markdown, without any text of the questions or the documents."""
    short = {file: name for name, file in load_labels().documents.items()}

    def name(chunk_id: str) -> str:
        source, number = chunk_id.rsplit("#", 1)
        return f"{short.get(source, source)} {number}"

    def top(item: Checked) -> str:
        return ", ".join(f"{name(chunk)} ({score:.3f})" for chunk, score in item.top)

    def rate(count: int, total: int) -> str:
        return f"{count / total:.0%} ({count} of {total})" if total else "none to count"

    rows = [
        ("All", summary.all),
        *summary.languages.items(),
        ("Same chunks for everybody", summary.same_for_everybody),
    ]
    low_1, high_1 = summary.hit_1_range
    low_3, high_3 = summary.hit_3_range
    lines = [
        f"# Ground truth evaluation: {run.model}",
        "",
        f"Run on {run.ran_at:%Y-%m-%d}. Ground truth file: {run.truth_sha256[:8]}. "
        "Questions are shown by ID only.",
        "",
        "## Questions with an answer in the chunks",
        "",
        "| Questions | Hit@1 | Hit@3 | Hit@5 | MRR |",
        "| --- | --- | --- | --- | --- |",
    ]
    lines += [
        f"| {title} | {rate(s.hit_1, s.questions)} | {rate(s.hit_3, s.questions)} "
        f"| {rate(s.hit_5, s.questions)} | {'' if s.mrr is None else f'{s.mrr:.2f}'} |"
        for title, s in rows
    ]
    lines += [
        "",
        f"The real Hit@1 is probably between {low_1:.0%} and {high_1:.0%}, and the real Hit@3 "
        f"between {low_3:.0%} and {high_3:.0%}.",
        "",
        "## Is every needed fact in the first chunks?",
        "",
        "| Questions | In the first 3 | In the first 5 |",
        "| --- | --- | --- |",
    ]
    lines += [
        f"| {title} | {rate(c.complete, c.questions)} | {rate(c.complete_5, c.questions)} |"
        for title, c in [
            ("All", summary.every_question),
            ("With several facts", summary.several_facts),
            ("That need several chunks", summary.several_chunks),
        ]
    ]
    lines += [
        "",
        "## Mistakes: the right chunk is not first, or a fact is missing",
        "",
        "| Question | Language | Position | Facts found | Right | First 5 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for item in checked:
        if item.question.group == "searchable" and (item.position != 1 or item.missing):
            total = len(item.question.required_facts)
            lines.append(
                f"| {item.question.id} | {item.question.language} | {item.position or 'not found'} "
                f"| {total - len(item.missing)} of {total} "
                f"| {', '.join(map(name, item.question.right))} | {top(item)} |"
            )
    if comparison:
        lines += ["", "## Before and after", "", f"{comparison.runs[1].change}.", ""]
        lines += ["| Version | Hit@1 | Hit@3 | Hit@5 | MRR |", "| --- | --- | --- | --- | --- |"]
        for version in comparison.runs:
            s = version.all
            lines.append(
                f"| {version.chunks} chunks | {rate(s.hit_1, s.questions)} "
                f"| {rate(s.hit_3, s.questions)} | {rate(s.hit_5, s.questions)} | {s.mrr:.2f} |"
            )
        lines += ["", "| Question | Position before | Position after |", "| --- | --- | --- |"]
        lines += [
            f"| {c.id} | {c.before or 'not found'} | {c.after or 'not found'} |"
            for c in comparison.changes
        ]
    for title, group in [
        ("In the documents, but lost before the search", "not_in_chunks"),
        ("No answer in the documents", "no_answer"),
    ]:
        lines += ["", f"## {title}", "", "| Question | Language | First 5 |", "| --- | --- | --- |"]
        lines += [
            f"| {item.question.id} | {item.question.language} | {top(item)} |"
            for item in checked
            if item.question.group == group
        ]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure the search with the ground truth.")
    parser.add_argument("--report", type=Path, help="also save the report in this file")
    arguments = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    try:
        done = run(CloudflareEmbedder(Settings()), FILES.truth, INDEX)
    except LLMError as error:
        print(f"STOPPED: {explain(error)}")
        return 1
    except (OSError, ValueError, IndexNotReady, LabelsOutdated) as error:
        print(f"NOT STARTED: {error}")
        return 1

    save(done, FILES)
    checked = check(load_truth(FILES.used), done)
    report = build_report(checked, summarize(checked), done, compare(FILES))
    print(report)
    if arguments.report:
        arguments.report.write_text(report, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
