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


def clean_text(text: str) -> str:
    # The same "é" can be stored as one character or as "e" plus an accent.
    # NFC always gives the first form, so that equal words are really equal.
    text = unicodedata.normalize("NFC", text.translate(JOINED_LETTERS).translate(INVISIBLE))
    lines = [" ".join(line.split()) for line in text.splitlines()]
    # Keep one empty line between paragraphs, never more.
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
