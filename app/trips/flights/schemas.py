"""What the flight search receives and what it answers."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

from app.trips.schemas import Text, TripBrief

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


class Airport(BaseModel):
    code: str
    # From here on, None means that Duffel did not say. The page then shows nothing.
    name: str | None = None
    city: str | None = None
    terminal: str | None = None


class Flight(BaseModel):
    """One flight. A leg with one connection has two."""

    origin: Airport
    destination: Airport
    # Local times at each airport, so they have no time zone.
    departing_at: datetime
    arriving_at: datetime
    # The real length. Subtracting two local times would be wrong across time zones.
    minutes: int | None = None
    # The airline on the ticket, and its flight number, such as "BA 1234".
    airline: str | None = None
    number: str | None = None
    # Only when another airline flies the plane.
    operated_by: str | None = None
    # Where the plane lands on the way without the travellers changing flight.
    stops: list[Airport] = []


class Leg(BaseModel):
    """One direction of the trip."""

    origin: str
    destination: str
    # Local times at each airport, so they have no time zone.
    departing_at: datetime
    arriving_at: datetime
    # Connections and landings on the way, together.
    stops: int
    minutes: int | None = None
    flights: list[Flight] = []
    # How many bags each traveller can take. None: Duffel did not say, or it is not
    # the same for every traveller and flight.
    checked_bags: int | None = None
    cabin_bags: int | None = None


class FlightOffer(BaseModel):
    airline: str
    # For all travellers together. Decimal, because a float cannot hold 0.10 exactly.
    price: Decimal
    currency: str
    outbound: Leg
    # None for a one-way trip.
    inbound: Leg | None = None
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
