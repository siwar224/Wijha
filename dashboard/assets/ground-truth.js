// The part of the Evaluation page about the checked questions of ground_truth/.
import { api, badge, count, date, facts, h, language, notice, openPanel, score, stat, stats } from "./common.js";

const TITLE = "Main test: the checked questions";
const percent = (share) => `${Math.round(share * 100)}%`;
const rate = (hits, total) => total ? `${percent(hits / total)} (${hits} of ${total})` : "No question";

/** measures and beforeAfter: the tables of the other test, so that both look the same. */
export async function groundTruth(measures, beforeAfter, reload) {
  const message = h("div", { role: "status" });
  const button = h("button", { type: "button", class: "primary", onclick: run }, "Run again");
  const top = (title, ...text) => h("div", { class: "top" }, h("div", {}, h("h2", {}, title), h("p", {}, text)), h("div", { class: "actions" }, button));

  async function run() {
    button.disabled = true;
    message.replaceChildren(notice("info", "Searching all the questions…"));
    try {
      await api("/ground-truth/runs", { method: "POST" });
      reload();
    } catch (error) {
      message.replaceChildren(notice("bad", error.message));
      button.disabled = false;
    }
  }

  let report;
  try {
    report = await api("/ground-truth");
  } catch (error) {
    return [h("h2", {}, TITLE), notice("bad", `These results could not be loaded: ${error.message} If the dashboard was open before this part existed, stop it and start it again.`)];
  }
  if (!report) return [top(TITLE, "No result yet. A run sends the questions to Cloudflare."), message];

  const { all, hit_1_range: one, hit_3_range: three, every_question: every, several_facts: several, several_chunks: spread, languages, same_for_everybody: same } = report.summary;
  const range = ([low, high]) => `Probably between ${percent(low)} and ${percent(high)}`;
  const group = (verdict) => report.questions.filter((item) => item.verdict === verdict).length;
  return [
    top(`Main test: the ${count(report.questions.length, "checked question")}`, `Written without looking at the search. Siwar reviewed every answer. The scores use the ${all.questions} questions that the chunks can answer. A run sends the questions to Cloudflare.`),
    message,
    report.outdated && notice("", "The chunks changed after this run, so these scores are about the old ones."),
    report.edited && notice("", "The questions or the labels changed after this run."),
    stats(
      stat("Hit@1: right chunk first", percent(all.hit_1 / all.questions), `${all.hit_1} of ${all.questions}. ${range(one)}.`, all.hit_1 / all.questions),
      stat("Hit@3: right chunk in the first 3", percent(all.hit_3 / all.questions), `${all.hit_3} of ${all.questions}. ${range(three)}.`, all.hit_3 / all.questions),
      stat("Hit@5: right chunk in the first 5", percent(all.hit_5 / all.questions), `${all.hit_5} of ${all.questions}. The search gives back 5 chunks.`, all.hit_5 / all.questions),
      stat("MRR: how high in the first 3", all.mrr.toFixed(2), "1 means always first.", all.mrr),
      stat("Every needed fact in the first 5", percent(every.complete_5 / every.questions), `${every.complete_5} of ${every.questions}. In the first 3: ${every.complete} of ${every.questions}.`, every.complete_5 / every.questions)),
    h("div", { class: "card flush" },
      h("div", { class: "card-head" }, h("h2", {}, "Scores in detail"), h("p", { class: "muted small" }, `Run on ${date(report.ran_at)} with ${report.model}`)),
      measures([
        ["All questions with an answer", all],
        ...Object.entries(languages).map(([code, item]) => [language(code), item]),
        ["Same chunks for everybody, without searching", same],
      ]),
      h("div", { class: "foot" }, facts([
        ["Questions with several facts, all found", rate(several.complete_5, several.questions)],
        ["Questions that need several chunks, all found", rate(spread.complete_5, spread.questions)],
        ["Lost before the search", group("not_in_chunks") === 0 ? "None" : `${count(group("not_in_chunks"), "question")}: the answer is in the original document but in no chunk. The whole system fails here, not the order of the results.`],
        ["No answer in the documents", `${count(group("no_answer"), "question")}: the right reply is "I don't know". The search has no way to say it yet.`],
      ]))),
    report.history && beforeAfter(report.history, ({ id, question }) =>
      h("button", { type: "button", class: "link", dir: "auto", onclick: () => open(report.questions.find((item) => item.id === id)) }, question)),
    table(report.questions),
  ];
}

const VERDICTS = {
  first: ["good", "Right chunk first"],
  in_top: ["warning", "Right chunk 2nd or 3rd"],
  missed: ["bad", "Right chunk missed"],
  not_in_chunks: ["bad", "Lost before the search"],
  no_answer: ["", "No answer in the documents"],
};
const isMistake = (item) => ["in_top", "missed", "not_in_chunks"].includes(item.verdict) || (item.verdict === "first" && item.missing.length > 0);

function result(item) {
  const [kind, label] = VERDICTS[item.verdict];
  return [badge(kind, item.verdict === "in_top" ? `Right chunk in position ${item.position}` : label),
    item.verdict !== "not_in_chunks" && item.missing.length > 0 && h("div", { class: "muted small" }, `${item.missing.length} of ${count(item.facts, "fact")} missing`)];
}

function table(questions) {
  const filter = h("select", { "aria-label": "Results of the checked questions", onchange: update },
    h("option", { value: "mistake" }, "Mistakes"), h("option", { value: "" }, "Every result"),
    Object.entries(VERDICTS).map(([value, [, label]]) => h("option", { value }, label)));
  const total = h("p", { class: "muted small", role: "status" });
  const rows = h("tbody");

  function update() {
    const shown = questions.filter((item) => !filter.value || (filter.value === "mistake" ? isMistake(item) : item.verdict === filter.value));
    total.textContent = `${shown.length} of ${count(questions.length, "question")}`;
    rows.replaceChildren(...(shown.length ? shown.map((item) => h("tr", {},
      h("td", { class: "muted nowrap" }, item.id),
      h("td", {}, h("button", { type: "button", class: "link", dir: "auto", onclick: () => open(item) }, item.question)),
      h("td", { class: "nowrap" }, language(item.language)),
      h("td", {}, result(item)),
      h("td", { class: "number" }, item.top[0].score.toFixed(3))))
      : [h("tr", {}, h("td", { colspan: 5, class: "muted" }, "No question has this result."))]));
  }

  update();
  return h("section", { class: "card flush" },
    h("div", { class: "card-head" }, h("h2", {}, "Checked questions"), h("div", { class: "filters" }, filter), total),
    h("div", { class: "scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, ["ID", "Question", "Language", "Result", "Best score"].map((name) => h("th", { scope: "col" }, name)))), rows)));
}

function open(item) {
  openPanel(item.id,
    h("p", { class: "text", dir: "auto" }, item.question),
    facts([
      ["Result", h("div", {}, result(item))],
      ["Expected answer", item.expected_answer],
      ["Right chunks", item.right.join(", ") || "None"],
      ["Not in the first 5", item.missing.join("; ") || "Nothing is missing"],
      ["Note", item.note || null],
    ]),
    h("div", {}, h("h3", {}, "First 5 chunks found"), h("div", { class: "context" }, item.top.map((found, index) => h("article", {},
      h("header", {}, h("h3", {}, `${index + 1}. ${found.id}`), h("div", { class: "actions" }, found.right ? badge("good", "Right") : badge("", "Not an answer"), score(found.score))),
      found.text ? h("div", { class: "text", dir: "auto" }, found.text) : h("p", { class: "muted" }, "The chunks changed after the run, so the text is not shown."))))));
}
