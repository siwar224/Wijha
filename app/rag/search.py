"""Find the chunks that are closest in meaning to a question.

The question becomes a vector, made by the same model as the chunks. Then plain math
compares it with the saved vectors of the documents for the customer's visa. No model
chooses the chunks.
"""

import math
import re
from typing import Protocol

from pydantic import BaseModel

from app.rag.embeddings import Vector
from app.rag.language import find_language
from app.rag.schemas import Chunk
from app.rag.store import Entry, Index
from app.rag.visas import find_visas, is_for

# How many chunks a search gives back.
RESULTS = 5
# How many for each visa, when the question is about several.
RESULTS_PER_VISA = 4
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


class GivenText(BaseModel):
    """A chunk that the model which writes the answer receives."""

    chunk: Chunk
    # None for a part of a list that came only because the search found another part.
    score: float | None


def similarity(a: Vector, b: Vector) -> float:
    """Cosine similarity: close to 1 for the same meaning, lower for other subjects."""
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.hypot(*a) * math.hypot(*b))


def search(
    question: str,
    embedder: Embedder,
    index: Index,
    limit: int = RESULTS,
    visas: set[str] | None = None,
) -> list[SearchResult]:
    """Give the best chunks, the closest first. The same content never comes twice.

    Without "visas", the words of the question decide which visa it is about.
    """
    [vector] = embedder.embed([question])
    language = find_language(question)
    # The papers of two visas look alike, so a good score does not show the wrong visa.
    if visas is None:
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


def choose_best(found: list[SearchResult], visas: set[str]) -> list[SearchResult]:
    """Keep the best chunks of a whole ranking: 5, or 4 for each visa if there are several.

    Without this, the visa with the most documents takes nearly all the places. A chunk
    that is useful for every visa counts for each of them, but is given once.
    """
    if len(visas) < 2:
        return found[:RESULTS]
    chosen: set[int] = set()
    for visa in visas:
        places = [place for place, item in enumerate(found) if is_for(item.chunk.source, {visa})]
        chosen.update(places[:RESULTS_PER_VISA])
    return [found[place] for place in sorted(chosen)]


# The first line of a chunk says "(part 1 of 3)" when a long list had to be cut.
PART = re.compile(r"^(.*) \(part \d+ of (\d+)\)$")


def complete_lists(found: list[SearchResult], index: Index) -> list[GivenText]:
    """Add the missing parts of every cut list, in order, at the place of its best part.

    A model that receives only some of the parts takes them for the whole list.
    """
    scores = {(item.chunk.source, item.chunk.number): item.score for item in found}
    texts: list[GivenText] = []
    # The lists already given, each with its language.
    given: dict[tuple[str, str, str], str | None] = {}
    for item in found:
        wanted = _find_list(item.chunk)
        if wanted is None:
            texts.append(GivenText(chunk=item.chunk, score=item.score))
            continue
        # The same document with the same number of parts, in another language: a translation.
        translated = any(
            (source, parts) == (wanted[0], wanted[2]) and language != item.chunk.language
            for (source, _, parts), language in given.items()
        )
        if wanted in given or translated:
            continue
        given[wanted] = item.chunk.language
        for entry in index.entries:
            if _find_list(entry.chunk) == wanted:
                score = scores.get((entry.chunk.source, entry.chunk.number))
                texts.append(GivenText(chunk=entry.chunk, score=score))
    return texts


def _find_list(chunk: Chunk) -> tuple[str, str, str] | None:
    """The cut list that this chunk is a part of: its document, title and number of parts."""
    part = PART.match(chunk.text.split("\n", 1)[0])
    return (chunk.source, part[1], part[2]) if part else None


def _is_translation(a: Entry, b: Entry) -> bool:
    return (
        a.chunk.source == b.chunk.source
        and a.chunk.language != b.chunk.language
        and similarity(a.vector, b.vector) >= SAME_CONTENT
    )
