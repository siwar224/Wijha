"""Run the real search and keep what explains its result.

search() gives the chunks in order. This file adds the chunks it left out, and why,
without changing the search itself.
"""

from pydantic import BaseModel

from app.rag.embeddings import Vector
from app.rag.language import Language, find_language
from app.rag.schemas import Chunk
from app.rag.search import RESULTS, Embedder, search, similarity
from app.rag.store import Index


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
    total_chunks: int
    results: list[RankedChunk]


class _Recorder:
    """Passes the question on to the real embedder and remembers its vector."""

    def __init__(self, embedder: Embedder) -> None:
        self._embedder = embedder
        self.vector: Vector = []

    def embed(self, texts: list[str]) -> list[Vector]:
        vectors = self._embedder.embed(texts)
        [self.vector] = vectors
        return vectors


def explain_search(question: str, embedder: Embedder, index: Index) -> SearchReport:
    recorder = _Recorder(embedder)
    # Ask for every chunk, to also see what came just after the ones that are returned.
    found = search(question, recorder, index, limit=len(index.entries)) if index.entries else []
    results = [
        RankedChunk(rank=rank, score=item.score, returned=rank <= RESULTS, chunk=item.chunk)
        for rank, item in enumerate(found, start=1)
    ]

    vectors = {_key(entry.chunk): entry.vector for entry in index.entries}
    shown = {_key(result.chunk): result for result in results}
    for entry in index.entries:
        if _key(entry.chunk) in shown:
            continue
        # The search leaves a chunk out only when a kept one is its translation.
        twin = max(
            (
                result
                for result in results
                if result.chunk.source == entry.chunk.source
                and result.chunk.language != entry.chunk.language
            ),
            key=lambda result: similarity(vectors[_key(result.chunk)], entry.vector),
        )
        score = similarity(recorder.vector, entry.vector)
        twin.hidden_translations.append(HiddenChunk(score=score, chunk=entry.chunk))

    return SearchReport(
        question=question,
        language=find_language(question),
        model=index.model,
        limit=RESULTS,
        total_chunks=len(index.entries),
        results=results,
    )


def _key(chunk: Chunk) -> tuple[str, int]:
    return chunk.source, chunk.number
