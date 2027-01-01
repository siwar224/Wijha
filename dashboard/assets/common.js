// What every page shares: the sidebar, the breadcrumbs, requests and small components.

const ICONS = {
  documents: "M6 3h8l4 4v14H6zM14 3v4h4",
  parsing: "M4 6h16M4 12h10M4 18h13",
  chunking: "M4 4h16v6H4zM4 14h7v6H4zM15 14h5v6h-5z",
  retrieval: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM20 20l-4-4",
  evaluation: "M5 20v-7M12 20V5M19 20v-10",
  model: "M5 5h14v11H10l-5 4z",
  settings: "M4 8h9M19 8h1M4 16h1M11 16h9M16 5.5v5M8 13.5v5",
};
// The same keys and choices as dashboard/models.py. A model that is off keeps its page.
const MODELS = [["qwen", "Qwen 3.8 27B", ""], ["gpt-oss", "GPT-OSS 120B", "Chosen"], ["gemma", "Gemma 4 26B", "Off"]];
const LANGUAGES = { fr: "French", en: "English", ar: "Arabic" };
export const STATUS = {
  indexed: ["good", "Indexed", "The search uses this version of the document."],
  outdated: ["warning", "Index out of date", "The document or the chunking rules changed. The search still uses older chunks."],
  not_indexed: ["warning", "Not in the index", "Parsed and cut, but the search cannot find it yet."],
  failed: ["bad", "Parsing failed", "The document cannot be read."],
  unsupported: ["", "Not supported", "Wijha cannot read this format."],
};

// Strings become text and never HTML: a document must not be able to add code here.
export function h(tag, attributes = {}, ...children) {
  const made = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes ?? {})) {
    if (value === null || value === undefined || value === false) continue;
    if (name.startsWith("on")) made.addEventListener(name.slice(2), value);
    else made.setAttribute(name, value === true ? "" : value);
  }
  made.append(...children.flat().filter((child) => child !== null && child !== undefined && child !== false));
  return made;
}

// ---------- Requests ----------

export async function api(path, options) {
  let response;
  try {
    response = await fetch(`/api${path}`, options);
  } catch {
    throw new Error("The dashboard server does not answer. Is python -m dashboard.server still running?");
  }
  if (response.status === 204) return null;
  const answer = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(typeof answer?.detail === "string" ? answer.detail : `The request failed (${response.status}).`);
  }
  return answer;
}

// ---------- Layout ----------

const main = document.getElementById("main");
const section = document.body.dataset.section;
// "/documents/abc/parsing" -> "abc". Null on pages without a document.
export const documentId = location.pathname.match(/^\/documents\/([^/]+)/)?.[1] ?? null;
// The sidebar leads back to the document that was open last in this tab.
const current = documentId ?? sessionStorage.getItem("document");

function buildSidebar() {
  const links = [
    ["documents", "Documents", "/documents"],
    ["parsing", "Parsing", current ? `/documents/${current}/parsing` : "/parsing"],
    ["chunking", "Chunking", current ? `/documents/${current}/chunks` : "/chunking"],
    ["retrieval", "Retrieval", "/retrieval"],
    ["evaluation", "Evaluation", "/evaluation"],
  ];
  const link = ([key, label, href, here, state]) => h("a", { href, "aria-current": here && "page", class: state === "Off" && "off" }, icon(ICONS[key]), label, state && tag(state));
  const sidebar = h("aside", { class: "sidebar" },
    h("a", { class: "brand", href: "/documents" },
      h("img", { src: "/static/icon.png", alt: "" }),
      h("span", {}, "Wijha", h("small", {}, "RAG pipeline"))),
    h("button", { id: "menu", type: "button", "aria-expanded": "false", onclick: toggleMenu }, "Menu"),
    h("nav", { "aria-label": "Main" },
      links.map((item) => link([...item, item[0] === section])),
      h("h2", {}, "Models generation"),
      MODELS.map(([key, label, state]) => link(["model", label, `/models/${key}`, location.pathname === `/models/${key}`, state])),
      link(["settings", "Settings", "/settings", section === "settings"])));
  document.body.prepend(sidebar);

  function toggleMenu(event) {
    event.currentTarget.setAttribute("aria-expanded", sidebar.classList.toggle("open"));
  }
}

function icon(path) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const line = document.createElementNS("http://www.w3.org/2000/svg", "path");
  line.setAttribute("d", path);
  svg.append(line);
  return svg;
}

// crumbs: [["Documents", "/documents"], ["visa.pdf"]]. The last one is the current page.
export function crumbs(...steps) {
  const parts = steps.flatMap(([label, href], index) => [
    index ? h("span", { "aria-hidden": "true" }, "/") : null,
    href ? h("a", { href }, label) : h("span", { "aria-current": "page" }, label),
  ]);
  return h("nav", { class: "crumbs", "aria-label": "Breadcrumb" }, parts);
}

export function heading(title, text, ...actions) {
  return h("div", { class: "top" },
    h("div", {}, h("h1", {}, title), text && h("p", {}, text)),
    actions.length ? h("div", { class: "actions" }, actions) : null);
}

/** A link to each page that writes answers. */
export const modelLinks = () => h("div", { class: "actions" }, MODELS.filter(([, , state]) => state !== "Off").map(([key, label]) => h("a", { class: "button", href: `/models/${key}` }, label)));

/** Show the loading state, then what build returns, or the error with a way to try again. */
export async function showPage(build) {
  main.replaceChildren(h("div", { class: "loading", role: "status", "aria-label": "Loading" }, h("i"), h("i")));
  try {
    main.replaceChildren(...(await build()).filter(Boolean));
  } catch (error) {
    main.replaceChildren(h("div", { class: "card empty", role: "alert" },
      h("h2", {}, "This page could not be loaded"),
      h("p", {}, error.message),
      h("div", { class: "actions" },
        h("button", { type: "button", onclick: () => showPage(build) }, "Try again"),
        h("a", { class: "button", href: "/documents" }, "Go to documents"))));
  }
}

/** For /parsing and /chunking: choose a document first. */
export async function chooseDocument(title, text, page) {
  const documents = await api("/documents");
  return [
    crumbs([title]),
    heading(title, text),
    documents.length
      ? h("div", { class: "card flush" }, h("div", { class: "card-head" }, h("h2", {}, "Choose a document")),
          h("table", {}, h("tbody", {}, documents.map((item) => h("tr", {},
            h("td", {}, h("a", { href: `/documents/${item.id}/${page}` }, item.name)),
            h("td", {}, statusBadge(item.status)))))))
      : empty("No document yet", "Add one on the Documents page.", h("a", { class: "button primary", href: "/documents" }, "Go to documents")),
  ];
}

export function rememberDocument(id) {
  sessionStorage.setItem("document", id);
}

export function documentTabs(id, page) {
  const tabs = [["", "Details"], ["/parsing", "Parsing"], ["/chunks", "Chunks"]];
  return tabs.filter(([path]) => path !== page).map(([path, label]) =>
    h("a", { class: "button", href: `/documents/${id}${path}` }, label));
}

// ---------- Small components ----------

export function stat(label, value, note, share) {
  const words = typeof value === "string" && !/^[\d<]/.test(value);
  return h("div", { class: "stat" }, h("dt", {}, label), h("dd", { class: words ? "words" : "number" }, String(value)),
    share === undefined ? null : meter(share), note && h("p", {}, note));
}

export const stats = (...items) => h("dl", { class: "stats" }, items);

// The value is always written next to the bar, so screen readers can skip it.
export function meter(share) {
  const bar = h("i");
  bar.style.width = `${Math.max(0, Math.min(1, share)) * 100}%`;
  return h("div", { class: "meter", "aria-hidden": "true" }, bar);
}

export const score = (value) =>
  h("div", { class: "score" }, h("span", { class: "number" }, value.toFixed(3)), meter(value));

export const badge = (kind, label, title) => h("span", { class: `badge ${kind}`, title }, label);
export const statusBadge = (status) => badge(...STATUS[status]);
export const tag = (text) => h("span", { class: "tag" }, text);
export const notice = (kind, ...children) => h("div", { class: `notice ${kind}` }, children);
export const empty = (title, text, action) =>
  h("div", { class: "card empty" }, h("h2", {}, title), h("p", {}, text), action);

export function facts(rows) {
  return h("dl", { class: "facts" }, rows.filter(([, value]) => value !== null && value !== undefined)
    .flatMap(([name, value]) => [h("dt", {}, name), h("dd", {}, value)]));
}

export const notReady = {
  not_indexed: () => notice("", "The search cannot find this document yet. To add it, run ", h("code", {}, "python -m scripts.build_index"), ". This sends the text of the chunks to Cloudflare."),
  outdated: () => notice("", "The search still uses older chunks of this document. To update them, run ", h("code", {}, "python -m scripts.build_index"), "."),
};

// ---------- Words ----------

export const language = (code) => LANGUAGES[code] ?? "Not detected";
export const date = (text) => new Date(text).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });
export const count = (number, word) => `${number.toLocaleString("en")} ${word}${number === 1 ? "" : "s"}`;
export const duration = (ms) => (ms < 1 ? "< 1 ms" : ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`);

// The tokenizer is downloaded on first use, which can fail without internet.
export const tokens = (number) => number === null ? "Not available: the tokenizer could not be loaded" : number.toLocaleString("en");

export function size(bytes) {
  return bytes < 1024 * 1024 ? `${Math.ceil(bytes / 1024)} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function pages({ first_page: first, last_page: last }) {
  if (first === null) return "No fixed pages";
  return first === last ? `Page ${first}` : `Pages ${first} to ${last}`;
}

export function kind(view) {
  if (view.kind === "part") return `Part ${view.position} of ${view.of}`;
  return "Whole section";
}

/** The facts and the text of one chunk, the same on every page. */
export function chunkFacts(view) {
  const { chunk } = view;
  return facts([
    ["Chunk ID", h("code", {}, view.id)],
    ["Index", `${chunk.number}`],
    ["Document", view.document_id ? h("a", { href: `/documents/${view.document_id}` }, chunk.source) : chunk.source],
    ["Source", pages(chunk)],
    ["Type", kind(view)],
    ["Language", language(chunk.language)],
    ["Characters", view.characters.toLocaleString("en")],
    ["Tokens", tokens(view.tokens)],
    ["Pictures", chunk.images.length ? chunk.images.join(", ") : "None"],
  ]);
}

export const chunkText = (chunk) => h("div", { class: "content text" }, chunk.text);

// The same answers as dashboard/visa.py.
const VISAS = { study: "Study", tourist: "Tourist", both: "Both", unclear: "Not clear" };
const SEARCHED = {
  study: "The search uses the documents for the study visa, and the ones for every visa.",
  tourist: "The search uses the documents for the tourist visa, and the ones for every visa.",
  both: "The question is about both visas, so the search uses all the documents.",
  unclear: "The question does not say which visa, so the search uses tourist.",
};

/** The step before the search: which visa the question is about, and who decided. */
export function visaStep(step) {
  const model = step.decided_by === "model";
  const numbers = [
    step.input_tokens > 0 && count(step.input_tokens + step.output_tokens, "token"),
    step.seconds > 0 && duration(step.seconds * 1000),
    step.requests_left !== null && `${count(step.requests_left, "Qwen request")} left today`,
  ].filter(Boolean);
  return h("section", { class: "card step" }, h("h2", {}, "Visa"),
    h("div", { class: "tags" }, badge(step.answer === "unclear" ? "warning" : "good", VISAS[step.answer]), tag(model ? "Decided by the LLM (Qwen)" : "Decided by the word detection")),
    h("p", {}, SEARCHED[step.answer]),
    step.failure && notice("bad", `The LLM did not decide: ${step.failure}. So the words of the question decided.`),
    numbers.length > 0 && h("p", { class: "muted small" }, numbers.join(" · ")));
}

/** A panel on the right, closed with Escape or the button. */
export function openPanel(title, ...content) {
  const panel = h("dialog", { "aria-label": title, onclose: () => panel.remove() },
    h("div", { class: "detail" },
      h("div", { class: "head" }, h("h2", {}, title), h("button", { type: "button", onclick: () => panel.close() }, "Close")),
      content));
  panel.addEventListener("click", (event) => event.target === panel && panel.close());
  document.body.append(panel);
  panel.showModal();
}

if (documentId) rememberDocument(documentId);
buildSidebar();
