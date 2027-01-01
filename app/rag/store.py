"""Save the chunks with their vectors in one file, so they are computed only once.

This is the only file that knows how they are kept. With thousands of chunks, a
vector database could replace it without changing the rest.
"""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from app.rag.embeddings import Vector
from app.rag.schemas import Chunk


class IndexNotReady(Exception):
    """The saved index cannot be used. The message says what to do."""


class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The text is kept too: a vector cannot be turned back into words.
    chunk: Chunk
    vector: Vector


class Index(BaseModel):
    """What the file contains."""

    model_config = ConfigDict(extra="forbid")

    # The model that made the vectors. A question must go through the same one.
    model: str
    entries: list[Entry]


def save_index(chunks: list[Chunk], vectors: list[Vector], model: str, file: Path) -> None:
    """Write the chunks and their vectors. The previous index is replaced."""
    # strict: refuse to save if a chunk has no vector, or a vector has no chunk.
    entries = [
        Entry(chunk=chunk, vector=vector)
        for chunk, vector in zip(chunks, vectors, strict=True)
    ]
    index = Index(model=model, entries=entries)

    file.parent.mkdir(parents=True, exist_ok=True)
    # Write next to the old file, then swap them: if the computer stops in the
    # middle, the old index is still complete.
    new_file = file.with_name(file.name + ".new")
    new_file.write_text(index.model_dump_json(), encoding="utf-8")
    new_file.replace(file)


def load_index(file: Path, model: str) -> Index:
    """Read the saved index. The model is the one that will read the questions."""
    try:
        index = Index.model_validate_json(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise IndexNotReady("There is no index yet. Run: python -m scripts.build_index") from None
    except ValidationError:
        # "from None" also hides the details, which repeat the text of the documents.
        raise IndexNotReady(
            "The index cannot be read. Run: python -m scripts.build_index"
        ) from None

    # Vectors from two models cannot be compared: the scores would mean nothing.
    if index.model != model:
        raise IndexNotReady(
            "The index was made by another model. Run: python -m scripts.build_index"
        )
    return index
