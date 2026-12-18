/* Manuals Library (Phase 1 Task Management, module 11). Uses the helpers in app.js. Everyone reads
   the manuals for their location and role; managers and owners add their location's manuals
   (Corporate approves them first); Corporate (admins) add franchise-wide ones. PDFs are shown with
   PDF.js (static/vendor/pdfjs), so every phone shows every page. Printing makes clean letter-size
   pages with the SOP footer and no name on them. Manuals can be saved on the device to read with
   no internet; signing out removes them. */
"use strict";

const ML = { st: null, loc: null, lib: null, box: null, q: "", lang: localStorage.getItem("rds_ml_lang") || "",
  blobs: new Map(), pdfjs: null, view: "current", part: "", zoom: 1, timer: 0, filter: "", logFilter: "" };
const ML_OFF = "rds_ml_offline"; // which manuals are saved on this device (the files are in the cache below)
const ML_CACHE = "rds-manuals";
const ML_PDFJS = ["/vendor/pdfjs/pdf.min.js", "/vendor/pdfjs/pdf.worker.min.js"];
const ML_ICONS = { prep: "🥣", plating: "🍽️", recipes: "📒", menu: "🥗", customer: "⭐", gift_cards: "🎁",
  employee: "👥", other: "📁" };
const ML_KIND_ICON = { pdf: "📄", image: "🖼️", word: "📝", video: "🎬", link: "🔗" };
const ML_KIND = { pdf: "PDF", image: "Picture", word: "Word", video: "Video", link: "Link" };
const ML_PRINTABLE = new Set(["pdf", "image", "word"]);

views.manuals = viewManuals;
viewManuals.module = true;

const mlFail = (ex) => toast(ex.message, true);
const mlLocName = (l) => `${l.name}${l.city && !l.name.includes(l.city) ? ` (${l.city})` : ""}`;
const mlHref = (...p) => "#manuals/" + [ML.loc, ...p].map(encodeURIComponent).join("/");
const mlSize = (n) => n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1000))} KB`;
const mlLines = (t) => esc(t).replace(/\n/g, "<br>").replace(/\t/g, " ");

window.addEventListener("hashchange", () => {
  if (!location.hash.startsWith("#manuals")) { document.body.classList.remove("ml-reading"); ML.blobs.clear(); }
});

/* ---------- Folders ---------- */
const mlFolder = (key) => ML.lib.folders.find((f) => f.key === key);
const mlFolderOf = (m) => mlFolder(m.folder) ? m.folder : "other";

function mlInside(key) {
  const keys = new Set([key]);
  for (let grew = true; grew;) {
    grew = false;
    for (const f of ML.lib.folders) if (keys.has(f.parent) && !keys.has(f.key)) { keys.add(f.key); grew = true; }
  }
  return keys;
}
const mlCount = (key) => { const ks = mlInside(key); return ML.lib.manuals.filter((m) => ks.has(mlFolderOf(m))).length; };

function mlPath(key) {
  const out = [];
  for (let f = mlFolder(key); f && out.length < 8; f = f.parent ? mlFolder(f.parent) : null) out.unshift(f);
  return out;
}

function mlFolderOptions(selected) {
  const out = [];
  const walk = (parent, depth) => {
    if (depth > 6) return;
    for (const f of ML.lib.folders.filter((x) => x.parent === parent)) {
      out.push(`<option value="${esc(f.key)}" ${f.key === selected ? "selected" : ""}>${"\u00a0\u00a0\u00a0".repeat(depth)}${esc(f.name)}</option>`);
      walk(f.key, depth + 1);
    }
  };
  walk("", 0);
  return out.join("");
}

/* ---------- The page ---------- */
async function viewManuals(box, loc = "", kind = "", a = "", b = "", c = "") {
  ML.box = box;
  document.body.classList.remove("ml-reading");
  let st;
  try {
    st = ML.st = await api("/api/manuals/status");
  } catch (ex) {
    if (ex.offline) return mlOffline(box, kind === "m" ? a : "");
    throw ex;
  }
  const head = `<div class="crumbs"><a href="#task-management">Task Management</a> › Manuals Library</div>`;
  if (!st.locations.length) {
    mlForget();
    box.innerHTML = head + `<div class="page-head"><h1>Manuals Library</h1></div>
      <div class="table-wrap"><div class="empty">The Manuals Library is not turned on at any of your locations.
      ${st.is_admin ? "Turn it on in Task Management." : "Ask an admin to turn it on."}</div></div>`;
    return;
  }
  if (loc && st.locations.some((l) => l.id === loc)) ML.loc = loc;
  else if (!st.locations.some((l) => l.id === ML.loc)) ML.loc = st.locations[0].id;
  try {
    ML.lib = await api(`/api/manuals/library?location_id=${ML.loc}`);
  } catch (ex) {
    if (ex.offline) return mlOffline(box, kind === "m" ? a : "");
    throw ex;
  }
  mlSync();
  if (kind === "m" && a) return mlReader(box, a, b, c);
  const tab = kind === "manage" && ML.lib.can.manage ? "manage" : kind === "log" && ML.lib.can.log ? "log" : "";
  box.innerHTML = mlHead(tab) + `<div id="ml-body"></div>`;
  mlWireHead(box);
  const body = $("#ml-body", box);
  if (tab === "manage") return mlManage(body);
  if (tab === "log") return mlLog(body);
  mlLibrary(body, kind === "f" ? a : "");
}

function mlHead(active) {
  const st = ML.st, lib = ML.lib;
  const brands = [...new Set(st.locations.map((l) => l.brand_name))];
  const opt = (l) => `<option value="${esc(l.id)}" ${l.id === ML.loc ? "selected" : ""}>${esc(mlLocName(l))}</option>`;
  const waiting = lib.approvals + lib.mine_waiting;
  const tabs = [["", "Library"]];
  if (lib.can.manage) tabs.push(["manage", `Manage${waiting ? ` <span class="count">${waiting}</span>` : ""}`]);
  if (lib.can.log) tabs.push(["log", "Print log"]);
  return `<div class="crumbs"><a href="#task-management">Task Management</a> › Manuals Library</div>
    <div class="page-head"><h1>Manuals Library</h1>
      ${st.locations.length > 1 ? `<select id="ml-loc" aria-label="Location">${brands.length > 1
        ? brands.map((b) => `<optgroup label="${esc(b)}">${st.locations.filter((l) => l.brand_name === b).map(opt).join("")}</optgroup>`).join("")
        : st.locations.map(opt).join("")}</select>` : `<span class="muted">${esc(mlLocName(lib.location))}</span>`}
      <span class="badge role-${esc(lib.role)}">${esc(lib.role_name)}</span></div>
    ${tabs.length > 1 ? `<div class="tabs" role="tablist">${tabs.map(([k, v]) =>
      `<a role="tab" href="${k ? mlHref(k) : mlHref()}" class="${k === active ? "active" : ""}">${v}</a>`).join("")}</div>` : ""}`;
}

function mlWireHead(box) {
  $("#ml-loc", box)?.addEventListener("change", (e) => { ML.q = ""; location.hash = "#manuals/" + encodeURIComponent(e.target.value); });
}

async function mlRedraw() {
  if (ML.box && location.hash.startsWith("#manuals")) await route();
}

/* ---------- Library: notices, search, favourites, recent, folders ---------- */
function mlLibrary(body, folderKey) {
  const lib = ML.lib;
  if (folderKey && !mlFolder(folderKey)) folderKey = "";
  const waitNote = lib.approvals ? `<div class="note warn">📥 <b>${lib.approvals} manual${lib.approvals === 1 ? "" : "s"}</b>
      wait${lib.approvals === 1 ? "s" : ""} for your approval. <a href="${mlHref("manage")}">Review now</a></div>`
    : lib.mine_waiting ? `<div class="note warn">${lib.mine_waiting} of your manuals ${lib.mine_waiting === 1 ? "needs" : "need"} attention
      (declined by Corporate). <a href="${mlHref("manage")}">See why</a></div>` : "";
  body.innerHTML = `${mlNotices()}${waitNote}
    <div class="toolbar ml-tools">
      <input type="search" id="ml-q" value="${esc(ML.q)}" aria-label="Search manuals"
        placeholder="Search titles and the words inside, e.g. sesame or gift card">
      ${lib.can.add ? `<button class="btn primary" type="button" id="ml-add">+ Add manual</button>` : ""}
      ${lib.can.folders ? `<button class="btn ghost" type="button" id="ml-addf">+ Add folder</button>` : ""}</div>
    <div id="ml-results"></div><div id="ml-main"></div>`;
  mlWireNotices(body);
  const main = $("#ml-main", body);
  if (folderKey) mlFolderView(main, folderKey);
  else mlHome(main);
  $("#ml-add", body)?.addEventListener("click", () => mlManualDialog(null, folderKey || ""));
  $("#ml-addf", body)?.addEventListener("click", () => mlFolderDialog(null, folderKey));
  const q = $("#ml-q", body);
  q.addEventListener("input", () => {
    ML.q = q.value;
    clearTimeout(ML.timer);
    ML.timer = setTimeout(() => mlSearch(body), 300);
  });
  if (ML.q.trim()) mlSearch(body);
}

function mlNotices() {
  const ns = ML.lib.notices || [];
  if (!ns.length) return "";
  return ns.slice(0, 4).map((n) => `<div class="note ml-notice" data-notice="${n.id}">
      📢 <b>${n.kind === "updated" ? "Updated" : "New"}: <a href="${mlHref("m", n.manual_id)}">${esc(n.title)}</a></b>
      ${n.version ? `<span class="muted small">(version ${esc(n.version)})</span>` : ""}
      <div>${esc(n.message)}</div>
      <div class="small muted">${esc(n.created_by_name)} · ${esc(when(n.created_at))}
        <button class="btn small ghost" type="button" data-read="${n.id}">Got it</button></div></div>`).join("");
}

function mlWireNotices(body) {
  body.querySelectorAll("[data-read]").forEach((b) => b.addEventListener("click", async () => {
    try {
      await api(`/api/manuals/notices/${b.dataset.read}/read`, { method: "POST" });
      ML.lib.notices = ML.lib.notices.filter((n) => String(n.id) !== b.dataset.read);
      b.closest(".ml-notice").remove();
    } catch (ex) { mlFail(ex); }
  }));
}

/** One manual in a list. */
function mlCard(m, extra = "") {
  const tags = (m.tags || []).map((t) => t === "new" ? '<span class="badge on">New</span>' : '<span class="badge ml-upd">Updated</span>').join(" ");
  const w = m.waiting;
  const state = m.status === "pending" ? '<span class="badge cash-yellow">Waiting for Corporate</span>'
    : m.status === "declined" ? '<span class="badge cash-red">Declined</span>'
    : w?.state === "pending" ? `<span class="badge cash-yellow">Version ${esc(w.number)} waiting</span>`
    : w?.state === "declined" ? `<span class="badge cash-red">Version ${esc(w.number)} declined</span>` : "";
  const icon = m.kinds?.length === 1 ? ML_KIND_ICON[m.kinds[0]] : "📘";
  return `<div class="card ml-item">
    <span class="ml-icon" aria-hidden="true">${icon}</span>
    <div class="grow"><a class="ml-title" href="${mlHref("m", m.id)}">${esc(m.title)}</a> ${tags} ${state}
      ${m.print_allowed ? "" : '<span class="badge off" title="No Print button">Read only</span>'}
      ${mlIsSaved(m.id) ? '<span class="badge ml-saved" title="Saved on this device">Offline ✓</span>' : ""}
      <div class="small muted">${m.number ? `Version ${esc(m.number)}` : ""}${m.effective_date ? ` · effective ${esc(niceDate(m.effective_date))}` : ""}
        ${m.kinds?.length ? ` · ${m.kinds.map((k) => ML_KIND[k]).join(", ")}` : ""}${m.languages?.length > 1 ? ` · ${m.languages.map(esc).join(", ")}` : ""}</div>
      ${m.description ? `<div class="small ml-desc">${esc(m.description)}</div>` : ""}${extra}</div>
    <button class="ml-pin ${m.pinned ? "on" : ""}" type="button" data-pin="${esc(m.id)}" data-pinned="${m.pinned ? 1 : 0}" aria-pressed="${m.pinned}"
      title="${m.pinned ? "Unpin" : "Pin to the top (favourite)"}" aria-label="${m.pinned ? "Unpin" : "Pin"} ${esc(m.title)}">${m.pinned ? "★" : "☆"}</button></div>`;
}

function mlWirePins(el) {
  el.querySelectorAll("[data-pin]").forEach((b) => b.addEventListener("click", async () => {
    const pinned = b.dataset.pinned !== "1";
    try {
      await api(`/api/manuals/m/${b.dataset.pin}/pin`, { method: "PUT", body: { location_id: ML.loc, pinned } });
      toast(pinned ? "Pinned to the top of the library" : "Unpinned");
      route();
    } catch (ex) { mlFail(ex); }
  }));
}

function mlHome(main) {
  const lib = ML.lib;
  const byId = Object.fromEntries(lib.manuals.map((m) => [m.id, m]));
  const pinned = lib.manuals.filter((m) => m.pinned);
  const recent = lib.recent.map((id) => byId[id]).filter((m) => m && !m.pinned);
  const tops = lib.folders.filter((f) => !f.parent);
  main.innerHTML = `
    ${pinned.length ? `<h2 class="ml-h">★ Pinned</h2><div class="ml-list">${pinned.map((m) => mlCard(m)).join("")}</div>` : ""}
    ${recent.length ? `<h2 class="ml-h">Recently opened</h2><div class="ml-list">${recent.map((m) => mlCard(m)).join("")}</div>` : ""}
    <h2 class="ml-h">Folders</h2>
    <div class="ml-folders">${tops.map((f) => mlFolderCard(f)).join("")}</div>
    ${lib.manuals.length ? "" : `<p class="muted small">No manuals here yet.${lib.can.add ? " Choose a folder and click <b>+ Add manual</b>." : ""}</p>`}`;
  mlWirePins(main);
}

function mlFolderCard(f) {
  const n = mlCount(f.key);
  return `<a class="card ml-folder ${n ? "" : "empty"}" href="${mlHref("f", f.key)}">
    <span class="ml-ficon" aria-hidden="true">${ML_ICONS[f.key] || "📂"}</span>
    <span class="grow"><b>${esc(f.name)}</b>${f.about ? `<span class="small muted">${esc(f.about)}</span>` : ""}</span>
    <span class="ml-n">${n}</span></a>`;
}

function mlFolderView(main, key) {
  const f = mlFolder(key), lib = ML.lib;
  const subs = lib.folders.filter((x) => x.parent === key);
  const here = lib.manuals.filter((m) => mlFolderOf(m) === key);
  main.innerHTML = `<div class="ml-crumbs"><a href="${mlHref()}">Library</a>${mlPath(key).map((p) =>
      ` › ${p.key === key ? `<b>${esc(p.name)}</b>` : `<a href="${mlHref("f", p.key)}">${esc(p.name)}</a>`}`).join("")}
      ${f.can_change ? `<span class="grow"></span><button class="btn small ghost" type="button" id="ml-frename">Rename folder</button>
        <button class="btn small danger-ghost" type="button" id="ml-fremove">Remove folder</button>` : ""}</div>
    ${f.about ? `<p class="muted small">${esc(f.about)}</p>` : ""}
    ${subs.length ? `<div class="ml-folders">${subs.map((s) => mlFolderCard(s)).join("")}</div>` : ""}
    ${here.length ? `<div class="ml-list">${here.map((m) => mlCard(m)).join("")}</div>`
      : `<div class="table-wrap"><div class="empty">No manuals in this folder${subs.length ? " itself" : ""} yet.
        ${lib.can.add ? "Click <b>+ Add manual</b> to add one here." : ""}</div></div>`}`;
  mlWirePins(main);
  $("#ml-frename", main)?.addEventListener("click", () => mlFolderDialog(f, f.parent));
  $("#ml-fremove", main)?.addEventListener("click", async () => {
    if (!confirm(`Remove the folder "${f.name}"? It must be empty.`)) return;
    try {
      await api(`/api/manuals/folders/${f.key}?location_id=${ML.loc}`, { method: "DELETE" });
      toast("Folder removed");
      location.hash = f.parent ? mlHref("f", f.parent) : mlHref();
    } catch (ex) { mlFail(ex); }
  });
}

async function mlSearch(body) {
  const out = $("#ml-results", body), main = $("#ml-main", body);
  const q = ML.q.trim();
  if (!out) return;
  if (!q) { out.innerHTML = ""; main.hidden = false; return; }
  main.hidden = true;
  out.innerHTML = `<p class="muted small">Searching…</p>`;
  try {
    const r = await api(`/api/manuals/search?location_id=${ML.loc}&q=${encodeURIComponent(q)}`);
    if (ML.q.trim() !== q) return; // typed more since
    out.innerHTML = r.results.length ? `<h2 class="ml-h">${r.results.length} manual${r.results.length === 1 ? "" : "s"} found</h2>
      <div class="ml-list">${r.results.map((m) => mlCard(m, m.found_in.map((h) =>
        `<a class="ml-hit small" href="${mlHref("m", m.id, h.file_id, h.page || 1)}">“${esc(h.snippet)}”
          <span class="muted">${esc(h.label)}${h.page ? `, page ${h.page}` : ""}</span></a>`).join(""))).join("")}</div>`
      : `<div class="table-wrap"><div class="empty">Nothing found for “${esc(q)}”. Try fewer words, or look in the folders.
        <br><span class="small muted">Scanned PDFs (photos of pages) can only be found by their title.</span></div></div>`;
    mlWirePins(out);
  } catch (ex) { out.innerHTML = `<p class="error">${esc(ex.message)}</p>`; }
}

/* ---------- Reading a manual ---------- */
async function mlReader(box, id, fileId = "", page = "") {
  let m;
  try {
    m = await api(`/api/manuals/m/${encodeURIComponent(id)}?location_id=${ML.loc}`);
  } catch (ex) {
    if (ex.offline) return mlOffline(box, id);
    if (ex.status === 404) {
      box.innerHTML = mlHead("") + `<div class="table-wrap"><div class="empty">${esc(ex.message)}
        <br><a href="${mlHref()}">Back to the library</a></div></div>`;
      mlWireHead(box);
      return;
    }
    throw ex;
  }
  if (ML.blobs.manual !== m.id) { ML.blobs.clear(); ML.blobs.manual = m.id; ML.view = "current"; ML.part = ""; ML.zoom = 1; }
  if (fileId) ML.part = fileId;
  mlDraw(box, m, { page: Number(page) || 1 });
}

function mlVersionShown(m) {
  if (ML.view === "previous" && m.previous) return m.previous;
  if (ML.view === "pending" && m.pending) return m.pending;
  ML.view = "current";
  return m.current;
}

function mlDraw(box, m, { offline = false, page = 1 } = {}) {
  const v = mlVersionShown(m);
  const files = v?.files || [];
  const langs = [...new Set(files.map((f) => f.language))];
  const wanted = files.find((f) => f.id === ML.part);
  let lang = wanted ? wanted.language : langs.includes(ML.lang) ? ML.lang : langs[0];
  const mine = files.filter((f) => f.language === lang);
  const part = mine.find((f) => f.id === ML.part) || mine[0];
  const can = offline ? {} : m.can;
  document.body.classList.add("ml-reading");
  document.body.dataset.mlPrintMsg = can.print ? "To print this manual, use the Print button in the app."
    : "This manual is Read only and cannot be printed.";
  const folder = (m.folder_path || []).map((p) => offline ? esc(p.name) : `<a href="${mlHref("f", p.key)}">${esc(p.name)}</a>`).join(" › ");
  const w = m.waiting;
  const staffSee = m.status === "live" ? "" : m.status === "declined"
    ? `<div class="note warn"><b>Corporate declined this manual:</b> ${esc(m.decline_reason || w?.reason || "")}
        ${can.edit ? `<br>Upload a new version to send it again, or remove it.` : ""}</div>`
    : `<div class="note warn"><b>Waiting for Corporate.</b> Staff cannot see this manual until Corporate approves it.</div>`;
  const pend = m.pending && m.status === "live" ? `<div class="note ${m.pending.state === "declined" ? "warn" : "ml-wait"}">
      ${m.pending.state === "declined" ? `<b>Version ${esc(m.pending.number)} was declined:</b> ${esc(m.pending.decline_reason)}`
        : `<b>Version ${esc(m.pending.number)} waits for Corporate</b> (sent by ${esc(m.pending.created_by_name)} on ${esc(when(m.pending.created_at))}). Staff see version ${esc(m.current?.number || "")} until it is approved.`}
      <button class="btn small ghost" type="button" data-view="${ML.view === "pending" ? "current" : "pending"}">${ML.view === "pending" ? "Show the live version" : "Look at it"}</button>
      ${can.approve ? `<button class="btn small primary" type="button" id="ml-approve">Approve…</button>
        <button class="btn small danger-ghost" type="button" id="ml-decline">Decline…</button>` : ""}
      ${can.edit ? `<button class="btn small ghost" type="button" id="ml-withdraw">Take it back</button>` : ""}</div>` : "";
  const firstApproval = m.status !== "live" && can.approve ? `<div class="actions ml-approve-row">
      <button class="btn primary" type="button" id="ml-approve">Approve…</button>
      <button class="btn danger-ghost" type="button" id="ml-decline">Decline…</button></div>` : "";
  const viewing = ML.view !== "current" ? `<div class="note ml-wait">You are looking at
      ${ML.view === "previous" ? "the previous version" : "the version waiting for Corporate"} (${esc(v.number)}).
      <button class="btn small ghost" type="button" data-view="current">Back to the live version</button></div>` : "";
  const tags = (m.tags || []).map((t) => t === "new" ? '<span class="badge on">New</span>' : '<span class="badge ml-upd">Updated</span>').join(" ");
  box.innerHTML = (offline ? `<div class="note ec-offline"><b>No internet: this is the copy saved on this device.</b>
      <button class="btn small ghost" type="button" id="ml-offback">All saved manuals</button></div>`
    : `<div class="crumbs"><a href="#task-management">Task Management</a> › <a href="${mlHref()}">Manuals Library</a>${folder ? " › " + folder : ""}</div>`)
    + `<div class="page-head ml-head"><h1>${esc(m.title)}</h1>${tags}
        ${m.print_allowed ? "" : '<span class="badge off">Read only</span>'}${m.corporate ? '<span class="badge ec-corp">Corporate</span>' : ""}</div>
    <div class="small muted ml-meta">Version ${esc(v?.number || "")}${v?.effective_date ? ` · effective ${esc(niceDate(v.effective_date))}` : ""}
      ${m.updated_at && !offline ? ` · updated ${esc(when(m.version_at || m.updated_at))}` : ""}${offline ? ` · saved ${esc(when(m.saved_at))}` : ""}</div>
    ${m.description ? `<p class="ml-about">${esc(m.description)}</p>` : ""}
    ${v?.note && ML.view === "current" && m.tags?.includes("updated") ? `<p class="small"><b>What changed:</b> ${esc(v.note)}</p>` : ""}
    ${staffSee}${firstApproval}${pend}${viewing}
    ${offline ? "" : `<div class="ml-actions">
      <button class="btn ghost" type="button" data-pin="${esc(m.id)}" data-pinned="${m.pinned ? 1 : 0}">${m.pinned ? "★ Pinned" : "☆ Pin"}</button>
      ${can.print && ML.view === "current" ? `<button class="btn primary" type="button" id="ml-print">🖨 Print</button>` : ""}
      ${m.status === "live" && ML.view === "current" ? `<button class="btn ghost" type="button" id="ml-save">${mlIsSaved(m.id) ? "✓ Saved for offline" : "⤓ Save for offline"}</button>` : ""}
      ${can.edit ? `<button class="btn ghost" type="button" id="ml-edit">Edit details</button>
        <button class="btn ghost" type="button" id="ml-newv">Upload new version</button>` : ""}
      ${can.notice ? `<button class="btn ghost" type="button" id="ml-notice">📢 Notice to staff</button>` : ""}
      ${can.link ? `<button class="btn ghost" type="button" id="ml-link">Copy link</button>` : ""}
      ${m.previous && ML.view !== "previous" ? `<button class="btn ghost" type="button" data-view="previous">Previous version (${esc(m.previous.number)})</button>` : ""}
      ${can.restore && ML.view === "previous" ? `<button class="btn ghost" type="button" id="ml-restore">Go back to this version</button>` : ""}
      ${can.edit ? `<button class="btn danger-ghost" type="button" id="ml-remove">Remove</button>` : ""}</div>`}
    ${!offline && can.log ? `<details class="ml-who small"><summary>Who can see it${m.prints != null ? ` · printed ${m.prints} time${m.prints === 1 ? "" : "s"} here` : ""}</summary>
      <p>${m.who.all_locations ? "Every location" : esc(m.who.location_names.join(", "))} · ${esc(m.who.role_names.join(", "))}
        (and Corporate). ${m.print_allowed ? "Print allowed." : "Read only: no Print button."}
        Added by ${esc(m.created_by_name)}${m.approved_by_name && !m.corporate ? `, approved by ${esc(m.approved_by_name)}` : ""}.</p>
      ${m.prints ? `<a href="${mlHref("log")}?m=${esc(m.id)}" data-log>See the print log</a>` : ""}</details>` : ""}
    ${langs.length > 1 ? `<div class="ml-langs" role="group" aria-label="Language">${langs.map((l) =>
      `<button type="button" class="btn small ${l === lang ? "primary" : "ghost"}" data-lang="${esc(l)}">${esc(l)}</button>`).join("")}</div>` : ""}
    ${mine.length > 1 ? `<div class="ml-parts" role="tablist">${mine.map((f) =>
      `<button type="button" role="tab" class="btn small ${f === part ? "primary" : "ghost"}" data-part="${esc(f.id)}">${ML_KIND_ICON[f.kind]} ${esc(f.label || f.filename || ML_KIND[f.kind])}</button>`).join("")}</div>` : ""}
    <div id="ml-view" class="ml-view"></div>`;
  const redraw = () => mlDraw(box, m, { offline });
  box.querySelectorAll("[data-lang]").forEach((b) => b.addEventListener("click", () => {
    ML.lang = b.dataset.lang; ML.part = ""; localStorage.setItem("rds_ml_lang", ML.lang); redraw();
  }));
  box.querySelectorAll("[data-part]").forEach((b) => b.addEventListener("click", () => { ML.part = b.dataset.part; redraw(); }));
  box.querySelectorAll("[data-view]").forEach((b) => b.addEventListener("click", () => { ML.view = b.dataset.view; ML.part = ""; redraw(); }));
  $("[data-log]", box)?.addEventListener("click", (e) => { e.preventDefault(); ML.logFilter = m.title; location.hash = mlHref("log"); });
  $("#ml-offback", box)?.addEventListener("click", () => mlOffline(box));
  if (!offline) mlWireReader(box, m, v, lang);
  if (part) mlShowPart($("#ml-view", box), m, part, { offline, page, readOnly: !m.print_allowed });
  else $("#ml-view", box).innerHTML = `<div class="table-wrap"><div class="empty">This version has no files.</div></div>`;
}

function mlWireReader(box, m, v, lang) {
  mlWirePins(box);
  $("#ml-print", box)?.addEventListener("click", () => mlPrintDialog(m, v, lang));
  $("#ml-save", box)?.addEventListener("click", async (e) => {
    const b = e.target;
    b.disabled = true;
    try {
      if (mlIsSaved(m.id)) {
        if (!confirm("Remove the offline copy of this manual from this device?")) return;
        await mlUnsave(m.id);
        toast("Removed from this device");
      } else {
        b.textContent = "Saving…";
        await mlSaveOffline(m.id);
        toast("Saved on this device. It opens with no internet, until you sign out.");
      }
    } catch (ex) { mlFail(ex); } finally { b.disabled = false; mlDraw(box, m); }
  });
  $("#ml-edit", box)?.addEventListener("click", () => mlManualDialog(m));
  $("#ml-newv", box)?.addEventListener("click", () => mlVersionDialog(m));
  $("#ml-notice", box)?.addEventListener("click", () => mlNoticeDialog(m));
  $("#ml-link", box)?.addEventListener("click", async () => {
    const link = `${location.origin}/#manuals/${ML.loc}/m/${m.id}`;
    try { await navigator.clipboard.writeText(link); toast("Link copied. It always opens the latest version."); }
    catch (_) { prompt("Copy this link:", link); }
  });
  $("#ml-restore", box)?.addEventListener("click", async () => {
    if (!confirm(`Go back to version ${m.previous.number}? Staff will see it straight away, and version ${m.current.number} becomes the previous version.`)) return;
    try {
      await api(`/api/manuals/m/${m.id}/restore`, { method: "POST", body: { location_id: ML.loc } });
      toast(`Staff now see version ${m.previous.number}`);
      ML.view = "current";
      route();
    } catch (ex) { mlFail(ex); }
  });
  $("#ml-remove", box)?.addEventListener("click", async () => {
    if (!confirm(`Remove "${m.title}" for everyone? Its files and both versions are deleted. The print log keeps its entries.`)) return;
    try {
      await api(`/api/manuals/m/${m.id}?location_id=${ML.loc}`, { method: "DELETE" });
      await mlUnsave(m.id);
      toast("Manual removed");
      location.hash = mlHref("f", m.folder);
    } catch (ex) { mlFail(ex); }
  });
  $("#ml-withdraw", box)?.addEventListener("click", async () => {
    if (!confirm("Take back the version waiting for Corporate? Staff keep the version they have now.")) return;
    try {
      await api(`/api/manuals/m/${m.id}/waiting?location_id=${ML.loc}`, { method: "DELETE" });
      toast("Taken back");
      ML.view = "current";
      route();
    } catch (ex) { mlFail(ex); }
  });
  box.querySelectorAll("#ml-approve").forEach((b) => b.addEventListener("click", () => mlApproveDialog(m.id, m.title, m.status === "live" ? m.print_allowed : true, () => { ML.view = "current"; route(); })));
  box.querySelectorAll("#ml-decline").forEach((b) => b.addEventListener("click", () => mlDeclineDialog(m.id, m.title, () => { ML.view = "current"; route(); })));
}

/** The bytes of a file: from this session, the internet or the offline copy. */
async function mlBlob(fileId, offline = false) {
  if (ML.blobs.has(fileId)) return ML.blobs.get(fileId);
  let blob = null;
  if (!offline) {
    try {
      blob = await (await api(`/api/manuals/files/${fileId}?location_id=${ML.loc}`)).blob();
    } catch (ex) {
      if (!ex.offline) throw ex;
    }
  }
  if (!blob) {
    const hit = await mlCached(`/offline/manuals/files/${fileId}`);
    if (!hit) throw new Error("This file is not saved on this device. Open it when you are back online.");
    blob = await hit.blob();
  }
  ML.blobs.set(fileId, blob);
  return blob;
}

async function mlShowPart(el, m, f, { offline = false, page = 1, readOnly = false } = {}) {
  if (f.kind === "link") {
    let host = "";
    try { host = new URL(f.url).host; } catch (_) {}
    el.innerHTML = `<div class="card ml-linkcard"><span class="ml-icon">🔗</span><div class="grow"><b>${esc(f.label || host)}</b>
      <div class="small muted">${esc(host)}${offline ? " · needs the internet" : ""}</div></div>
      <a class="btn primary" href="${esc(f.url)}" target="_blank" rel="noopener noreferrer">Open link ↗</a></div>`;
    return;
  }
  if (f.kind === "word") {
    el.innerHTML = `<article class="ml-word">${mlWordHtml(f.doc || [])}</article>
      <p class="small muted">Shown as text: pictures and page layout from the Word file are not shown here.
      ${!offline && m.can?.download ? `<button class="btn small ghost" type="button" id="ml-dl">Download the Word file</button>` : ""}</p>`;
    $("#ml-dl", el)?.addEventListener("click", () => mlDownload(`/api/manuals/files/${f.id}?location_id=${ML.loc}&download=true`));
    return;
  }
  el.innerHTML = `<p class="muted small">Opening…</p>`;
  let blob;
  try { blob = await mlBlob(f.id, offline); } catch (ex) { el.innerHTML = `<p class="error">${esc(ex.message)}</p>`; return; }
  const url = URL.createObjectURL(blob);
  if (f.kind === "image") {
    el.innerHTML = `<img class="ml-img" src="${url}" alt="${esc(f.label || m.title)}">`;
  } else if (f.kind === "video") {
    el.innerHTML = `<video class="ml-video" src="${url}" controls playsinline preload="metadata"
      ${readOnly ? 'controlslist="nodownload" disablepictureinpicture' : ""}></video>
      <p class="small muted">If the video does not play on this device, ask the manager to add it as a link instead.</p>`;
    if (readOnly) $("video", el).addEventListener("contextmenu", (e) => e.preventDefault());
  } else if (f.kind === "pdf") {
    URL.revokeObjectURL(url);
    await mlShowPdf(el, blob, page);
  }
}

function mlWordHtml(blocks) {
  let out = "", list = false, table = false;
  const end = () => {
    if (list) { out += "</ul>"; list = false; }
    if (table) { out += "</tbody></table>"; table = false; }
  };
  for (const b of blocks) {
    if (b.row) {
      if (list) { out += "</ul>"; list = false; }
      if (!table) { out += '<table class="ml-wtable"><tbody>'; table = true; }
      out += `<tr>${b.row.map((c) => `<td>${mlLines(c)}</td>`).join("")}</tr>`;
    } else if (b.li) {
      if (table) { out += "</tbody></table>"; table = false; }
      if (!list) { out += "<ul>"; list = true; }
      out += `<li>${mlLines(b.t)}</li>`;
    } else {
      end();
      out += b.h ? `<h${b.h + 1}>${esc(b.t)}</h${b.h + 1}>` : `<p>${mlLines(b.t)}</p>`;
    }
  }
  end();
  return out || '<p class="muted">This Word file has no text.</p>';
}

/* ---------- PDF pages (PDF.js) ---------- */
function mlPdfjs() {
  if (!ML.pdfjs) {
    ML.pdfjs = import(ML_PDFJS[0]).then((lib) => {
      lib.GlobalWorkerOptions.workerSrc = ML_PDFJS[1];
      return lib;
    }).catch(() => { ML.pdfjs = null; throw new Error("The PDF viewer could not load. Check the internet and try again."); });
  }
  return ML.pdfjs;
}

async function mlPdfDoc(blob) {
  const lib = await mlPdfjs();
  return lib.getDocument({ data: new Uint8Array(await blob.arrayBuffer()), isEvalSupported: false }).promise;
}

async function mlShowPdf(el, blob, startPage = 1) {
  let pdf;
  try { pdf = await mlPdfDoc(blob); } catch (ex) {
    el.innerHTML = `<p class="error">This PDF could not be opened on this device. ${esc(ex.message || "")}</p>
      <p class="small muted">If it keeps happening, ask the manager to upload it again.</p>`;
    return;
  }
  const first = (await pdf.getPage(1)).getViewport({ scale: 1 });
  const n = pdf.numPages;
  el.innerHTML = `<div class="ml-pdfbar small muted"><span>${n} page${n === 1 ? "" : "s"}</span><span class="grow"></span>
      <button class="btn small ghost" type="button" data-zoom="-1" aria-label="Smaller" ${ML.zoom <= 1 ? "disabled" : ""}>−</button>
      <span>${Math.round(ML.zoom * 100)}%</span>
      <button class="btn small ghost" type="button" data-zoom="1" aria-label="Bigger" ${ML.zoom >= 3 ? "disabled" : ""}>+</button></div>
    <div class="ml-scroll"><div class="ml-pages" style="width:${ML.zoom * 100}%">${Array.from({ length: n }, (_, i) =>
      `<div class="ml-page" data-page="${i + 1}" style="aspect-ratio:${first.width} / ${first.height}"><canvas></canvas>
        <span class="ml-pno">Page ${i + 1} of ${n}</span></div>`).join("")}</div></div>`;
  el.querySelectorAll("[data-zoom]").forEach((b) => b.addEventListener("click", () => {
    ML.zoom = Math.max(1, Math.min(3, ML.zoom + Number(b.dataset.zoom) * 0.5));
    mlShowPdf(el, blob, 1);
  }));
  const io = new IntersectionObserver((entries) => entries.forEach((e) => {
    if (!e.isIntersecting) return;
    io.unobserve(e.target);
    mlRenderPage(pdf, Number(e.target.dataset.page), e.target).catch(() => {});
  }), { rootMargin: "800px 0px" });
  el.querySelectorAll(".ml-page").forEach((p) => io.observe(p));
  if (startPage > 1) el.querySelector(`[data-page="${Math.min(startPage, n)}"]`)?.scrollIntoView({ block: "start" });
}

async function mlRenderPage(pdf, n, box) {
  const page = await pdf.getPage(n);
  const base = page.getViewport({ scale: 1 });
  const ratio = Math.min(2, window.devicePixelRatio || 1);
  const vp = page.getViewport({ scale: ((box.clientWidth || 800) / base.width) * ratio });
  const c = box.querySelector("canvas");
  c.width = Math.floor(vp.width);
  c.height = Math.floor(vp.height);
  box.style.aspectRatio = `${base.width} / ${base.height}`;
  await page.render({ canvasContext: c.getContext("2d"), viewport: vp }).promise;
  box.classList.add("ready");
}

/** A PDF page as a picture for printing (about 200 dots per inch on letter paper). */
async function mlPageImage(pdf, n, urls) {
  const page = await pdf.getPage(n);
  const base = page.getViewport({ scale: 1 });
  const vp = page.getViewport({ scale: Math.min(3, 1700 / Math.max(base.width, base.height * 0.77)) });
  const c = document.createElement("canvas");
  c.width = Math.floor(vp.width);
  c.height = Math.floor(vp.height);
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, c.width, c.height);
  await page.render({ canvasContext: ctx, viewport: vp }).promise;
  const blob = await new Promise((ok) => c.toBlob(ok, "image/jpeg", 0.92));
  const url = URL.createObjectURL(blob);
  urls.push(url);
  return url;
}

/* ---------- Printing (SOP 7) ---------- */
function mlSections(doc) { return (doc || []).map((b, i) => ({ b, i })).filter((x) => x.b.h); }
function mlSectionBlocks(doc, i) {
  const lvl = doc[i].h;
  let j = i + 1;
  while (j < doc.length && !(doc[j].h && doc[j].h <= lvl)) j++;
  return doc.slice(i, j);
}

function mlPrintDialog(m, v, lang) {
  const printable = v.files.filter((f) => f.language === lang && ML_PRINTABLE.has(f.kind));
  if (!printable.length) return toast("Videos and links cannot be printed.", true);
  const several = printable.length > 1;
  const d = modal(`Print: ${m.title}`, `<form class="grid" novalidate>
    ${several ? `<label class="span2">Which part<select name="part">
      <option value="">The whole manual (all ${printable.length} parts)</option>
      ${printable.map((f) => `<option value="${esc(f.id)}" ${f.id === ML.part ? "selected" : ""}>${esc(f.label || f.filename)} (${ML_KIND[f.kind]}${f.pages > 1 ? `, ${f.pages} pages` : ""})</option>`).join("")}</select></label>` : ""}
    <fieldset class="span2"><legend>What to print</legend><div id="ml-pwhat"></div></fieldset>
    <p class="span2 small muted">Letter size. Every page shows the manual name, version ${esc(v.number)}, today's date and
      “Check the app for the latest version”. Your name is not printed on the pages; the print is recorded in the print log.</p>
    <p class="error span2" hidden></p>
    <div class="actions span2"><span class="grow"></span><button class="btn ghost" type="button" data-close>Cancel</button>
      <button class="btn primary" type="submit">🖨 Print</button></div></form>`);
  const form = $("form", d), what = $("#ml-pwhat", d), err = $(".error", d);
  $("[data-close]", d).addEventListener("click", () => d.close());
  const current = () => several ? printable.find((f) => f.id === form.elements.part.value) : printable[0];
  const radio = (val, label, extra = "", on = false) => `<label class="check ml-radio"><input type="radio" name="mode" value="${val}" ${on ? "checked" : ""}> ${label}</label>${extra}`;
  const draw = () => {
    const f = current();
    if (!f) { what.innerHTML = radio("all", "Everything, part after part", "", true); return; }
    const secs = f.kind === "word" ? mlSections(f.doc) : [];
    what.innerHTML = radio("all", f.kind === "pdf" ? `All ${f.pages || ""} page${f.pages === 1 ? "" : "s"}` : several ? "This whole part" : "The whole manual", "", true)
      + (f.kind === "pdf" && f.pages > 1 ? radio("pages", "Only some pages:", `<div class="ml-range">from page <input type="number" name="from" min="1" max="${f.pages}" value="1">
          to <input type="number" name="to" min="1" max="${f.pages}" value="${f.pages}"></div>`) : "")
      + (secs.length ? radio("section", "One section:", `<select name="section" class="ml-sec">${secs.map((s) => `<option value="${s.i}">${"\u00a0\u00a0".repeat(s.b.h - 1)}${esc(s.b.t)}</option>`).join("")}</select>`) : "")
      + (f.kind === "pdf" || f.kind === "image" ? radio("poster", "A one-page poster to put up in the kitchen, with a QR code to the latest version",
          f.kind === "pdf" && f.pages > 1 ? `<div class="ml-range">page <input type="number" name="ppage" min="1" max="${f.pages}" value="1"></div>` : "") : "");
  };
  draw();
  form.elements.part?.addEventListener("change", draw);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    err.hidden = true;
    const f = current(), mode = form.elements.mode.value || "all";
    const btn = form.querySelector("[type=submit]");
    const choice = { parts: f ? [f] : printable, mode, from: Number(form.elements.from?.value || 1), to: Number(form.elements.to?.value || 1),
      section: Number(form.elements.section?.value || 0), page: Number(form.elements.ppage?.value || 1) };
    if (mode === "pages" && (choice.from < 1 || choice.to > f.pages || choice.from > choice.to)) {
      err.textContent = `Choose pages between 1 and ${f.pages}, the first one before the last.`;
      err.hidden = false;
      return;
    }
    btn.disabled = true;
    btn.textContent = "Getting the pages ready…";
    try {
      await mlPrint(m, v, choice);
      d.close();
    } catch (ex) {
      err.textContent = ex.message;
      err.hidden = false;
    } finally { btn.disabled = false; btn.textContent = "🖨 Print"; }
  });
}

function mlPrintWhat(m, choice) {
  const f = choice.parts.length === 1 ? choice.parts[0] : null;
  const name = f && f.label && f.label !== m.title ? `${f.label}${f.language !== "English" ? ` (${f.language})` : ""}: ` : "";
  if (choice.mode === "pages") return `${name}pages ${choice.from} to ${choice.to}`;
  if (choice.mode === "section") return `${name}section “${f.doc[choice.section]?.t || ""}”`.slice(0, 160);
  if (choice.mode === "poster") return `${name}one-page poster${f.kind === "pdf" ? ` (page ${choice.page})` : ""}`;
  return f && name ? `${name}whole part` : "Whole manual";
}

async function mlPrint(m, v, choice) {
  const urls = [], html = [];
  const r = await api(`/api/manuals/m/${m.id}/prints`, { method: "POST",
    body: { location_id: ML.loc, what: mlPrintWhat(m, choice) } }); // refused for a Read only manual
  if (choice.mode === "poster") {
    const f = choice.parts[0];
    let art;
    if (f.kind === "pdf") art = await mlPageImage(await mlPdfDoc(await mlBlob(f.id)), choice.page, urls);
    else { art = URL.createObjectURL(await mlBlob(f.id)); urls.push(art); }
    let qr = "";
    try {
      qr = await (await api(`/api/manuals/m/${m.id}/qr.svg?location_id=${ML.loc}&origin=${encodeURIComponent(location.origin)}`)).text();
    } catch (_) {}
    html.push(`<section class="mp-page mp-poster"><h1>${esc(m.title)}</h1><img class="mp-art" src="${art}" alt="">
      ${qr.startsWith("<svg") ? `<div class="mp-qr">${qr}<div><b>Scan for the latest version</b><br>Opens this manual in the app.</div></div>` : ""}</section>`);
  } else {
    for (const f of choice.parts) {
      if (f.kind === "pdf") {
        const pdf = await mlPdfDoc(await mlBlob(f.id));
        const from = choice.mode === "pages" ? choice.from : 1, to = choice.mode === "pages" ? choice.to : pdf.numPages;
        for (let n = from; n <= to; n++) html.push(`<section class="mp-page"><img src="${await mlPageImage(pdf, n, urls)}" alt=""></section>`);
      } else if (f.kind === "image") {
        const u = URL.createObjectURL(await mlBlob(f.id));
        urls.push(u);
        html.push(`<section class="mp-page"><img src="${u}" alt=""></section>`);
      } else if (f.kind === "word") {
        const blocks = choice.mode === "section" ? mlSectionBlocks(f.doc, choice.section) : f.doc || [];
        html.push(`<table class="mp-flow"><tbody><tr><td><div class="mp-text">${mlWordHtml(blocks)}</div></td></tr></tbody>
          <tfoot><tr><td><div class="mp-space"></div></td></tr></tfoot></table>`);
      }
    }
  }
  let area = $("#ml-sheet");
  if (!area) { area = Object.assign(document.createElement("div"), { id: "ml-sheet" }); document.body.append(area); }
  // The footer the SOP asks for (7.4), on every page. No name: printed pages do not show who printed them.
  area.innerHTML = `<div class="mp-foot">${esc(m.title)} · Version ${esc(r.version)} · Printed ${esc(niceDate(today()))}
    · Check the app for the latest version</div>${html.join("")}`;
  await Promise.all([...area.querySelectorAll("img")].map((i) => i.decode().catch(() => {})));
  const done = () => {
    document.body.classList.remove("ml-printing");
    area.innerHTML = "";
    urls.forEach((u) => URL.revokeObjectURL(u));
  };
  document.body.classList.add("ml-printing");
  window.addEventListener("afterprint", done, { once: true });
  window.print();
  toast("Printing… The print is recorded in the print log.");
}

/* ---------- Adding and changing manuals ---------- */
function mlWhoFields(m) {
  const lib = ML.lib, admin = lib.role === "admin";
  const all = m ? m.all_locations : admin;
  const chosen = new Set(m ? m.location_ids : [ML.loc]);
  const roles = new Set(m ? m.roles : Object.keys(lib.roles));
  const known = new Set(lib.choose_locations.map((l) => l.id));
  const others = m ? m.location_ids.filter((i) => !known.has(i)) : [];
  return `<fieldset class="span2"><legend>Who can see it</legend>
    ${admin ? `<label class="check"><input type="radio" name="where" value="all" ${all ? "checked" : ""}> Every location of the brand</label>
      <label class="check"><input type="radio" name="where" value="some" ${all ? "" : "checked"}> Only these locations:</label>` : ""}
    <div class="ml-checks ml-locs">${lib.choose_locations.map((l) => `<label class="check"><input type="checkbox" name="loc" value="${esc(l.id)}"
      ${chosen.has(l.id) ? "checked" : ""}> ${esc(mlLocName(l))}</label>`).join("")}${others.map((i) => `<label class="check"><input type="checkbox"
      name="loc" value="${esc(i)}" checked> Another location</label>`).join("")}</div>
    <div class="small muted">Roles:</div>
    <div class="ml-checks">${Object.entries(lib.roles).map(([k, r]) => `<label class="check"><input type="checkbox" name="role" value="${k}"
      ${roles.has(k) ? "checked" : ""}> ${esc(r)}</label>`).join("")}</div>
    <p class="small muted">Corporate (admins) always see every manual.</p></fieldset>`;
}

function mlReadWho(form) {
  const admin = ML.lib.role === "admin";
  return { all_locations: admin && form.elements.where?.value === "all",
    location_ids: [...form.querySelectorAll("[name=loc]:checked")].map((i) => i.value),
    roles: [...form.querySelectorAll("[name=role]:checked")].map((i) => i.value) };
}

function mlWireWho(form) {
  const sync = () => { const box = $(".ml-locs", form); if (box && form.elements.where) box.classList.toggle("off", form.elements.where.value === "all"); };
  form.querySelectorAll("[name=where]").forEach((r) => r.addEventListener("change", sync));
  sync();
}

const mlPrintFields = (on) => `<fieldset class="span2"><legend>Printing (Corporate decides)</legend>
  <label class="check"><input type="radio" name="print" value="1" ${on ? "checked" : ""}> Print allowed: staff see a Print button</label>
  <label class="check"><input type="radio" name="print" value="0" ${on ? "" : "checked"}> Read only: no Print button (for example confidential recipes)</label></fieldset>`;

async function mlShrink(file) {
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise((ok, bad) => {
      const i = new Image();
      i.onload = () => ok(i);
      i.onerror = () => bad(new Error("This picture cannot be read. Save it as a JPEG and try again."));
      i.src = url;
    });
    const scale = Math.min(1, 2600 / Math.max(img.naturalWidth, img.naturalHeight)); // charts stay readable
    const c = document.createElement("canvas");
    c.width = Math.round(img.naturalWidth * scale);
    c.height = Math.round(img.naturalHeight * scale);
    c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
    let q = 0.9, blob = await new Promise((ok) => c.toBlob(ok, "image/jpeg", q));
    while (blob.size > 3_500_000 && q > 0.4) { q -= 0.1; blob = await new Promise((ok) => c.toBlob(ok, "image/jpeg", q)); }
    return blob;
  } finally { URL.revokeObjectURL(url); }
}

async function mlUpload(file) {
  const max = ML.lib.max_file_mb * 1e6, type = file.type || "";
  let blob = file;
  if (type.startsWith("image/") && (file.size > max || !/^image\/(jpeg|png|webp|gif)$/.test(type))) blob = await mlShrink(file);
  else if (file.size > max) {
    throw new Error(type.startsWith("video/")
      ? `${file.name}: this video is larger than ${ML.lib.max_file_mb} MB. Put it on YouTube (as Unlisted) or Google Drive and add the link instead.`
      : `${file.name} is larger than ${ML.lib.max_file_mb} MB. Make the PDF smaller (many PDF apps have “Reduce file size”) or split it into parts: a manual can have several files.`);
  }
  let res;
  try {
    res = await fetch(`/api/manuals/uploads?location_id=${encodeURIComponent(ML.loc)}&filename=${encodeURIComponent(file.name || "file")}`,
      { method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": blob.type || "application/octet-stream" }, body: blob });
  } catch (_) { throw new Error("No internet connection. Try again when you are back online."); }
  if (!res.ok) {
    let msg = res.statusText;
    try { const j = await res.json(); if (typeof j.detail === "string") msg = j.detail; } catch (_) {}
    throw new Error(`${file.name}: ${msg || "the file could not be sent"}`);
  }
  return res.json();
}

/** The list of files and links of a version, with their names and languages. */
function mlPartsEditor(box, parts) {
  const draw = () => {
    box.innerHTML = (parts.length ? parts.map((p, i) => `<div class="ml-partrow" data-i="${i}">
        <span class="ml-icon" aria-hidden="true">${p.busy ? "⏳" : ML_KIND_ICON[p.kind] || "📄"}</span>
        <div class="grow"><div class="small"><b>${esc(p.kind === "link" ? p.url : p.filename || p.label)}</b>
          <span class="muted">${p.busy ? "uploading…" : `${ML_KIND[p.kind] || ""}${p.size ? ` · ${mlSize(p.size)}` : ""}${p.pages > 1 ? ` · ${p.pages} pages` : ""}${p.kept ? " · kept from now" : ""}`}</span>
          ${p.kind === "pdf" && p.has_text === false ? '<span class="warn-text"> · scanned: its words cannot be searched</span>' : ""}</div>
          ${p.busy ? "" : `<div class="ml-partin"><input data-label value="${esc(p.label)}" maxlength="120" placeholder="Name staff see, e.g. Allergy chart" aria-label="Name">
          <input data-lang value="${esc(p.language)}" maxlength="40" list="ml-langs" aria-label="Language"></div>`}</div>
        ${p.busy ? "" : `<button class="x" type="button" data-rm aria-label="Remove">×</button>`}</div>`).join("")
      : `<p class="muted small">No files yet.</p>`)
      + `<datalist id="ml-langs">${ML.lib.languages.map((l) => `<option value="${esc(l)}">`).join("")}</datalist>`;
    box.querySelectorAll(".ml-partrow").forEach((row) => {
      const p = parts[Number(row.dataset.i)];
      $("[data-label]", row)?.addEventListener("input", (e) => { p.label = e.target.value; });
      $("[data-lang]", row)?.addEventListener("input", (e) => { p.language = e.target.value; });
      $("[data-rm]", row)?.addEventListener("click", () => { parts.splice(parts.indexOf(p), 1); draw(); });
    });
  };
  draw();
  return {
    draw,
    async add(files, onError) {
      for (const file of files) {
        const p = { kind: "", filename: file.name, label: "", language: "English", busy: true };
        parts.push(p);
        draw();
        try {
          Object.assign(p, await mlUpload(file), { busy: false });
        } catch (ex) {
          parts.splice(parts.indexOf(p), 1);
          onError(ex.message);
        }
        draw();
      }
    },
    link(url, label) { parts.push({ kind: "link", url, label: label || "", language: "English" }); draw(); },
  };
}

const mlPartsBody = (parts) => parts.map((p) => p.kind === "link" ? { url: p.url, label: p.label, language: p.language }
  : { id: p.id, label: p.label, language: p.language });

const mlFilesField = () => `<fieldset class="span2"><legend>Files and links</legend>
  <div id="ml-partlist"></div>
  <div class="row-actions left"><label class="btn small ghost file">⤒ Upload files<input type="file" multiple hidden
      accept="application/pdf,.pdf,.docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document,image/*,video/*"></label>
    <button class="btn small ghost" type="button" id="ml-addlink">+ Add a link</button></div>
  <p class="small muted">PDF, Word (.docx), pictures or short videos, up to ${ML.lib.max_file_mb} MB each. A manual can have several files,
    for example the same manual in another language. For a long video, put it on YouTube or Google Drive and add the link.</p></fieldset>`;

function mlWireFiles(d, editor, err) {
  $("input[type=file]", d).addEventListener("change", async (e) => {
    const files = [...e.target.files];
    e.target.value = "";
    await editor.add(files, (msg) => { err.textContent = msg; err.hidden = false; });
  });
  $("#ml-addlink", d).addEventListener("click", () => {
    const url = prompt("Paste the link (it starts with https://):", "https://");
    if (!url || url === "https://") return;
    if (!/^https?:\/\/\S+$/i.test(url.trim())) return toast("A link must start with https://", true);
    editor.link(url.trim(), prompt("A name for it, e.g. Plating video:", "") || "");
  });
}

function mlManualDialog(m = null, folderKey = "") {
  const lib = ML.lib, admin = lib.role === "admin";
  const v = m ? m.current : null;
  const d = modal(m ? `Edit: ${m.title}` : "Add a manual", `<form class="grid" novalidate>
    <label class="span2">Title<input name="title" required maxlength="200" value="${esc(m?.title)}" placeholder="e.g. Allergy chart"></label>
    <label class="span2"><span>Short description <span class="opt">(optional)</span></span><textarea name="description" rows="2"
      maxlength="1000" placeholder="What it is for">${esc(m?.description)}</textarea></label>
    <label>Folder<select name="folder">${mlFolderOptions(m ? m.folder : folderKey || "other")}</select></label>
    ${m ? "" : `<label>Version number<input name="number" value="1" maxlength="30" required></label>
      <label>Effective date<input type="date" name="effective_date" value="${today()}"></label><span></span>
      ${mlFilesField()}`}
    ${m && v ? `<fieldset class="span2"><legend>Names and languages of the files</legend>${v.files.map((f) => `<div class="ml-partrow">
        <span class="ml-icon">${ML_KIND_ICON[f.kind]}</span><div class="grow ml-partin"><input data-fid="${esc(f.id)}" data-label value="${esc(f.label)}" maxlength="120" aria-label="Name">
        <input data-fid="${esc(f.id)}" data-lang value="${esc(f.language)}" maxlength="40" list="ml-langs2" aria-label="Language"></div></div>`).join("")}
      <datalist id="ml-langs2">${lib.languages.map((l) => `<option value="${esc(l)}">`).join("")}</datalist>
      <p class="small muted">To change the files themselves, upload a new version.</p></fieldset>` : ""}
    ${mlWhoFields(m)}
    ${admin ? mlPrintFields(m ? m.print_allowed : true) : `<p class="span2 note ml-wait">Corporate approves this manual before staff can see it,
      and decides if it can be printed.</p>`}
    ${m ? "" : `<label class="span2"><span>Notice to staff <span class="opt">(optional)</span></span><input name="notice" maxlength="400"
      placeholder="e.g. New allergy chart: sesame added"><span class="small muted">Staff who can see the manual get this notice when it goes live.</span></label>`}
    <p class="error span2" hidden></p>
    <div class="actions span2"><span class="grow"></span><button class="btn ghost" type="button" data-close>Cancel</button>
      <button class="btn primary" type="submit">${m ? "Save" : admin ? "Add manual" : "Send to Corporate"}</button></div></form>`, { wide: true });
  const form = $("form", d), err = $(".error", d);
  $("[data-close]", d).addEventListener("click", () => d.close());
  mlWireWho(form);
  const parts = [];
  const editor = m ? null : mlPartsEditor($("#ml-partlist", d), parts);
  if (editor) mlWireFiles(d, editor, err);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    err.hidden = true;
    if (parts.some((p) => p.busy)) { err.textContent = "Wait for the files to finish uploading."; err.hidden = false; return; }
    const body = { location_id: ML.loc, folder: form.elements.folder.value, title: form.elements.title.value, description: form.elements.description.value,
      ...mlReadWho(form) };
    if (admin) body.print_allowed = form.elements.print.value === "1";
    const btn = form.querySelector("[type=submit]");
    btn.disabled = true;
    try {
      if (m) {
        const files = {};
        form.querySelectorAll("[data-fid]").forEach((i) => {
          const f = files[i.dataset.fid] || (files[i.dataset.fid] = { id: i.dataset.fid });
          f[i.hasAttribute("data-label") ? "label" : "language"] = i.value;
        });
        await api(`/api/manuals/m/${m.id}`, { method: "PUT", body: { ...body, files: Object.values(files) } });
        toast("Saved");
        d.close();
        route();
      } else {
        const r = await api("/api/manuals", { method: "POST", body: { ...body, number: form.elements.number.value,
          effective_date: form.elements.effective_date.value || null, notice: form.elements.notice.value, parts: mlPartsBody(parts) } });
        toast(r.status === "live" ? "Manual added" : "Sent to Corporate for approval. Staff see it once it is approved.");
        d.close();
        location.hash = mlHref("m", r.id);
      }
    } catch (ex) { err.textContent = ex.message; err.hidden = false; } finally { btn.disabled = false; }
  });
}

function mlVersionDialog(m) {
  const admin = ML.lib.role === "admin";
  const base = m.current;
  const parts = (base?.files || []).map((f) => ({ ...f, kept: true }));
  const next = /^\d+$/.test(base?.number || "") ? String(Number(base.number) + 1)
    : /^\d+\.\d+$/.test(base?.number || "") ? (Number(base.number) + 0.1).toFixed(1) : "";
  const d = modal(`New version: ${m.title}`, `<form class="grid" novalidate>
    <p class="span2 small">${m.status === "live" ? `Staff see version <b>${esc(m.current.number)}</b> now. The new version replaces it,
      and it is kept as the previous version (the one before it is deleted).` : "This manual is not live yet. The new version replaces the one waiting."}</p>
    <label>New version number<input name="number" required maxlength="30" value="${esc(next)}"></label>
    <label>Effective date<input type="date" name="effective_date" value="${today()}"></label>
    <label class="span2"><span>What changed <span class="opt">(optional)</span></span><input name="note" maxlength="400"
      placeholder="e.g. Sesame added to the bun"></label>
    ${mlFilesField()}
    ${m.status === "live" ? `<label class="span2"><span>Notice to staff <span class="opt">(optional)</span></span><input name="notice" maxlength="400"
      placeholder="For an important change, e.g. Allergy chart updated: sesame"></label>` : '<input type="hidden" name="notice" value="">'}
    ${admin ? "" : `<p class="span2 note ml-wait">Corporate approves the new version first. Staff keep the version they have until then.</p>`}
    <p class="error span2" hidden></p>
    <div class="actions span2"><span class="grow"></span><button class="btn ghost" type="button" data-close>Cancel</button>
      <button class="btn primary" type="submit">${admin ? "Upload new version" : "Send to Corporate"}</button></div></form>`, { wide: true });
  const form = $("form", d), err = $(".error", d);
  $("[data-close]", d).addEventListener("click", () => d.close());
  const editor = mlPartsEditor($("#ml-partlist", d), parts);
  mlWireFiles(d, editor, err);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    err.hidden = true;
    if (parts.some((p) => p.busy)) { err.textContent = "Wait for the files to finish uploading."; err.hidden = false; return; }
    const btn = form.querySelector("[type=submit]");
    btn.disabled = true;
    try {
      const r = await api(`/api/manuals/m/${m.id}/versions`, { method: "POST", body: { location_id: ML.loc,
        number: form.elements.number.value, effective_date: form.elements.effective_date.value || null, note: form.elements.note.value,
        notice: form.elements.notice.value, parts: mlPartsBody(parts) } });
      toast(r.version === "current" ? `Staff now see version ${form.elements.number.value}` : "Sent to Corporate for approval");
      d.close();
      ML.view = "current";
      route();
    } catch (ex) { err.textContent = ex.message; err.hidden = false; } finally { btn.disabled = false; }
  });
}

function mlNoticeDialog(m) {
  const d = modal(`Notice to staff: ${m.title}`, `<form class="grid" novalidate>
    <p class="span2 small">Everyone who can see this manual gets it at the top of their library, for 30 days or until they tap Got it.</p>
    <label class="span2">Notice<input name="message" required maxlength="400" placeholder="e.g. Read the new allergy chart before your next shift"></label>
    <p class="error span2" hidden></p>
    <div class="actions span2"><span class="grow"></span><button class="btn ghost" type="button" data-close>Cancel</button>
      <button class="btn primary" type="submit">Send</button></div></form>`);
  const form = $("form", d), err = $(".error", d);
  $("[data-close]", d).addEventListener("click", () => d.close());
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api(`/api/manuals/m/${m.id}/notice`, { method: "POST", body: { location_id: ML.loc, message: form.elements.message.value } });
      toast("Notice sent");
      d.close();
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
}

function mlApproveDialog(id, title, printOn, done) {
  const d = modal(`Approve: ${title}`, `<form class="grid" novalidate>${mlPrintFields(printOn)}
    <p class="span2 small muted">Once approved, the staff it is for can open it (and get its notice, if one was written).</p>
    <p class="error span2" hidden></p>
    <div class="actions span2"><span class="grow"></span><button class="btn ghost" type="button" data-close>Cancel</button>
      <button class="btn primary" type="submit">Approve</button></div></form>`);
  const form = $("form", d), err = $(".error", d);
  $("[data-close]", d).addEventListener("click", () => d.close());
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api(`/api/manuals/m/${id}/approve`, { method: "POST", body: { location_id: ML.loc, print_allowed: form.elements.print.value === "1" } });
      toast("Approved: staff can see it now");
      d.close();
      done();
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
}

function mlDeclineDialog(id, title, done) {
  const d = modal(`Decline: ${title}`, `<form class="grid" novalidate>
    <label class="span2">Why? The location sees this.<textarea name="reason" rows="3" maxlength="400" required
      placeholder="e.g. Use the Corporate allergy chart instead"></textarea></label>
    <p class="error span2" hidden></p>
    <div class="actions span2"><span class="grow"></span><button class="btn ghost" type="button" data-close>Cancel</button>
      <button class="btn danger-ghost" type="submit">Decline</button></div></form>`);
  const form = $("form", d), err = $(".error", d);
  $("[data-close]", d).addEventListener("click", () => d.close());
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api(`/api/manuals/m/${id}/decline`, { method: "POST", body: { location_id: ML.loc, reason: form.elements.reason.value } });
      toast("Declined. The location can see why.");
      d.close();
      done();
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
}

function mlFolderDialog(f, parent) {
  const d = modal(f ? `Rename: ${f.name}` : "Add a folder", `<form class="grid" novalidate>
    ${f ? "" : `<label class="span2">Inside<select name="parent"><option value="">The library (a main folder)</option>${mlFolderOptions(parent || "")}</select></label>`}
    <label class="span2">Folder name<input name="name" required maxlength="80" value="${esc(f?.name)}" placeholder="e.g. Fryers"></label>
    ${f || ML.lib.role === "admin" ? "" : `<p class="span2 small muted">The folder is for your locations only.</p>`}
    <p class="error span2" hidden></p>
    <div class="actions span2"><span class="grow"></span><button class="btn ghost" type="button" data-close>Cancel</button>
      <button class="btn primary" type="submit">${f ? "Save" : "Add folder"}</button></div></form>`);
  const form = $("form", d), err = $(".error", d);
  $("[data-close]", d).addEventListener("click", () => d.close());
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const r = f ? await api(`/api/manuals/folders/${f.key}`, { method: "PUT", body: { location_id: ML.loc, name: form.elements.name.value } })
        : await api("/api/manuals/folders", { method: "POST", body: { location_id: ML.loc, parent: form.elements.parent.value, name: form.elements.name.value } });
      toast(f ? "Folder renamed" : "Folder added");
      d.close();
      if (location.hash === mlHref("f", r.key)) route(); else location.hash = mlHref("f", r.key);
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
}

/* ---------- Manage: approvals and the manuals you look after ---------- */
async function mlManage(body) {
  const r = await api(`/api/manuals/manage?location_id=${ML.loc}`);
  const admin = r.role === "admin";
  const who = (x) => `${x.who.all_locations ? "Every location" : esc(x.who.location_names.join(", ") || "—")} · ${esc(x.who.role_names.join(", "))}`;
  const status = (x) => x.status === "pending" ? '<span class="badge cash-yellow">Waiting for Corporate</span>'
    : x.status === "declined" ? `<span class="badge cash-red">Declined</span><div class="sub">${esc(x.waiting?.reason || "")}</div>`
    : x.waiting?.state === "pending" ? `<span class="badge on">Live</span> <span class="badge cash-yellow">Version ${esc(x.waiting.number)} waiting</span>`
    : x.waiting?.state === "declined" ? `<span class="badge on">Live</span> <span class="badge cash-red">Version ${esc(x.waiting.number)} declined</span><div class="sub">${esc(x.waiting.reason)}</div>`
    : '<span class="badge on">Live</span>';
  const link = (x) => x.at ? `#manuals/${encodeURIComponent(x.at)}/m/${encodeURIComponent(x.id)}` : "";
  body.innerHTML = `${admin ? `<h2 class="ml-h">Waiting for your approval${r.approvals.length ? ` <span class="count">${r.approvals.length}</span>` : ""}</h2>
    ${r.approvals.length ? `<div class="ml-list">${r.approvals.map((x) => `<div class="card ml-item ml-appr">
      <span class="ml-icon">📥</span><div class="grow"><a class="ml-title" href="${link(x)}">${esc(x.title)}</a>
        <div class="small">${x.waiting.first ? "New manual" : `Version ${esc(x.waiting.number)} (now ${esc(x.number)})`} · ${esc(x.folder)}</div>
        <div class="small muted">Sent by ${esc(x.waiting.by)} on ${esc(when(x.waiting.at))} · ${who(x)}</div></div>
      <div class="row-actions"><a class="btn small ghost" href="${link(x)}">Open</a>
        <button class="btn small primary" type="button" data-appr="${esc(x.id)}">Approve…</button>
        <button class="btn small danger-ghost" type="button" data-decl="${esc(x.id)}">Decline…</button></div></div>`).join("")}</div>`
      : `<p class="muted small">Nothing is waiting. Manuals added by managers and owners show here.</p>`}` : ""}
    <h2 class="ml-h">${admin ? "All manuals of the brand" : "Manuals you look after"}</h2>
    <div class="toolbar"><input type="search" id="ml-mf" placeholder="Filter by title or folder" value="${esc(ML.filter)}">
      ${ML.lib.can.add ? `<button class="btn primary" type="button" id="ml-madd">+ Add manual</button>` : ""}</div>
    ${r.manuals.length ? `<div class="table-wrap"><table class="cards"><thead><tr><th>Manual</th><th>Folder</th><th>Who sees it</th>
      <th>Version</th><th>Printing</th><th>Status</th><th>Updated</th></tr></thead><tbody>${r.manuals.map((x) => `
      <tr data-row="${esc((x.title + " " + x.folder).toLowerCase())}">
        <td data-label="Manual">${x.at ? `<a href="${link(x)}"><b>${esc(x.title)}</b></a>` : `<b>${esc(x.title)}</b>`}
          ${x.corporate ? '<span class="badge ec-corp">Corporate</span>' : `<div class="sub">Added by ${esc(x.created_by_name)}</div>`}</td>
        <td data-label="Folder">${esc(x.folder)}</td><td data-label="Who sees it">${who(x)}</td>
        <td data-label="Version">${esc(x.number)}${x.has_previous ? '<div class="sub">+ previous</div>' : ""}</td>
        <td data-label="Printing">${x.print_allowed ? "Print allowed" : "Read only"}</td>
        <td data-label="Status">${status(x)}</td>
        <td data-label="Updated">${esc(when(x.updated_at))}<div class="sub">${esc(x.updated_by_name)}</div></td></tr>`).join("")}</tbody></table></div>`
      : `<div class="table-wrap"><div class="empty">${admin ? "No manuals yet." : "You have not added any manuals here yet."}</div></div>`}`;
  const filter = () => {
    const q = ML.filter.trim().toLowerCase();
    body.querySelectorAll("[data-row]").forEach((tr) => { tr.hidden = q && !tr.dataset.row.includes(q); });
  };
  $("#ml-mf", body).addEventListener("input", (e) => { ML.filter = e.target.value; filter(); });
  filter();
  $("#ml-madd", body)?.addEventListener("click", () => mlManualDialog(null, ""));
  const find = (id) => r.manuals.find((x) => x.id === id);
  body.querySelectorAll("[data-appr]").forEach((b) => b.addEventListener("click", () => {
    const x = find(b.dataset.appr);
    mlApproveDialog(x.id, x.title, x.status === "live" ? x.print_allowed : true, () => mlRedraw());
  }));
  body.querySelectorAll("[data-decl]").forEach((b) => b.addEventListener("click", () => {
    const x = find(b.dataset.decl);
    mlDeclineDialog(x.id, x.title, () => mlRedraw());
  }));
}

/* ---------- The print log (SOP 7.7) ---------- */
async function mlLog(body) {
  const rows = await api(`/api/manuals/prints?location_id=${ML.loc}`);
  body.innerHTML = `<p class="muted small">Every print at this location: who printed which manual, and when. The printed pages themselves show no name.</p>
    <div class="toolbar"><input type="search" id="ml-lf" placeholder="Filter by manual or person" value="${esc(ML.logFilter)}">
      <button class="btn ghost" type="button" id="ml-csv">Download (CSV)</button></div>
    ${rows.length ? `<div class="table-wrap"><table class="cards"><thead><tr><th>Printed</th><th>By</th><th>Manual</th><th>Version</th><th>What</th></tr></thead>
      <tbody>${rows.map((p) => `<tr data-row="${esc((p.title + " " + p.user_name).toLowerCase())}">
        <td data-label="Printed">${esc(when(p.printed_at))}</td><td data-label="By">${esc(p.user_name)}</td>
        <td data-label="Manual">${esc(p.title)}</td><td data-label="Version">${esc(p.version)}</td>
        <td data-label="What">${esc(p.what)}</td></tr>`).join("")}</tbody></table></div>`
      : `<div class="table-wrap"><div class="empty">Nothing has been printed here yet.</div></div>`}`;
  const filter = () => {
    const q = ML.logFilter.trim().toLowerCase();
    body.querySelectorAll("[data-row]").forEach((tr) => { tr.hidden = q && !tr.dataset.row.includes(q); });
  };
  $("#ml-lf", body).addEventListener("input", (e) => { ML.logFilter = e.target.value; filter(); });
  filter();
  $("#ml-csv", body).addEventListener("click", () => mlDownload(`/api/manuals/export/prints.csv?location_id=${ML.loc}`));
}

async function mlDownload(path) {
  try {
    const res = await api(path);
    const name = (res.headers.get("content-disposition") || "").match(/filename="([^"]+)"/)?.[1] || "download";
    const url = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href: url, download: name });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  } catch (ex) { mlFail(ex); }
}

/* ---------- Offline reading (SOP 13.1) ---------- */
function mlSaved() {
  try {
    const all = JSON.parse(localStorage.getItem(ML_OFF) || "[]");
    return Array.isArray(all) ? all : [];
  } catch (_) { return []; }
}
const mlIsSaved = (id) => mlSaved().some((s) => s.id === id);
function mlSetSaved(list) { if (token) localStorage.setItem(ML_OFF, JSON.stringify(list)); }

async function mlCached(path) {
  if (!("caches" in window)) return null;
  return (await caches.open(ML_CACHE)).match(path);
}

/** Keep a manual (its details and files) on this device. */
async function mlSaveOffline(id, loc = ML.loc) {
  if (!("caches" in window)) throw new Error("This browser cannot keep manuals for offline reading.");
  const d = await api(`/api/manuals/m/${encodeURIComponent(id)}?location_id=${loc}&quiet=true`);
  const c = await caches.open(ML_CACHE);
  for (const f of d.current.files) {
    if (f.kind === "link" || f.kind === "word") continue; // Word text is in the details
    const blob = ML.blobs.get(f.id) || await (await api(`/api/manuals/files/${f.id}?location_id=${loc}`)).blob();
    await c.put(`/offline/manuals/files/${f.id}`, new Response(blob, { headers: { "Content-Type": f.content_type } }));
  }
  const l = ML.st?.locations.find((x) => x.id === loc);
  const saved = { ...d, saved_at: new Date().toISOString() };
  await c.put(`/offline/manuals/${id}.json`, new Response(JSON.stringify(saved), { headers: { "Content-Type": "application/json" } }));
  if (d.current.files.some((f) => f.kind === "pdf")) await c.addAll(ML_PDFJS).catch(() => {});
  const b = state.me?.brand;
  const list = mlSaved().filter((s) => s.id !== id);
  const old = mlSaved().find((s) => s.id === id);
  list.push({ id, loc, loc_name: l ? mlLocName(l) : "", title: d.title, number: d.current.number, version_id: d.current.id,
    files: d.current.files.map((f) => f.id), saved_at: saved.saved_at, user_id: state.me?.id || ML.st?.user_id,
    brand: b ? { name: b.name, colour: b.colour } : old?.brand || null });
  mlSetSaved(list);
  if (old) for (const f of old.files || []) if (!d.current.files.some((x) => x.id === f)) await c.delete(`/offline/manuals/files/${f}`);
}

async function mlUnsave(id) {
  const s = mlSaved().find((x) => x.id === id);
  mlSetSaved(mlSaved().filter((x) => x.id !== id));
  if (!s || !("caches" in window)) return;
  const c = await caches.open(ML_CACHE);
  await c.delete(`/offline/manuals/${id}.json`);
  for (const f of s.files || []) await c.delete(`/offline/manuals/files/${f}`);
}

/** Remove every saved manual (signing out does this too). */
function mlForget() {
  localStorage.removeItem(ML_OFF);
  if ("caches" in window) caches.delete(ML_CACHE).catch(() => {});
}

/** After the library loads: update saved manuals that have a new version; drop ones no longer shown. */
async function mlSync() {
  const mine = mlSaved().filter((s) => s.loc === ML.loc);
  for (const s of mine) {
    const m = ML.lib.manuals.find((x) => x.id === s.id);
    try {
      if (!m || m.status !== "live") await mlUnsave(s.id);
      else if (m.version_id !== s.version_id) await mlSaveOffline(s.id, s.loc);
    } catch (_) {}
  }
}

async function mlOffline(box, id = "") {
  const list = mlSaved();
  const s = id && list.find((x) => x.id === id);
  if (s) {
    const hit = await mlCached(`/offline/manuals/${id}.json`).catch(() => null);
    if (hit) {
      ML.loc = s.loc;
      if (ML.blobs.manual !== id) { ML.blobs.clear(); ML.blobs.manual = id; ML.view = "current"; ML.part = ""; }
      return mlDraw(box, await hit.json(), { offline: true });
    }
  }
  box.innerHTML = `<div class="page-head"><h1>Manuals Library</h1></div>
    <div class="note ec-offline"><b>No internet: these are the manuals saved on this device.</b>
      Search, printing and the other manuals need the internet.
      <button class="btn small ghost" type="button" id="ml-retry">Try again</button></div>
    ${list.length ? `<div class="ml-list">${list.map((x) => `<div class="card ml-item"><span class="ml-icon">📘</span>
        <div class="grow"><a class="ml-title" href="#" data-offm="${esc(x.id)}">${esc(x.title)}</a>
        <div class="small muted">Version ${esc(x.number)}${x.loc_name ? ` · ${esc(x.loc_name)}` : ""} · saved ${esc(when(x.saved_at))}</div></div></div>`).join("")}</div>`
      : `<div class="table-wrap"><div class="empty">No manuals are saved on this device. When you are online, open a manual
        and tap <b>Save for offline</b>.</div></div>`}`;
  box.querySelectorAll("[data-offm]").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); mlOffline(box, a.dataset.offm); }));
  $("#ml-retry", box).addEventListener("click", () => (state.me ? route()
    : start().catch((ex) => ex.offline ? offlineStart("manuals") : signedOut())));
}

OFFLINE.push({ view: "manuals", label: "Manuals", has: () => mlSaved().length > 0,
  brand: () => mlSaved().find((s) => s.brand)?.brand, show: (box) => mlOffline(box) });
