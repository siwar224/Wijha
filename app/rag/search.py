"""Find the chunks that are closest in meaning to a question.

The question becomes a vector, made by the same model as the chunks. Then plain math
compares it with the saved vectors of the documents for the customer's visa. No model
chooses the chunks.
"""

import math
from typing import Protocol

from pydantic import BaseModel

from app.rag.embeddings import Vector
from app.rag.language import find_language
from app.rag.schemas import Chunk
from app.rag.store import Entry, Index
from app.rag.visas import find_visas, is_for

# How many chunks a search gives back.
RESULTS = 5
# From this score, two chunks of one document in two languages are translations of each
# other. On the first 3 documents, real translations score 0.93 or more, others 0.79 or less.
SAME_CONTENT = 0.88


class Embedder(Protocol):
    """Anything that turns texts into vectors: Cloudflare, or a fake one in the tests."""

    def embed(self, texts: list[str]) -> list[Vector]: ...


class SearchResult(BaseModel):
    chunk: Chunk
    # Close to 1: nearly the same meaning. It compares chunks for one question. It does
    # not prove that the chunk answers the question.
    score: float


def similarity(a: Vector, b: Vector) -> float:
    """Cosine similarity: close to 1 for the same meaning, lower for other subjects."""
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.hypot(*a) * math.hypot(*b))


def search(
    question: str, embedder: Embedder, index: Index, limit: int = RESULTS
) -> list[SearchResult]:
    """Give the best chunks, the closest first. The same content never comes twice."""
    [vector] = embedder.embed([question])
    language = find_language(question)
    # The papers of two visas look alike, so a good score does not show the wrong visa.
    visas = find_visas(question)
    entries = [entry for entry in index.entries if is_for(entry.chunk.source, visas)]
    scored = [(similarity(vector, entry.vector), entry) for entry in entries]

    # Chunks in the language of the question go first, then the closest ones. So when a
    # chunk and its translation meet, the one that stays is the best for this customer.
    scored.sort(key=lambda pair: (pair[1].chunk.language == language, pair[0]), reverse=True)
    kept: list[tuple[float, Entry]] = []
    for score, entry in scored:
        if not any(_is_translation(entry, other) for _, other in kept):
            kept.append((score, entry))

    # The language only chooses between translations. The order depends on the score alone.
    kept.sort(key=lambda pair: pair[0], reverse=True)
    return [SearchResult(chunk=entry.chunk, score=score) for score, entry in kept[:limit]]


def _is_translation(a: Entry, b: Entry) -> bool:
    return (
        a.chunk.source == b.chunk.source
        and a.chunk.language != b.chunk.language
        and similarity(a.vector, b.vector) >= SAME_CONTENT
    )
