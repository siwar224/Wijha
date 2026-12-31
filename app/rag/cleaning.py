"""Tidy the spaces and special characters of extracted text.

Only the form changes, never the words, the numbers or their order.
"""

import re
import unicodedata

# PDFs often store "fi" as one joined character, which a search for "fi" misses.
JOINED_LETTERS = str.maketrans(
    {"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl"}
)
# Characters nobody sees: soft hyphen, zero-width space, byte order mark, null.
INVISIBLE = dict.fromkeys(map(ord, "\u00ad\u200b\ufeff\x00"))

# "1) ", "2. ", "a) ", "- " or a bullet: a new point of a list.
LIST_POINT = re.compile(r"(?:[0-9]{1,2}[.)]|[a-z]\)|[-–•▪■●◦])\s")
SENTENCE_END = (".", ";", ":", "!", "?")
# A word or a link cut after "-", or a link cut after "_", "=" or "&": no space is missing.
CUT_INSIDE = re.compile(r"\S-$|https?://\S*[_=&]$")


def clean_text(text: str) -> str:
    # The same "é" can be stored as one character or as "e" plus an accent.
    # NFC always gives the first form, so that equal words are really equal.
    text = unicodedata.normalize("NFC", text.translate(JOINED_LETTERS).translate(INVISIBLE))
    lines = [" ".join(line.split()) for line in text.splitlines()]
    # Keep one empty line between paragraphs, never more.
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def join_cut_lines(text: str) -> str:
    """Put back together the sentences that a PDF cuts at the end of each line.

    A PDF stores lines, not sentences. Use this on one page, after clean_text.
    """
    lines = text.split("\n")
    width = max(len(line) for line in lines)
    joined = [lines[0]]
    for previous, line in zip(lines, lines[1:]):
        if starts_new_line(previous, line, width):
            joined.append(line)
        else:
            space = "" if CUT_INSIDE.search(previous) else " "
            joined[-1] += space + line
    return "\n".join(joined)


def starts_new_line(previous: str, line: str, width: int) -> bool:
    """Was this line break wanted by the author, or was the line just full?"""
    if not previous or not line:
        return True
    if LIST_POINT.match(line) or previous.endswith(SENTENCE_END):
        return True
    # If the next word had plenty of room, the author chose to stop there, as after a
    # title. 0.75, because letters have different widths: full lines vary in length.
    return len(previous) + 1 + len(line.split()[0]) < 0.75 * width
