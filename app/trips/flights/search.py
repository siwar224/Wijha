"""Turn a complete brief into a flight search, and choose the offers to show.

This is plain code, not the model. When the brief is not precise enough to search,
the answer says what the customer has to settle. Nothing is guessed.
"""

import time
import unicodedata
from collections import Counter
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal

from app.llm.retries import call_with_retries
from app.trips.flights.duffel import DuffelClient
from app.trips.flights.schemas import (
    FlightOffer,
    FlightSearchRequest,
    FlightSearchResponse,
    Place,
)
from app.trips.schemas import TripBrief

MAX_OFFERS = 3
MAX_PLACES = 6
# Airlines sell at most nine seats in one booking.
MAX_TRAVELLERS = 9


def search_flights(
    client: DuffelClient,
    request: FlightSearchRequest,
    today: date,
    sleep: Callable[[float], None] = time.sleep,
) -> FlightSearchResponse:
    """Search for a complete brief. May raise LLMError."""
    brief = request.brief

    # First the checks that need no network.
    if brief.start_date is None:
        return FlightSearchResponse(status="needs_start_date")
    if brief.start_date < today:
        return FlightSearchResponse(status="dates_passed")
    if brief.adults + len(brief.child_ages) > MAX_TRAVELLERS:
        return FlightSearchResponse(status="too_many_travellers")

    origin = request.origin
    if origin is None:
        places = call_with_retries(lambda: client.find_places(brief.departure_city), sleep)
        origin, choices = pick_place(brief.departure_city, places)
        if origin is None:
            return FlightSearchResponse(status="choose_origin", places=choices)

    destination = request.destination
    if destination is None:
        places = call_with_retries(lambda: client.find_places(brief.destination), sleep)
        destination, choices = pick_place(brief.destination, places)
        if destination is None:
            # The origin goes along, so the customer is not asked about it twice.
            return FlightSearchResponse(
                status="choose_destination", places=choices, origin=origin
            )

    if brief.one_way:
        come_back = None
    else:
        # The customer's own return date wins over a calculated one.
        come_back = brief.end_date or brief.start_date + timedelta(days=brief.nights)
    offers = call_with_retries(
        lambda: client.search(
            origin.code,
            destination.code,
            brief.start_date,
            come_back,
            brief.adults,
            brief.child_ages,
        ),
        sleep,
    )
    best = choose_offers(offers, brief)
    return FlightSearchResponse(
        status="found" if best else "no_flights",
        origin=origin,
        destination=destination,
        offers=best,
    )


def pick_place(name: str, places: list[Place]) -> tuple[Place | None, list[Place]]:
    """Return the place the customer means, or None and the places to choose from.

    There can be several: Valencia is in Spain and in Venezuela.
    """
    same_name = [place for place in places if _simplify(name) in _names(place)]
    # Large cities have a code of their own that covers all their airports.
    cities = [place for place in same_name if place.is_city]
    if len(cities) == 1:
        return cities[0], []
    if len(same_name) == 1:
        return same_name[0], []
    return None, (cities or same_name or places)[:MAX_PLACES]


def _names(place: Place) -> list[str]:
    # An airport between two cities has both names: "Raleigh/Durham".
    city_names = (place.city or "").split("/")
    return [_simplify(name) for name in ([place.name] if place.is_city else city_names)]


def _simplify(name: str) -> str:
    """Ignore capitals and accents: "Málaga" and "malaga" are the same place."""
    letters = unicodedata.normalize("NFKD", name.strip().casefold())
    return "".join(letter for letter in letters if not unicodedata.combining(letter))


def _same_flights_key(offer: FlightOffer) -> tuple:
    """Two offers with the same key are the same flights.

    Bags are left out on purpose: they often change with the price of the same flight.
    """
    flights = offer.outbound.flights + (offer.inbound.flights if offer.inbound else [])
    return offer.airline, *(
        (flight.origin.code, flight.destination.code, flight.departing_at, flight.arriving_at)
        for flight in flights
    )


def choose_offers(offers: list[FlightOffer], brief: TripBrief) -> list[FlightOffer]:
    """Return the cheapest offers, each with different flights."""
    if not offers:
        return []

    # 100 EUR and 100 TND cannot be sorted together, so keep a single currency: the
    # budget's if possible, otherwise the most frequent one.
    counts = Counter(offer.currency for offer in offers)
    currency = brief.budget_currency
    if currency not in counts:
        currency = counts.most_common(1)[0][0]
    cheapest_first = sorted(
        (offer for offer in offers if offer.currency == currency),
        key=lambda offer: offer.price,
    )

    # The same flights are often sold at several prices. Keep the lowest.
    different: dict[tuple, FlightOffer] = {}
    for offer in cheapest_first:
        different.setdefault(_same_flights_key(offer), offer)

    best = list(different.values())[:MAX_OFFERS]
    if currency != brief.budget_currency:
        return best
    # str() first: Decimal(0.1) would copy the tiny error of the float.
    budget = Decimal(str(brief.budget_amount))
    return [
        offer.model_copy(update={"over_budget": offer.price > budget}) for offer in best
    ]
