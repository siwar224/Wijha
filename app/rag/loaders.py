"""Turn a document into clean text. This is the only file other code needs to call.

    pages = load_document(Path("documents/italy/visa-tourism.pdf"))

To support another format, write its function and add it to LOADERS.
"""

import zipfile
from collections.abc import Callable
from pathlib import Path
from xml.etree.ElementTree import ParseError

import pypdfium2 as pdfium

from app.rag.cleaning import clean_text, join_cut_lines
from app.rag.examples import take_examples
from app.rag.pdf import pieces_to_text, read_pieces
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
    pages, empty = [], []
    try:
        with pdfium.PdfDocument(path) as pdf:
            for number, page in enumerate(pdf, start=1):
                examples, pieces = take_examples(page, read_pieces(page), path.name, number)
                text = join_cut_lines(pieces_to_text(pieces))
                # The examples come last, so that they do not cut a sentence in two.
                references = "\n".join(example.line for example in examples)
                text = f"{text}\n\n{references}".strip()
                if text:
                    pages.append(
                        Page(source=path.name, number=number, text=text, examples=examples)
                    )
                else:
                    empty.append(str(number))
    except pdfium.PdfiumError as error:
        # For example: the file is damaged, or it is protected by a password.
        raise DocumentError(f"{path.name}: the PDF cannot be read ({error})") from error

    # Refuse the document rather than lose a page without telling anyone.
    if empty:
        raise DocumentError(
            f"{path.name}: no text on page {', '.join(empty)}. It is blank or an image"
        )
    if not pages:
        raise DocumentError(f"{path.name}: the PDF has no pages")
    return pages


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
