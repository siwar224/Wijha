"""Run the search evaluation of evals/ and show its result question by question.

The measures are the ones of evals/run_search.py. Nothing here judges an answer, because
that is the work of dashboard/exam.py.
"""

from datetime import UTC, date, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from app.rag.search import RESULTS, Embedder
from app.rag.store import Index
from evals.run_search import (
    Labels,
    Question,
    Result,
    evaluate,
    fingerprint,
    likely_range,
    measure,
    without_searching,
)


class SavedRun(BaseModel):
    """The positions and scores of one run, without the texts."""

    model_config = ConfigDict(extra="forbid")

    ran_at: datetime
    model: str
    chunks_fingerprint: str
    # Question ID -> every chunk with its score, the best first.
    found: dict[str, list[tuple[str, float]]]


class PastRun(BaseModel):
    """What stays of a run when the chunks or the search change, to compare before and after."""

    model_config = ConfigDict(extra="forbid")

    ran_on: date
    model: str
    chunks_fingerprint: str
    chunks: int
    # What was different in this run. None if nobody wrote it down.
    change: str | None = None
    # Question ID -> position of the first right chunk, with the labels of that day.
    # Only the questions that have an answer.
    positions: dict[str, int | None]
    best_scores: dict[str, float]


class History(BaseModel):
    model_config = ConfigDict(extra="forbid")

    runs: list[PastRun]


class Measure(BaseModel):
    questions: int
    hit_1: int
    hit_3: int
    hit_5: int
    # None for the comparison without a search, which has no order.
    mrr: float | None


class RunSummary(BaseModel):
    ran_on: date
    chunks: int
    change: str | None
    all: Measure
    languages: dict[str, Measure]


class Change(BaseModel):
    """A question whose right chunk moved between the last two runs."""

    id: str
    question: str
    before: int | None
    after: int | None


class Comparison(BaseModel):
    runs: list[RunSummary]
    changes: list[Change]


class Summary(BaseModel):
    ran_at: datetime
    model: str
    # The chunks changed since this run.
    outdated: bool
    all: Measure
    hit_1_range: tuple[float, float]
    hit_3_range: tuple[float, float]
    languages: dict[str, Measure]
    # The same checks as the report of evals/run_search.py.
    without_debatable: Measure
    accepting_debatable: Measure
    # A fake search that gives the same chunks to everybody. A real one must do better.
    same_for_everybody: Measure


def run_evaluation(
    questions: list[Question],
    labels: Labels,
    embedder: Embedder,
    index: Index,
    file: Path,
    history_file: Path,
) -> None:
    """Search every question and save the result. The last run is replaced, but its
    positions stay in the history if the chunks or the positions changed since."""
    results = evaluate(questions, labels, embedder, index)
    run = SavedRun(
        ran_at=datetime.now(UTC),
        model=index.model,
        chunks_fingerprint=fingerprint(index),
        found={result.question.id: result.found for result in results},
    )
    _write(file, run.model_dump_json())

    history = load_history(history_file)
    last = history.runs[-1] if history.runs else None
    positions = {r.question.id: r.position for r in results if r.label.right}
    if last and (last.chunks_fingerprint, last.model, last.positions) == (
        run.chunks_fingerprint, run.model, positions
    ):  # fmt: skip
        return
    history.runs.append(
        PastRun(
            ran_on=date.today(),
            model=run.model,
            chunks_fingerprint=run.chunks_fingerprint,
            chunks=len(index.entries),
            positions=positions,
            best_scores={r.question.id: round(r.best_score, 3) for r in results},
        )
    )
    _write(history_file, history.model_dump_json(indent=1) + "\n")


def _write(file: Path, text: str) -> None:
    """Write next to the old file, then swap them, so a file is never half written."""
    file.parent.mkdir(parents=True, exist_ok=True)
    new_file = file.with_name(file.name + ".new")
    new_file.write_text(text, encoding="utf-8")
    new_file.replace(file)


def load_history(file: Path) -> History:
    # A damaged history is an error, and not an empty one: writing would then erase it.
    if not file.is_file():
        return History(runs=[])
    return History.model_validate_json(file.read_text(encoding="utf-8"))


def compare(history: History, questions: list[Question]) -> Comparison:
    by_id = {question.id: question for question in questions}
    runs = [
        RunSummary(
            ran_on=run.ran_on,
            chunks=run.chunks,
            change=run.change,
            all=_measure(list(run.positions.values())),
            languages={
                language: _measure(
                    [
                        position
                        for id, position in run.positions.items()
                        if id in by_id and by_id[id].language == language
                    ]
                )
                for language in sorted({question.language for question in questions})
            },
        )
        for run in history.runs
    ]
    changes = []
    if len(history.runs) > 1:
        before, after = (run.positions for run in history.runs[-2:])
        changes = [
            Change(id=id, question=by_id[id].question, before=before[id], after=after[id])
            for id in after
            if id in before and id in by_id and before[id] != after[id]
        ]
    return Comparison(runs=runs, changes=changes)


def load_run(file: Path) -> SavedRun | None:
    """None if there is no usable run: running again is always possible."""
    try:
        return SavedRun.model_validate_json(file.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValidationError):
        return None


def rebuild_results(
    questions: list[Question], labels: Labels, run: SavedRun | None
) -> dict[str, Result]:
    """Put the saved scores next to the labels. Empty if the labels are for other chunks."""
    if run is None or run.chunks_fingerprint != labels.chunks_fingerprint:
        return {}
    by_id = {label.id: label for label in labels.labels}
    return {
        question.id: Result(question, by_id[question.id], run.found[question.id])
        for question in questions
        if question.id in by_id and run.found.get(question.id)
    }


def summarize(results: list[Result], run: SavedRun, index: Index | None) -> Summary | None:
    # Only questions that have an answer in the chunks can be found or missed.
    answered = [result for result in results if result.label.right]
    if not answered:
        return None
    total = _measure([result.position for result in answered])
    accepting = [r for r in results if r.label.right or r.label.also_possible]
    first, three, five = without_searching(answered)
    return Summary(
        ran_at=run.ran_at,
        model=run.model,
        outdated=index is None or fingerprint(index) != run.chunks_fingerprint,
        all=total,
        hit_1_range=likely_range(total.hit_1, total.questions),
        hit_3_range=likely_range(total.hit_3, total.questions),
        languages={
            language: _measure([r.position for r in answered if r.question.language == language])
            for language in sorted({result.question.language for result in answered})
        },
        without_debatable=_measure([r.position for r in answered if not r.label.debatable]),
        accepting_debatable=_measure(
            [r.position_of(r.label.right + r.label.also_possible) for r in accepting]
        ),
        same_for_everybody=Measure(
            questions=len(answered), hit_1=first, hit_3=three, hit_5=five, mrr=None
        ),
    )


def _measure(positions: list[int | None]) -> Measure:
    hit_1, hit_3, hit_5, mrr = measure(positions)
    return Measure(
        questions=len(positions), hit_1=hit_1, hit_3=hit_3, hit_5=hit_5, mrr=mrr
    )


def find_verdict(result: Result) -> str:
    """first, in_top, missed, or no_answer when no chunk has the answer."""
    if not result.label.right:
        return "no_answer"
    if result.position == 1:
        return "first"
    return "in_top" if result.position and result.position <= RESULTS else "missed"
