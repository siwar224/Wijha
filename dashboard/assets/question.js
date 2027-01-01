import { api, badge, chunkFacts, chunkText, crumbs, empty, facts, h, heading, language, modelLinks, openPanel, pages, score, showPage } from "./common.js";
import { MISSING, verdictBadge } from "./verdicts.js";

const id = decodeURIComponent(location.pathname.split("/")[2]);

showPage(async () => {
  const item = await api(`/evaluation/${encodeURIComponent(id)}`);
  return [
    crumbs(["Evaluation", "/evaluation"], [item.id]),
    heading(`Question ${item.id}`, null, move("Previous", item.previous), move("Next", item.next),
      h("a", { class: "button", href: `/retrieval?test=${item.id}` }, "Try it in Retrieval")),
    h("section", { class: "card" }, h("h2", {}, "Original question"), h("p", { class: "text" }, item.question),
      h("p", { class: "muted small" }, `Language: ${language(item.language)}`)),
    h("div", { class: "columns" },
      h("section", { class: "card" }, h("h2", {}, "Evaluation result"), facts([
        ["Retrieval", verdictBadge(item)],
        ["Best score", item.best_score?.toFixed(3) ?? "Not run"],
        ["Right chunks", item.right.join(", ") || "None: no chunk answers this question"],
        ["Also accepted by some", item.also_possible.join(", ") || "None"],
        ...MISSING.map((name) => [name, "Not measured"]),
      ])),
      h("div", { class: "columns", style: "grid-template-columns: minmax(0, 1fr)" },
        h("section", { class: "card" }, h("h2", {}, "Identified problems"), h("p", {}, problem(item))),
        h("section", { class: "card" }, h("h2", {}, "Evaluation feedback"), h("p", {}, item.debatable ?? "No note was written for this question."),
          item.debatable && h("p", { class: "muted small" }, "This label is debatable: someone else could choose differently.")))),
    h("section", { class: "card" }, h("h2", {}, "Generated answer"), h("p", { class: "muted" }, "The evaluation does not write answers. To ask this question to a model, choose one:"), modelLinks()),
    item.found.length ? h("section", { class: "card" }, h("h2", {}, "Retrieved chunks"),
      h("div", { class: "context" }, item.found.map(card)))
      : empty("No retrieved chunks yet", "Run the evaluation first.", h("a", { class: "button primary", href: "/evaluation" }, "Go to Evaluation")),
  ];
});

const move = (label, to) => to ? h("a", { class: "button", href: `/evaluation/${to}` }, label) : h("button", { disabled: true }, label);

function problem(item) {
  if (!item.verdict) return "Unknown until the evaluation has run.";
  if (item.verdict === "first") return "None found: a right chunk comes first.";
  if (item.verdict === "no_answer") return "No chunk answers this question, but the search still gives its closest chunks. It has no minimum score yet.";
  const first = item.found[0]?.label ? "The first chunk is only accepted by some" : "The first chunk does not answer";
  if (item.verdict === "in_top") return `${first}. A right one only comes in position ${item.position}.`;
  return item.position ? `No right chunk is in the first 5. The best one is in position ${item.position}.` : "No right chunk was found.";
}

function card(found, index) {
  const label = found.label === "right" ? badge("good", "Right") : found.label ? badge("warning", "Debatable") : badge("", "Not an answer");
  const { view } = found;
  return h("article", {},
    h("header", {}, h("h3", { dir: "auto" }, `${index + 1}. ${view?.chunk.title || found.name}`), h("div", { class: "actions" }, label, score(found.score))),
    view ? h("div", { class: "text", tabindex: "0", role: "region", "aria-label": `Chunk ${found.name}` }, view.chunk.text)
      : h("p", { class: "muted" }, "The chunks changed since the labels were written, so the text is not shown."),
    view && h("p", { class: "small" },
      h("button", { type: "button", class: "link", onclick: () => openPanel(`Chunk ${view.chunk.number}`, h("div", {}, h("h3", {}, "Content"), chunkText(view.chunk)), h("div", {}, h("h3", {}, "Metadata"), chunkFacts(view)),
        view.document_id && h("a", { class: "button", href: `/documents/${view.document_id}/chunks?chunk=${view.chunk.number}` }, "Open in Chunking")) }, "Inspect this chunk"),
      h("span", { class: "muted" }, ` ${found.name}, ${view.chunk.source}, ${pages(view.chunk).toLowerCase()}`)));
}
