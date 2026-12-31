import json
import logging
from datetime import date, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.trips.api import get_flight_client
from app.trips.flights.duffel import DuffelClient
from app.trips.flights.schemas import Place
from app.trips.flights.search import pick_place

LEAVE = date.today() + timedelta(days=30)
BRIEF = {
    "destination": "Rome",
    "departure_city": "Tunis",
    "start_date": LEAVE.isoformat(),
    "nights": 7,
    "adults": 2,
    "children_mentioned": True,
    "children": 1,
    "child_ages": [6],
    "budget_amount": 500,
    "budget_currency": "EUR",
    "language": "en",
}

TUNIS = {"type": "airport", "iata_code": "TUN", "name": "Tunis-Carthage Airport",
         "city_name": "Tunis", "iata_country_code": "TN"}
ROME = {"type": "city", "iata_code": "ROM", "name": "Rome",
        "city_name": None, "iata_country_code": "IT"}
FIUMICINO = {"type": "airport", "iata_code": "FCO", "name": "Fiumicino Airport",
             "city_name": "Rome", "iata_country_code": "IT"}
VALENCIA_ES = {"type": "airport", "iata_code": "VLC", "name": "Valencia Airport",
               "city_name": "Valencia", "iata_country_code": "ES"}
VALENCIA_VE = {"type": "airport", "iata_code": "VLN", "name": "Arturo Michelena Airport",
               "city_name": "Valencia", "iata_country_code": "VE"}
PLACES = {"Tunis": [TUNIS], "Rome": [ROME, FIUMICINO], "Valencia": [VALENCIA_ES, VALENCIA_VE]}


def segment(origin, destination, day, leaves="08:00", arrives="09:30"):
    return {
        "origin": {"iata_code": origin},
        "destination": {"iata_code": destination},
        "departing_at": f"{day}T{leaves}:00",
        "arriving_at": f"{day}T{arrives}:00",
    }


def offer(price, currency="EUR", leaves="08:00"):
    back = LEAVE + timedelta(days=7)
    return {
        "owner": {"name": "Duffel Airways"},
        "total_amount": price,
        "total_currency": currency,
        "slices": [
            {"segments": [segment("TUN", "FCO", LEAVE, leaves)]},
            {"segments": [segment("FCO", "MLA", back), segment("MLA", "TUN", back, "11:00", "12:00")]},
        ],
    }


def detailed_offer():
    """An offer with the details that Duffel can add. Names are from its documentation."""
    found = offer("450.00")
    out, back = found["slices"]
    out["duration"] = "PT02H26M"
    bags = [{"type": "checked", "quantity": 1}, {"type": "carry_on", "quantity": 1}]
    out["segments"][0].update(
        origin={"iata_code": "TUN", "name": "Tunis-Carthage Airport", "city_name": "Tunis"},
        origin_terminal="M",
        destination_terminal=None,
        duration="PT02H26M",
        marketing_carrier={"name": "British Airways", "iata_code": "BA"},
        marketing_carrier_flight_number="1234",
        operating_carrier={"name": "Iberia", "iata_code": "IB"},
        stops=[{"airport": {"iata_code": "PMO", "name": "Palermo Airport"}}],
        passengers=[{"baggages": bags}, {"baggages": bags}, {"baggages": bags[:1]}],
    )
    same = {"name": "British Airways", "iata_code": "BA"}
    back["duration"] = "P1DT1H"
    for flight in back["segments"]:
        flight.update(marketing_carrier=same, operating_carrier=same)
    return found


class FakeDuffel:
    def __init__(self):
        self.offers = [offer("450.00")]
        self.live_mode = False
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        if request.url.path == "/places/suggestions":
            return httpx.Response(200, json={"data": PLACES.get(request.url.params["query"], [])})
        # The only other address the app may use. Orders have another one.
        assert request.url.path == "/air/offer_requests"
        return httpx.Response(201, json={"data": {"live_mode": self.live_mode, "offers": self.offers}})


@pytest.fixture
def duffel():
    return FakeDuffel()


@pytest.fixture
def search(monkeypatch, duffel):
    """Search with a changed brief, with Duffel replaced by the handler function."""
    monkeypatch.setattr("app.llm.retries.RETRY_DELAYS", (0, 0))

    def search(changes=None, handler=duffel, **chosen):
        settings = Settings(_env_file=None, duffel_token="duffel_test_not-real")
        client = DuffelClient(settings, httpx.MockTransport(handler))
        app.dependency_overrides[get_flight_client] = lambda: client
        body = {"brief": {**BRIEF, **(changes or {})}, **chosen}
        return TestClient(app).post("/flight-searches", json=body)

    yield search
    app.dependency_overrides.clear()


def test_turns_the_brief_into_a_search(search, duffel):
    answer = search().json()

    sent = duffel.requests[-1]
    assert sent.headers["duffel-version"] == "v2"
    assert json.loads(sent.content)["data"] == {
        "slices": [
            {"origin": "TUN", "destination": "ROM", "departure_date": LEAVE.isoformat()},
            {
                "origin": "ROM",
                "destination": "TUN",
                "departure_date": (LEAVE + timedelta(days=7)).isoformat(),
            },
        ],
        "passengers": [{"type": "adult"}, {"type": "adult"}, {"age": 6}],
    }
    assert answer["status"] == "found"
    assert answer["test_mode"] is True
    assert answer["origin"]["code"] == "TUN"
    [found] = answer["offers"]
    assert found["price"] == "450.00"
    assert found["outbound"]["stops"] == 0
    assert found["inbound"]["stops"] == 1
    assert found["inbound"]["destination"] == "TUN"


def test_uses_the_return_date_of_the_customer(search, duffel):
    back = (LEAVE + timedelta(days=9)).isoformat()
    search({"nights": None, "end_date": back})

    trip = json.loads(duffel.requests[-1].content)["data"]
    assert trip["slices"][1]["departure_date"] == back


def test_one_way_searches_and_shows_only_the_outbound_flight(search, duffel):
    cheap, dear, later = offer("90.00"), offer("95.00"), offer("120.00", leaves="10:00")
    duffel.offers = [dear, cheap, later]
    for found in duffel.offers:
        del found["slices"][1]
    answer = search({"nights": None, "one_way": True}).json()

    assert json.loads(duffel.requests[-1].content)["data"]["slices"] == [
        {"origin": "TUN", "destination": "ROM", "departure_date": LEAVE.isoformat()}
    ]
    assert [found["price"] for found in answer["offers"]] == ["90.00", "120.00"]
    assert [found["inbound"] for found in answer["offers"]] == [None, None]


def test_nights_do_not_add_a_return_to_a_one_way_trip(search, duffel):
    del duffel.offers[0]["slices"][1]

    assert search({"nights": 7, "one_way": True}).json()["status"] == "found"
    assert len(json.loads(duffel.requests[-1].content)["data"]["slices"]) == 1


def test_never_shows_a_return_trip_without_its_return(search, duffel):
    del duffel.offers[0]["slices"][1]

    assert search().status_code == 502


def test_shows_the_three_cheapest_different_flights(search, duffel):
    duffel.offers = [
        offer("1000.00", leaves="06:00"),
        offer("90.00", leaves="07:00"),
        offer("95.00", leaves="07:00"),  # The same flights, at a higher price.
        offer("501.00", leaves="10:00"),
        offer("200.00", leaves="11:00"),
        offer("10.00", currency="USD", leaves="12:00"),
    ]
    offers = search().json()["offers"]

    assert [found["price"] for found in offers] == ["90.00", "200.00", "501.00"]
    assert [found["over_budget"] for found in offers] == [False, False, True]


def test_shows_the_details_of_each_flight(search, duffel):
    duffel.offers = [detailed_offer()]
    [found] = search().json()["offers"]
    out, back = found["outbound"], found["inbound"]

    assert (out["minutes"], back["minutes"]) == (146, 25 * 60)
    [flight] = out["flights"]
    assert flight["origin"] == {
        "code": "TUN", "name": "Tunis-Carthage Airport", "city": "Tunis", "terminal": "M",
    }
    assert (flight["airline"], flight["number"]) == ("British Airways", "BA 1234")
    assert flight["operated_by"] == "Iberia"
    assert [stop["code"] for stop in flight["stops"]] == ["PMO"]
    assert out["stops"] == 1
    # The third traveller has no line about cabin bags, so we promise none.
    assert (out["checked_bags"], out["cabin_bags"]) == (1, None)

    assert [flight["destination"]["code"] for flight in back["flights"]] == ["MLA", "TUN"]
    # The same airline sells and flies: nothing to add.
    assert back["flights"][0]["operated_by"] is None


def test_missing_details_stay_empty(search):
    [found] = search().json()["offers"]
    out = found["outbound"]

    assert (out["minutes"], out["checked_bags"], out["cabin_bags"]) == (None, None, None)
    [flight] = out["flights"]
    assert flight["origin"] == {"code": "TUN", "name": None, "city": None, "terminal": None}
    assert (flight["airline"], flight["number"], flight["minutes"]) == (None, None, None)


def test_other_bags_do_not_make_other_flights(search, duffel):
    with_bags, without = detailed_offer(), detailed_offer()
    without["total_amount"] = "300.00"
    for traveller in without["slices"][0]["segments"][0]["passengers"]:
        traveller["baggages"] = [{"type": "checked", "quantity": 0}]
    duffel.offers = [with_bags, without]
    [found] = search().json()["offers"]

    assert (found["price"], found["outbound"]["checked_bags"]) == ("300.00", 0)


def test_does_not_compare_two_currencies(search):
    [found] = search({"budget_currency": "TND"}).json()["offers"]

    assert found["currency"] == "EUR"
    assert found["over_budget"] is None


def test_says_when_there_are_no_flights(search, duffel):
    duffel.offers = []

    assert search().json()["status"] == "no_flights"


@pytest.mark.parametrize(
    ("changes", "status"),
    [
        ({"start_date": None, "travel_month": "2099-04"}, "needs_start_date"),
        ({"start_date": "2020-04-10"}, "dates_passed"),
        ({"adults": 9}, "too_many_travellers"),
    ],
)
def test_asks_instead_of_searching(search, duffel, changes, status):
    assert search(changes).json()["status"] == status
    assert duffel.requests == []


def test_asks_which_place_then_uses_the_choice(search, duffel):
    answer = search({"destination": "Valencia"}).json()

    assert answer["status"] == "choose_destination"
    assert [place["country"] for place in answer["places"]] == ["ES", "VE"]

    chosen = {"origin": answer["origin"], "destination": answer["places"][0]}
    duffel.requests.clear()
    assert search({"destination": "Valencia"}, **chosen).json()["status"] == "found"
    [only_request] = duffel.requests
    assert json.loads(only_request.content)["data"]["slices"][0]["destination"] == "VLC"


def test_never_replaces_a_place_without_an_airport(search):
    answer = search({"departure_city": "Atlantis"}).json()

    assert answer["status"] == "choose_origin"
    assert answer["places"] == []


def test_place_names_ignore_accents_but_countries_are_not_cities():
    malaga = Place(code="AGP", name="Málaga Airport", city="Málaga", country="ES")
    assert pick_place("malaga", [malaga]) == (malaga, [])
    assert pick_place("Spain", [malaga]) == (None, [malaga])


@pytest.mark.parametrize("changes", [{"adults": None}, {"child_ages": [6, 9]}])
def test_refuses_an_incomplete_brief(search, duffel, changes):
    assert search(changes).status_code == 422
    assert duffel.requests == []


def test_never_shows_live_offers(search, duffel):
    duffel.live_mode = True

    assert search().status_code == 502


@pytest.mark.parametrize(
    ("answer", "status", "calls"),
    [
        (httpx.Response(429), 503, 3),
        (httpx.Response(401, text="private words"), 502, 1),
        (httpx.Response(500, text="private words"), 502, 3),
        (httpx.Response(200, json={"private words": 1}), 502, 3),
        (httpx.ReadTimeout("too slow"), 504, 3),
    ],
)
def test_failures_become_clear_errors(search, caplog, answer, status, calls):
    seen = []

    def handler(request):
        seen.append(request)
        if isinstance(answer, Exception):
            raise answer
        return answer

    with caplog.at_level(logging.WARNING):
        response = search(handler=handler)

    assert response.status_code == status
    assert len(seen) == calls
    assert "Flight search failed" in caplog.text
    assert "private words" not in caplog.text + response.text
    assert "duffel_test_" not in caplog.text + response.text


@pytest.mark.parametrize("token", [None, "duffel_live_not-real"])
def test_refuses_a_missing_or_live_token(monkeypatch, token):
    settings = Settings(_env_file=None, duffel_token=token)
    monkeypatch.setattr("app.trips.api.Settings", lambda: settings)
    get_flight_client.cache_clear()

    response = TestClient(app).post("/flight-searches", json={"brief": BRIEF})

    assert response.status_code == 500
    assert "DUFFEL_TOKEN" in response.json()["detail"]
    assert "not-real" not in response.text
