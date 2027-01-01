"""What the dashboard knows about each document.

Nothing is stored here. Every value comes from the file itself, from running the real
parsing and chunking on it, or from the files that the scripts leave behind.
"""

import hashlib
import io
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal

import pypdfium2 as pdfium

from app.rag.chunking import chunk_pages
from app.rag.loaders import LOADERS, DocumentError, load_document
from app.rag.schemas import Chunk, Page
from scripts.parse_documents import find_documents, output_path

Status = Literal["indexed", "outdated", "not_indexed", "failed", "unsupported"]

# Documents added from the dashboard go here, inside the documents folder.
UPLOADS = "uploads"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024

# The PDF library cannot do two things at once, and FastAPI answers several requests
# at the same time.
_pdf_lock = threading.Lock()


class UploadRefused(Exception):
    """The file was not added. The message says why."""


@dataclass(frozen=True)
class Folders:
    """Where the scripts read and write. The tests use temporary folders."""

    documents: Path
    parsed: Path
    chunks: Path
    index: Path


@dataclass(frozen=True)
class Parsed:
    """The result of one real run on one version of a file."""

    pages: list[Page]
    chunks: list[Chunk]
    error: str | None
    parsed_at: datetime
    parsing_ms: float
    chunking_ms: float


def document_id(file: Path, folders: Folders) -> str:
    """The same file always gets the same ID, and the ID says nothing about the disk."""
    inside = file.relative_to(folders.documents).as_posix()
    return hashlib.sha256(inside.encode()).hexdigest()[:12]


def list_files(folders: Folders) -> dict[str, Path]:
    """Every document by ID. An address can only name one of these, never another file."""
    if not folders.documents.is_dir():
        return {}
    return {document_id(file, folders): file for file in find_documents(folders.documents)}


def is_supported(file: Path) -> bool:
    return file.suffix.lower() in LOADERS


def parse(file: Path) -> Parsed:
    """Parse and cut the document, or reuse the result if the file did not change."""
    details = file.stat()
    return _parse_version(file, details.st_mtime_ns, details.st_size)


@lru_cache(maxsize=64)
def _parse_version(file: Path, modified: int, size: int) -> Parsed:
    started_at = datetime.now(UTC)
    pages: list[Page] = []
    error = None
    with _pdf_lock:
        start = time.perf_counter()
        try:
            pages = load_document(file)
        except DocumentError as problem:
            error = str(problem)
        parsing_ms = (time.perf_counter() - start) * 1000

    start = time.perf_counter()
    chunks = chunk_pages(pages) if pages else []
    chunking_ms = (time.perf_counter() - start) * 1000
    return Parsed(pages, chunks, error, started_at, parsing_ms, chunking_ms)


def find_status(file: Path, indexed: list[Chunk]) -> Status:
    """Compare the document as it is now with what the search uses."""
    if not is_supported(file):
        return "unsupported"
    parsed = parse(file)
    if parsed.error:
        return "failed"
    saved = [chunk for chunk in indexed if chunk.source == file.name]
    if not saved:
        return "not_indexed"
    return "indexed" if saved == parsed.chunks else "outdated"


def added_at(file: Path) -> datetime:
    """When the file arrived in its folder. On Windows, st_ctime is the creation date."""
    details = file.stat()
    return _date(getattr(details, "st_birthtime", details.st_ctime))


def find_history(file: Path, folders: Folders, status: Status) -> list[tuple[str, datetime]]:
    """The last time of each step, oldest first. Earlier runs are not recorded anywhere."""
    steps = [("added", added_at(file))]
    for step, folder in [("text_saved", folders.parsed), ("chunks_saved", folders.chunks)]:
        output = output_path(file, folders.documents, folder)
        if output.is_file():
            steps.append((step, _date(output.stat().st_mtime)))
    if status in ("indexed", "outdated"):
        steps.append(("indexed", _date(folders.index.stat().st_mtime)))
    if is_supported(file):
        steps.append(("parsed_here", parse(file).parsed_at))
    return sorted(steps, key=lambda step: step[1])


def _date(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, UTC)


def draw_page(file: Path, number: int) -> bytes | None:
    """A picture of one page of the original PDF. None if the page does not exist."""
    with _pdf_lock, pdfium.PdfDocument(file) as pdf:
        if not 1 <= number <= len(pdf):
            return None
        picture = pdf[number - 1].render(scale=2).to_pil()
    output = io.BytesIO()
    picture.convert("RGB").save(output, "JPEG", quality=85)
    return output.getvalue()


def add_document(name: str, content: bytes, folders: Folders) -> Path:
    """Save a new document. It is refused if the parsing cannot read it, because one
    unreadable document stops the whole index from being built."""
    name = name.strip()
    if not name or name != Path(name).name or any(character in '<>:"/\\|?*' for character in name):
        raise UploadRefused("This file name cannot be used.")
    if name.startswith((".", "~$")) or not name.isprintable():
        raise UploadRefused("This file name cannot be used.")
    if Path(name).suffix.lower() not in LOADERS:
        raise UploadRefused(f"This format is not supported. Use {', '.join(LOADERS)}.")
    # The index only keeps the file name, so two documents with one name would be mixed up.
    if name.lower() in {file.name.lower() for file in list_files(folders).values()}:
        raise UploadRefused("A document with this name already exists.")

    file = folders.documents / UPLOADS / name
    file.parent.mkdir(parents=True, exist_ok=True)
    try:
        # "x" never replaces a file.
        with file.open("xb") as output:
            output.write(content)
    except OSError:
        raise UploadRefused("The file could not be saved under this name.") from None
    try:
        error = parse(file).error
    except Exception:
        # A damaged file can fail in ways that the loaders do not expect.
        error = f"{name}: the file cannot be read"
    if error:
        file.unlink()
        raise UploadRefused(error)
    return file
