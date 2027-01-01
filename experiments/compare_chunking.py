"""Compare the chunks of the LLM with ours, and write a page to read them side by side.

    python -m experiments.compare_chunking student

Makes no call to a model. Our chunks are computed again in memory and only read.
"""

import re
import sys
from collections import Counter
from html import escape
from typing import NamedTuple

from app.rag.blocks import looks_like_title
from app.rag.chunking import chunk_pages
from app.rag.language import find_language
from app.rag.loaders import load_document
from dashboard.tokens import get_token_counter
from experiments.llm_chunking import (
    DOCUMENTS,
    ROOT,
    Line,
    Run,
    parsed_file,
    read_lines,
    results_folder,
)
from scripts.parse_documents import to_text

POINT = re.compile(r"(\d{1,2})\) ")
LIMIT = 2000


class Piece(NamedTuple):
    title: str
    body: str
    # The title and the text, as the search would read them.
    text: str
    language: str


def find_points(lines: list[Line]) -> dict[str, list[Line]]:
    """The lines of each numbered point: "en list 1, point 11" -> its lines."""
    points: dict[str, list[Line]] = {}
    lists, language, current = 0, "", None
    for line in lines:
        # The title at the bottom of a page is not part of a point, but does not end it.
        if "[image:" in line.text:
            continue
        if line.text.startswith(("PLEASE NOTE", "ATTENTION")) or looks_like_title(line.text):
            current = None
        if match := POINT.match(line.text):
            if match[1] == "1":
                lists += 1
                language = find_language(line.text) or language
            current = f"{language} list {lists}, point {match[1]}"
            points[current] = []
        if current:
            points[current].append(line)
    return points


def describe(name: str, pieces: list[Piece], lines: list[Line]) -> dict[str, str]:
    count = get_token_counter()
    points = find_points(lines)
    cut = [
        point
        for point, its_lines in points.items()
        if not any(all(line.text in piece.body for line in its_lines) for piece in pieces)
    ]
    copies = Counter({line.number: sum(line.text in p.body for p in pieces) for line in lines})
    sizes = [len(piece.text) for piece in pieces]
    return {
        "method": name,
        "chunks": str(len(pieces)),
        "characters, smallest to largest": f"{min(sizes)} to {max(sizes)}",
        f"chunks over {LIMIT} characters": str(sum(size > LIMIT for size in sizes)),
        "tokens of the largest chunk": str(max(count(piece.text) or 0 for piece in pieces)),
        "points cut in two": f"{len(cut)} of {len(points)}: {', '.join(cut) or 'none'}",
        "title in another language than the text": str(
            sum(find_language(piece.title) not in (None, piece.language) for piece in pieces)
        ),
        "lines not found in one piece": str([n for n, copy in copies.items() if not copy]),
        "lines found more than once": str([n for n, copy in copies.items() if copy > 1]),
    }


def card(number: int, piece: Piece) -> str:
    return (
        f"<section><h3>{number}. {escape(piece.title)}</h3><p class=s>{piece.language}, "
        f"{len(piece.text)} characters</p><p class=t>{escape(piece.body)}</p></section>"
    )


def main() -> None:
    key = sys.argv[1]
    lines = read_lines(parsed_file(key))
    pages = load_document(ROOT / "documents" / "italy" / DOCUMENTS[key])
    assert to_text(pages) == parsed_file(key).read_text(encoding="utf-8"), "not the same input"

    ours = []
    for chunk in chunk_pages(pages):
        heading, body = chunk.text.split("\n\n", 1)
        ours.append(Piece(heading, body, chunk.text, chunk.language or "?"))
    runs = [
        Run.model_validate_json((results_folder(key) / f"run_{n}.json").read_text(encoding="utf-8"))
        for n in (1, 2)
    ]
    theirs, copied = [], []
    for cut in runs[0].chunks:
        part = lines[cut.first_line - 1 : cut.last_line]
        copied += part
        body = "\n".join(line.text for line in part)
        language = "fr" if find_language(body) == "fr" else "en"
        theirs.append(Piece(cut.title, body, f"{cut.title}\n\n{body}", language))
    assert copied == lines, "a line was lost, repeated or moved"
    print("Two runs identical:", runs[0].chunks == runs[1].chunks)

    tables = [describe("Ours", ours, lines), describe("LLM", theirs, lines)]
    rows = ""
    for name in tables[0]:
        print(f"{name}: {tables[0][name]} | {tables[1][name]}")
        cells = "".join(f"<td>{escape(table[name])}</td>" for table in tables)
        rows += f"<tr><th>{escape(name)}</th>{cells}</tr>"
    columns = "".join(
        f"<div><h2>{title}</h2>{''.join(card(n, p) for n, p in enumerate(pieces, 1))}</div>"
        for title, pieces in [("Our chunks", ours), ("LLM chunks", theirs)]
    )
    (results_folder(key) / f"comparison_{key}.html").write_text(
        "<!DOCTYPE html><html lang=en><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width'><title>Our chunks and LLM chunks</title>"
        "<style>body{font:16px/1.5 system-ui;margin:24px;background:#faf9f6;color:#222}"
        "table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:6px 10px;"
        "text-align:left}.c{display:grid;grid-template-columns:1fr 1fr;gap:20px}"
        "section{background:#fff;border:1px solid #cbc3e3;border-radius:8px;padding:12px;"
        "margin-bottom:16px}h3{margin:0;font-size:17px}.s{color:#665;margin:4px 0}"
        ".t{white-space:pre-line;overflow-wrap:anywhere;margin:0}</style>"
        f"<h1>{key.capitalize()} PDF: our chunks and the LLM chunks</h1>"
        f"<table>{rows}</table><div class=c>{columns}</div></html>",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
