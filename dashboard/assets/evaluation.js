import { api, badge, count, crumbs, date, empty, h, heading, language, notice, showPage, stat, stats } from "./common.js";
import { exam } from "./exam.js";
import { groundTruth } from "./ground-truth.js";
import { MISSING, verdictBadge } from "./verdicts.js";

const message = h("div", { role: "status" });
const percent = (share) => `${Math.round(share * 100)}%`;

const build = async () => {
  const { summary, history, documents, questions, labelled_by: author, rule } = await api("/evaluation");
  const button = h("button", { type: "button", class: "primary", onclick: run }, summary ? "Run again" : "Run the evaluation");

  async function run() {
    button.disabled = true;
    message.replaceChildren(notice("info", `Searching ${questions.length} questions…`));
    try {
      await api("/evaluation/runs", { method: "POST" });
      message.replaceChildren();
      showPage(build);
    } catch (error) {
      message.replaceChildren(notice("bad", error.message));
      button.disabled = false;
    }
  }

  const written = await exam();
  return [
    crumbs(["Evaluation"]),
    heading("Evaluation", "How good the written answers are, and how often the search finds the right chunk."),
    ...written.parts,
    ...(await groundTruth(measures, beforeAfter, () => showPage(build))),
    h("div", { class: "top" },
      h("div", {}, h("h2", {}, `First test: ${questions.length} questions`), h("p", {}, "Used while the search was being built, so it is less strict. A run sends the questions to Cloudflare.")),
      h("div", { class: "actions" }, button)),
    message,
    summary?.outdated && notice("", "The chunks changed after this run, so these scores are about the old ones."),
    summary ? scores(summary) : empty("No result yet", "Run the evaluation to measure the search with the labelled questions."),
    beforeAfter(history),
    table(questions, documents),
    !written.scored && h("section", { class: "card" }, h("h2", {}, "Not measured yet"),
      h("div", { class: "tags" }, MISSING.map((name) => badge("", name))),
      h("p", { class: "muted" }, "These judge a written answer, and need a complete final exam. There is also no overall score: it would mix measures that do not exist.")),
    h("details", { class: "card" }, h("summary", {}, "How the questions were labelled"), h("p", {}, rule), h("p", { class: "muted small" }, `Labelled by: ${author}`)),
  ];
};
showPage(build);

function scores(summary) {
  const { all, hit_1_range: one, hit_3_range: three } = summary;
  const range = ([low, high]) => `With so few questions, probably between ${percent(low)} and ${percent(high)}`;
  return h("section", { class: "columns", style: "grid-template-columns: minmax(0, 1fr)" },
    h("h2", {}, "Retrieval relevance"),
    stats(
      stat("Hit@1: right chunk first", percent(all.hit_1 / all.questions), `${all.hit_1} of ${all.questions}. ${range(one)}.`, all.hit_1 / all.questions),
      stat("Hit@3: right chunk in the first 3", percent(all.hit_3 / all.questions), `${all.hit_3} of ${all.questions}. ${range(three)}.`, all.hit_3 / all.questions),
      stat("Hit@5: right chunk in the first 5", percent(all.hit_5 / all.questions), `${all.hit_5} of ${all.questions}. The search gives back 5 chunks.`, all.hit_5 / all.questions),
      stat("MRR: how high in the first 3", all.mrr.toFixed(2), "1 means always first.", all.mrr)),
    h("div", { class: "card flush" }, h("div", { class: "card-head" }, h("h2", {}, "Scores in detail"), h("p", { class: "muted small" }, `Run on ${date(summary.ran_at)} with ${summary.model}`)),
      measures([
        ["All questions with an answer", all],
        ...Object.entries(summary.languages).map(([code, item]) => [language(code), item]),
        ["Without the debatable labels", summary.without_debatable],
        ["Accepting the debatable chunks too", summary.accepting_debatable],
        ["Same chunks for everybody, without searching", summary.same_for_everybody],
      ]),
      h("p", { class: "muted small foot" }, "The last line is a fake search. It shows how easy the test is: a good search must do clearly better.")));
}

const rate = (hits, total) => total ? `${percent(hits / total)} (${hits} of ${total})` : "No question";

function measures(rows) {
  return h("div", { class: "scroll" }, h("table", {},
    h("thead", {}, h("tr", {}, ["Questions", "Hit@1", "Hit@3", "Hit@5", "MRR"].map((name) => h("th", { scope: "col" }, name)))),
    h("tbody", {}, rows.map(([name, item]) => h("tr", {}, h("td", {}, name),
      h("td", { class: "number nowrap" }, rate(item.hit_1, item.questions)), h("td", { class: "number nowrap" }, rate(item.hit_3, item.questions)), h("td", { class: "number nowrap" }, rate(item.hit_5, item.questions)),
      h("td", { class: "number" }, item.mrr?.toFixed(2) ?? "Does not apply"))))));
}

/** The last two versions of the chunks side by side, and the questions that moved. */
function beforeAfter({ runs, changes }, link = questionLink) {
  if (runs.length < 2) return null;
  const [before, after] = runs.slice(-2);
  const better = changes.filter((item) => rank(item.after) < rank(item.before));
  const row = (name, old, now) => h("tr", {}, h("td", {}, name),
    ["hit_1", "hit_3", "hit_5"].flatMap((key) => [h("td", { class: "number nowrap" }, rate(old[key], old.questions)), h("td", { class: "number nowrap" }, rate(now[key], now.questions))]),
    h("td", { class: "number" }, old.mrr.toFixed(2)), h("td", { class: "number" }, now.mrr.toFixed(2)));
  return h("section", { class: "card flush" },
    h("div", { class: "card-head" }, h("h2", {}, "Before and after the last change"), h("p", { class: "muted small" }, after.change ?? "The change was not described")),
    h("div", { class: "scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, ["Questions", "Hit@1 before", "Hit@1 after", "Hit@3 before", "Hit@3 after", "Hit@5 before", "Hit@5 after", "MRR before", "MRR after"].map((name) => h("th", { scope: "col" }, name)))),
      h("tbody", {}, row("All", before.all, after.all), Object.keys(after.languages).map((code) => row(language(code), before.languages[code], after.languages[code]))))),
    h("div", { class: "foot" },
      h("p", { class: "muted small" }, `Before: ${day(before.ran_on)}, ${count(before.chunks, "chunk")}. After: ${day(after.ran_on)}, ${count(after.chunks, "chunk")}.`),
      h("div", { class: "columns" },
        moved(`Better: ${count(better.length, "question")}`, better, link), moved(`Worse: ${count(changes.length - better.length, "question")}`, changes.filter((item) => !better.includes(item)), link))));
}

const rank = (position) => position ?? Infinity;
const day = (text) => new Date(`${text}T12:00`).toLocaleDateString("en-GB", { dateStyle: "medium" });
const place = (position) => position ? `position ${position}` : "not found";

const questionLink = (item) => h("a", { href: `/evaluation/${item.id}`, dir: "auto" }, item.question);

function moved(title, items, link) {
  return h("div", {}, h("h3", {}, title), items.length ? h("ul", { class: "moved" }, items.map((item) => h("li", {},
    link(item),
    h("span", { class: "muted small" }, `${item.id}: ${place(item.before)}, then ${place(item.after)}`)))) : h("p", { class: "muted" }, "None"));
}

function table(questions, documents) {
  const filter = h("select", { "aria-label": "Every result", onchange: update }, h("option", { value: "" }, "Every result"),
    [["first", "Right chunk first"], ["in_top", "Right chunk 2nd or 3rd"], ["missed", "Right chunk missed"], ["no_answer", "No answer in the documents"], ["mistake", "Mistakes: right chunk not first"]].map(([value, label]) => h("option", { value }, label)));
  const search = h("input", { type: "search", placeholder: "Search in the questions", "aria-label": "Search in the questions", oninput: update });
  const total = h("p", { class: "muted small", role: "status" });
  const rows = h("tbody");

  function update() {
    const words = search.value.trim().toLowerCase();
    const shown = questions.filter((item) => (!filter.value || item.verdict === filter.value || (filter.value === "mistake" && ["in_top", "missed"].includes(item.verdict))) && item.question.toLowerCase().includes(words));
    total.textContent = `${shown.length} of ${count(questions.length, "question")}`;
    rows.replaceChildren(...(shown.length ? shown.map((item) => h("tr", {},
      h("td", { class: "muted nowrap" }, item.id),
      h("td", {}, h("a", { href: `/evaluation/${item.id}`, dir: "auto" }, item.question)),
      h("td", { class: "nowrap" }, language(item.language)),
      h("td", {}, verdictBadge(item), item.debatable && h("div", { class: "muted small" }, "Debatable label")),
      h("td", { class: "small" }, item.right.join(", ") || "None"),
      h("td", { class: "small" }, item.top.length ? item.top.flatMap((name, index) => [index ? ", " : null, item.right.includes(name) ? h("strong", {}, name) : name]) : "Not run"),
      h("td", { class: "number" }, item.best_score?.toFixed(3) ?? "Not run")))
      : [h("tr", {}, h("td", { colspan: 7, class: "muted" }, "No question matches these filters."))]));
  }

  update();
  return h("section", { class: "card flush" },
    h("div", { class: "card-head" }, h("h2", {}, "Questions"), h("div", { class: "filters" }, search, filter), total),
    h("div", { class: "scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, ["ID", "Question", "Language", "Result", "Expected", "First 5 found", "Best score"].map((name) => h("th", { scope: "col" }, name)))), rows)),
    h("p", { class: "muted small foot" }, "Right chunks are in bold. Short names: ", Object.entries(documents).map(([name, file]) => `${name} = ${file}`).join("; "), "."));
}
