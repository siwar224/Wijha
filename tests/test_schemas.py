import pytest
from pydantic import ValidationError

from app.trips.schemas import TripBrief


def test_unsaid_details_stay_empty():
    brief = TripBrief(language="en", destination="Istanbul")

    assert brief.model_dump(exclude={"language", "destination"}) == {
        "departure_city": None,
        "start_date": None,
        "end_date": None,
        "travel_month": None,
        "nights": None,
        "one_way": False,
        "adults": None,
        "children_mentioned": False,
        "children": None,
        "child_ages": [],
        "budget_amount": None,
        "budget_currency": None,
        "constraints": [],
    }


@pytest.mark.parametrize(
    "fields",
    [
        {"adults": 1},
        {"children": 0},
        {"nights": 1},
        {"nights": 90},
        {"travel_month": "2027-04"},
        {"start_date": "2027-04-10", "end_date": "2027-04-10"},
        {"budget_amount": 1500, "budget_currency": "EUR"},
    ],
)
def test_valid_values_are_accepted(fields):
    TripBrief(language="en", **fields)


@pytest.mark.parametrize(
    ("fields", "expected_error"),
    [
        ({"adults": 0}, "adults"),
        ({"children": -1}, "children"),
        ({"child_ages": [5, -1]}, "child_ages"),
        ({"nights": 0}, "nights"),
        ({"nights": 91}, "nights"),
        ({"budget_amount": 0}, "budget_amount"),
        ({"budget_currency": "GBP"}, "budget_currency"),
        ({"destination": "  "}, "destination"),
        ({"travel_month": "2027-13"}, "travel_month"),
        ({"travel_month": "٢٠٢٧-٠٤"}, "travel_month"),
        ({"language": "de"}, "language"),
        ({"hotel": "Hilton"}, "hotel"),
        (
            {"start_date": "2027-04-10", "end_date": "2027-04-09"},
            "end_date must not be before start_date",
        ),
        (
            {"start_date": "2027-04-10", "travel_month": "2027-04"},
            "travel_month must be empty",
        ),
        (
            {"end_date": "2027-04-10", "travel_month": "2027-04"},
            "travel_month must be empty",
        ),
    ],
)
def test_invalid_values_are_rejected(fields, expected_error):
    with pytest.raises(ValidationError, match=expected_error):
        TripBrief(**{"language": "en", **fields})


def test_language_is_required():
    with pytest.raises(ValidationError, match="language"):
        TripBrief()
