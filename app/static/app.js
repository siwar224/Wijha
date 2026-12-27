// The page in one idea: "state" holds everything we know, and render() draws the
// page from it. Every action changes the state, then calls render().

const MAX_CHARACTERS = 2000;
const SLOW_AFTER_MS = 8000;

// What the customer has to tell us. One detail can cover several fields of the brief.
const DETAILS = [
  ["destination"],
  ["departure_city"],
  ["start_date"],
  ["nights"],
  ["adults", "children", "child_ages"],
  ["budget_amount", "budget_currency"],
];

function firstState() {
  return {
    view: "start", // start, chat, recap or confirmed
    // The server stores nothing, so this list is the only memory of the conversation.
    // Each entry is { role: "customer" or "app", text: "..." }, oldest first.
    messages: [],
    pending: null, // the message waiting for its answer
    slow: false,
    answer: null, // the last answer of the server
    error: null, // { key, n }: a sentence of texts.js
    notice: null, // the key of a sentence that is not an error
    voice: null, // the recording in progress, see voice.js
    flights: null, // the flight search, see flights.js
  };
}

let state = firstState();
// English first. The page then follows the language the customer writes in, unless
// they choose one themselves.
let language = "en";
let languageChosen = false;

const $ = (id) => document.getElementById(id);
const messageBox = $("message");
const noMotion = matchMedia("(prefers-reduced-motion: reduce)");


// ---------- Words, numbers and dates in the customer's language ----------

function t(key, values = {}) {
  let text = TEXTS[language][key];
  for (const [name, value] of Object.entries(values)) {
    text = text.replace(`{${name}}`, value);
  }
  return text;
}

function plural(key, n, values = {}) {
  const forms = TEXTS[language][key];
  const form = n === 0 && forms.zero ? "zero" : new Intl.PluralRules(language).select(n);
  return Object.entries({ n, ...values }).reduce(
    (text, [name, value]) => text.replace(`{${name}}`, value),
    forms[form] ?? forms.other,
  );
}

// Prefer the customer's own region: April is "أفريل" in Tunis but "أبريل" in Riyadh.
function locale() {
  const defaults = { en: "en-GB", fr: "fr-FR", ar: "ar-TN" };
  const own = navigator.languages.find((tag) => tag.startsWith(language + "-"));
  // Some regions use another calendar or other digits, so ask for ours.
  return new Intl.Locale(own ?? defaults[language], { calendar: "gregory", numberingSystem: "latn" });
}

// timeZone "UTC": otherwise 10 April can become 9 April west of Greenwich.
function formatDates({ start_date, end_date, travel_month }) {
  const day = new Intl.DateTimeFormat(locale(), {
    weekday: "short", day: "numeric", month: "long", year: "numeric", timeZone: "UTC",
  });
  if (start_date && end_date) return day.formatRange(new Date(start_date), new Date(end_date));
  if (start_date) return day.format(new Date(start_date));

  const month = new Intl.DateTimeFormat(locale(), { month: "long", year: "numeric", timeZone: "UTC" });
  const lines = [];
  if (travel_month) lines.push(month.format(new Date(travel_month + "-01")));
  if (end_date) lines.push(t("until", { value: day.format(new Date(end_date)) }));
  return lines.join(" ");
}

function formatBudget({ budget_amount: amount, budget_currency: currency }) {
  return amount === null ? currency ?? "" : formatMoney(amount, currency);
}

function formatMoney(amount, currency) {
  // Some Arabic regions write 4500 as "4.500", which others read as four and a half.
  // The French way, "4 500", is clear for everyone.
  const numbers = new Intl.NumberFormat(language === "ar" ? "fr" : locale(), {
    // 312 or 289.90, but never 289.9.
    minimumFractionDigits: Number.isInteger(amount) ? 0 : 2,
    maximumFractionDigits: 2,
  });
  // The code (TND) and not a symbol: "$" or "DT" is not clear for everyone.
  return [numbers.format(amount), currency].filter(Boolean).join(" ");
}

function formatTravellers({ adults, children, child_ages: ages }) {
  const people = [];
  if (adults !== null) people.push(plural("adults", adults));
  if (children !== null) people.push(plural("children", children));

  const lines = [people.join(language === "ar" ? "، " : ", ")];
  if (ages.length) {
    const list = new Intl.ListFormat(locale(), { type: "conjunction" });
    const value = list.format(ages.map((age) => (age === 0 ? t("baby") : String(age))));
    lines.push(plural("ages", ages.length === 1 ? 1 : 5, { value }));
  }
  return lines.filter(Boolean);
}

// The rows of the trip, as { label, lines, needed }. Only what the customer said.
function listFacts({ brief, missing }) {
  const isMissing = (...fields) => fields.some((field) => missing.includes(field));
  const rows = [
    { label: "dates", lines: [formatDates(brief)], needed: isMissing("start_date") },
    {
      label: "stay",
      lines: brief.nights === null ? [] : [plural("nights", brief.nights)],
      needed: isMissing("nights"),
    },
    {
      label: "travellers",
      lines: formatTravellers(brief),
      needed: isMissing("adults", "children", "child_ages"),
    },
    {
      label: "budget",
      lines: [formatBudget(brief)],
      needed: isMissing("budget_amount", "budget_currency"),
    },
    { label: "wishes", lines: brief.constraints, needed: false },
  ];
  return rows
    .map((row) => ({ ...row, lines: row.lines.filter(Boolean) }))
    .filter((row) => row.lines.length || row.needed);
}


// ---------- Drawing the page ----------

// textContent never runs HTML, so a customer or a model that writes "<b>" only
// shows those characters.
function element(tag, text = "", className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
}

function render() {
  document.documentElement.lang = language;
  document.documentElement.dir = language === "ar" ? "rtl" : "ltr";
  document.body.dataset.view = state.view;
  document.title = `Wijha: ${t(state.view === "confirmed" ? "confirmedTitle" : "headline")}`;
  document.querySelector(`[name="language"][value="${language}"]`).checked = true;
  for (const node of document.querySelectorAll("[data-text]")) {
    node.textContent = t(node.dataset.text);
  }

  renderExamples();
  renderConversation();
  renderForm();
  $("trip").hidden = !state.answer;
  if (state.answer) {
    renderTrip(state.answer);
    renderFlights();
  }
}

function renderExamples() {
  $("examples").replaceChildren(...t("exampleTrips").map(({ place, text }) => {
    const button = element("button");
    button.type = "button";
    button.append(element("strong", place), element("span", text));
    button.addEventListener("click", () => {
      messageBox.value = text;
      renderCounter();
      messageBox.focus();
    });
    return button;
  }));
}

function renderConversation() {
  const bubbles = state.messages.map(({ role, text }) => bubble(text, role));
  if (state.pending) {
    bubbles.push(bubble(state.pending, "customer"));
    const waiting = bubble(t(state.slow ? "stillThinking" : "thinking"), "app waiting");
    waiting.append(element("i"), element("i"), element("i"));
    bubbles.push(waiting);
  }
  $("conversation").replaceChildren(...bubbles);
}

function bubble(text, className) {
  const node = element("p", text, "bubble " + className);
  node.dir = "auto";
  return node;
}

function renderForm() {
  const isComplete = state.answer?.status === "complete";
  const label = state.view === "start" ? "labelStart" : isComplete ? "labelChange" : "labelReply";
  $("label").textContent = t(label);
  $("back").hidden = !isComplete;
  $("back").disabled = $("send").disabled = $("restart").disabled = state.pending !== null;
  $("error").textContent = state.error ? t(state.error.key, { n: state.error.n }) : "";
  renderVoice();
  renderCounter();
}

function renderCounter() {
  const count = countCharacters(messageBox.value);
  // Only useful near the limit.
  $("counter").textContent = count > MAX_CHARACTERS * 0.8 ? `${count} / ${MAX_CHARACTERS}` : "";
  $("counter").classList.toggle("too-long", count > MAX_CHARACTERS);
}

function renderTrip({ brief, missing }) {
  const done = DETAILS.filter((fields) => !fields.some((field) => missing.includes(field))).length;
  $("progress").textContent = t("progress", { n: done, total: DETAILS.length });

  const facts = listFacts({ brief, missing });
  for (const list of [$("trip-facts"), $("recap-facts")]) {
    list.replaceChildren(...facts.map(factRow));
  }

  const isConfirmed = state.view === "confirmed";
  $("recap-title").textContent = t(isConfirmed ? "confirmedTitle" : "recapTitle");
  $("recap-intro").textContent = t(isConfirmed ? "confirmedIntro" : "recapIntro");

  for (const route of document.querySelectorAll(".route")) {
    showCity(route.querySelector(".from"), brief.departure_city);
    showCity(route.querySelector(".to"), brief.destination);
  }
  flyTo($("trip-route"), done / DETAILS.length);
  flyTo($("recap-route"), state.view === "recap" || isConfirmed ? 1 : 0);
}

function factRow({ label, lines, needed }) {
  const row = element("div", "", label);
  row.append(element("dt", t(label)));
  for (const line of lines) {
    const value = element("dd", line);
    value.dir = "auto";
    row.append(value);
  }
  if (needed) row.append(element("dd", t("needed"), "needed"));
  return row;
}

function showCity(node, city) {
  // <bdi> keeps an Arabic name from reordering the text around it.
  node.replaceChildren(element("bdi", city ?? t("needed")));
  node.classList.toggle("needed", city === null);
}

// Move the plane of a route to a point between 0 (departure) and 1 (arrival).
function flyTo(route, goal) {
  const from = Number(route.dataset.position ?? 0);
  if (from === goal && route.dataset.position) return;
  route.dataset.position = goal;

  const path = route.querySelector(".path");
  const length = path.getTotalLength();
  const duration = noMotion.matches ? 0 : 1400;
  const begin = performance.now();

  function step(now) {
    if (Number(route.dataset.position) !== goal) return; // A newer flight took over.
    const time = duration ? Math.min(Math.max(now - begin, 0) / duration, 1) : 1;
    const position = from + (goal - from) * (1 - (1 - time) ** 3); // Slows down on arrival.
    const here = path.getPointAtLength(position * length);
    const before = path.getPointAtLength(position * length - 1);
    const after = path.getPointAtLength(position * length + 1);
    const angle = (Math.atan2(after.y - before.y, after.x - before.x) * 180) / Math.PI;
    route.querySelector(".plane").setAttribute("transform", `translate(${here.x} ${here.y}) rotate(${angle})`);
    route.querySelector(".flown").style.strokeDashoffset = 1 - position;
    if (time < 1) requestAnimationFrame(step);
  }
  step(begin);
}


// ---------- Talking to the server ----------

// [...value] counts characters the way Python's len() does. value.length would
// count an emoji as two.
function countCharacters(value) {
  return [...value].length;
}

// Send the whole conversation and return { answer } or { error }.
async function requestBrief(messages) {
  let response;
  try {
    response = await fetch("/trip-requests", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages }),
    });
  } catch {
    return { error: "errorOffline" };
  }

  const data = await response.json().catch(() => null);
  if (response.ok && data?.brief && Array.isArray(data.missing)) {
    return { answer: data };
  }
  // The technical reason is for the developer (F12, Console), not for the customer.
  console.error("Trip request failed:", response.status, data?.detail);
  return { error: { 503: "errorBusy", 504: "errorSlow" }[response.status] ?? "errorOther" };
}

async function send() {
  if (state.pending !== null || state.voice) return;

  const text = messageBox.value.trim();
  const tooLong = countCharacters(messageBox.value) > MAX_CHARACTERS;
  if (!text || tooLong) {
    state.error = { key: tooLong ? "errorTooLong" : "errorEmpty", n: MAX_CHARACTERS };
    render();
    messageBox.focus();
    return;
  }

  const viewBefore = state.view;
  Object.assign(state, { view: "chat", pending: text, slow: false, error: null, notice: null });
  messageBox.value = "";
  render();
  $("form").scrollIntoView({ block: "end" });
  const slowTimer = setTimeout(() => {
    state.slow = true;
    renderConversation();
  }, SLOW_AFTER_MS);

  const entry = { role: "customer", text };
  const { answer, error } = await requestBrief([...state.messages, entry]);
  clearTimeout(slowTimer);
  state.pending = null;

  if (error) {
    // Put the message back in the box, unless the customer already wrote another.
    messageBox.value = messageBox.value ? `${text}\n${messageBox.value}` : text;
    Object.assign(state, { view: viewBefore, error: { key: error } });
    render();
    messageBox.focus();
    return;
  }

  // Kept only once it worked, so sending again never sends it twice.
  state.messages.push(entry);
  if (answer.question) {
    state.messages.push({ role: "app", text: answer.question });
  }
  state.answer = answer;
  state.flights = null; // The offers were for the trip as it was before.
  if (!languageChosen) language = answer.brief.language;

  if (answer.status === "complete") {
    showView("recap");
  } else {
    render();
    $("form").scrollIntoView({ block: "end" });
    messageBox.focus({ preventScroll: true });
  }
}

function showView(view) {
  Object.assign(state, { view, error: null, notice: null });
  render();
  scrollTo(0, 0);
  // Move the focus too, so a screen reader announces the new screen.
  (view === "recap" || view === "confirmed" ? $("recap-title") : messageBox).focus({ preventScroll: true });
}


// ---------- What the customer can do ----------

$("form").addEventListener("submit", (event) => {
  event.preventDefault(); // Stop the browser from reloading the page.
  send();
});

messageBox.addEventListener("input", renderCounter);
messageBox.addEventListener("keydown", (event) => {
  // With a real keyboard, Enter sends and Shift+Enter adds a line. On a touch
  // screen Enter adds a line, and isComposing means an accent is being typed.
  const hasKeyboard = matchMedia("(pointer: fine)").matches;
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing && hasKeyboard) {
    event.preventDefault();
    send();
  }
});

for (const choice of document.querySelectorAll('[name="language"]')) {
  choice.addEventListener("change", () => {
    language = choice.value;
    languageChosen = true;
    render();
  });
}

$("speak").addEventListener("click", startVoice);
$("voice-done").addEventListener("click", finishRecording);
$("voice-cancel").addEventListener("click", cancelVoice);
$("voice").addEventListener("keydown", (event) => {
  if (event.key === "Escape") cancelVoice();
});

$("confirm").addEventListener("click", () => showView("confirmed"));
$("change").addEventListener("click", () => showView("chat"));
$("back").addEventListener("click", () => showView("recap"));

for (const button of [$("restart"), $("another")]) {
  button.addEventListener("click", () => {
    cancelVoice();
    state = firstState();
    messageBox.value = "";
    for (const route of document.querySelectorAll(".route")) delete route.dataset.position;
    showView("start");
  });
}

for (const route of document.querySelectorAll(".route")) {
  route.append($("route").content.cloneNode(true));
}
render();
