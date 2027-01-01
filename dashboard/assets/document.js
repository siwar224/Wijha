import { api, crumbs, date, documentId, documentTabs, facts, h, heading, notice, notReady, showPage, size, STATUS, statusBadge } from "./common.js";

const STEPS = {
  added: ["File added", "The file arrived in its folder."],
  text_saved: ["Text saved", "By scripts.parse_documents, in the parsed folder."],
  chunks_saved: ["Chunks saved", "By scripts.chunk_documents, in the chunks folder."],
  indexed: ["Added to the index", "By scripts.build_index. This is the date of the whole index."],
  parsed_here: ["Parsed by the dashboard", "The result shown on these pages."],
};

showPage(async () => {
  const item = await api(`/documents/${documentId}`);
  return [
    crumbs(["Documents", "/documents"], [item.name]),
    heading(item.name, STATUS[item.status][2], ...documentTabs(item.id, "")),
    item.error && notice("bad", item.error),
    notReady[item.status]?.(),
    h("div", { class: "columns" },
      h("section", { class: "card" }, h("h2", {}, "Details"), facts([
        ["Document ID", h("code", {}, item.id)],
        ["File name", item.name],
        ["Folder", item.folder || "documents"],
        ["Format", item.format.toUpperCase()],
        ["Size", size(item.size)],
        ["Pages", item.pages ? String(item.pages) : item.error ? "Unknown" : "No fixed pages in this format"],
        ["Chunks", String(item.chunks)],
        ["Status", statusBadge(item.status)],
        ["Added", date(item.added_at)],
        ["Original", h("a", { href: `/api/documents/${item.id}/original`, target: "_blank" }, "Open the file")],
      ])),
      h("section", { class: "card" }, h("h2", {}, "Processing history"),
        h("ol", { class: "steps" }, item.history.map(({ step, at }) => h("li", {},
          h("h3", {}, STEPS[step][0]), h("p", { class: "number" }, date(at)), h("p", { class: "muted small" }, STEPS[step][1])))),
        h("p", { class: "muted small" }, "Only the last run of each step is known. Wijha does not record earlier ones."))),
  ];
});
