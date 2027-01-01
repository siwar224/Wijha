import { api, chooseDocument, count, crumbs, documentId, documentTabs, duration, empty, h, heading, language, notice, showPage, stat, stats } from "./common.js";

const TEXT = "Compare the original document with the text that Wijha took from it.";

showPage(async () => {
  if (!documentId) return chooseDocument("Parsing", TEXT, "parsing");
  const report = await api(`/documents/${documentId}/parsing`);
  const { document: item, pages, errors, warnings } = report;
  const sum = (key) => pages.reduce((total, page) => total + page[key], 0);
  return [
    crumbs(["Documents", "/documents"], [item.name, `/documents/${item.id}`], ["Parsing"]),
    heading("Parsing", item.name, ...documentTabs(item.id, "/parsing")),
    errors.length ? notice("bad", list(errors)) : null,
    warnings.length ? notice("", list(warnings)) : null,
    pages.length ? stats(
      stat("Pages", item.pages ?? "No fixed pages", item.pages ? null : `A ${item.format.toUpperCase()} file is read as one text`),
      stat("Characters", sum("characters").toLocaleString("en")),
      stat("Words", sum("words").toLocaleString("en")),
      stat("Pictures", pages.reduce((total, page) => total + page.pictures.length, 0), item.format === "pdf" ? "Saved with their captions" : "Only looked for in PDF files"),
      stat("Parsing time", duration(report.duration_ms), "Measured on this computer"),
      stat("Problems", errors.length + warnings.length, warnings.length ? null : "No error and no warning"),
    ) : empty("No text to show", "The parsing stopped before it could give a text."),
    pages.length ? viewer(item, pages) : null,
  ];
});

const list = (items) => items.length === 1 ? items[0] : h("ul", {}, items.map((text) => h("li", {}, text)));

function viewer(item, pages) {
  const wanted = Number(new URLSearchParams(location.search).get("page"));
  let place = Math.max(0, pages.findIndex((page) => page.number === wanted));
  const previous = h("button", { type: "button", onclick: () => go(place - 1) }, "Previous");
  const next = h("button", { type: "button", onclick: () => go(place + 1) }, "Next");
  const select = h("select", { "aria-label": "Page", onchange: () => go(Number(select.value)) },
    pages.map((page, index) => h("option", { value: index }, `Page ${page.number} of ${pages.length}`)));
  const facts = h("p", { class: "muted small", role: "status" });
  const body = h("div", { class: "compare" });
  const pictures = h("div");

  function go(index) {
    place = index;
    const page = pages[place];
    previous.disabled = place === 0;
    next.disabled = place === pages.length - 1;
    select.value = place;
    facts.textContent = [count(page.characters, "character"), count(page.words, "word"), count(page.pictures.length, "picture"), `Language: ${language(page.language)}`].join(" · ");
    if (page.number) history.replaceState(null, "", `?page=${page.number}`);
    body.replaceChildren(
      h("section", {}, h("h3", {}, "Original"), original(item, page)),
      h("section", {}, h("h3", {}, "Extracted text"), h("div", { class: "text" }, page.text)));
    pictures.replaceChildren(...(page.pictures.length ? [gallery(item, page)] : []));
  }

  go(place);
  return h("div", { class: "columns", style: "grid-template-columns: minmax(0, 1fr)" },
    h("section", { class: "card flush" },
      h("div", { class: "card-head" }, pages.length > 1 ? h("div", { class: "actions" }, previous, select, next) : h("h2", {}, item.pages ? "Page 1" : "Whole document"), facts),
      body),
    pictures);
}

function original(item, page) {
  const file = `/api/documents/${item.id}/original`;
  if (page.number) {
    const image = h("img", { class: "page", src: `/api/documents/${item.id}/pages/${page.number}/image`, alt: `Page ${page.number} of the original document` });
    image.addEventListener("error", () => image.replaceWith(notice("bad", "The original page could not be drawn.")));
    return image;
  }
  if (item.format.startsWith("htm")) {
    return h("div", {},
      h("iframe", { src: file, sandbox: "", title: "Original web page" }),
      h("p", { class: "muted small" }, "Shown without its colors, pictures and code, which Wijha does not read either."));
  }
  return h("p", {}, "A browser cannot show a Word file. ", h("a", { href: file }, "Download the original"), " to compare.");
}

function gallery(item, page) {
  return h("section", { class: "card" }, h("h2", {}, "Pictures found on this page"),
    h("div", { class: "pictures" }, page.pictures.map((picture) => h("figure", {},
      h("img", { src: `/api/documents/${item.id}/pictures/${picture.name}`, alt: picture.caption || "No caption found", loading: "lazy" }),
      h("figcaption", {}, picture.verdict && h("strong", {}, `${picture.verdict === "correct" ? "Correct" : "Not correct"}. `), picture.caption || (picture.verdict ? "" : "No caption found"))))));
}
