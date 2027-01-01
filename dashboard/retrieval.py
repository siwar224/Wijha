"""Run the real search and keep what explains its result.

search() gives the chunks in order. This file adds the chunks it left out, and why,
without changing the search itself.
"""

from pydantic import BaseModel

from app.rag.embeddings import Vector
from app.rag.language import Language, find_language
from app.rag.schemas import Chunk
from app.rag.search import (
    RESULTS,
    RESULTS_PER_VISA,
    Embedder,
    choose_best,
    complete_lists,
    search,
    similarity,
)
from app.rag.store import Index
from app.rag.visas import find_label_problem, is_for


class RankedChunk(BaseModel):
    rank: int
    score: float
    # True for the chunks that the search really gives back.
    returned: bool
    chunk: Chunk
    # Translations of this chunk that the search left out, to not say the same thing twice.
    hidden_translations: list["HiddenChunk"] = []


class HiddenChunk(BaseModel):
    score: float
    chunk: Chunk


class SearchReport(BaseModel):
    question: str
    language: Language | None
    model: str
    limit: int
    limit_per_visa: int
    total_chunks: int
    # The visas that the question is about.
    visas: list[str]
    results: list[RankedChunk]
    # The other parts of a cut list. A model that writes an answer receives them too.
    added_parts: list[Chunk]
    # Chunks about another visa, the closest first. The search never looked at them.
    other_visas: list[HiddenChunk]
    # What is wrong with the visa label of a document, if anything.
    label_problems: list[str]


class _Recorder:
    """Passes the question on to the real embedder and remembers its vector."""

    def __init__(self, embedder: Embedder) -> None:
        self._embedder = embedder
        self.vector: Vector = []

    def embed(self, texts: list[str]) -> list[Vector]:
        vectors = self._embedder.embed(texts)
        [self.vector] = vectors
        return vectors


def explain_search(
    question: str, embedder: Embedder, index: Index, visas: set[str]
) -> SearchReport:
    recorder = _Recorder(embedder)
    # Ask for every chunk, to also see what came just after the ones that are returned.
    everything = len(index.entries)
    found = search(question, recorder, index, everything, visas) if everything else []
    best = choose_best(found, visas)
    returned = {_key(item.chunk) for item in best}
    results = [
        RankedChunk(
            rank=rank,
            score=item.score,
            returned=_key(item.chunk) in returned,
            chunk=item.chunk,
        )
        for rank, item in enumerate(found, start=1)
    ]

    vectors = {_key(entry.chunk): entry.vector for entry in index.entries}
    shown = {_key(result.chunk): result for result in results}
    other_visas = []
    for entry in index.entries:
        if _key(entry.chunk) in shown:
            continue
        score = similarity(recorder.vector, entry.vector)
        if not is_for(entry.chunk.source, visas):
            other_visas.append(HiddenChunk(score=score, chunk=entry.chunk))
            continue
        # The other chunks are left out only when a kept one is their translation.
        twin = max(
            (
                result
                for result in results
                if result.chunk.source == entry.chunk.source
                and result.chunk.language != entry.chunk.language
            ),
            key=lambda result: similarity(vectors[_key(result.chunk)], entry.vector),
        )
        twin.hidden_translations.append(HiddenChunk(score=score, chunk=entry.chunk))

    return SearchReport(
        question=question,
        language=find_language(question),
        model=index.model,
        limit=RESULTS,
        limit_per_visa=RESULTS_PER_VISA,
        total_chunks=len(index.entries),
        visas=sorted(visas),
        results=results,
        added_parts=[text.chunk for text in complete_lists(best, index) if text.score is None],
        other_visas=sorted(other_visas, key=lambda hidden: hidden.score, reverse=True),
        label_problems=[
            f"{source}: {problem}."
            for source in sorted({entry.chunk.source for entry in index.entries})
            if (problem := find_label_problem(source))
        ],
    )


def _key(chunk: Chunk) -> tuple[str, int]:
    return chunk.source, chunk.number
