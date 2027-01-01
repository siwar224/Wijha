// The part of the Evaluation page about the 50 checked questions.
import { api, badge, count, date, facts, h, language, notice, openPanel, score, stat, stats } from "./common.js";

const COMMAND = h("code", {}, "python -m evals.run_ground_truth");
const TITLE = "Main test: the 50 checked questions";
const percent = (share) => `${Math.round(share * 100)}%`;
const rate = (hits, total) => total ? `${percent(hits / total)} (${hits} of ${total})` : "No question";

/** measures: the table of scores of the other test, so that both look the same. */
export async function groundTruth(measures) {
  let report;
  try {
    report = await api("/ground-truth");
  } catch (error) {
    return [h("h2", {}, TITLE), notice("bad", `These results could not be loaded: ${error.message} If the dashboard was open before this part existed, stop it and start it again.`)];
  }
  if (!report) return [h("h2", {}, TITLE), notice("info", "No result yet. To measure, run ", COMMAND, ".")];

  const { all, hit_1_range: one, hit_3_range: three, every_question: every, several_facts: several, several_chunks: spread, languages, same_for_everybody: same } = report.summary;
  const range = ([low, high]) => `Probably between ${percent(low)} and ${percent(high)}`;
  const group = (verdict) => report.questions.filter((item) => item.verdict === verdict).length;
  return [
    h("h2", {}, TITLE),
    h("p", { class: "muted" }, `Written without looking at the search. Siwar reviewed every answer. The scores use the ${all.questions} questions that the chunks can answer.`),
    report.outdated && notice("", "The chunks changed after this run, so these scores are about the old ones."),
    report.edited && notice("", "The questions or the labels changed after this run."),
    stats(
      stat("Hit@1: right chunk first", percent(all.hit_1 / all.questions), `${all.hit_1} of ${all.questions}. ${range(one)}.`, all.hit_1 / all.questions),
      stat("Hit@3: right chunk in the first 3", percent(all.hit_3 / all.questions), `${all.hit_3} of ${all.questions}. ${range(three)}.`, all.hit_3 / all.questions),
      stat("MRR: how high the right chunk is", all.mrr.toFixed(2), "1 means always first.", all.mrr),
      stat("Every needed fact in the first 3", percent(every.complete / every.questions), `${every.complete} of ${every.questions}.`, every.complete / every.questions)),
    h("div", { class: "card flush" },
      h("div", { class: "card-head" }, h("h2", {}, "Scores in detail"), h("p", { class: "muted small" }, `Run on ${date(report.ran_at)} with ${report.model}`)),
      measures([
        ["All questions with an answer", all],
        ...Object.entries(languages).map(([code, item]) => [language(code), item]),
        ["Same 3 chunks for everybody, without searching", same],
      ]),
      h("div", { class: "foot" }, facts([
        ["Questions with several facts, all found", rate(several.complete, several.questions)],
        ["Questions that need several chunks, all found", rate(spread.complete, spread.questions)],
        ["Lost before the search", `${count(group("not_in_chunks"), "question")}: the answer is in the original document but in no chunk. The whole system fails here, not the order of the results.`],
        ["No answer in the documents", `${count(group("no_answer"), "question")}: the right reply is "I don't know". The search has no way to say it yet.`],
      ]))),
    table(report.questions),
    h("p", { class: "muted small" }, "To measure again after a change, run ", COMMAND, ". Do it rarely: this is the final check."),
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
      ["Not in the first 3", item.missing.join("; ") || "Nothing is missing"],
      ["Note", item.note || null],
    ]),
    h("div", {}, h("h3", {}, "First 3 chunks found"), h("div", { class: "context" }, item.top.map((found, index) => h("article", {},
      h("header", {}, h("h3", {}, `${index + 1}. ${found.id}`), h("div", { class: "actions" }, found.right ? badge("good", "Right") : badge("", "Not an answer"), score(found.score))),
      found.text ? h("div", { class: "text", dir: "auto" }, found.text) : h("p", { class: "muted" }, "The chunks changed after the run, so the text is not shown."))))));
}
