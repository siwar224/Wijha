"""Read the text of a Word file (.docx).

A .docx is a zip file. The text is in word/document.xml: <w:p> is a paragraph,
<w:t> a piece of text, and <w:tbl> a table. Footnotes and the header and footer
repeated on each page are in other files, and are not read.
"""

import re
import zipfile
from collections.abc import Iterator
from pathlib import Path
from xml.etree import ElementTree
from xml.etree.ElementTree import Element

from app.rag.tables import Cell, table_to_lines

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
# An older copy of the same text box, kept by Word for old versions.
DUPLICATE = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


def word_to_text(path: Path) -> str:
    with zipfile.ZipFile(path) as file:
        body = ElementTree.fromstring(file.read("word/document.xml")).find(f"{W}body")
        styles = {}
        if "word/styles.xml" in file.namelist():
            styles = style_names(ElementTree.fromstring(file.read("word/styles.xml")))
    return "\n".join(block_lines(body, styles)) if body is not None else ""


def style_names(root: Element) -> dict[str, str]:
    """A French Word writes "Titre1" in the text, but its real name is "heading 1"."""
    names = {}
    for style in root.iter(f"{W}style"):
        name = style.find(f"{W}name")
        if name is not None:
            names[style.get(f"{W}styleId", "")] = name.get(f"{W}val", "").lower()
    return names


def block_lines(parent: Element, styles: dict[str, str]) -> Iterator[str]:
    for block in parent:
        if block.tag == f"{W}p":
            yield paragraph_text(block, styles)
        elif block.tag == f"{W}tbl":
            yield from table_to_lines(table_rows(block, styles))
        else:
            # Some blocks, such as a form field, contain other paragraphs.
            yield from block_lines(block, styles)


def paragraph_text(paragraph: Element, styles: dict[str, str]) -> str:
    text = "".join(pieces(paragraph)).strip()
    properties = paragraph.find(f"{W}pPr")
    if not text or properties is None:
        return text

    style = properties.find(f"{W}pStyle")
    name = styles.get(style.get(f"{W}val", ""), "") if style is not None else ""
    if heading := re.fullmatch(r"heading ([1-9])", name):
        return "#" * int(heading[1]) + " " + text
    if name == "title":
        return "# " + text
    if properties.find(f"{W}numPr") is not None or name.startswith("list "):
        # Word calculates 1, 2, 3 on screen and does not store them in the text.
        return "- " + text
    return text


def pieces(element: Element) -> Iterator[str]:
    """Text of a paragraph. Deleted text (<w:delText>) is left out."""
    for child in element:
        if child.tag == f"{W}t":
            yield child.text or ""
        elif child.tag == f"{W}tab":
            yield " "
        elif child.tag in (f"{W}br", f"{W}cr"):
            yield "\n"
        elif child.tag == f"{W}noBreakHyphen":
            yield "-"
        elif child.tag not in (DUPLICATE, f"{W}pPr"):
            yield from pieces(child)
            if child.tag == f"{W}p":  # A paragraph inside a text box.
                yield "\n"


def inside_table(parent: Element, tag: str) -> Iterator[Element]:
    """Rows of a table, or cells of a row, but not those of a table inside a cell."""
    for child in parent:
        if child.tag == tag:
            yield child
        elif child.tag != f"{W}tbl":
            yield from inside_table(child, tag)


def table_rows(table: Element, styles: dict[str, str]) -> list[list[Cell]]:
    rows = []
    # Column number -> text of the last cell there, for cells merged downwards.
    above: dict[int, str] = {}
    for row in inside_table(table, f"{W}tr"):
        cells = []
        column = 0
        for cell in inside_table(row, f"{W}tc"):
            text = " ".join(block_lines(cell, styles))
            columns = 1
            properties = cell.find(f"{W}tcPr")
            if properties is not None:
                span = properties.find(f"{W}gridSpan")
                if span is not None:
                    columns = int(span.get(f"{W}val", "1"))
                merge = properties.find(f"{W}vMerge")
                # "restart" is the first merged cell. The next ones are empty.
                if merge is not None and merge.get(f"{W}val") != "restart":
                    text = above.get(column, "")
            above[column] = text
            cells.append(Cell(text, columns))
            column += columns
        rows.append(cells)
    return rows
