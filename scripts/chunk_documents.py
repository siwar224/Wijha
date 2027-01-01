"""Cut every document in documents/ into chunks and save them in chunks/ to check them.

    python -m scripts.chunk_documents

To do only one file or one folder, add its path at the end.
"""

import argparse
import sys
from pathlib import Path

from app.rag.chunking import chunk_pages, find_problems
from app.rag.loaders import LOADERS, DocumentError, load_document
from app.rag.schemas import Chunk
from scripts.parse_documents import DOCUMENTS, ROOT, find_documents, output_path

CHUNKS = ROOT / "chunks"


def describe(chunk: Chunk) -> str:
    """For example: chunk 2, pages 1-2, en, 1229 characters."""
    details = [f"chunk {chunk.number}"]
    if chunk.first_page == chunk.last_page and chunk.first_page:
        details.append(f"page {chunk.first_page}")
    elif chunk.first_page:
        details.append(f"pages {chunk.first_page}-{chunk.last_page}")
    details += [chunk.language or "unknown language", f"{len(chunk.text)} characters"]
    if chunk.images:
        details.append(f"{len(chunk.images)} picture(s)")
    return ", ".join(details)


def print_problems(chunks: list[Chunk]) -> None:
    for chunk in chunks:
        for problem in find_problems(chunk):
            print(f"CHECK    {chunk.source}, chunk {chunk.number}: {problem}")


def chunk_all(path: Path, documents: Path = DOCUMENTS, output_folder: Path = CHUNKS) -> int:
    """Cut what is in path. Return the number of documents that failed."""
    files = find_documents(path)
    if not files:
        print(f"No document found in {path}")
        return 1

    failed = 0
    for file in files:
        if file.suffix.lower() not in LOADERS:
            print(f"SKIPPED  {file.name}: this format is not supported")
            continue
        output = output_path(file, documents, output_folder)
        # Remove the old result first: after a failure it would look like a success.
        output.unlink(missing_ok=True)
        try:
            chunks = chunk_pages(load_document(file))
        except DocumentError as error:
            failed += 1
            print(f"FAILED   {error}")
            continue
        output.parent.mkdir(parents=True, exist_ok=True)
        parts = [f"===== {describe(chunk)} =====\n\n{chunk.text}\n" for chunk in chunks]
        output.write_text("\n".join(parts), encoding="utf-8")
        print(f"OK       {file.name}: {len(chunks)} chunk(s) -> {output}")
        for chunk in chunks:
            print(f"         {describe(chunk)}")
        print_problems(chunks)
    return failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Cut documents into chunks.")
    parser.add_argument("path", nargs="?", type=Path, default=DOCUMENTS)
    sys.exit(1 if chunk_all(parser.parse_args().path) else 0)
