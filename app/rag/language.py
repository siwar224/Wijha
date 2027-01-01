"""Recognise French, English and Arabic, the three languages of Wijha."""

import re
from typing import Literal

Language = Literal["fr", "en", "ar"]

# Small words found in almost every sentence, and that the other language does not use.
SMALL_WORDS: dict[Language, set[str]] = {
    "en": set("the of and to for is are with must be by your you this that or from not it".split()),
    "fr": set("le la les des du de un une et est pour avec dans par sur vous votre ce cette "
              "au aux ou qui en il".split()),
}  # fmt: skip

# "esteri.it" is not the English word "it".
ADDRESS = re.compile(r"\S+@\S+|(?:https?://|www\.)\S+", re.IGNORECASE)


def find_language(text: str) -> Language | None:
    """None when the text gives no clear answer, as in "90 €" or "Tunis"."""
    text = ADDRESS.sub(" ", text)
    letters = [character for character in text if character.isalpha()]
    arabic = sum("\u0600" <= character <= "\u06ff" for character in letters)
    if arabic > len(letters) / 2:
        return "ar"

    words = re.findall(r"[^\W\d_]+", text.lower())
    french = sum(word in SMALL_WORDS["fr"] for word in words)
    english = sum(word in SMALL_WORDS["en"] for word in words)
    if french == english:
        return None
    return "fr" if french > english else "en"
