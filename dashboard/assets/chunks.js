import { api, chooseDocument, chunkFacts, chunkText, count, crumbs, documentId, documentTabs, duration, empty, h, heading, kind, language, meter, notice, notReady, pages, showPage, stat, stats, tag } from "./common.js";

const TEXT = "See how the document was cut into the pieces that the search can find.";

showPage(async () => {
  if (!documentId) return chooseDocument("Chunking", TEXT, "chunks");
  const [report, parsing] = await Promise.all([api(`/documents/${documentId}/chunks`), api(`/documents/${documentId}/parsing`)]);
  const { document: item, strategy, chunks } = report;
  const sizes = chunks.map((view) => view.characters);
  return [
    crumbs(["Documents", "/documents"], [item.name, `/documents/${item.id}`], ["Chunks"]),
    heading("Chunking", item.name, ...documentTabs(item.id, "/chunks")),
    item.error && notice("bad", item.error),
    notReady[item.status]?.(),
    chunks.length ? stats(
      stat("Chunks", chunks.length, `Cut in ${duration(report.duration_ms)}`),
      stat("Average size", Math.round(sizes.reduce((a, b) => a + b, 0) / sizes.length).toLocaleString("en"), `Characters, from ${Math.min(...sizes)} to ${Math.max(...sizes)}`),
      stat("Maximum size", strategy.max_characters.toLocaleString("en"), "Characters, the limit of the chunking"),
      stat("Overlap", "No fixed overlap", "Some chunks repeat text on purpose. See the rules below."),
      stat("Tokens", "Not counted", "Wijha has no token counter, so sizes are in characters"),
    ) : empty("No chunk to show", "This document gave no text to cut."),
    h("details", { class: "card" }, h("summary", {}, "How documents are cut: by structure"),
      h("ol", { class: "rules" }, strategy.rules.map((rule) => h("li", {}, rule))),
      h("p", { class: "muted small" }, `A list counts as long from ${strategy.long_list_points} points, and a note as short up to ${strategy.short_characters} characters.`)),
    chunks.length ? inspector(chunks, parsing.pages, strategy.max_characters) : null,
  ];
});

function inspector(chunks, parsedPages, maximum) {
  const search = h("input", { type: "search", placeholder: "Search in the chunks", "aria-label": "Search in the chunks", oninput: update });
  const languages = choice("Every language", unique((view) => view.chunk.language ?? ""), (code) => language(code));
  const kinds = choice("Every type", unique((view) => view.kind), (key) => ({ whole: "Whole sections", point: "Points of a list", part: "Parts" })[key]);
  const numbers = parsedPages.map((page) => page.number).filter(Boolean);
  const pageChoice = choice("Every page", numbers, (number) => `Page ${number}`);
  pageChoice.hidden = !numbers.length;
  const total = h("p", { class: "muted small", role: "status" });
  const list = h("ol", { class: "chunk-list" });
  const detail = h("section", { id: "detail", class: "card", "aria-label": "Chunk details", tabindex: "-1" });
  const wanted = Number(new URLSearchParams(location.search).get("chunk"));
  let selected = chunks.find((view) => view.chunk.number === wanted) ?? chunks[0];

  function unique(read) {
    return [...new Set(chunks.map(read))];
  }

  function choice(all, values, label) {
    return h("select", { "aria-label": all, onchange: update }, h("option", { value: "all" }, all), values.map((value) => h("option", { value }, label(value))));
  }

  function update() {
    const words = search.value.trim().toLowerCase();
    const page = Number(pageChoice.value);
    const shown = chunks.filter(({ chunk, kind: type }) =>
      chunk.text.toLowerCase().includes(words)
      && (languages.value === "all" || (chunk.language ?? "") === languages.value)
      && (kinds.value === "all" || type === kinds.value)
      && (pageChoice.value === "all" || (chunk.first_page <= page && page <= chunk.last_page)));
    total.textContent = `${shown.length} of ${count(chunks.length, "chunk")}`;
    list.replaceChildren(...(shown.length ? shown.map(row) : [h("li", { class: "empty" }, "No chunk matches these filters.")]));
  }

  function row(view) {
    const { chunk } = view;
    return h("li", { "data-number": chunk.number, "aria-current": view === selected && "true" },
      h("button", { type: "button", onclick: () => select(view, true) },
        h("span", { class: "muted number" }, `#${chunk.number}`),
        h("strong", { dir: "auto" }, chunk.title || "No title"),
        h("span", { class: "line preview", dir: "auto" }, body(chunk)),
        h("span", { class: "line muted small" }, [kind(view), pages(chunk), language(chunk.language), count(view.characters, "character")].join(" · ")),
        h("span", { class: "line" }, meter(view.characters / maximum))));
  }

  function select(view, move) {
    selected = view;
    history.replaceState(null, "", `?chunk=${view.chunk.number}`);
    for (const item of list.children) item.toggleAttribute("aria-current", Number(item.dataset.number) === view.chunk.number);
    list.querySelector("[aria-current]")?.scrollIntoView({ block: "nearest" });
    const place = chunks.indexOf(view);
    detail.replaceChildren(h("div", { class: "detail" },
      h("div", { class: "head" },
        h("div", {}, h("h2", { dir: "auto" }, `Chunk ${view.chunk.number}`), h("p", { class: "muted", dir: "auto" }, view.chunk.title || "No title")),
        h("div", { class: "actions" }, step("Previous chunk", chunks[place - 1]), step("Next chunk", chunks[place + 1]))),
      h("div", { class: "tags" }, tag(kind(view)), tag(pages(view.chunk)), tag(language(view.chunk.language))),
      h("div", {}, h("h3", {}, "Content"), chunkText(view.chunk)),
      h("details", { open: true }, h("summary", {}, "Where it comes from"), origin(view.chunk, parsedPages)),
      h("div", {}, h("h3", {}, "Metadata"), chunkFacts(view))));
    detail.scrollTop = 0;
    // On a small screen the details are below the list.
    if (move && matchMedia("(max-width: 1080px)").matches) detail.scrollIntoView();
  }

  function step(label, view) {
    return h("button", { type: "button", disabled: !view, onclick: () => select(view) }, label);
  }

  update();
  select(selected);
  return h("div", { class: "inspect" },
    h("section", { class: "card flush", "aria-label": "Chunks" }, h("div", { class: "card-head" }, h("div", { class: "filters" }, search, languages, kinds, pageChoice), total), list),
    detail);
}

// The first line is the title, which is already shown above.
const body = (chunk) => chunk.title ? chunk.text.slice(chunk.text.indexOf("\n")).trim() : chunk.text;
const plain = (line) => line.replace(/^#+\s+/, "").trim();

/** The extracted text of the same pages, with the lines of this chunk marked. */
function origin(chunk, parsedPages) {
  const lines = new Set(chunk.text.split("\n").map(plain));
  // A very long line can be cut in two chunks: then only a part of it is in this one.
  const isInside = (line) => line && (lines.has(line) || [...lines].some((part) => part.length > 40 && line.includes(part)));
  const shown = parsedPages.filter((page) => page.number === null || (chunk.first_page <= page.number && page.number <= chunk.last_page));
  return h("div", {},
    h("p", { class: "muted small" }, "The extracted text, with the lines found in this chunk marked."),
    shown.map((page) => h("div", {},
      page.number && h("h3", {}, h("a", { href: `/documents/${documentId}/parsing?page=${page.number}` }, `Page ${page.number}`)),
      h("div", { class: "content text", tabindex: "0", role: "region", "aria-label": "Extracted text" }, page.text.split("\n").flatMap((line) => [isInside(plain(line)) ? h("mark", {}, line) : line, "\n"])))));
}
