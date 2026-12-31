import pytest

from app.trips.completeness import find_missing_fields
from app.trips.questions import QUESTIONS, build_question
from app.trips.schemas import TripBrief

LANGUAGES = ["fr", "ar", "en"]
TOPICS = {
    "destination",
    "departure_city",
    "start_date",
    "nights",
    "adults",
    "children",
    "child_ages",
    "children_and_ages",
    "budget_amount",
    "budget_currency",
    "budget",
}


def test_nothing_missing_means_no_question():
    assert build_question([], "en") is None


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_topic_has_a_sentence_in_every_language(language):
    assert set(QUESTIONS[language]) == TOPICS
    assert all(text.endswith(("?", "؟")) for text in QUESTIONS[language].values())


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("topic", ["budget", "budget_currency"])
def test_currency_questions_name_every_accepted_currency(language, topic):
    for currency in ["EUR", "TND", "MAD", "SAR", "USD"]:
        assert currency in QUESTIONS[language][topic]


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        (
            "fr",
            "De quelle ville partez-vous ? Combien de nuits souhaitez-vous rester, ou est-ce un aller simple ?",
        ),
        ("ar", "من أي مدينة ستنطلقون؟ كم عدد الليالي التي ترغبون في قضائها، أم أن الرحلة ذهاب فقط؟"),
        (
            "en",
            "Which city are you leaving from? How many nights would you like to stay, or is it a one-way trip?",
        ),
    ],
)
def test_question_is_in_the_customer_language(language, expected):
    assert build_question(["departure_city", "nights"], language) == expected


@pytest.mark.parametrize(
    ("missing", "expected_topics"),
    [
        (["adults"], ["adults"]),
        # Only the first two are asked, in the order of the list.
        (["destination", "departure_city", "start_date"], ["destination", "departure_city"]),
        # A pair counts as one question, so its two halves are never separated.
        (["children", "child_ages"], ["children_and_ages"]),
        (["adults", "children", "child_ages"], ["adults", "children_and_ages"]),
        (
            ["children", "child_ages", "budget_amount", "budget_currency"],
            ["children_and_ages", "budget"],
        ),
        # Half a pair: do not ask again for what the customer already said.
        (["children"], ["children"]),
        (["child_ages"], ["child_ages"]),
        (["budget_amount"], ["budget_amount"]),
        (["budget_currency"], ["budget_currency"]),
    ],
)
def test_which_questions_are_asked(missing, expected_topics):
    expected = " ".join(QUESTIONS["en"][topic] for topic in expected_topics)

    assert build_question(missing, "en") == expected


def test_with_my_kids_asks_how_many_and_how_old():
    brief = TripBrief(
        language="en",
        destination="Istanbul",
        departure_city="Tunis",
        travel_month="2027-04",
        nights=7,
        adults=2,
        children_mentioned=True,
        budget_amount=1500,
        budget_currency="EUR",
    )

    assert build_question(find_missing_fields(brief), brief.language) == (
        "How many children are travelling, and how old is each of them?"
    )
