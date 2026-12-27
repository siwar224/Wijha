"""What the flight search receives and what it answers."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

from app.schemas import Text, TripBrief

# The code of a city or an airport, such as TUN.
PlaceCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]


class Place(BaseModel):
    """A city or an airport that has flights."""

    code: PlaceCode
    name: Text
    # The city an airport serves: "Tunis" for "Tunis-Carthage Airport".
    city: str | None = None
    # Two letters, such as TN. The page writes the name in the customer's language.
    country: str | None = None
    is_city: bool = False


class FlightSearchRequest(BaseModel):
    brief: TripBrief
    # Filled in when the customer picked a place from a list we showed them.
    origin: Place | None = None
    destination: Place | None = None


class Leg(BaseModel):
    """One direction of the trip."""

    origin: str
    destination: str
    # Local times at each airport, so they have no time zone.
    departing_at: datetime
    arriving_at: datetime
    stops: int


class FlightOffer(BaseModel):
    airline: str
    # For all travellers together. Decimal, because a float cannot hold 0.10 exactly.
    price: Decimal
    currency: str
    outbound: Leg
    inbound: Leg
    # None: the price and the budget are in different currencies, so we cannot tell.
    over_budget: bool | None = None


class FlightSearchResponse(BaseModel):
    status: Literal[
        "found",
        "no_flights",
        # The search cannot start before the customer settles one of these.
        "needs_start_date",
        "dates_passed",
        "too_many_travellers",
        "choose_origin",
        "choose_destination",
    ]
    # The choices for choose_origin and choose_destination. Empty: we found no airport.
    places: list[Place] = []

    origin: Place | None = None
    destination: Place | None = None
    offers: list[FlightOffer] = []
    # True: the offers are examples, not real flights.
    test_mode: bool = True
