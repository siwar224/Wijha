"""Write a page with the chunks before and after a change of the rules, side by side.

    python -m experiments.before_after

Reads the copy in experiments/results/chunks_before/ and the files in chunks/italy/.
"""

import re
from html import escape
from pathlib import Path

from experiments.llm_chunking import RESULTS, ROOT

HEADER = re.compile(r"^===== (chunk .*) =====$", re.MULTILINE)
STYLE = (
    "body{font:16px/1.5 system-ui;margin:24px;background:#faf9f6;color:#222}"
    ".c{display:grid;grid-template-columns:1fr 1fr;gap:20px}section{background:#fff;"
    "border:1px solid #cbc3e3;border-radius:8px;padding:12px;margin-bottom:16px}"
    ".new{border:2px solid #7c5cc4}h3{margin:0 0 6px;font-size:16px}"
    "p{white-space:pre-line;overflow-wrap:anywhere;margin:0}"
)


def read_chunks(file: Path) -> list[tuple[str, str]]:
    parts = HEADER.split(file.read_text(encoding="utf-8"))[1:]
    return [(head, text.strip()) for head, text in zip(parts[::2], parts[1::2], strict=True)]


def show(chunks: list[tuple[str, str]], others: set[str]) -> str:
    return "".join(
        f"<section{'' if text in others else ' class=new'}><h3>{escape(head)}"
        f"{'' if text in others else ' (different)'}</h3><p>{escape(text)}</p></section>"
        for head, text in chunks
    )


def main() -> None:
    body = ""
    for old_file in sorted((RESULTS / "chunks_before").glob("*.txt")):
        old = read_chunks(old_file)
        new = read_chunks(ROOT / "chunks" / "italy" / old_file.name)
        body += f"<h2>{escape(old_file.stem)}: {len(old)} chunks before, {len(new)} after</h2>"
        if old == new:
            body += "<p>No change at all.</p>"
            continue
        body += (
            f"<div class=c><div><h3>Before</h3>{show(old, {text for _, text in new})}</div>"
            f"<div><h3>After</h3>{show(new, {text for _, text in old})}</div></div>"
        )
    (RESULTS / "before_after.html").write_text(
        "<!DOCTYPE html><html lang=en><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width'><title>Chunks before and after</title>"
        f"<style>{STYLE}</style><h1>Chunks before and after</h1>{body}</html>",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
