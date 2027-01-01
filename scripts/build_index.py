"""Turn every document in documents/ into chunks and vectors, saved in index/.

    python -m scripts.build_index

Run it again after adding, changing or removing a document. The text of the chunks is
sent to Cloudflare, which makes the vectors.
"""

import sys
from pathlib import Path

from app.config import Settings
from app.llm.base import LLMError
from app.rag.chunking import chunk_pages
from app.rag.embeddings import MODEL, CloudflareEmbedder
from app.rag.loaders import LOADERS, DocumentError, load_document
from app.rag.schemas import Chunk
from app.rag.store import save_index
from app.rag.visas import find_label_problem
from scripts.chunk_documents import print_problems
from scripts.parse_documents import DOCUMENTS, ROOT, find_documents
from scripts.try_embeddings import explain

INDEX = ROOT / "index" / "index.json"


def read_chunks(documents: Path) -> tuple[list[Chunk], int]:
    """Cut every document. Also return the number of documents that failed."""
    chunks: list[Chunk] = []
    failed = 0
    for file in find_documents(documents):
        if file.suffix.lower() not in LOADERS:
            print(f"SKIPPED  {file.name}: this format is not supported")
            continue
        try:
            found = chunk_pages(load_document(file))
        except DocumentError as error:
            failed += 1
            print(f"FAILED   {error}")
            continue
        chunks += found
        print(f"OK       {file.name}: {len(found)} chunk(s)")
        print_problems(found)
        if problem := find_label_problem(file.name):
            print(f"WARNING  {file.name}: {problem}")
    return chunks, failed


def build(embedder: CloudflareEmbedder, documents: Path = DOCUMENTS, file: Path = INDEX) -> int:
    """Return 0 if the index was saved, 1 if not. The old index stays if it fails."""
    chunks, failed = read_chunks(documents)
    # An index without one of the documents would give wrong answers in silence.
    if failed:
        print(f"NOT SAVED: {failed} document(s) failed. Fix or remove them, then try again.")
        return 1
    if not chunks:
        print(f"NOT SAVED: no document found in {documents}")
        return 1

    try:
        vectors = embedder.embed([chunk.text for chunk in chunks])
    except LLMError as error:
        print(f"NOT SAVED: {explain(error)}")
        return 1

    save_index(chunks, vectors, MODEL, file)
    print(f"SAVED    {len(chunks)} chunk(s), {len(vectors[0])} numbers each -> {file}")
    return 0


def main() -> int:
    try:
        embedder = CloudflareEmbedder(Settings())
    except ValueError as error:
        print(f"NOT SAVED: {error}")
        return 1
    return build(embedder)


if __name__ == "__main__":
    # An older Windows terminal cannot print Arabic: show "?" instead of stopping.
    sys.stdout.reconfigure(errors="replace")
    sys.exit(main())
