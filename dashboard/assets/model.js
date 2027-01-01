import { api, badge, count, crumbs, date, facts, h, heading, language, notice, pages, score, showPage, stat, stats, visaStep } from "./common.js";

const key = decodeURIComponent(location.pathname.split("/")[2]);
const RESULTS = {
  answered: ["good", "Answered"],
  incomplete: ["warning", "Not settled by the documents"],
  not_found: ["", "I don't know"],
  unverified: ["bad", "Refused by the checks"],
  failed: ["bad", "Request failed"],
};
const CHOICES = { chosen: "Chosen", "not chosen": "Not chosen", kept: "Kept active, not chosen" };
const number = (value) => value.toLocaleString("en");
const neurons = (value) => value.toLocaleString("en", { maximumFractionDigits: 1 });
const dollars = (value) => `$${value.toFixed(value && value < 0.01 ? 5 : 3)}`;
const time = (text) => new Date(text).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });

const counters = h("div", { class: "columns one" });
const answer = h("div", { class: "columns one", "aria-live": "polite" });
const details = h("div", { class: "columns one" });

showPage(async () => {
  const report = await api(`/models/${encodeURIComponent(key)}`);
  const { model } = report;
  const input = h("input", { id: "question", dir: "auto", maxlength: 2000, autocomplete: "off", required: true, disabled: !model.active });
  const button = h("button", { class: "primary", disabled: !model.active || report.missing_keys.length > 0 }, "Ask");
  document.title = `${model.name} | Wijha RAG`;
  refresh(report);

  async function ask(event) {
    event.preventDefault();
    if (!input.value.trim()) return;
    button.disabled = true;
    answer.replaceChildren(h("div", { class: "loading", role: "status", "aria-label": "Writing the answer" }, h("i")));
    try {
      const written = await api(`/models/${key}/answers`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question: input.value }) });
      answer.replaceChildren(...show(written));
    } catch (error) {
      answer.replaceChildren(h("div", { role: "alert" }, notice("bad", error.message)));
    }
    // A failed question can also use up a limit, so the counters are read again.
    try {
      refresh(await api(`/models/${key}`));
    } catch (error) {
      counters.replaceChildren(notice("bad", `The counters could not be read again. ${error.message}`));
    }
    button.disabled = false;
  }

  return [
    crumbs(["Models generation"], [model.name]),
    heading(model.name, model.active ? `Ask a question. The search finds ${report.texts} texts, or ${report.texts_per_visa} for each visa if the question is about both, adds the missing parts of a cut list, and this model writes the answer from them.` : "This model is turned off. Its page stays for the report."),
    notice(model.choice === "chosen" ? "info" : "", h("strong", {}, `${CHOICES[model.choice]}. `), model.choice_note),
    model.active && report.missing_keys.length > 0 && notice("bad", `To use this model, add ${report.missing_keys.join(" and ")} to the .env file, then restart the dashboard.`),
    model.active && h("form", { class: "card ask", onsubmit: ask },
      h("label", { for: "question" }, "Question in French, English or Arabic"), input, button,
      h("p", { class: "muted small" }, `The question goes to Groq, where Qwen finds its visa, to Cloudflare for the search, then to ${model.provider} with the texts. Wijha saves neither the question nor the answer, only the numbers.`)),
    answer, counters, comparison(report), details,
  ];
});

// ---------- Counters ----------

function refresh(report) {
  const { model, today, total } = report;
  counters.replaceChildren(...[
    report.unreadable_lines > 0 && notice("bad", `${count(report.unreadable_lines, "line")} of the counter file cannot be read, so the real totals are higher.`),
    stats(
      left(report),
      stat("Questions today", number(today.questions), `${number(total.questions)} in total. ${count(today.requests, "request")} sent today.`),
      stat("Tokens today", number(today.input_tokens + today.output_tokens), `${number(today.input_tokens)} in, ${number(today.output_tokens)} out. In total: ${number(total.input_tokens + total.output_tokens)}.`),
      stat("Cost per question (estimate)", total.measured ? dollars(total.cost / total.measured) : "Not known yet", total.measured ? `On average${total.neurons === null ? "" : `, or ${neurons(total.neurons / total.measured)} neurons`}. Failed requests are left out.` : null),
      stat("Cost in total (estimate)", dollars(total.cost), `${dollars(today.cost)} today${total.neurons === null ? "" : `. ${neurons(total.neurons)} neurons in total`}.`)),
  ].filter(Boolean));
  details.replaceChildren(limits(report), history(report), about(report));
}

const active = (window) => window && new Date(window.resets_at) > new Date();

function left({ model, requests_per_day: day, neurons_left_today: free, today }) {
  if (free !== null) {
    const each = today.measured ? today.neurons / today.measured : 0;
    return stat("Left today (estimate)", `${neurons(free)} neurons`, each ? `About ${number(Math.floor(free / each))} questions like today's.` : `Of ${number(model.neurons_per_day)} free neurons.`, free / model.neurons_per_day);
  }
  if (active(day)) return stat("Requests left today", number(day.remaining), `Of ${number(day.limit)}. Sent by ${model.provider} with the last answer.`, day.remaining / day.limit);
  return stat("Requests left today", "Not known yet", `${model.provider} says it with each answer.`);
}

function limits(report) {
  const { model, requests_per_day: day, tokens_per_minute: minute } = report;
  const docs = `Official page, read on ${new Date(report.read_on).toLocaleDateString("en-GB", { dateStyle: "medium" })}`;
  const said = (name, window, documented) => [name, window?.limit ?? documented,
    active(window) ? `${number(window.remaining)} after the last answer. All back at ${time(window.resets_at)}.` : window ? "All of it again" : "Known after the first answer",
    window ? `Sent by ${model.provider}` : docs];
  const rows = [
    ["Requests per minute", model.requests_per_minute, `${model.provider} does not say`, docs],
    (day || model.requests_per_day) && said("Requests per day", day, model.requests_per_day),
    (minute || model.tokens_per_minute) && said("Tokens per minute", minute, model.tokens_per_minute),
    model.tokens_per_day && ["Tokens per day", model.tokens_per_day, `${number(report.tokens_left_today)} (estimate)`, docs],
    model.neurons_per_day && ["Free neurons per day", model.neurons_per_day, `${neurons(report.neurons_left_today)} (estimate)`, docs],
  ].filter(Boolean);
  return h("section", { class: "card flush" },
    h("div", { class: "card-head" }, h("h2", {}, "Limits"), h("p", { class: "muted small" }, "One question is one request, or more if an answer is refused or a request fails")),
    table(["Limit", "Maximum", "Left", "Where the maximum comes from"], rows.map(([name, maximum, rest, source]) => [name, h("span", { class: "number" }, number(maximum)), rest, source])),
    h("div", { class: "foot small muted" },
      h("p", {}, model.limits_note),
      h("p", {}, model.provider === "Groq"
        ? "The estimate counts only the questions asked on this page since 00:00 UTC. The visa step uses one Qwen request for each question, here and on the Retrieval page. It shares Qwen's limits but is not counted here, and neither is the customer app."
        : "The estimate counts only the questions asked on this page. The search also uses these neurons, to make the vectors, and is not counted here."),
      h("p", {}, "Official pages: ", model.sources.flatMap((source, index) => [index ? ", " : "", h("a", { href: source.url, target: "_blank", rel: "noreferrer" }, source.label)]), ".")));
}

function history({ questions, total }) {
  const withNeurons = total.neurons !== null;
  const head = ["Time", "Result", "Requests", "Tokens in", "Tokens out", "Cost (estimate)", withNeurons && "Neurons (estimate)", "Duration"].filter(Boolean);
  return h("section", { class: "card flush" },
    h("div", { class: "card-head" }, h("h2", {}, "Each question"), h("p", { class: "muted small" }, total.questions > questions.length ? `The last ${questions.length} of ${number(total.questions)}` : "The newest first")),
    questions.length ? table(head, questions.map((item) => [
      date(item.asked_at), badge(...RESULTS[item.result]),
      `${item.requests}${item.failed_requests ? ` (${item.failed_requests} failed)` : ""}`,
      number(item.input_tokens), number(item.output_tokens), dollars(item.cost), ...(withNeurons ? [neurons(item.neurons)] : []), seconds(item.seconds),
    ])) : h("p", { class: "muted foot" }, "No question yet."),
    h("p", { class: "muted small foot" }, "The text of a question is never saved. The provider gives no token count for a failed request."));
}

function comparison({ compared, model: current }) {
  return h("section", { class: "card flush" },
    h("div", { class: "card-head" }, h("h2", {}, "First test: the three models"), h("p", { class: "muted small" }, "The same 6 questions to each, on 1 January 2027")),
    table(["Model", "Choice", "Points", "Average time", "Tokens in", "Tokens out", "Cost (estimate)"], compared.map(({ key: other, name, choice, first_test: test }) => [
      other === current.key ? h("strong", {}, name) : h("a", { href: `/models/${other}` }, name),
      badge({ chosen: "good", "not chosen": "bad", kept: "" }[choice], CHOICES[choice]),
      `${test.points} of 48`, seconds(test.seconds), number(test.input_tokens), number(test.output_tokens), dollars(test.cost)])),
    h("p", { class: "muted small foot" }, "Claude gave the points: faithful, correct, complete, “I don't know” used properly, and language. Six questions are few: they help to choose, but they prove little. The rule about fees was added after this test."));
}

function about(report) {
  const { model } = report;
  return h("section", { class: "card" }, h("h2", {}, "Settings and price"), facts([
    ["Model", h("code", {}, model.id)],
    ["Provider", model.provider],
    ["Stage", model.stage === "Preview" ? badge("warning", "Preview: can be withdrawn at short notice") : model.stage],
    ["Texts given", `${report.texts}, or ${report.texts_per_visa} for each visa if the question is about both. The same for the three models`],
    ["Thinking before the answer", model.thinking],
    ["Longest answer", `${number(report.max_output_tokens)} tokens`],
    ["Price", `$${model.input_price.toFixed(2)} per million tokens in, $${model.output_price.toFixed(2)} per million tokens out${model.cached_price ? `, $${model.cached_price.toFixed(2)} for repeated text` : ""}`],
    ["Neurons", model.input_neurons && `${number(model.input_neurons)} per million tokens in, ${number(model.output_neurons)} per million tokens out`],
    ["About the cost", "The tokens are counted by the provider. The cost is an estimate with the price of the paid plan: inside the free limits you pay nothing."],
  ]));
}

// ---------- The answer ----------

const seconds = (value) => `${value.toFixed(1)} s`;

function show({ visa_step: step, answer: written, context, usage }) {
  return [
    visaStep(step),
    h("section", { class: "card" }, h("h2", {}, "Answer"),
      h("p", {}, badge(...RESULTS[written.status])),
      h("p", { class: "text answer" }, written.text),
      written.status === "unverified" && notice("bad", "The model gave an answer, but twice a quote or a number in it was not in the texts. Wijha does not show it, and sends the customer to the visa office."),
      h("p", { class: "muted small" }, `${language(written.language)} · ${seconds(usage.seconds)} · ${number(usage.input_tokens)} tokens in, ${number(usage.output_tokens)} out · ${dollars(usage.cost)}${usage.neurons === null ? "" : ` or ${neurons(usage.neurons)} neurons`} (estimate) · ${count(usage.requests, "request")}`)),
    written.sources.length > 0 && h("section", { class: "card" }, h("h2", {}, "Sources"),
      h("p", { class: "muted small" }, "The words that prove the answer. Wijha checked that they are really in the texts."),
      h("div", { class: "context" }, written.sources.map(({ chunk, quotes }) => h("article", {},
        h("h3", { dir: "auto" }, chunk.title || "No title"),
        quotes.map((quote) => h("blockquote", { class: "text" }, quote)),
        h("p", { class: "small muted" }, `${chunk.source}, ${pages(chunk).toLowerCase()}, chunk ${chunk.number}`))))),
    h("details", { class: "card" }, h("summary", {}, `The ${context.length} texts that the model received`),
      h("p", { class: "muted small" }, "The model reads them without the names of the pictures, and with \"307,000 TND\" written as \"307 TND\", because a dinar has three decimals."),
      h("div", { class: "context" }, context.map((found, index) => h("article", {},
        h("header", {}, h("h3", { dir: "auto" }, `${index + 1}. ${found.chunk.title || "No title"}`), found.score === null ? h("span", { class: "muted small" }, "Added to complete a list") : score(found.score)),
        h("div", { class: "text", tabindex: "0", role: "region", "aria-label": `Text ${index + 1}` }, found.chunk.text),
        h("p", { class: "small muted" }, `${found.chunk.source}, chunk ${found.chunk.number}`))))),
  ].filter(Boolean);
}

function table(head, rows) {
  return h("div", { class: "scroll" }, h("table", {},
    h("thead", {}, h("tr", {}, head.map((name) => h("th", { scope: "col" }, name)))),
    h("tbody", {}, rows.map((cells) => h("tr", {}, cells.map((cell) => h("td", {}, cell)))))));
}
