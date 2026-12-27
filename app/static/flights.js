// The flight search, on the page that follows the confirmation.
//
// The server searches. This file sends the confirmed brief, asks the customer for
// what the search still needs, and shows the offers. It uses state, render() and the
// small functions of app.js.

// state.flights is null before the first search. Then it holds:
//   searching: true while we wait
//   answer: the last answer of the server
//   error: the key of a sentence in texts.js
//   origin, destination: the places the customer picked from a list

async function searchFlights(chosen = {}) {
  const search = { ...chosen, searching: true };
  state.flights = search;
  render();
  $("flights-title").focus({ preventScroll: true });

  const result = await requestFlights({
    brief: state.answer.brief,
    origin: search.origin ?? null,
    destination: search.destination ?? null,
  });
  // The customer started over or changed the trip while we were waiting.
  if (state.flights !== search) return;

  Object.assign(search, { searching: false }, result);
  render();
}

// Return { answer } or { error }.
async function requestFlights(body) {
  let response;
  try {
    response = await fetch("/flight-searches", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    return { error: "flightsOffline" };
  }

  const data = await response.json().catch(() => null);
  if (response.ok && data?.status) return { answer: data };
  // The technical reason is for the developer (F12, Console), not for the customer.
  console.error("Flight search failed:", response.status, data?.detail);
  return { error: { 503: "flightsBusy", 504: "flightsSlow" }[response.status] ?? "flightsOther" };
}

function renderFlights() {
  if (state.view !== "flights") return;

  const { searching, answer, error } = state.flights ?? {};
  const { brief } = state.answer;
  const needsDate = brief.start_date === null;

  $("flights-status").textContent = searching ? t("flightsSearching") : describeAnswer(answer);
  $("flights-status").classList.toggle("waiting", Boolean(searching));
  if (searching) $("flights-status").append(element("i"), element("i"), element("i"));
  $("flights-error").textContent = error ? t(error) : "";

  // Only a month was given: the customer picks the day, we never pick it for them.
  $("flights-date").hidden = !needsDate;
  // A hidden field that is required would block the button without saying why.
  $("flights-day").disabled = !needsDate;
  if (needsDate) {
    const { first, last } = daysOfMonth(brief.travel_month);
    Object.assign($("flights-day"), { min: first, max: last });
  }

  renderChoices(answer);
  renderOffers(answer, brief);

  // After a result, the same search would give the same answer.
  $("flights-start").hidden = Boolean(searching || answer);
}

function describeAnswer(answer) {
  if (!answer) return t("flightsIntro");
  const { brief } = state.answer;
  if (answer.status.startsWith("choose_")) {
    const value = answer.status === "choose_origin" ? brief.departure_city : brief.destination;
    return t(answer.places.length ? "flightsChoose" : "flightsNoAirport", { value });
  }
  if (answer.status === "found" || answer.status === "no_flights") {
    // The places we searched, so the customer can see a wrong one.
    return t(answer.status === "found" ? "flightsFound" : "flightsNone", {
      from: placeName(answer.origin),
      to: placeName(answer.destination),
    });
  }
  return t({ dates_passed: "flightsPassed", too_many_travellers: "flightsTooMany" }[answer.status] ?? "flightsOther");
}

function placeName({ code, name, country }) {
  const countries = new Intl.DisplayNames(language, { type: "region" });
  return [`${name} (${code})`, country && countries.of(country)].filter(Boolean).join(language === "ar" ? "، " : ", ");
}

function renderChoices(answer) {
  const places = answer?.status.startsWith("choose_") ? answer.places : [];
  $("flights-places").replaceChildren(...places.map((place) => {
    const button = element("button", placeName(place), "second-button");
    button.type = "button";
    button.dir = "auto";
    button.addEventListener("click", () => {
      const { origin, destination } = state.flights;
      searchFlights(answer.status === "choose_origin"
        ? { origin: place, destination }
        // answer.origin: found by the server, or picked in the step before.
        : { origin: answer.origin ?? origin, destination: place });
    });
    return button;
  }));
}

function renderOffers(answer, brief) {
  const offers = answer?.offers ?? [];
  $("offers").replaceChildren(...offers.map(offerCard));

  const notes = [];
  if (offers.length) {
    if (answer.test_mode) notes.push(element("p", t("flightsTest"), "test"));
    if (offers[0].over_budget === null) {
      notes.push(element("p", t("flightsCurrency", { value: offers[0].currency, budget: formatBudget(brief) })));
    }
    if (brief.constraints.length) notes.push(element("p", t("flightsWishes")));
  }
  $("flights-notes").replaceChildren(...notes);
}

function offerCard(offer) {
  const card = element("li", "", "offer");
  const top = element("div", "", "offer-top");
  const airline = element("strong", offer.airline);
  airline.dir = "auto";
  const price = element("strong", formatMoney(Number(offer.price), offer.currency), "price");
  price.dir = "ltr";
  top.append(airline, price);

  const under = element("p", t("flightsPriceFor"), "price-note");
  if (offer.over_budget) under.append(" ", element("b", t("flightsOver")));
  card.append(top, under, legRow("flightsOut", offer.outbound), legRow("flightsBack", offer.inbound));
  return card;
}

function legRow(label, leg) {
  const row = element("div", "", "leg");
  const middle = element("span", plural("stops", leg.stops), "stops");
  row.append(element("span", t(label), "leg-label"), airport(leg.origin, leg.departing_at), middle, airport(leg.destination, leg.arriving_at));
  return row;
}

function airport(code, time) {
  // The time is local to the airport, so it is shown as written, never converted.
  const day = new Intl.DateTimeFormat(locale(), { day: "numeric", month: "short", timeZone: "UTC" });
  const node = element("span", "", "airport");
  node.append(
    element("b", time.slice(11, 16)),
    element("bdi", code),
    element("span", day.format(new Date(time.slice(0, 10)))),
  );
  return node;
}

// The days the customer can pick: in their month, and not in the past.
function daysOfMonth(month) {
  const [year, number] = month.split("-").map(Number);
  const now = new Date();
  const today = [now.getFullYear(), String(now.getMonth() + 1).padStart(2, "0"), String(now.getDate()).padStart(2, "0")].join("-");
  const first = `${month}-01`;
  // Day 0 of the next month is the last day of this one.
  const last = new Date(Date.UTC(year, number, 0)).toISOString().slice(0, 10);
  return { first: first > today ? first : today, last };
}

$("flights-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const { brief } = state.answer;
  if (brief.start_date === null) {
    // The browser has already checked the day: "required", "min" and "max".
    const day = $("flights-day").value;
    Object.assign(brief, { start_date: day, travel_month: null });
    // Also a message, so the day is not lost if the customer changes something later.
    state.messages.push({ role: "customer", text: t("flightsDayMessage", { value: day }) });
  }
  searchFlights({ origin: state.flights?.origin, destination: state.flights?.destination });
});
