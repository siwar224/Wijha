"""Turn the list of missing fields into a question in the customer's language.

The sentences are fixed text, not written by the model, so they are free,
instant, and can only ask for what completeness.py listed.
"""

# How many questions one message may contain. The rest wait for the next message.
MAX_QUESTIONS = 2

# When both fields of a pair are missing, one question asks for the two together.
ASKED_TOGETHER = {
    ("children", "child_ages"): "children_and_ages",
    ("budget_amount", "budget_currency"): "budget",
}

# Each entry is a complete sentence, so any two can follow each other.
QUESTIONS = {
    "fr": {
        "destination": "Où souhaitez-vous aller ?",
        "departure_city": "De quelle ville partez-vous ?",
        "start_date": "À quelle date, ou en quel mois, souhaitez-vous partir ?",
        "nights": "Combien de nuits souhaitez-vous rester, ou est-ce un aller simple ?",
        "adults": "Combien d'adultes participent au voyage ?",
        "children": "Combien d'enfants participent au voyage ?",
        "child_ages": "Quel âge a chaque enfant ?",
        "children_and_ages": (
            "Combien d'enfants participent au voyage, et quel âge a chacun d'eux ?"
        ),
        "budget_amount": "Quel est votre budget total ?",
        "budget_currency": (
            "Dans quelle devise est votre budget (EUR, TND, MAD, SAR ou USD) ?"
        ),
        "budget": (
            "Quel est votre budget total, "
            "et dans quelle devise (EUR, TND, MAD, SAR ou USD) ?"
        ),
    },
    "ar": {
        "destination": "إلى أين ترغبون في السفر؟",
        "departure_city": "من أي مدينة ستنطلقون؟",
        "start_date": "في أي تاريخ أو في أي شهر ترغبون في السفر؟",
        "nights": "كم عدد الليالي التي ترغبون في قضائها، أم أن الرحلة ذهاب فقط؟",
        "adults": "كم عدد البالغين المسافرين؟",
        "children": "كم عدد الأطفال المسافرين؟",
        "child_ages": "كم عمر كل طفل؟",
        "children_and_ages": "كم عدد الأطفال المسافرين، وكم عمر كل واحد منهم؟",
        "budget_amount": "ما هي ميزانيتكم الإجمالية؟",
        "budget_currency": (
            "بأي عملة ميزانيتكم (EUR أو TND أو MAD أو SAR أو USD)؟"
        ),
        "budget": (
            "ما هي ميزانيتكم الإجمالية، "
            "وبأي عملة (EUR أو TND أو MAD أو SAR أو USD)؟"
        ),
    },
    "en": {
        "destination": "Where would you like to go?",
        "departure_city": "Which city are you leaving from?",
        "start_date": "On what date, or in which month, would you like to leave?",
        "nights": "How many nights would you like to stay, or is it a one-way trip?",
        "adults": "How many adults are travelling?",
        "children": "How many children are travelling?",
        "child_ages": "How old is each child?",
        "children_and_ages": (
            "How many children are travelling, and how old is each of them?"
        ),
        "budget_amount": "What is your total budget?",
        "budget_currency": (
            "Which currency is your budget in (EUR, TND, MAD, SAR or USD)?"
        ),
        "budget": (
            "What is your total budget, "
            "and in which currency (EUR, TND, MAD, SAR or USD)?"
        ),
    },
}


def build_question(missing: list[str], language: str) -> str | None:
    """Return the next question for the customer, or None if nothing is missing."""
    if not missing:
        return None

    topics = _merge_pairs(missing)[:MAX_QUESTIONS]
    return " ".join(QUESTIONS[language][topic] for topic in topics)


def _merge_pairs(missing: list[str]) -> list[str]:
    """Replace each complete pair with its single combined topic."""
    topics = list(missing)
    for (first, second), combined in ASKED_TOGETHER.items():
        if first in topics and second in topics:
            topics[topics.index(first)] = combined
            topics.remove(second)
    return topics
