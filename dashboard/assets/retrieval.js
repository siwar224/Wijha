import { api, chunkFacts, chunkText, count, crumbs, empty, facts, h, heading, kind, language, modelLinks, notice, openPanel, pages, score, showPage, tag, visaStep } from "./common.js";

const answer = h("div", { class: "columns", style: "grid-template-columns: minmax(0, 1fr)", "aria-live": "polite" });

showPage(async () => {
  // Only the ID of a test question can be in the address, never a question itself.
  const id = new URLSearchParams(location.search).get("test");
  const question = id ? (await api(`/evaluation/${encodeURIComponent(id)}`)).question : "";
  const input = h("input", { id: "question", dir: "auto", maxlength: 2000, autocomplete: "off", required: true, value: question });
  const button = h("button", { class: "primary" }, "Search");

  async function search(event) {
    event.preventDefault();
    if (!input.value.trim()) return;
    button.disabled = true;
    answer.replaceChildren(h("div", { class: "loading", role: "status", "aria-label": "Searching" }, h("i"), h("i")));
    try {
      const report = await api("/searches", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question: input.value }) });
      answer.replaceChildren(...show(report));
    } catch (error) {
      answer.replaceChildren(h("div", { role: "alert" }, notice("bad", error.message)));
    } finally {
      button.disabled = false;
    }
  }

  return [
    crumbs(["Retrieval"]),
    heading("Retrieval", "Ask a question and see which chunks the search finds, in which order, and why."),
    h("form", { class: "card ask", onsubmit: search },
      h("label", { for: "question" }, "Question in French, English or Arabic"), input, button,
      h("p", { class: "muted small" }, "The question goes to Groq, where an LLM finds its visa, then to Cloudflare, which makes its vector. Each search uses one of the 100 Qwen requests per day. Wijha does not save the question, so there is no history.")),
    answer,
  ];
});

function show(report) {
  const views = report.results.map((result, index) => ({ ...result, view: view(result.chunk, report.tokens[index], report) }));
  const returned = views.filter((item) => item.returned);
  if (!views.length) return [empty("The index is empty", "Add a document, then run python -m scripts.build_index.")];
  return [
    ...report.label_problems.map((problem) => notice("bad", problem)),
    h("section", { class: "card" }, h("h2", {}, "User query"),
      h("p", { class: "text" }, report.question),
      h("p", { class: "muted small" }, `Detected language: ${language(report.language)} ${report.question_tokens === null ? "" : `· ${count(report.question_tokens, "token")} `}· Model: ${report.model}`)),
    visaStep(report.visa_step),
    h("section", { class: "card" }, h("h2", {}, "Retrieved context"),
      h("p", { class: "muted small" }, `The ${returned.length} chunks that the search gives back, in full. It compared the question with ${report.total_chunks - report.other_visas.length} of ${count(report.total_chunks, "chunk")}.`),
      h("div", { class: "context" }, returned.map((item) => h("article", {},
        h("header", {}, h("h3", { dir: "auto" }, `${item.rank}. ${item.chunk.title || "No title"}`), score(item.score)),
        h("div", { class: "text", tabindex: "0", role: "region", "aria-label": `Chunk in position ${item.rank}` }, item.chunk.text),
        h("p", { class: "small" }, h("button", { type: "button", class: "link", onclick: () => inspect(item, views, report) }, "Why this chunk?"), h("span", { class: "muted" }, ` ${item.chunk.source}, ${pages(item.chunk).toLowerCase()}`))))),
      report.added_parts.length > 0 && h("p", { class: "small" }, `These chunks hold only a part of a long list. A model that writes the answer also receives the other parts: ${report.added_parts.map((chunk) => `chunk ${chunk.number} of ${chunk.source}`).join(", ")}.`)),
    h("section", { class: "card" }, h("h2", {}, "Generated answer"),
      h("p", { class: "muted" }, "This page only tests the search. To get an answer written from these chunks, choose a model:"), modelLinks()),
    ranking(views, report),
    otherVisas(report),
  ].filter(Boolean);
}

function ranking(views, report) {
  // With two visas, the chunks that are given back do not all follow each other.
  const both = report.visas.length > 1;
  const rows = views.flatMap((item) => [
    !both && item.rank === report.limit + 1 ? h("tr", { class: "cut" }, h("td", { colspan: 6 }, `The search stops here. The chunks below are not given back.`)) : null,
    h("tr", {},
      h("td", { class: "number" }, item.rank, both && item.returned ? " ✓" : ""),
      h("td", {}, h("button", { type: "button", class: "link", dir: "auto", onclick: () => inspect(item, views, report) }, `${item.chunk.title || "No title"} (chunk ${item.chunk.number})`)),
      h("td", {}, score(item.score)),
      h("td", { class: "small" }, item.chunk.source),
      h("td", { class: "nowrap small" }, kind(item.view)),
      h("td", { class: "nowrap small" }, language(item.chunk.language))),
  ]).filter(Boolean);
  const hidden = views.reduce((total, item) => total + item.hidden_translations.length, 0);
  return h("section", { class: "card flush" },
    h("div", { class: "card-head" }, h("h2", {}, "Ranked results"), h("p", { class: "muted small" }, hidden ? `${count(hidden, "chunk")} left out as a translation of another one` : "No translation was left out"),
      both && h("p", { class: "muted small" }, `The question is about two visas, so the search gives back the best ${report.limit_per_visa} for each one. They have a ✓.`)),
    h("div", { class: "scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, ["Rank", "Chunk", "Similarity", "Document", "Type", "Language"].map((name) => h("th", { scope: "col" }, name)))),
      h("tbody", {}, rows))));
}

function otherVisas({ other_visas: others }) {
  if (!others.length) return null;
  return h("details", { class: "card" }, h("summary", {}, `Not searched: ${count(others.length, "chunk")} about another visa`),
    h("p", { class: "muted small" }, "The visa step above decided it. The label of each document is in app/rag/visas.py."),
    h("ul", { class: "rules" }, others.map(({ chunk, score: value }) => h("li", { dir: "auto" }, `${value.toFixed(3)}: ${chunk.title || "No title"} (chunk ${chunk.number}, ${chunk.source})`))));
}

function inspect(item, views, report) {
  const next = views[item.rank];
  const before = views[item.rank - 2];
  const why = [
    `Its similarity to the question is ${item.score.toFixed(3)}. The closest possible is 1, and the order depends only on this number.`,
    before && `It comes after chunk ${before.chunk.number} of ${before.chunk.source}, which has ${before.score.toFixed(3)}.`,
    next && `The next one has ${next.score.toFixed(3)}, a difference of ${(item.score - next.score).toFixed(3)}.`,
    `It is ${item.returned ? "in" : "below"} the first ${report.visas.length > 1 ? `${report.limit_per_visa} for its visa` : report.limit}, so the search ${item.returned ? "gives it back" : "does not give it back"}.`,
    ...item.hidden_translations.map(({ chunk, score: other }) =>
      `It was kept instead of chunk ${chunk.number} (${language(chunk.language)}, ${other.toFixed(3)}), which says nearly the same thing in another language.`),
  ].filter(Boolean);
  openPanel(`Chunk ${item.chunk.number}`,
    h("p", { class: "muted", dir: "auto" }, item.chunk.title || "No title"),
    h("div", { class: "tags" }, tag(`Rank ${item.rank} of ${views.length}`), tag(kind(item.view)), tag(pages(item.chunk))),
    h("div", {}, h("h3", {}, "Why it is here"), h("ul", { class: "rules" }, why.map((line) => h("li", {}, line))),
      h("p", { class: "muted small" }, "A high score means a close subject. It does not prove that the chunk answers the question.")),
    h("div", {}, h("h3", {}, "Content"), chunkText(item.chunk)),
    h("div", {}, h("h3", {}, "Metadata"), chunkFacts(item.view)),
    item.view.document_id && h("a", { class: "button", href: `/documents/${item.view.document_id}/chunks?chunk=${item.chunk.number}` }, "Open in Chunking"));
}

// The same shape as the chunks of the Chunking page.
function view(chunk, tokens, report) {
  const note = chunk.text.split("\n", 1)[0].match(/\((part) (\d+) of (\d+)\)$/);
  const document_id = report.documents[chunk.source] ?? null;
  return { id: `${document_id ?? "removed"}-${chunk.number}`, document_id, chunk, characters: chunk.text.length, tokens, kind: note?.[1] ?? "whole", position: note?.[2], of: note?.[3] };
}
