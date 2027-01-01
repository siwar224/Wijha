"""Turn a document into clean text. This is the only file other code needs to call.

    pages = load_document(Path("documents/italy/visa-tourism.pdf"))

To support another format, write its function and add it to LOADERS.
"""

import zipfile
from collections.abc import Callable
from pathlib import Path
from xml.etree.ElementTree import ParseError

from pypdf import PdfReader
from pypdf.errors import DependencyError, PyPdfError

from app.rag.cleaning import clean_text, join_cut_lines
from app.rag.schemas import Page
from app.rag.web_page import decode_html, html_to_text
from app.rag.word import word_to_text


class DocumentError(Exception):
    """The document cannot be read. The message says which one and why."""


def load_document(path: Path) -> list[Page]:
    loader = LOADERS.get(path.suffix.lower())
    if loader is None:
        raise DocumentError(f"{path.name}: this format is not supported")
    if not path.is_file():
        raise DocumentError(f"{path.name}: the file does not exist")
    return loader(path)


def load_pdf(path: Path) -> list[Page]:
    try:
        reader = PdfReader(path)
        if reader.is_encrypted and not reader.decrypt(""):
            raise DocumentError(f"{path.name}: the PDF is protected by a password")
        texts = [join_cut_lines(clean_text(page.extract_text())) for page in reader.pages]
    except DependencyError as error:
        raise DocumentError(f"{path.name}: the PDF is encrypted, save a copy first") from error
    except PyPdfError as error:
        raise DocumentError(f"{path.name}: the PDF cannot be read ({error})") from error

    if not texts:
        raise DocumentError(f"{path.name}: the PDF has no pages")
    # Refuse the document rather than lose a page without telling anyone.
    if empty := [str(number) for number, text in enumerate(texts, start=1) if not text]:
        raise DocumentError(
            f"{path.name}: no text on page {', '.join(empty)}. It is blank or an image"
        )
    return [
        Page(source=path.name, number=number, text=text)
        for number, text in enumerate(texts, start=1)
    ]


def load_web_page(path: Path) -> list[Page]:
    return single_page(path, html_to_text(decode_html(path.read_bytes())))


def load_word(path: Path) -> list[Page]:
    try:
        text = word_to_text(path)
    except (zipfile.BadZipFile, KeyError, ParseError) as error:
        raise DocumentError(f"{path.name}: this is not a valid Word file") from error
    return single_page(path, text)


def single_page(path: Path, text: str) -> list[Page]:
    """For formats without fixed pages: the whole document is one Page."""
    text = clean_text(text)
    if not text:
        raise DocumentError(f"{path.name}: no text was found")
    return [Page(source=path.name, text=text)]


LOADERS: dict[str, Callable[[Path], list[Page]]] = {
    ".pdf": load_pdf,
    ".html": load_web_page,
    ".htm": load_web_page,
    ".docx": load_word,
}
