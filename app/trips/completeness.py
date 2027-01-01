"""Decide which details are still missing from a trip brief.

This is plain code, not the model, so the same brief always gives the same answer.
"""

from app.trips.schemas import TripBrief


def find_missing_fields(brief: TripBrief) -> list[str]:
    """Return the fields to ask the customer about. An empty list means complete."""
    missing = []

    if brief.destination is None:
        missing.append("destination")
    if brief.departure_city is None:
        missing.append("departure_city")

    # Either field answers "when do you leave?", so ask for only one of them.
    if brief.start_date is None and brief.travel_month is None:
        missing.append("start_date")

    if brief.one_way:
        # "One way" and a return date cannot both be true, so ask which one is.
        if brief.end_date is not None:
            missing.append("nights")
    # Either field answers "how long do you stay?".
    elif brief.end_date is None and brief.nights is None:
        missing.append("nights")

    if brief.adults is None:
        missing.append("adults")

    # Children are optional, so ask only if the customer brought them up.
    if brief.children is None:
        if brief.children_mentioned or brief.child_ages:
            missing.append("children")
            # Ages given without a number are kept, so do not ask for them again.
            if not brief.child_ages:
                missing.append("child_ages")
    elif len(brief.child_ages) < brief.children:
        missing.append("child_ages")

    if brief.budget_amount is None:
        missing.append("budget_amount")
    if brief.budget_currency is None:
        missing.append("budget_currency")

    return missing
