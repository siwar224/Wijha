"""Find airports and flights with Duffel.

This is the only file that knows which service does it. It can search but not book:
it has no code that creates an order.

Errors never include Duffel's answer, and the token is never logged.
"""

import re
from collections.abc import Callable
from datetime import date
from typing import Any, TypeVar

import httpx

from app.config import Settings
from app.llm.base import LLMRateLimited, LLMRejected, LLMTimeout, LLMUnavailable
from app.trips.flights.schemas import Airport, Flight, FlightOffer, Leg, Place

# Every test token starts with this. Any other token could reach real airlines.
TEST_TOKEN_START = "duffel_test_"

# How Duffel writes a duration: "PT2H26M", or "P1DT2H" for more than a day.
DURATION = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:\d+S)?)?")

# How long we wait for Duffel.
TIMEOUT_SECONDS = 20
# How long Duffel waits for the airlines. It must be shorter: Duffel then still has
# time to send us the offers it received.
AIRLINES_TIMEOUT_MS = 15_000

Answer = TypeVar("Answer")


class DuffelClient:
    """Each method makes one attempt. Trying again is the job of retries.py."""

    def __init__(
        self, settings: Settings, transport: httpx.BaseTransport | None = None
    ) -> None:
        if settings.duffel_token is None:
            raise ValueError("DUFFEL_TOKEN is missing: add it to your .env file")
        token = settings.duffel_token.get_secret_value()
        if not token.startswith(TEST_TOKEN_START):
            raise ValueError(f"DUFFEL_TOKEN must be a test token ({TEST_TOKEN_START}...)")

        # Tests pass a fake transport, so they never use the network.
        self._http = httpx.Client(
            base_url="https://api.duffel.com",
            headers={"Authorization": f"Bearer {token}", "Duffel-Version": "v2"},
            timeout=TIMEOUT_SECONDS,
            transport=transport,
        )

    def find_places(self, name: str) -> list[Place]:
        """Return the cities and airports that look like this name."""
        return self._send(
            "GET", "/places/suggestions", _read_places, params={"query": name}
        )

    def search(
        self,
        origin: str,
        destination: str,
        leave: date,
        come_back: date | None,
        adults: int,
        child_ages: list[int],
    ) -> list[FlightOffer]:
        """Return every offer. Without a day to come back, the trip is one way."""
        # Duffel wants the age of each traveller under 18, and only "adult" for the rest.
        travellers: list[dict[str, Any]] = [{"type": "adult"}] * adults
        travellers += [{"age": age} if age < 18 else {"type": "adult"} for age in child_ages]
        # Duffel calls each direction of the trip a slice.
        slices = [
            {
                "origin": origin,
                "destination": destination,
                "departure_date": leave.isoformat(),
            }
        ]
        if come_back is not None:
            slices.append(
                {
                    "origin": destination,
                    "destination": origin,
                    "departure_date": come_back.isoformat(),
                }
            )
        return self._send(
            "POST",
            "/air/offer_requests",
            lambda data: _read_offers(data, directions=len(slices)),
            params={"return_offers": "true", "supplier_timeout": AIRLINES_TIMEOUT_MS},
            json={"data": {"slices": slices, "passengers": travellers}},
        )

    def _send(
        self, method: str, path: str, read: Callable[[Any], Answer], **content: Any
    ) -> Answer:
        """Send the request, and raise the errors that retries.py understands."""
        try:
            response = self._http.request(method, path, **content)
        except httpx.TimeoutException:
            raise LLMTimeout("Duffel took too long") from None
        except httpx.RequestError:
            raise LLMUnavailable("Duffel cannot be reached") from None

        if response.status_code == 429:
            raise LLMRateLimited(None)
        if response.status_code >= 500:
            raise LLMUnavailable(f"server error {response.status_code}")
        if not response.is_success:
            raise LLMRejected(response.status_code)

        try:
            return read(response.json()["data"])
        # ValueError also covers the errors of json and Pydantic.
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise LLMUnavailable("Duffel's answer has an unexpected shape") from None


def _read_places(data: list[dict[str, Any]]) -> list[Place]:
    return [
        Place(
            code=place["iata_code"],
            name=place["name"],
            city=place.get("city_name"),
            country=place.get("iata_country_code"),
            is_city=place["type"] == "city",
        )
        for place in data
        if place.get("iata_code")
    ]


def _read_offers(data: dict[str, Any], directions: int) -> list[FlightOffer]:
    # A second lock beside the check of the token: never show a real offer by accident.
    if data["live_mode"] is not False:
        raise ValueError("not a test search")
    # Never show a return trip without its return, or the other way round.
    if any(len(offer["slices"]) != directions for offer in data["offers"]):
        raise ValueError("not the directions we asked for")
    return [
        FlightOffer(
            airline=offer["owner"]["name"],
            price=offer["total_amount"],
            currency=offer["total_currency"],
            outbound=_read_leg(offer["slices"][0]),
            inbound=_read_leg(offer["slices"][1]) if directions == 2 else None,
        )
        for offer in data["offers"]
    ]


def _read_leg(part: dict[str, Any]) -> Leg:
    # A flight with one connection has two segments.
    flights = part["segments"]
    first, last = flights[0], flights[-1]
    return Leg(
        origin=first["origin"]["iata_code"],
        destination=last["destination"]["iata_code"],
        departing_at=first["departing_at"],
        arriving_at=last["arriving_at"],
        # A plane can also land on the way without the travellers changing flight.
        stops=len(flights) - 1 + sum(len(flight.get("stops") or []) for flight in flights),
        minutes=_read_minutes(part.get("duration")),
        flights=[_read_flight(flight) for flight in flights],
        checked_bags=_read_bags(flights, "checked"),
        cabin_bags=_read_bags(flights, "carry_on"),
    )


# Below, every detail except codes and times is optional: get() returns None when it is
# missing. An offer without a terminal is still a good offer.


def _read_flight(flight: dict[str, Any]) -> Flight:
    seller = flight.get("marketing_carrier") or {}
    operator = flight.get("operating_carrier") or {}
    code, number = seller.get("iata_code"), flight.get("marketing_carrier_flight_number")
    return Flight(
        origin=_read_airport(flight["origin"], flight.get("origin_terminal")),
        destination=_read_airport(flight["destination"], flight.get("destination_terminal")),
        departing_at=flight["departing_at"],
        arriving_at=flight["arriving_at"],
        minutes=_read_minutes(flight.get("duration")),
        airline=seller.get("name"),
        number=f"{code} {number}" if code and number else None,
        operated_by=operator.get("name") if operator.get("name") != seller.get("name") else None,
        stops=[_read_airport(stop["airport"]) for stop in flight.get("stops") or [] if stop.get("airport")],
    )


def _read_airport(airport: dict[str, Any], terminal: str | None = None) -> Airport:
    return Airport(
        code=airport["iata_code"],
        name=airport.get("name"),
        city=airport.get("city_name"),
        terminal=terminal,
    )


def _read_minutes(duration: str | None) -> int | None:
    match = DURATION.fullmatch(duration or "")
    if match is None:
        return None
    days, hours, minutes = (int(number or 0) for number in match.groups())
    # A flight of zero minutes means that the duration is missing.
    return (days * 24 + hours) * 60 + minutes or None


def _read_bags(flights: list[dict[str, Any]], kind: str) -> int | None:
    """Return the number of bags that every traveller has on every flight."""
    counts = set()
    for flight in flights:
        for traveller in flight.get("passengers") or [{}]:
            bags = [bag for bag in traveller.get("baggages") or [] if bag.get("type") == kind]
            # No line about these bags is not the same as "no bag": we do not know.
            counts.add(sum(bag.get("quantity", 0) for bag in bags) if bags else None)
    return counts.pop() if len(counts) == 1 else None
