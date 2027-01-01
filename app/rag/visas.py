"""Say which visa each document is about, and which visa a question is about.

The papers for a study visa and for a tourist visa look alike, so their chunks get close
scores. A customer who asks about one visa must not receive the rules of the other.

To add a visa, such as business:
1. Add its name and its words to VISA_WORDS.
2. Write its name next to its documents in DOCUMENT_VISAS.
The index does not change, because the labels are only here.
"""

import re
import unicodedata

# The label of a document that is useful for every visa.
ALL = "all"
# The visa of a question that names none.
DEFAULT_VISA = "tourist"

# File name -> its visa. A file without a label is still searched, for every question, and
# the scripts and the dashboard show a warning.
DOCUMENT_VISAS = {
    "scheda_informativa_visto_turismo-ENG-FRA.pdf": "tourist",
    "scheda_informativa_visto_studio_ENG_FRA_student.pdf": "study",
    "scheda_informativa_visto_studio_immatricolazione_ENG_FRA_Study University Enrolment.pdf": "study",
    "Annex_A-Photograph_Guidelines.pdf": ALL,
    "Contacts – Ambasciata d'Italia Tunisi.html": ALL,
    "Cost for a visa and how to pay – Ambasciata d'Italia Tunisi.html": ALL,
}

# Visa -> the words that show it, in English, French and Arabic, with Tunisian dialect.
# "*" means any ending: "student*" is also "students". Accents do not matter.
# A word with another common meaning is left out, or needs a second word: "stage" alone is
# also an English word, and "cours" is also in "en cours".
VISA_WORDS = {
    "tourist": [
        "touris*", "holiday*", "vacation*", "sightseeing", "visit", "visiting",
        "vacances", "visiter", "visite",
        "سياح*", "سائح*", "عطلة", "عطله", "زيارة", "زياره", "نزور", "نحوس", "siya7a", "n7awes",
    ],
    "study": [
        "study", "studies", "studying", "student*", "universit*", "enrol*", "scholarship*",
        "internship*", "language course*", "master", "masters", "phd", "erasmus",
        "etud*", "inscription universitaire", "preinscri*", "immatricul*", "bourse*",
        "un stage", "mon stage", "de stage", "stagiaire*", "cours de langue*", "mastere*",
        "doctorat*", "faculte*",
        "دراس*", "طالب", "طالبة", "طالبه", "طلاب", "طلبة", "جامعة", "جامعه", "جامعات", "جامعي*",
        "ماجستير", "دكتوراه", "منحة", "تربص*", "نقرا", "نقرى", "قراية", "na9ra", "9raya",
    ],
}  # fmt: skip

# Arabic writes "and", "for", "in" and "the" in one piece with the next word.
ARABIC_START = "[وف]?(?:لل|[بلك]?ال|[بلك])?"


def find_visas(question: str) -> set[str]:
    """The visas to search for: the ones that the question names, or the default one."""
    return find_named_visas(question) or {DEFAULT_VISA}


def find_named_visas(question: str) -> set[str]:
    """Every visa that the question names. It only looks for words: it does not know if the
    student is the customer or the customer's brother."""
    text = _simplify(question)
    return {visa for visa, words in PATTERNS.items() if words.search(text)}


def is_for(source: str, visas: set[str]) -> bool:
    """Should this document be searched for these visas? Without a good label: always."""
    return find_label_problem(source) is not None or DOCUMENT_VISAS[source] in {ALL, *visas}


def find_label_problem(source: str) -> str | None:
    """What is wrong with the visa label of a document. None if it is good."""
    label = DOCUMENT_VISAS.get(source)
    if label is None:
        problem = "it has no visa label"
    elif label != ALL and label not in VISA_WORDS:
        problem = f'its visa label "{label}" is not in VISA_WORDS'
    else:
        return None
    return f"{problem}, so it is searched for every visa. Fix it in app/rag/visas.py"


def _simplify(text: str) -> str:
    """Small letters, without accents, Arabic vowel signs, hamza or stretched letters."""
    letters = unicodedata.normalize("NFKD", text.lower().replace("\u0640", ""))
    return "".join(letter for letter in letters if not unicodedata.combining(letter))


def _to_pattern(words: list[str]) -> re.Pattern[str]:
    choices = "|".join(
        re.escape(_simplify(word)).replace(r"\*", r"\w*").replace(r"\ ", r"\s+") for word in words
    )
    return re.compile(rf"\b{ARABIC_START}(?:{choices})\b")


PATTERNS = {visa: _to_pattern(words) for visa, words in VISA_WORDS.items()}
