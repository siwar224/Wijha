"""Read the text of a PDF page, and where each piece of it is on the page."""

from dataclasses import dataclass
from typing import NamedTuple, Self

import pypdfium2 as pdfium
from pypdfium2.raw import FPDFText_GetUnicode

from app.rag.cleaning import clean_text

# How the library marks a hyphen that ends a line.
HYPHEN_AT_LINE_END = "\ufffe\x02"


class Box(NamedTuple):
    """A rectangle on the page. In a PDF, y = 0 is the bottom, so top > bottom."""

    left: float
    bottom: float
    right: float
    top: float

    @property
    def width(self) -> float:
        return self.right - self.left

    @property
    def height(self) -> float:
        return self.top - self.bottom

    def join(self, other: Self) -> "Box":
        return Box(
            min(self.left, other.left),
            min(self.bottom, other.bottom),
            max(self.right, other.right),
            max(self.top, other.top),
        )

    def shared_width(self, other: Self) -> float:
        return max(0, min(self.right, other.right) - max(self.left, other.left))

    def shared_height(self, other: Self) -> float:
        return max(0, min(self.top, other.top) - max(self.bottom, other.bottom))

    def overlaps(self, other: Self) -> bool:
        return self.shared_width(other) > 1 and self.shared_height(other) > 1


@dataclass(eq=False)  # Two pieces with the same words are still two pieces.
class Piece:
    """Words that follow each other on one line, without a big space between them."""

    text: str
    box: Box
    line: int


def read_pieces(page: pdfium.PdfPage) -> list[Piece]:
    """In the order of the file, which is normally the order of reading."""
    text_page = page.get_textpage()
    pieces: list[Piece] = []
    line = 0
    new_piece = True
    for index in range(text_page.count_chars()):
        code = FPDFText_GetUnicode(text_page, index)
        if code == 0 or 0xD800 <= code <= 0xDFFF:
            continue  # No known letter, or one half of an emoji.
        character = chr(code)
        if character in HYPHEN_AT_LINE_END and not new_piece:
            # "tem-" + "por": the library glues the two lines together. Cut them again,
            # so that join_cut_lines sees the real length of each line.
            pieces[-1].text += "-"
            line += 1
            new_piece = True
            continue
        if character in "\r\n":
            line += 1
            new_piece = True
            continue
        # "loose" gives the height of the whole line: the same for "a" and for "g".
        box = Box(*text_page.get_charbox(index, loose=True))
        if character.isspace() or box.width <= 0:
            if not new_piece:
                pieces[-1].text += character
            continue
        # Captions side by side are one line in the file: "blurred      ink marked".
        if new_piece or box.left - pieces[-1].box.right > box.height:
            pieces.append(Piece(character, box, line))
            new_piece = False
        else:
            pieces[-1].text += character
            pieces[-1].box = pieces[-1].box.join(box)
    return pieces


def pieces_to_text(pieces: list[Piece]) -> str:
    """Put the pieces back into lines, with an empty line between paragraphs."""
    # The space above each piece, compared with the height of its line.
    spaces = [
        (above.box.bottom - piece.box.top) / piece.box.height
        for above, piece in zip(pieces, pieces[1:])
    ]
    # The space between two lines of a sentence depends on the document, so measure it.
    # It is one of the small ones: take the value a quarter of the way from the smallest.
    small_first = sorted(space for space in spaces if space > 0) or [0]
    usual = small_first[len(small_first) // 4]

    lines = [pieces[0].text] if pieces else []
    for above, piece, space in zip(pieces, pieces[1:], spaces):
        if piece.line == above.line:
            lines[-1] += " " + piece.text
            continue
        if space > 1.5 * usual:
            lines.append("")
        lines.append(piece.text)
    return clean_text("\n".join(lines))
