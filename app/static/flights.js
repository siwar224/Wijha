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
  const { brief } = state.answer;
  if (!answer) return t(brief.one_way ? "flightsIntroOneWay" : "flightsIntro");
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
    notes.push(element("p", t("localTimes")));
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

  // A one-way offer has no way back.
  const under = element("p", t(offer.inbound ? "flightsPriceFor" : "flightsPriceOneWay"), "price-note");
  if (offer.over_budget) under.append(" ", element("b", t("flightsOver")));
  card.append(top, under, legRow("flightsOut", offer.outbound));
  if (offer.inbound) card.append(legRow("flightsBack", offer.inbound));
  return card;
}

// Every detail below comes from Duffel. A detail it did not send is left out, never guessed.
function legRow(label, leg) {
  const row = element("section", "", "leg");
  // Missing when the offers were saved by an older version of the page.
  const flights = leg.flights ?? [];
  const [first, last] = [flights[0], flights.at(-1)];

  const middle = element("span", "", "journey");
  if (leg.minutes) middle.append(element("span", formatMinutes(leg.minutes)));
  middle.append(element("span", plural("stops", leg.stops), "stops"));

  const times = element("div", "", "leg-times");
  times.append(
    airport(first?.origin ?? { code: leg.origin }, leg.departing_at),
    middle,
    airport(last?.destination ?? { code: leg.destination }, leg.arriving_at, leg.departing_at),
  );
  row.append(element("h3", t(label)), times);

  const list = element("ol", "", "leg-flights");
  flights.forEach((flight, i) => {
    if (i > 0) list.append(connection(flights[i - 1].destination, flight.origin));
    const item = flightRow(flight, flights.length > 1);
    if (item.childNodes.length) list.append(item);
  });
  if (list.childNodes.length) row.append(list);

  const bags = formatBags(leg);
  if (bags) row.append(element("p", bags, "bags"));
  return row;
}

// departed: only for an arrival, to say when it is on another day.
function airport(place, time, departed = time) {
  const node = element("div", "", "airport");
  const code = element("p", "", "airport-time");
  code.append(element("b", time.slice(11, 16)), " ", element("bdi", place.code));
  const date = element("p", formatDay(time));
  const days = daysBetween(departed, time);
  if (days) date.append(" ", element("b", days > 0 ? plural("arrivesLater", days) : t("arrivesBefore"), "other-day"));
  node.append(code, date);

  const name = airportName(place);
  if (name) {
    const line = element("p");
    line.append(element("bdi", name));
    node.append(line);
  }
  if (place.terminal) node.append(element("p", t("terminal", { value: place.terminal })));
  return node;
}

// One flight: who sells it, its number, who flies it. With a connection, also its own times.
function flightRow(flight, showTimes) {
  const item = element("li");
  if (showTimes) {
    const times = element("p", "", "flight-times");
    const arrival = element("span", `${flight.arriving_at.slice(11, 16)} ${flight.destination.code}`);
    const departure = element("span", `${flight.departing_at.slice(11, 16)} ${flight.origin.code}`);
    for (const node of [departure, arrival]) node.dir = "ltr";
    times.append(departure, element("i"), arrival);
    // The date only when it changes during this flight: the rest is shown above.
    if (daysBetween(flight.departing_at, flight.arriving_at)) times.append(element("span", formatDay(flight.arriving_at)));
    if (flight.minutes) times.append(element("span", formatMinutes(flight.minutes), "flight-length"));
    item.append(times);
  }
  if (flight.airline || flight.number) {
    const line = element("p", "", "carrier");
    if (flight.airline) line.append(element("bdi", flight.airline), " ");
    if (flight.number) line.append(element("bdi", flight.number, "flight-number"));
    item.append(line);
  }
  if (flight.operated_by) item.append(element("p", t("operatedBy", { value: isolate(flight.operated_by) })));
  for (const stop of flight.stops) item.append(element("p", t("landsAt", { value: fullName(stop) })));
  return item;
}

function connection(landing, leaving) {
  // Some connections leave from another airport of the same city: easy to miss.
  const text = landing.code === leaving.code
    ? t("changePlanes", { value: fullName(landing) })
    : t("changeAirport", { from: fullName(landing), to: fullName(leaving) });
  return element("li", text, "connection");
}

function airportName({ name, city }) {
  // "Tunis-Carthage Airport" already says the city, "Heathrow" does not.
  return name && city && !name.includes(city) ? `${name}, ${city}` : name ?? city;
}

function fullName(place) {
  const name = airportName(place);
  return isolate(name ? `${name} (${place.code})` : place.code);
}

// Invisible marks around a Latin name, so it does not mix up an Arabic sentence.
function isolate(text) {
  return `\u2068${text}\u2069`;
}

function formatBags({ checked_bags: checked, cabin_bags: cabin }) {
  const parts = [];
  if (Number.isInteger(checked)) parts.push(plural("checkedBags", checked));
  if (Number.isInteger(cabin)) parts.push(plural("cabinBags", cabin));
  return parts.length ? t("bags", { value: new Intl.ListFormat(language).format(parts) }) : "";
}

function formatMinutes(minutes) {
  const unit = (number, name) => new Intl.NumberFormat(locale(), { style: "unit", unit: name, unitDisplay: "short" }).format(number);
  const parts = [];
  if (minutes >= 60) parts.push(unit(Math.floor(minutes / 60), "hour"));
  if (minutes % 60) parts.push(unit(minutes % 60, "minute"));
  return parts.join(" ");
}

// Times are local to each airport, so they are shown as written, never converted.
function formatDay(time) {
  return new Intl.DateTimeFormat(locale(), { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" })
    .format(new Date(time.slice(0, 10)));
}

function daysBetween(start, end) {
  return (new Date(end.slice(0, 10)) - new Date(start.slice(0, 10))) / 86_400_000;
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
