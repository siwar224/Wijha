import pytest

from app.trips.completeness import find_missing_fields
from app.trips.schemas import TripBrief

COMPLETE = {
    "language": "en",
    "destination": "Istanbul",
    "departure_city": "Tunis",
    "start_date": "2027-04-10",
    "nights": 7,
    "adults": 2,
    "budget_amount": 1500,
    "budget_currency": "EUR",
}


def missing_after(**changes):
    """Change a complete brief, then list what is missing from it."""
    return find_missing_fields(TripBrief(**{**COMPLETE, **changes}))


def test_empty_brief_lists_every_required_field_in_order():
    assert find_missing_fields(TripBrief(language="en")) == [
        "destination",
        "departure_city",
        "start_date",
        "nights",
        "adults",
        "budget_amount",
        "budget_currency",
    ]


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"start_date": None, "travel_month": "2027-04"},
        {"nights": None, "end_date": "2027-04-17"},
        {"nights": None, "one_way": True},
        # A one-way flight and a stay of 7 nights can both be true.
        {"one_way": True},
        {"children": None},
        {"children": 0},
        {"children_mentioned": True, "children": 0},
        {"children": 2, "child_ages": [4, 9]},
        # Age 0 is a baby, not a missing age.
        {"children": 1, "child_ages": [0]},
    ],
)
def test_complete_briefs_have_nothing_missing(changes):
    assert missing_after(**changes) == []


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"destination": None}, ["destination"]),
        ({"departure_city": None}, ["departure_city"]),
        ({"start_date": None}, ["start_date"]),
        # An end date alone does not say when the trip starts.
        ({"start_date": None, "nights": None, "end_date": "2027-04-17"}, ["start_date"]),
        ({"nights": None}, ["nights"]),
        # One way, but with a return date: ask which one is right.
        ({"nights": None, "one_way": True, "end_date": "2027-04-17"}, ["nights"]),
        ({"adults": None}, ["adults"]),
        # "With my kids": ask how many and how old.
        ({"children_mentioned": True}, ["children", "child_ages"]),
        # "One of my kids is 5": the age is known, the number is not.
        ({"children_mentioned": True, "child_ages": [5]}, ["children"]),
        ({"child_ages": [5]}, ["children"]),
        ({"children": 2}, ["child_ages"]),
        ({"children": 2, "child_ages": [4]}, ["child_ages"]),
        ({"budget_amount": None}, ["budget_amount"]),
        ({"budget_currency": None}, ["budget_currency"]),
    ],
)
def test_missing_fields_are_listed(changes, expected):
    assert missing_after(**changes) == expected
