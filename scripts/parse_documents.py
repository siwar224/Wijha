"""Parse every document in documents/ and save the result in parsed/ to check it.

    python -m scripts.parse_documents

To parse only one file or one folder, add its path at the end.
"""

import argparse
import sys
from pathlib import Path

from app.rag.loaders import LOADERS, DocumentError, load_document
from app.rag.schemas import Page

ROOT = Path(__file__).parent.parent
DOCUMENTS = ROOT / "documents"
PARSED = ROOT / "parsed"


def find_documents(path: Path) -> list[Path]:
    if path.is_file():
        return [path]
    return sorted(file for file in path.rglob("*") if file.is_file() and is_document(file, path))


def is_document(file: Path, folder: Path) -> bool:
    # A browser saves the images and code of page.html in a folder "page_files".
    # Word creates "~$name.docx" while a file is open.
    in_page_files = any(
        parent.endswith(("_files", "_fichiers"))
        for parent in file.relative_to(folder).parts[:-1]
    )
    return not in_page_files and not file.name.startswith(("~$", "."))


def to_text(pages: list[Page]) -> str:
    parts = []
    for page in pages:
        title = f"{page.source}, page {page.number}" if page.number else page.source
        parts.append(f"===== {title} =====\n\n{page.text}\n")
    return "\n".join(parts)


def output_path(file: Path, documents: Path, parsed: Path) -> Path:
    """documents/italy/visa.pdf -> parsed/italy/visa.pdf.txt"""
    file, documents = file.resolve(), documents.resolve()
    inside = file.relative_to(documents) if file.is_relative_to(documents) else Path(file.name)
    return parsed / inside.with_name(inside.name + ".txt")


def save_examples(pages: list[Page], folder: Path) -> str:
    """Save the pictures in the folder, and return a summary to print."""
    # Pictures left by an earlier run.
    for old in folder.glob("page-*-example-*.jpg"):
        old.unlink()
    examples = [example for page in pages for example in page.examples]
    if not examples:
        return ""

    folder.mkdir(parents=True, exist_ok=True)
    for example in examples:
        (folder / example.file_name).write_bytes(example.image)
    lines = [f"\n         {len(examples)} picture(s) -> {folder}"]
    if unknown := [
        example.file_name for example in examples if not example.caption and not example.verdict
    ]:
        lines.append(f"\n         No caption found, please check: {', '.join(unknown)}")
    return "".join(lines)


def parse_all(path: Path, documents: Path = DOCUMENTS, parsed: Path = PARSED) -> int:
    """Parse what is in path. Return the number of documents that failed."""
    files = find_documents(path)
    if not files:
        print(f"No document found in {path}")
        return 1

    failed = 0
    for file in files:
        if file.suffix.lower() not in LOADERS:
            print(f"SKIPPED  {file.name}: this format is not supported")
            continue
        output = output_path(file, documents, parsed)
        # Remove the old text first: after a failure it would look like a success.
        output.unlink(missing_ok=True)
        try:
            pages = load_document(file)
        except DocumentError as error:
            failed += 1
            print(f"FAILED   {error}")
            continue
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(to_text(pages), encoding="utf-8")
        characters = sum(len(page.text) for page in pages)
        # visa.pdf.txt -> visa.pdf.images/
        pictures = save_examples(pages, output.with_suffix(".images"))
        print(
            f"OK       {file.name}: {len(pages)} page(s), {characters} characters -> {output}"
            + pictures
        )
    return failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Turn documents into clean text.")
    parser.add_argument("path", nargs="?", type=Path, default=DOCUMENTS)
    sys.exit(1 if parse_all(parser.parse_args().path) else 0)
