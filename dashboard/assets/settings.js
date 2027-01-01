import { api, badge, crumbs, facts, h, heading, showPage, size } from "./common.js";

showPage(async () => {
  const settings = await api("/settings");
  const { strategy } = settings;
  const card = (title, rows) => h("section", { class: "card" }, h("h2", {}, title), facts(rows));
  return [
    crumbs(["Settings"]),
    heading("Settings", "The values the pipeline uses now. They are read from the code and can only be changed there."),
    h("div", { class: "columns" },
      card("Vectors", [
        ["Model", h("code", {}, settings.embedding_model)],
        ["Vector size", `${settings.vector_size} numbers`],
        ["Cloudflare keys", settings.cloudflare_ready ? badge("good", "Found in .env") : badge("bad", "Missing from .env")],
      ]),
      card("Search", [
        ["Chunks given back", String(settings.results)],
        ["Same content from", `${settings.same_content} similarity`],
        ["Chunks in the index", settings.index_chunks === null ? badge("warning", "No usable index") : String(settings.index_chunks)],
      ]),
      card("Chunking", [
        ["Maximum size", `${strategy.max_characters} characters`],
        ["Short note", `Up to ${strategy.short_characters} characters`],
        ["Long list", `From ${strategy.long_list_points} points`],
      ]),
      card("Documents", [
        ["Formats", settings.formats.join(", ")],
        ["Largest upload", size(settings.max_upload_bytes)],
        ...Object.entries(settings.folders).map(([name, path]) => [name[0].toUpperCase() + name.slice(1), h("code", {}, path)]),
      ])),
  ];
});
