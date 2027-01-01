"""Keep the useful text of a web page: no menu, footer, code or share button."""

import re
from html.parser import HTMLParser

from app.rag.blocks import looks_like_title
from app.rag.tables import Cell, table_to_lines

IGNORED = {"script", "style", "noscript", "template", "svg", "title", "nav", "footer",
           "aside", "button", "select"}  # fmt: skip
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
# Many sites write a title as a short line in bold. It goes below the real ones, h1 to h6.
BOLD = {"b", "strong"}
BOLD_TITLE = "#" * 7 + " "
# These tags start a new line. Others, such as <b> or <a>, stay inside a sentence.
BLOCKS = HEADINGS | {"p", "div", "section", "article", "main", "header", "ul", "ol", "li",
                     "br", "hr", "dl", "dt", "dd", "blockquote", "caption"}  # fmt: skip
# Browsers refuse larger values too. Without a limit, one wrong number fills the memory.
MAX_MERGED = 1000

# "Share on Facebook", "Partager sur WhatsApp", "Condividi su X", or "Share" alone.
SHARE_BUTTON = (
    r"(?:share|partager|condividi)"
    r"(?: (?:this page|cette page|questa pagina))?"
    r"(?: (?:on|via|by|sur|par|su|tramite) "
    r"(?:facebook|twitter|x|whatsapp|linkedin|telegram|messenger|instagram|pinterest"
    r"|e-?mail|social media|social networks|les réseaux sociaux|i social|social network))?"
)
# One or more buttons and nothing else, so that a real sentence is never removed.
SHARE_LINE = re.compile(rf"(?:- )?{SHARE_BUTTON}(?: {SHARE_BUTTON})*", re.IGNORECASE)


class OpenTable:
    def __init__(self) -> None:
        self.rows: list[list[Cell]] = []
        # The cell being read, or None between two cells.
        self.cell: Cell | None = None


class PageReader(HTMLParser):
    """HTMLParser reads the file and calls a method for each tag and each text."""

    def __init__(self) -> None:
        super().__init__()  # It also turns &eacute; into é.
        self.lines: list[str] = []
        # Only what is inside <main>, where modern sites put the real content.
        self.main_lines: list[str] = []
        self._line = ""
        self._prefix = ""
        self._bold_depth = 0
        # True if the whole line is in bold so far. None if it has no text yet.
        self._all_bold: bool | None = None
        self._ignored_tag: str | None = None
        self._ignored_depth = 0
        self._main_depth = 0
        # A list, because old sites put tables inside tables.
        self._tables: list[OpenTable] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._ignored_tag:
            self._ignored_depth += tag == self._ignored_tag
        elif tag in IGNORED:
            self._ignored_tag, self._ignored_depth = tag, 1
        elif tag == "table":
            self._open_table()
        elif tag == "tr" and self._tables:
            self._tables[-1].cell = None
            self._tables[-1].rows.append([])
        elif tag in ("td", "th") and self._tables:
            self._open_cell(dict(attrs))
        elif tag in BOLD:
            self._bold_depth += 1
        elif tag in BLOCKS:
            self._new_line()
            if tag == "main":
                self._main_depth += 1
            elif tag in HEADINGS:
                self._prefix = "#" * int(tag[1]) + " "
            elif tag == "li":
                self._prefix = "- "

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # HTML ignores the "/" of <div/>, except inside a drawing (<svg>).
        if self._ignored_tag != "svg":
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if self._ignored_tag:
            self._ignored_depth -= tag == self._ignored_tag
            if self._ignored_depth == 0:
                self._ignored_tag = None
        elif tag == "table" and self._tables:
            self._close_table()
        elif tag in ("td", "th", "tr") and self._tables:
            self._tables[-1].cell = None
        elif tag in BOLD:
            self._bold_depth = max(0, self._bold_depth - 1)
        elif tag in BLOCKS:
            self._new_line()
            if tag == "main":
                self._main_depth = max(0, self._main_depth - 1)

    def handle_data(self, data: str) -> None:
        if self._ignored_tag:
            return
        if self._tables and self._tables[-1].cell:
            self._tables[-1].cell.text += data
        else:
            self._line += data
            if data.strip():
                self._all_bold = self._all_bold is not False and self._bold_depth > 0

    def close(self) -> None:
        super().close()
        while self._tables:
            self._close_table()
        self._new_line()

    def _new_line(self) -> None:
        if self._tables and self._tables[-1].cell:
            # A table row is one line, so a new line inside a cell becomes a space.
            self._tables[-1].cell.text += " "
            return
        text = " ".join(self._line.split())
        is_bold, self._all_bold = self._all_bold, None
        # A forgotten </b> must not turn the rest of the page into titles.
        self._bold_depth = 0
        self._line = ""
        if text:
            if is_bold and not self._prefix and looks_like_title(text):
                self._prefix = BOLD_TITLE
            self._add(self._prefix + text)
            self._prefix = ""

    def _add(self, line: str) -> None:
        self.lines.append(line)
        if self._main_depth:
            self.main_lines.append(line)

    def _open_table(self) -> None:
        if self._tables and self._tables[-1].cell:
            # The outer table is only there for the layout: write its text now, so that
            # it stays before the inner table.
            outer = self._tables[-1].cell
            self._line, outer.text = outer.text, ""
            self._tables[-1].cell = None
            self._new_line()
            self._tables[-1].cell = outer
        else:
            self._new_line()
        self._tables.append(OpenTable())

    def _open_cell(self, attrs: dict[str, str | None]) -> None:
        table = self._tables[-1]
        if not table.rows:
            table.rows.append([])
        table.cell = Cell("", merged(attrs.get("colspan")), merged(attrs.get("rowspan")))
        table.rows[-1].append(table.cell)

    def _close_table(self) -> None:
        self._new_line()
        for line in table_to_lines(self._tables.pop().rows):
            self._add(line)


def merged(value: str | None) -> int:
    """Read colspan or rowspan. Anything that is not a normal number counts as 1."""
    if value and re.fullmatch(r"[0-9]{1,4}", value.strip()):
        return min(max(int(value), 1), MAX_MERGED)
    return 1


def html_to_text(html: str) -> str:
    reader = PageReader()
    reader.feed(html)
    reader.close()
    lines = reader.main_lines or reader.lines
    return "\n".join(line for line in lines if not SHARE_LINE.fullmatch(line))


def decode_html(content: bytes) -> str:
    """Turn the bytes of a file into text, using the encoding the page declares."""
    declared = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", content[:4096], re.IGNORECASE)
    encodings = ["utf-8-sig", declared[1].decode("ascii", "ignore") if declared else "cp1252"]
    for encoding in encodings:
        try:
            return content.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    # Old Western European pages. A few bytes have no meaning there: show them as �.
    return content.decode("cp1252", errors="replace")
