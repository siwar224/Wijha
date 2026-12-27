"""Find airports and flights with Duffel.

This is the only file that knows which service does it. It can search but not book:
it has no code that creates an order.

Errors never include Duffel's answer, and the token is never logged.
"""

from collections.abc import Callable
from datetime import date
from typing import Any, TypeVar

import httpx

from app.config import Settings
from app.flights.schemas import FlightOffer, Leg, Place
from app.llm.base import LLMRateLimited, LLMRejected, LLMTimeout, LLMUnavailable

# Every test token starts with this. Any other token could reach real airlines.
TEST_TOKEN_START = "duffel_test_"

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
        come_back: date,
        adults: int,
        child_ages: list[int],
    ) -> list[FlightOffer]:
        """Return every offer for a return trip."""
        # Duffel wants the age of each traveller under 18, and only "adult" for the rest.
        travellers: list[dict[str, Any]] = [{"type": "adult"}] * adults
        travellers += [{"age": age} if age < 18 else {"type": "adult"} for age in child_ages]
        trip = {
            "slices": [
                {
                    "origin": origin,
                    "destination": destination,
                    "departure_date": leave.isoformat(),
                },
                {
                    "origin": destination,
                    "destination": origin,
                    "departure_date": come_back.isoformat(),
                },
            ],
            "passengers": travellers,
        }
        return self._send(
            "POST",
            "/air/offer_requests",
            _read_offers,
            params={"return_offers": "true", "supplier_timeout": AIRLINES_TIMEOUT_MS},
            json={"data": trip},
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


def _read_offers(data: dict[str, Any]) -> list[FlightOffer]:
    # A second lock beside the check of the token: never show a real offer by accident.
    if data["live_mode"] is not False:
        raise ValueError("not a test search")
    return [
        FlightOffer(
            airline=offer["owner"]["name"],
            price=offer["total_amount"],
            currency=offer["total_currency"],
            outbound=_read_leg(offer["slices"][0]),
            inbound=_read_leg(offer["slices"][1]),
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
    )
