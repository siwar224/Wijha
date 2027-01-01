import { api, count, crumbs, date, empty, h, heading, notice, showPage, size, STATUS, statusBadge } from "./common.js";

const message = h("div", { role: "status" });

showPage(async () => {
  const [documents, settings] = await Promise.all([api("/documents"), api("/settings")]);
  const accepted = settings.formats.map((format) => `.${format}`).join(",");
  const chooser = h("input", { type: "file", accept: accepted, hidden: true, onchange: () => upload(chooser.files[0]) });
  const button = h("button", { type: "button", class: "primary", onclick: () => chooser.click() }, "Add a document");

  async function upload(file) {
    if (!file) return;
    chooser.value = "";
    if (file.size > settings.max_upload_bytes) return say("bad", `The file is larger than ${size(settings.max_upload_bytes)}.`);
    button.disabled = true;
    say("info", `Adding and parsing ${file.name}…`);
    try {
      const added = await api("/documents", { method: "POST", headers: { "X-File-Name": encodeURIComponent(file.name) }, body: file });
      location.href = `/documents/${added.id}`;
    } catch (error) {
      say("bad", `Not added. ${error.message}`);
      button.disabled = false;
    }
  }

  return [
    crumbs(["Documents"]),
    heading("Documents", "The files that Wijha can search. Open one to see how it was read and cut.", button, chooser),
    message,
    ...documents.filter((item) => item.visa_problem).map((item) => notice("bad", `${item.name}: ${item.visa_problem}.`)),
    documents.length ? list(documents)
      : empty("No document yet", `Add a file to start: ${settings.formats.join(", ")}. It stays in the documents folder on this computer.`),
  ];
});

function say(kind, text) {
  message.replaceChildren(notice(kind, text));
}

function list(documents) {
  const search = h("input", { type: "search", placeholder: "Search by name", "aria-label": "Search by name", oninput: update });
  const status = choice("Every status", [...new Set(documents.map((item) => item.status))].map((key) => [key, STATUS[key][1]]));
  const format = choice("Every format", [...new Set(documents.map((item) => item.format))].map((key) => [key, key.toUpperCase()]));
  const rows = h("tbody");
  const total = h("p", { class: "muted small", role: "status" });

  function choice(all, options) {
    return h("select", { "aria-label": all, onchange: update }, h("option", { value: "" }, all),
      options.map(([value, label]) => h("option", { value }, label)));
  }

  function update() {
    const words = search.value.trim().toLowerCase();
    const shown = documents.filter((item) => item.name.toLowerCase().includes(words)
      && (!status.value || item.status === status.value) && (!format.value || item.format === format.value));
    total.textContent = `${shown.length} of ${count(documents.length, "document")}`;
    rows.replaceChildren(...(shown.length ? shown.map(row)
      : [h("tr", {}, h("td", { colspan: 7, class: "muted" }, "No document matches these filters."))]));
  }

  update();
  return h("div", { class: "card flush" },
    h("div", { class: "card-head" }, h("div", { class: "filters" }, search, status, format), total),
    h("div", { class: "scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, ["Name", "Format", "Size", "Added", "Status", "Chunks", "Inspect"].map((name) => h("th", { scope: "col" }, name)))),
      rows)));
}

function row(item) {
  return h("tr", {},
    h("td", {}, h("a", { href: `/documents/${item.id}` }, item.name), h("div", { class: "muted small" }, item.folder && `${item.folder} · `, `Visa: ${item.visa ?? "no label"}`)),
    h("td", {}, item.format.toUpperCase()),
    h("td", { class: "nowrap number" }, size(item.size)),
    h("td", { class: "nowrap number" }, date(item.added_at)),
    h("td", {}, statusBadge(item.status)),
    h("td", { class: "number" }, item.error || item.status === "unsupported" ? "None" : item.chunks),
    h("td", { class: "nowrap" }, h("a", { href: `/documents/${item.id}/parsing` }, "Parsing"), " · ", h("a", { href: `/documents/${item.id}/chunks` }, "Chunks")));
}
