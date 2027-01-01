// The part of the Evaluation page about the written answers.
import { api, badge, count, date, duration, facts, h, language, notice, openPanel, stat, stats } from "./common.js";

const TITLE = "Final exam: the written answers";
const KINDS = { simple: "One simple fact", detail: "A precise detail", condition: "With a condition", multi: "Several facts", unanswerable: "No answer in the documents" };
const CAUSES = { search: "The search", model: "The model", document: "The documents", rule: "A rule of Wijha" };
const STATUS = { answered: "Answered", incomplete: "Not settled by the documents", not_found: "I don't know", unverified: "Refused by the checks" };
const MEASURES = [
  ["correct", "Correctness", "The facts are right."],
  ["faithful", "Faithfulness", "Nothing is said that the texts do not say."],
  ["complete", "Completeness", "Nothing important is missing."],
  ["dont_know", "“I don't know” used properly", "When there is no answer, and only then."],
  ["language", "Language", "The language of the question."],
];
const percent = (share) => `${Math.round(share * 100)}%`;
const total = (points) => points.faithful + points.correct + points.complete + points.dont_know + points.language;

/** scored is false until the exam is complete and every answer has its points. */
export async function exam() {
  let report;
  try {
    report = await api("/answer-exam");
  } catch (error) {
    return { scored: false, parts: [h("h2", {}, TITLE), notice("bad", `These results could not be loaded: ${error.message} If the dashboard was open before this part existed, stop it and start it again.`)] };
  }
  if (!report) return { scored: false, parts: [] };
  const { score, answers } = report;
  const top = h("div", { class: "top" }, h("div", {}, h("h2", {}, TITLE),
    h("p", {}, `${report.name} answered ${answers.length} of the ${report.questions} checked questions once, from the 5 texts that the search found. Started on ${date(report.started_at)}.`)));
  if (!score) {
    return { scored: false, parts: [top, notice("", answers.length < report.questions
      ? "This exam was stopped before the end, so it has no scores. A part of the questions would give a wrong picture."
      : "Every question is answered, but the points are not given yet.")] };
  }

  const invented = score.questions - score.faithful;
  const wrong = answers.filter((item) => item.kind !== "unanswerable" && !item.points.dont_know).length;
  const missing = answers.filter((item) => item.kind === "unanswerable" && !item.points.dont_know).length;
  const usage = (field) => answers.reduce((sum, item) => sum + item[field], 0);
  return { scored: true, parts: [
    top,
    report.reviewed_by
      ? notice("info", `${report.scored_by} gave the points on ${date(report.scored_on)}. Reviewed by ${report.reviewed_by}.`)
      : notice("", `${report.scored_by} gave the points on ${date(report.scored_on)}, by comparing each answer with the expected one. Siwar has not reviewed them yet.`),
    report.changed.length > 0 && notice("", `Changed after this exam: ${report.changed.join(", ")}. The scores are about the old version.`),
    stats(
      stat("Points", `${score.points} of ${score.maximum}`, percent(score.points / score.maximum), score.points / score.maximum),
      ...MEASURES.slice(0, 3).map(([key, name, note]) => stat(name, percent(score[key] / score.questions), `${score[key]} of ${score.questions}. ${note}`, score[key] / score.questions)),
      stat("Hallucinations", String(invented), invented ? `${count(invented, "answer")} with something the texts do not say.` : "No answer says something the texts do not say."),
      stat("Wrong “I don't know”", String(wrong), "An answer exists, but the customer was sent away."),
      stat("Missing “I don't know”", String(missing), "No answer exists, but the model gave one.")),
    h("div", { class: "card flush" },
      h("div", { class: "card-head" }, h("h2", {}, "Points in detail"), h("p", { class: "muted small" }, "How many answers got everything")),
      h("div", { class: "scroll" }, h("table", {},
        h("thead", {}, h("tr", {}, ["Questions", "Points", ...MEASURES.map(([, name]) => name)].map((name) => h("th", { scope: "col" }, name)))),
        h("tbody", {}, row("All", score),
          Object.entries(report.languages).map(([code, item]) => row(language(code), item)),
          Object.entries(report.kinds).map(([kind, item]) => row(KINDS[kind] ?? kind, item))))),
      h("div", { class: "foot" }, facts([
        ["Points for one answer", "At most 8: faithful 2, correct 2, complete 1, “I don't know” 2, language 1"],
        ["Asked twice", `${count(answers.filter((item) => item.requests > 1).length, "question")}, because the first answer did not pass the checks or a request failed`],
        ["Tokens", `${usage("input_tokens").toLocaleString("en")} in, ${usage("output_tokens").toLocaleString("en")} out`],
        ["Cost (estimate)", `$${usage("cost").toFixed(3)} at the paid price`],
        ["Average time", duration(usage("seconds") / answers.length * 1000)],
      ]))),
    table(answers),
  ] };
}

const row = (name, item) => h("tr", {}, h("td", {}, `${name} (${item.questions})`),
  h("td", { class: "number nowrap" }, `${item.points} of ${item.maximum} (${percent(item.points / item.maximum)})`),
  MEASURES.map(([key]) => h("td", { class: "number nowrap" }, `${item[key]} of ${item.questions}`)));

const mark = (points) => badge(total(points) === 8 ? "good" : points.faithful && points.correct ? "warning" : "bad", `${total(points)} of 8`);

function table(answers) {
  const filter = h("select", { "aria-label": "Answers of the final exam", onchange: update },
    h("option", { value: "lost" }, "Lost points"), h("option", { value: "" }, "Every answer"), h("option", { value: "unanswerable" }, "No answer in the documents"));
  const shownCount = h("p", { class: "muted small", role: "status" });
  const rows = h("tbody");

  function update() {
    const shown = answers.filter((item) => !filter.value || (filter.value === "lost" ? total(item.points) < 8 : item.kind === filter.value));
    shownCount.textContent = `${shown.length} of ${count(answers.length, "answer")}`;
    rows.replaceChildren(...(shown.length ? shown.map((item) => h("tr", {},
      h("td", { class: "muted nowrap" }, item.id),
      h("td", {}, h("button", { type: "button", class: "link", dir: "auto", onclick: () => open(item) }, item.question)),
      h("td", { class: "nowrap" }, language(item.language)),
      h("td", {}, mark(item.points)),
      h("td", { class: "small" }, item.points.reason ?? "")))
      : [h("tr", {}, h("td", { colspan: 5, class: "muted" }, "No answer has this result."))]));
  }

  update();
  return h("section", { class: "card flush" },
    h("div", { class: "card-head" }, h("h2", {}, "Answers"), h("div", { class: "filters" }, filter), shownCount),
    h("div", { class: "scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, ["ID", "Question", "Language", "Points", "Why points were lost"].map((name) => h("th", { scope: "col" }, name)))), rows)));
}

function open(item) {
  const { points } = item;
  openPanel(item.id,
    h("p", { class: "text", dir: "auto" }, item.question),
    h("div", {}, h("h3", {}, "Given answer"), h("p", { class: "text", dir: "auto" }, item.text)),
    h("div", {}, h("h3", {}, "Expected answer"), h("p", { class: "text", dir: "auto" }, item.expected_answer)),
    facts([
      ["Points", h("div", {}, mark(points))],
      ["In detail", `Faithful ${points.faithful} of 2, correct ${points.correct} of 2, complete ${points.complete} of 1, “I don't know” ${points.dont_know} of 2, language ${points.language} of 1`],
      ["Why points were lost", points.reason],
      ["Where the problem is", points.cause && CAUSES[points.cause]],
      ["Result", STATUS[item.status]],
      ["Sources", item.sources.join(", ") || "None"],
      ["Texts received", item.context.join(", ")],
    ]),
    item.quotes.length > 0 && h("div", {}, h("h3", {}, "Words that prove it"), item.quotes.map((quote) => h("blockquote", { class: "text" }, quote))));
}
