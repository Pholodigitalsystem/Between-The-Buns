/* Inspection (Phase 1 Task Management). Uses the helpers in app.js, ckForm and ckChecked from
   checklist.js, and the picture helpers of branding-orders.js (boImages, boOpenFile, boBlob,
   boWhen, boQ, boLocName, boKeepTabInView).
   Locations: in-house inspections (Pass, Needs attention or Fail, no score), surprise inspection
   results once submitted, corrective actions, rankings as Corporate allows, reports. Staff see
   only the corrective actions given to them.
   Corporate and its inspectors work by brand: surprise inspections, templates, rankings,
   reports and settings. An inspection in progress is kept on the phone, so it can be finished
   without internet and sent later. */
"use strict";

const IN = { st: null, scope: "loc", loc: null, brand: null, home: null, box: null, cur: null,
  list: { kind: "", status: "", template: "", loc: "" }, actShow: "", actLoc: "", rep: { loc: "", tpl: "", months: 12 },
  rank: { tpl: "", period: "", day: "" }, ed: null, timer: null, offline: false };
const IN_ICON = { due: "📅", not_done: "⏰", inhouse: "📋", critical: "🚨", surprise: "🕵️", failing: "🔴",
  overdue: "⏰", ranking: "🏆", assigned: "📌", fixed: "🛠", reopened: "↩️", plan: "📝", correction: "✏️",
  expired: "⌛", planned: "🗓", surprise_due: "🗓", follow_up: "🔁" };
const IN_SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
const IN_Q = "rds_in_q:", IN_SNAP = "rds_in_snap:";

views.inspection = viewInspection;
viewInspection.module = true;

const inFail = (ex) => toast(ex.message, true);
const inBrand = () => IN.scope === "c";
const inScope = () => (inBrand() ? { brand_id: IN.brand } : { location_id: IN.loc });
const inApi = (path, o = {}, opts) => api(`/api/inspection/${path}${path.includes("?") ? "&" : "?"}${boQ({ ...inScope(), ...o })}`, opts);
const inPost = (path, body, o = {}) => inApi(path, o, { method: "POST", body: body || {} });
const inPut = (path, body, o = {}) => inApi(path, o, { method: "PUT", body });
const inHref = (...p) => "#inspection/" + (inBrand() ? ["c", IN.brand] : [IN.loc]).concat(p)
  .filter((x) => x !== undefined && x !== "").map(encodeURIComponent).join("/");
const inN = (v) => (v ? ` <span class="count">${v}</span>` : "");
const inDay = (iso, year = true) => {
  if (!iso) return "";
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric", ...(year ? { year: "numeric" } : {}) });
};
const inLines = (t) => esc(t || "").replace(/\n/g, "<br>");
const inSel = (name, map, val, blank) => `<select name="${name}">${blank !== undefined ? `<option value="">${esc(blank)}</option>` : ""}${Object.entries(map).map(([k, v]) =>
  `<option value="${esc(k)}" ${String(k) === String(val ?? "") ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>`;
const inPct = (v) => (v == null ? "" : `${Math.round(v * 10) / 10}%`);
const inToday = () => IN.home?.today || new Date().toISOString().slice(0, 10);
const inAddDays = (iso, n) => { const [y, m, d] = iso.split("-").map(Number); const x = new Date(y, m - 1, d + n);
  return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`; };

/** A grade band, with an icon and its name (never colour alone). */
function inBand(score, band, color, failed) {
  if (score == null) return "";
  const ic = { green: "✓", yellow: "!", red: "✕" }[color] || "";
  return `<span class="badge in-band in-${esc(color || "grey")}">${ic} ${esc(inPct(score))} · ${esc(band)}${failed ? " (critical point)" : ""}</span>`;
}
function inLevelChip(level, text) {
  if (!level) return `<span class="badge">Not answered</span>`;
  const ic = { ok: "✓", attention: "!", fail: "✕", na: "–" }[level];
  return `<span class="badge in-lv in-lv-${esc(level)}">${ic} ${esc(text || IN.home?.levels?.[level] || level)}</span>`;
}
function inCounts(c, compact = false) {
  c = c || {};
  const parts = [["ok", "pass"], ["attention", "need attention"], ["fail", "fail"], ["na", "not applicable"]];
  if (compact) return parts.filter(([k]) => c[k]).map(([k, w]) => `<span class="in-c in-lv-${k}">${c[k]} ${w}</span>`).join(" ") || '<span class="muted small">—</span>';
  return `<div class="stats">${parts.map(([k, w]) => `<div class="stat static in-stat-${k}"><b>${c[k] || 0}</b><span>${w}</span></div>`).join("")}</div>`;
}
function inResultCell(i) {
  if (i.score != null) return inBand(i.score, i.band, i.band_color, i.failed);
  if (i.status === "submitted") return inCounts(i.counts, true);
  return `<span class="small muted">${i.counts?.answered || 0} of ${i.counts?.total || "?"} answered</span>`;
}
const inKind = (k) => (k === "surprise" ? '<span class="badge in-kind-s">Surprise</span>' : '<span class="badge in-kind-h">In-house</span>');
const inStatus = (i) => `<span class="badge in-st-${esc(i.status)}">${esc(i.status_name)}</span>`;

async function inDownload(path, o = {}) {
  try {
    const res = await inApi(path, o);
    const name = (res.headers.get("content-disposition") || "").match(/filename="([^"]+)"/)?.[1] || "inspection";
    const href = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href, download: name });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(href), 60000);
  } catch (ex) { inFail(ex); }
}
function inPick(accept, capture = false) {
  return new Promise((resolve) => {
    const i = Object.assign(document.createElement("input"), { type: "file", accept });
    if (capture) i.setAttribute("capture", "environment");
    i.addEventListener("change", () => resolve(i.files[0] || null));
    i.click();
  });
}
async function inSendPhoto(path, blob) {
  const res = await fetch(path, { method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": blob.type || "image/jpeg" }, body: blob })
    .catch(() => { throw Object.assign(new Error("No internet connection"), { offline: true }); });
  const j = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(j.detail || "The photo could not be sent"), { status: res.status });
  return j;
}
async function inUpload(kind, file) {
  let blob = file;
  try { blob = boBlob(await shrinkImage(file, 1600, "image/jpeg", 2_000_000)); } catch (_) { /* as it is */ }
  return inSendPhoto(`/api/inspection/files?${boQ({ ...inScope(), kind, device_at: new Date().toISOString() })}`, blob);
}
function inWire(root) {
  boImages(root);
  root.addEventListener("click", (e) => {
    const z = e.target.closest("[data-zoom]");
    if (z && !z.dataset.local) { e.preventDefault(); boOpenFile(z.dataset.zoom); }
  });
}
const inThumb = (ph) => ph.local
  ? `<img class="in-thumb" alt="Photo waiting to be sent" src="${esc(ph.local)}" data-local="1"><span class="small muted">waiting to send</span>`
  : `<img class="in-thumb" alt="Photo ${esc(boWhen(ph.at))}" title="${esc(boWhen(ph.at))}${ph.by ? " · " + esc(ph.by) : ""}" data-bo-src="${esc(ph.url)}" data-zoom="${esc(ph.url)}">`;

/* ---------- Kept on this phone: inspections in progress ---------- */
function inLoad(key) { try { return JSON.parse(localStorage.getItem(key) || "null"); } catch (_) { return null; } }
function inStore(key, v) {
  try { if (v) localStorage.setItem(key, JSON.stringify(v)); else localStorage.removeItem(key); return true; }
  catch (_) { toast("This phone is out of room for offline photos. Connect to the internet to send them.", true); return false; }
}
function inSnap(i) {
  if (!i || i.status !== "draft") return;
  inStore(IN_SNAP + i.id, { insp: i, scope: inScope(), meta: { values: IN.home.values, levels: IN.home.levels, needs: IN.home.needs },
    where: inBrand() ? "c/" + IN.brand : IN.loc, at: new Date().toISOString() });
}
function inForget(id) { inStore(IN_SNAP + id, null); inStore(IN_Q + id, null); }
function inQueue(id) { return inLoad(IN_Q + id) || { scope: inScope(), answers: {}, photos: [] }; }

/** Sends what was saved on the phone: the answers first, then the photos one at a time. */
async function inFlush(id) {
  const q = inLoad(IN_Q + id);
  if (!q) return true;
  const base = `/api/inspection/inspections/${encodeURIComponent(id)}`;
  try {
    const answers = Object.values(q.answers || {});
    if (answers.length) {
      const r = await api(`${base}/answers?${boQ(q.scope)}`, { method: "PUT", body: { answers } });
      q.answers = {};
      inStore(IN_Q + id, q);
      if (IN.cur?.id === id) IN.cur.counts = r.counts;
    }
    while (q.photos?.length) {
      const ph = q.photos[0];
      const saved = await inSendPhoto(`${base}/photos?${boQ({ ...q.scope, point_id: ph.point_id, device_at: ph.device_at })}`, boBlob(ph.data));
      q.photos.shift();
      inStore(IN_Q + id, q.photos.length || Object.keys(q.answers).length ? q : null);
      if (IN.cur?.id === id) {
        const p = inPoints(IN.cur).find((x) => x.id === ph.point_id);
        const at = p?.photos.findIndex((x) => x.local === ph.data);
        if (p && at >= 0) p.photos[at] = saved;
      }
    }
    inStore(IN_Q + id, null);
    return true;
  } catch (ex) {
    if (ex.offline) return false;
    if (ex.status === 409 || ex.status === 404) { inForget(id); toast(ex.message, true); return true; }
    toast(ex.message, true);
    return false;
  }
}
async function inFlushAll() {
  for (const k of Object.keys(localStorage).filter((x) => x.startsWith(IN_Q))) await inFlush(k.slice(IN_Q.length));
  if (IN.cur) inSaved();
}
if (!window.__inOnline) { window.__inOnline = true; window.addEventListener("online", () => inFlushAll()); }

/* ---------- The page ---------- */
async function viewInspection(box, scope = "", a = "", b = "", c = "") {
  IN.box = box;
  IN.cur = null;
  let st;
  try {
    st = IN.st = await api("/api/inspection/status");
  } catch (ex) {
    if (!ex.offline) throw ex;
    return inOfflinePage(box, scope === "c" ? b : a, scope === "c" ? c : b);
  }
  if (st.brands.length && (st.is_admin || st.is_inspector)) {
    IN.scope = "c";
    const want = scope === "c" ? a : "";
    IN.brand = st.brands.some((x) => x.id === want) ? want : (st.brands.some((x) => x.id === IN.brand) ? IN.brand : st.brands[0].id);
    IN.home = await api(`/api/inspection/home?brand_id=${IN.brand}`);
    return inPage(box, scope === "c" ? b : "", scope === "c" ? c : "");
  }
  if (!st.locations.length) {
    box.innerHTML = `<div class="crumbs"><a href="#task-management">Task Management</a> › Inspection</div>
      <div class="page-head"><h1>Inspection</h1></div><div class="table-wrap"><div class="empty">Inspection is not
      turned on at any ${st.is_admin ? "" : "of your "}locations. ${st.is_admin ? "Turn it on in Task Management." : "Ask an admin to turn it on."}</div></div>`;
    return;
  }
  IN.scope = "loc";
  if (scope && st.locations.some((l) => l.id === scope)) IN.loc = scope;
  else if (!st.locations.some((l) => l.id === IN.loc)) IN.loc = st.locations[0].id;
  IN.home = await api(`/api/inspection/home?location_id=${IN.loc}`);
  return inPage(box, a, b);
}

const inSnaps = () => Object.keys(localStorage).filter((k) => k.startsWith(IN_SNAP)).map(inLoad).filter(Boolean);

/** With no internet: the inspections in progress kept on this phone. */
function inOfflinePage(box, page, id) {
  const snaps = inSnaps();
  const open = page === "inspection" && snaps.find((s) => s.insp.id === id);
  if (open) {
    IN.scope = open.scope.brand_id ? "c" : "loc";
    IN.brand = open.scope.brand_id || IN.brand;
    IN.loc = open.scope.location_id || IN.loc;
    IN.home = { ...(IN.home || {}), ...open.meta, today: new Date().toISOString().slice(0, 10) };
    IN.offline = true;
    box.innerHTML = `<div class="crumbs"><a href="#inspection" id="in-off-back">Inspection</a> › ${esc(open.insp.number)}</div><div id="in-body"></div>`;
    $("#in-off-back", box).addEventListener("click", (e) => { if (!state.me) { e.preventDefault(); inOfflinePage(box); } });
    return inDo($("#in-body", box), open.insp, inLoad(IN_Q + id));
  }
  box.innerHTML = `<div class="crumbs">Inspection</div><div class="page-head"><h1>Inspection</h1></div>
    <div class="note warn">No internet connection. Inspections in progress on this phone can still be filled in; they are sent when you are back online.</div>
    ${snaps.length ? `<div class="card"><table class="mk-list"><tbody>${snaps.map((s) => `<tr><td><a href="#inspection/${esc(s.where)}/inspection/${esc(s.insp.id)}" data-snap="${esc(s.insp.id)}"><b>${esc(s.insp.name)}</b></a>
      <div class="small muted">${esc(s.insp.number)} · ${esc(s.insp.location)} · saved ${esc(boWhen(s.at))}</div></td></tr>`).join("")}</tbody></table></div>`
      : `<div class="table-wrap"><div class="empty">No inspection in progress is saved on this phone.</div></div>`}`;
  box.querySelectorAll("[data-snap]").forEach((a) => a.addEventListener("click", (e) => {
    if (state.me) return; // signed in with internet: the address opens it
    e.preventDefault();
    inOfflinePage(box, "inspection", a.dataset.snap);
  }));
}
OFFLINE.push({ view: "inspection", label: "Inspections", has: () => inSnaps().length > 0, brand: () => null,
  show: (box) => {
    const [, x = "", y = "", z = "", w = ""] = location.hash.slice(1).split("/").map(decodeURIComponent);
    return x === "c" ? inOfflinePage(box, z, w) : inOfflinePage(box, y, z);
  } });

async function inPage(box, page, id) {
  IN.offline = false;
  const h = IN.home, can = h.can, cn = h.counts;
  const pages = { "": inHome, home: inHome, inspection: inInspection, action: inAction, alerts: inAlerts };
  const tabs = [["home", "Home"]];
  if (can.inspections) { pages.inspections = inList; tabs.push(["inspections", "Inspections"]); }
  if (can.actions && (can.lead || can.corporate)) { pages.actions = inActions; tabs.push(["actions", "Actions" + inN((cn.overdue || 0) + (cn.to_close || 0))]); }
  if (can.templates) { Object.assign(pages, { templates: inTemplates, template: inTemplate, edit: inEditPage }); tabs.push(["templates", "Templates"]); }
  if (can.ranking || can.rankings) { pages.ranking = can.ranking ? inRankingCorp : inRankingLoc; tabs.push(["ranking", "Ranking"]); }
  if (can.reports) { pages.reports = inReports; tabs.push(["reports", "Reports"]); }
  if (can.settings) { pages.settings = inSettings; tabs.push(["settings", "Settings"]); }
  tabs.push(["alerts", "Alerts" + inN(cn.alerts)]);
  const key = page in pages ? page : "";
  const active = { "": "home", inspection: "inspections", action: "actions", template: "templates", edit: "templates" }[key] ?? key;
  const st = IN.st;
  let picker;
  if (inBrand()) {
    picker = st.brands.length > 1 ? `<select id="in-pick" aria-label="Brand">${st.brands.map((b) =>
      `<option value="c/${esc(b.id)}" ${b.id === IN.brand ? "selected" : ""}>${esc(b.name)}</option>`).join("")}</select>` : `<span class="muted">${esc(h.brand.name)}</span>`;
  } else {
    picker = st.locations.length > 1 ? `<select id="in-pick" aria-label="Location">${st.locations.map((l) =>
      `<option value="${esc(l.id)}" ${l.id === IN.loc ? "selected" : ""}>${esc(boLocName(l))}</option>`).join("")}</select>` : `<span class="muted">${esc(boLocName(h.location))}</span>`;
  }
  box.innerHTML = `<div class="crumbs"><a href="#task-management">Task Management</a> › Inspection</div>
    <div class="page-head"><h1>Inspection</h1>${picker}<span class="badge role-${esc(h.role)}">${esc(h.role_name)}</span></div>
    ${can.settings && !h.email_ready ? `<div class="note warn small">Email is not set up on this server, so alerts are shown in the app only.</div>` : ""}
    <div class="tabs" role="tablist">${tabs.map(([k, v]) => `<a role="tab" href="${inHref(k)}" class="${k === active ? "active" : ""}">${v}</a>`).join("")}</div>
    <div id="in-body"></div>`;
  boKeepTabInView(box);
  $("#in-pick", box)?.addEventListener("change", (e) => { location.hash = "#inspection/" + e.target.value; });
  await pages[key]($("#in-body", box), id);
}

/* ---------- Home ---------- */
function inActionRows(rows, showLoc = false) {
  return `<div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Action</th>${showLoc ? '<th class="in-wide">Location</th>' : ""}<th class="in-wide">Given to</th><th>Due</th><th>Status</th></tr></thead><tbody>
    ${rows.map((a) => `<tr data-open-a="${esc(a.id)}"><td><b>${esc(a.description.slice(0, 120))}</b><div class="small muted">${a.critical ? '<span class="badge in-crit">Critical</span> ' : ""}${esc(a.area)} · ${esc(a.point_text.slice(0, 90))}</div>
      <div class="small in-narrow">${showLoc ? esc(a.location) + " · " : ""}${a.user_name ? esc(a.user_name) : '<span class="bad-text">Not given to anyone</span>'}</div></td>
      ${showLoc ? `<td class="small in-wide">${esc(a.location)}</td>` : ""}<td class="in-wide">${a.user_name ? esc(a.user_name) : '<span class="bad-text small">Not given to anyone</span>'}</td>
      <td class="mk-nowrap ${a.overdue ? "bad-text" : ""}">${a.due_date ? esc(inDay(a.due_date, false)) : "—"}${a.overdue ? "<br><b>Overdue</b>" : ""}</td>
      <td><span class="badge in-a-${esc(a.status)}">${esc(a.status_name)}</span></td></tr>`).join("")}</tbody></table></div>`;
}
function inInspRows(rows, showLoc = false) {
  return `<div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Inspection</th>${showLoc ? '<th class="in-wide">Location</th>' : ""}<th class="in-wide">Date</th><th>Result</th></tr></thead><tbody>
    ${rows.map((i) => {
      const when = i.day ? inDay(i.day) : i.planned_at ? boWhen(i.planned_at) : boWhen(i.started_at);
      return `<tr data-open-i="${esc(i.id)}"><td><b>${esc(i.name)}</b><div class="small muted">${inKind(i.kind)} ${esc(i.number)}${i.started_by_name ? " · " + esc(i.started_by_name) : ""}${i.status !== "submitted" ? " " + inStatus(i) : ""}${i.corrections ? ` · ${i.corrections} correction${i.corrections === 1 ? "" : "s"}` : ""}</div>
      <div class="small in-narrow">${showLoc ? esc(i.location) + " · " : ""}${esc(when)}</div></td>
      ${showLoc ? `<td class="small in-wide">${esc(i.location)}</td>` : ""}<td class="mk-nowrap small in-wide">${esc(when)}</td>
      <td>${inResultCell(i)}</td></tr>`;
    }).join("")}</tbody></table></div>`;
}
function inRowLinks(body) {
  body.addEventListener("click", (e) => {
    const i = e.target.closest("[data-open-i]");
    if (i && !e.target.closest("a,button")) { location.hash = inHref("inspection", i.dataset.openI); return; }
    const a = e.target.closest("[data-open-a]");
    if (a && !e.target.closest("a,button")) location.hash = inHref("action", a.dataset.openA);
  });
}

async function inStart(templateId, extra = {}) {
  try {
    const i = await inPost("inspections", { template_id: templateId, ...extra });
    location.hash = inHref("inspection", i.id);
  } catch (ex) { inFail(ex); }
}

async function inHome(body) {
  const h = IN.home, can = h.can, cn = h.counts;
  if (inBrand()) return inHomeCorp(body);
  const drafts = h.drafts || [];
  const draftOf = (tid) => drafts.find((d) => d.template_id === tid && !d.follow_up_of);
  const monthLine = (m) => !m.monthly ? "" : m.done_id
    ? `<span class="ok-text small">✓ This month's is done (${esc(inDay(m.done_day, false))})</span>`
    : `<span class="${m.late ? "bad-text" : "small muted"} small">${m.late ? "⏰ Late: was due" : "Due by"} ${esc(inDay(m.due, false))}</span>`;
  body.innerHTML = `
    ${(h.plans || []).map((i) => `<div class="note warn">📝 Corporate needs an action plan with a follow-up date for surprise inspection <a href="${inHref("inspection", i.id)}">${esc(i.number)}</a>.</div>`).join("")}
    ${can.lead ? `<div class="stats">
      <a class="stat" href="${inHref("actions")}"><b>${cn.actions || 0}</b><span>open actions</span></a>
      <a class="stat ${cn.overdue ? "bad" : ""}" href="${inHref("actions")}"><b>${cn.overdue || 0}</b><span>overdue</span></a>
      <a class="stat ${cn.to_close ? "warn" : ""}" href="${inHref("actions")}"><b>${cn.to_close || 0}</b><span>fixed, to close</span></a>
      <a class="stat ${cn.unassigned ? "warn" : ""}" href="${inHref("actions")}"><b>${cn.unassigned || 0}</b><span>not given to anyone</span></a></div>` : ""}
    ${h.inspect?.length ? `<h3 class="bo-h">Inspect</h3><div class="in-cards">${h.inspect.map((t) => {
      const d = draftOf(t.id);
      return `<div class="card in-card"><b>${esc(t.name)}</b><div class="small muted">${esc(t.about)} · ${t.points} points</div>
        <div>${monthLine(t.month)}</div>
        <div class="row-actions left">${d ? `<a class="btn primary small" href="${inHref("inspection", d.id)}">Continue (${d.counts?.answered || 0} of ${d.counts?.total || t.points})</a>`
          : `<button class="btn primary small" type="button" data-start="${esc(t.id)}">Start</button>`}
          <a class="btn ghost small" href="${inHref("template", t.id)}">See the points</a></div></div>`;
    }).join("")}</div>` : can.inspections && !can.lead ? `<div class="note small">No in-house inspection is set for your role here. Ask Corporate if you think it should be.</div>` : ""}
    ${drafts.filter((d) => d.follow_up_of).length ? `<h3 class="bo-h">Follow-ups in progress</h3>${inInspRows(drafts.filter((d) => d.follow_up_of))}` : ""}
    ${(h.my_actions || []).length ? `<h3 class="bo-h">Corrective actions for you</h3>${inActionRows(h.my_actions)}` : !can.inspections ? `<div class="table-wrap"><div class="empty">No corrective actions for you. 👍</div></div>` : ""}
    ${h.due?.length ? `<h3 class="bo-h">This month's in-house inspections</h3><div class="card bo-scroll"><table class="mk-list"><tbody>${h.due.map((d) => `<tr>
      <td><b>${esc(d.name)}</b><div class="small muted">${esc(d.who)}</div></td><td>${monthLine(d)}</td>
      <td>${d.done_id ? `<a href="${inHref("inspection", d.done_id)}">Open</a>` : ""}</td></tr>`).join("")}</tbody></table></div>` : ""}
    ${h.last_surprise ? `<h3 class="bo-h">Last surprise inspection</h3><div class="card in-last" data-open-i="${esc(h.last_surprise.id)}">
      <div><b>${esc(h.last_surprise.name)}</b> <span class="small muted">${esc(h.last_surprise.number)} · ${esc(inDay(h.last_surprise.day))}</span></div>
      <div>${h.last_surprise.score != null ? inBand(h.last_surprise.score, h.last_surprise.band, h.last_surprise.band_color, h.last_surprise.failed) : inCounts(h.last_surprise.counts, true)}</div>
      ${inBench(h.last_surprise.benchmark)}</div>` : ""}
    ${h.recent?.length ? `<h3 class="bo-h">${can.lead ? "Latest inspections" : "Your latest inspections"}</h3>${inInspRows(h.recent)}` : ""}`;
  body.querySelectorAll("[data-start]").forEach((b) => b.addEventListener("click", () => inStart(b.dataset.start)));
  inRowLinks(body);
}
function inBench(b) {
  if (!b) return "";
  return `<div class="small muted">Franchise average ${esc(inPct(b.average))} · best ${esc(inPct(b.best))}${b.best_location ? ` (${esc(b.best_location)})` : ""} · ${b.locations} location${b.locations === 1 ? "" : "s"} in the last year</div>`;
}

async function inHomeCorp(body) {
  const h = IN.home, admin = h.role === "admin";
  body.innerHTML = `<div class="bo-bar">
      ${h.surprise_templates.length ? `<button class="btn primary small" type="button" id="in-now">Start a surprise inspection now</button>
      <button class="btn ghost small" type="button" id="in-plan">Plan one for later</button>` : `<span class="small muted">No template is set for surprise inspections yet.${admin ? " Choose one in Templates." : ""}</span>`}
      <span class="grow"></span></div>
    ${h.drafts.length ? `<h3 class="bo-h">Your inspections in progress</h3>${inInspRows(h.drafts, true)}` : ""}
    <h3 class="bo-h">Planned surprise inspections <span class="small muted">(never shown to the location)</span></h3>
    ${h.planned.length ? `<div class="card bo-scroll"><table class="mk-list"><tbody>${h.planned.map((i) => `<tr data-open-i="${esc(i.id)}">
      <td><b>${esc(i.location)}</b><div class="small muted">${esc(i.name)} · ${esc(i.number)}</div></td>
      <td class="small">${esc(boWhen(i.planned_at))}<div class="muted">${esc(i.inspector_name || "Any inspector")}</div></td>
      <td><button class="btn small primary" type="button" data-go="${esc(i.id)}">Start</button></td></tr>`).join("")}</tbody></table></div>`
      : `<div class="table-wrap"><div class="empty">Nothing planned.</div></div>`}
    ${admin && h.in_progress?.length ? `<h3 class="bo-h">In progress at the locations</h3>${inInspRows(h.in_progress, true)}` : ""}
    ${admin ? `<h3 class="bo-h">All locations side by side</h3>${inSide(h.side)}` : ""}
    ${h.recent?.length ? `<h3 class="bo-h">${admin ? "Latest submitted" : "Your latest surprise inspections"}</h3>${inInspRows(h.recent, true)}` : ""}`;
  $("#in-now", body)?.addEventListener("click", () => inPlanForm(true));
  $("#in-plan", body)?.addEventListener("click", () => inPlanForm(false));
  body.querySelectorAll("[data-go]").forEach((b) => b.addEventListener("click", async (e) => {
    e.stopPropagation();
    try { await inPost(`inspections/${b.dataset.go}/start`); location.hash = inHref("inspection", b.dataset.go); } catch (ex) { inFail(ex); }
  }));
  inRowLinks(body);
}

function inSide(rows) {
  if (!rows?.length) return `<div class="table-wrap"><div class="empty">No location has Inspection on.</div></div>`;
  return `<div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Location</th><th>Last surprise inspection</th><th>Last in-house</th><th>This month</th><th>Open actions</th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td><b>${esc(r.name)}</b><div class="small muted">${esc(r.city || "")}</div></td>
      <td>${r.surprise ? `<a href="${inHref("inspection", r.surprise.id)}">${r.surprise.score != null ? inBand(r.surprise.score, r.surprise.band, r.surprise.band_color, r.surprise.failed) : esc(r.surprise.number)}</a><div class="small muted">${esc(inDay(r.surprise.day))}</div>` : '<span class="muted small">None yet</span>'}</td>
      <td>${r.inhouse ? `<a href="${inHref("inspection", r.inhouse.id)}">${esc(inDay(r.inhouse.day, false))}</a><div>${inCounts(r.inhouse.counts, true)}</div>` : '<span class="muted small">None yet</span>'}</td>
      <td class="${r.month_late ? "bad-text" : ""}">${r.month_due ? `${r.month_done} of ${r.month_due} done${r.month_late ? "<br><b>Late</b>" : ""}` : '<span class="muted small">None due</span>'}</td>
      <td>${r.actions}${r.overdue ? ` <span class="bad-text small">(${r.overdue} overdue)</span>` : ""}</td></tr>`).join("")}</tbody></table></div>`;
}

function inPlanForm(now, opts = {}) {
  const h = IN.home;
  const later = new Date(Date.now() + 86400000);
  const local = `${inAddDays(inToday(), 1)}T${String(later.getHours()).padStart(2, "0")}:00`;
  ckForm(now ? "Start a surprise inspection" : "Plan a surprise inspection", `
    <label class="span2">Location <select name="loc" required>${h.locations.map((l) => `<option value="${esc(l.id)}" ${l.id === opts.loc ? "selected" : ""}>${esc(boLocName(l))}</option>`).join("")}</select></label>
    <label class="span2">Template <select name="tpl" required>${h.surprise_templates.map((t) => `<option value="${esc(t.id)}" ${t.id === opts.tpl ? "selected" : ""}>${esc(t.name)} (${t.points} points)</option>`).join("")}</select></label>
    ${now ? `<p class="small muted span2">It starts now, under your name. The location is not told until you submit it.</p>`
      : `<label>Date and time (the location's time) <input type="datetime-local" name="when" required value="${esc(local)}"></label>
      <label>Inspector <select name="who"><option value="">Any inspector</option>${h.inspectors.map((u) => `<option value="${esc(u.id)}">${esc(u.name)}</option>`).join("")}</select></label>
      <p class="small muted span2">The location never sees a planned inspection. The inspector you choose is told.</p>`}`,
  now ? "Start" : "Plan it", async (f) => {
    const body = { template_id: f.tpl.value, location_id: f.loc.value, now };
    if (!now) Object.assign(body, { planned_at: f.when.value, inspector_id: f.who.value });
    const i = await inPost("inspections", body);
    location.hash = inHref("inspection", i.id);
    if (!now) route();
  });
}

/* ---------- Inspections list ---------- */
async function inList(body) {
  const h = IN.home, f = IN.list;
  const tpls = await inApi("templates").catch(() => []);
  const rows = await inApi("inspections", { kind: f.kind, status: f.status, template_id: f.template, loc: f.loc });
  const statuses = { "": "Every status", open: "Planned or in progress", ...h.statuses };
  body.innerHTML = `<div class="bo-bar">
      <select id="in-f-kind" aria-label="Type"><option value="">In-house and surprise</option><option value="inhouse" ${f.kind === "inhouse" ? "selected" : ""}>In-house</option><option value="surprise" ${f.kind === "surprise" ? "selected" : ""}>Surprise</option></select>
      <select id="in-f-status" aria-label="Status">${Object.entries(statuses).map(([k, v]) => `<option value="${esc(k)}" ${k === f.status ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>
      <select id="in-f-tpl" aria-label="Template"><option value="">Every template</option>${tpls.map((t) => `<option value="${esc(t.id)}" ${t.id === f.template ? "selected" : ""}>${esc(t.name)}</option>`).join("")}</select>
      ${inBrand() ? `<select id="in-f-loc" aria-label="Location"><option value="">Every location</option>${h.locations.map((l) => `<option value="${esc(l.id)}" ${l.id === f.loc ? "selected" : ""}>${esc(l.name)}</option>`).join("")}</select>` : ""}
      <span class="grow"></span>
      <button class="btn ghost small" type="button" data-x="xlsx">Excel</button><button class="btn ghost small" type="button" data-x="csv">CSV</button></div>
    ${rows.length ? inInspRows(rows, inBrand()) : `<div class="table-wrap"><div class="empty">No inspections for these filters.</div></div>`}`;
  const set = (k, id) => $(id, body)?.addEventListener("change", (e) => { f[k] = e.target.value; inList(body); });
  set("kind", "#in-f-kind"); set("status", "#in-f-status"); set("template", "#in-f-tpl"); set("loc", "#in-f-loc");
  body.querySelectorAll("[data-x]").forEach((b) => b.addEventListener("click", () =>
    inDownload("inspections/export", { format: b.dataset.x, kind: f.kind, status: f.status, template_id: f.template, loc: f.loc })));
  inRowLinks(body);
}

/* ---------- One inspection ---------- */
const inPoints = (i) => i.areas.flatMap((a) => a.points);

async function inInspection(body, id) {
  if (inLoad(IN_Q + id)) await inFlush(id);
  let i;
  try { i = await inApi(`inspections/${id}`); } catch (ex) {
    const snap = ex.offline && inLoad(IN_SNAP + id);
    if (!snap) throw ex;
    IN.offline = true;
    return inDo(body, snap.insp, inLoad(IN_Q + id));
  }
  if (i.status === "draft" && i.can.answer) return inDo(body, i, null);
  inForget(i.id);
  if (i.status === "planned") return inPlanned(body, i);
  return inResult(body, i);
}

function inPlanned(body, i) {
  body.innerHTML = `<div class="card in-head"><h2>${esc(i.name)}</h2>
    <p>${inKind(i.kind)} ${inStatus(i)} <b>${esc(i.location)}</b> · ${esc(i.number)}</p>
    <p>Planned for <b>${esc(boWhen(i.planned_at))}</b> · ${esc(i.inspector_name || "any inspector")} · planned by ${esc(i.planned_by_name)}</p>
    <p class="small muted">The location cannot see this inspection until it is submitted.</p>
    <div class="row-actions left">${i.can.start ? `<button class="btn primary" type="button" id="in-go">Start now</button>` : ""}
      ${i.can.cancel ? `<button class="btn danger-ghost" type="button" id="in-cancel">Cancel it</button>` : ""}</div></div>`;
  $("#in-go", body)?.addEventListener("click", async () => {
    try { await inPost(`inspections/${i.id}/start`); route(); } catch (ex) { inFail(ex); }
  });
  $("#in-cancel", body)?.addEventListener("click", async () => {
    if (!confirm("Cancel this planned inspection?")) return;
    try { await inPost(`inspections/${i.id}/cancel`); location.hash = inHref(); } catch (ex) { inFail(ex); }
  });
}

/* ----- Doing it: point by point, saved as it goes (also with no internet) ----- */
function inLevel(p, v) {
  if (!v) return "";
  if (v === "na") return "na";
  if (p.answer === "pnf") return { pass: "ok", attention: "attention", fail: "fail" }[v] || "";
  if (p.answer === "ypn") return { yes: "ok", partial: "attention", no: "fail" }[v] || "";
  if (p.answer === "rating") { const r = Number(v); return r >= 4 ? "ok" : r === 3 ? "attention" : "fail"; }
  const n = Number(v);
  if (Number.isNaN(n)) return "";
  return (p.min != null && n < p.min) || (p.max != null && n > p.max) ? "fail" : "ok";
}
function inValueText(p, v) {
  if (!v) return "";
  if (v === "na") return "Not applicable";
  if (p.answer === "number") return `${v} ${p.unit || ""}`.trim();
  if (p.answer === "rating") return `${v} of 5`;
  return IN.home.values?.[p.answer]?.[v] || v;
}
function inMissing(p, photoOnFail) {
  if (!p.value) return ["an answer"];
  const need = [];
  if (p.value !== "na") {
    if ((p.photo === "required" || (photoOnFail && p.level === "fail")) && !p.photos.length) need.push("a photo");
    if (p.comment === "required" && !(p.note || "").trim()) need.push("a comment");
  }
  return need;
}
function inRecount(i) {
  const c = { ok: 0, attention: 0, fail: 0, na: 0, total: 0, answered: 0 };
  for (const p of inPoints(i)) { c.total++; if (p.value) { c.answered++; c[p.level]++; } }
  i.counts = { ...i.counts, ...c };
  return c;
}

function inAnswerButtons(p) {
  const opts = p.answer === "number" ? null : Object.entries(IN.home.values[p.answer] || {});
  const cls = (v) => `in-b in-b-${inLevel(p, v)}${p.value === v ? " sel" : ""}`;
  const na = `<button type="button" class="in-b in-b-na${p.value === "na" ? " sel" : ""}" data-v="na" aria-pressed="${p.value === "na"}">N/A</button>`;
  if (!opts) {
    const range = p.min != null || p.max != null ? `${p.min ?? "…"} to ${p.max ?? "…"} ${p.unit || ""}` : "";
    return `<div class="in-ans"><input type="number" step="any" inputmode="decimal" class="in-num" value="${p.value && p.value !== "na" ? esc(p.value) : ""}" aria-label="The number">
      <span class="small muted">${esc(p.unit || "")}${range ? ` (passes: ${esc(range)})` : ""}</span>${na}</div>`;
  }
  return `<div class="in-ans" role="group" aria-label="Answer">${opts.map(([v, name]) => `<button type="button" class="${cls(v)}" data-v="${esc(v)}" aria-pressed="${p.value === v}">${{ ok: "✓ ", attention: "! ", fail: "✕ " }[inLevel(p, v)] || ""}${esc(name)}</button>`).join("")}${na}</div>`;
}

function inPointCard(p, n, photoOnFail, offline) {
  const miss = p.value ? inMissing(p, photoOnFail) : [];
  const showCom = p.comment === "required" || (p.note || "") !== "" || p._com;
  const flags = [p.photo === "required" ? "📷 Photo required" : "", p.comment === "required" ? "💬 Comment required" : "",
    photoOnFail && p.photo !== "required" ? "📷 Photo needed for a Fail" : "", IN.cur.scored && p.points != null ? `${p.points} pt${p.points === 1 ? "" : "s"}${p.weight && p.weight !== 1 ? ` × ${p.weight}` : ""}` : ""].filter(Boolean);
  return `<div class="card in-pt in-pt-${esc(p.level || "none")}" data-pid="${esc(p.id)}" id="in-pt-${esc(p.id)}">
    <div class="in-pt-head"><span class="in-pt-n">${n}</span><div><b>${p.critical ? '<span class="badge in-crit">Critical</span> ' : ""}${esc(p.text)}</b>
      ${flags.length ? `<div class="small muted">${flags.map(esc).join(" · ")}</div>` : ""}</div></div>
    ${p.good || p.good_photo_url || p.manual ? `<details class="in-good"><summary>What good looks like</summary>${p.good ? `<div>${inLines(p.good)}</div>` : ""}
      ${p.good_photo_url && !offline ? `<img class="in-thumb big" alt="Example" data-bo-src="${esc(p.good_photo_url)}" data-zoom="${esc(p.good_photo_url)}">` : ""}
      ${p.manual?.link && !offline ? `<div><a href="${esc(p.manual.link)}">📘 ${esc(p.manual.title)}</a></div>` : ""}</details>` : ""}
    ${inAnswerButtons(p)}
    <div class="in-tools">${p.photos.map(inThumb).join("")}
      <button type="button" class="btn small ghost" data-photo>📷 Photo</button>
      ${showCom ? "" : `<button type="button" class="btn small ghost" data-com>💬 Comment</button>`}
      ${offline ? "" : `<button type="button" class="btn small ghost" data-hist>Earlier photos</button>`}</div>
    ${showCom ? `<textarea class="in-com" rows="2" maxlength="2000" placeholder="Comment${p.comment === "required" ? " (required)" : ""}">${esc(p.note || "")}</textarea>` : ""}
    ${miss.length ? `<div class="small bad-text">Still needs ${esc(miss.join(" and "))}</div>` : ""}</div>`;
}

function inSaved(state) {
  const el = $("#in-saved");
  if (!el || !IN.cur) return;
  const q = inLoad(IN_Q + IN.cur.id);
  const waiting = q && (Object.keys(q.answers || {}).length || q.photos?.length);
  el.textContent = state === "saving" ? "Saving…" : waiting ? `Saved on this phone${q.photos?.length ? ` (${q.photos.length} photo${q.photos.length === 1 ? "" : "s"} to send)` : ""}: it is sent when you are online`
    : "All saved";
  el.className = "small " + (waiting ? "bad-text" : "muted");
  const c = inRecount(IN.cur);
  $("#in-progress-n").textContent = `${c.answered} of ${c.total} answered`;
  $("#in-progress-bar").style.width = `${c.total ? (c.answered / c.total) * 100 : 0}%`;
  $("#in-tally").innerHTML = inCounts(c, true);
}

function inSchedule() {
  clearTimeout(IN.timer);
  inSaved("saving");
  IN.timer = setTimeout(async () => { await inFlush(IN.cur.id); inSaved(); }, 700);
}

function inDo(body, i, queue) {
  IN.cur = i;
  const offline = IN.offline;
  for (const p of inPoints(i)) {
    p.photos = p.photos || [];
    const qa = queue?.answers?.[p.id];
    if (qa) { p.value = qa.value; p.level = inLevel(p, qa.value); if (qa.comment != null) p.note = qa.comment; }
    for (const ph of queue?.photos || []) if (ph.point_id === p.id && !p.photos.some((x) => x.local === ph.data)) p.photos.push({ local: ph.data });
  }
  inSnap(i);
  const pof = !!i.rules?.photo_on_fail;
  let n = 0;
  body.innerHTML = `<div class="card in-head">
      <h2>${esc(i.name)}</h2>
      <p>${inKind(i.kind)} <b>${esc(i.location)}</b> · ${esc(i.number)} · version ${i.version}${i.follow_up_of_number ? ` · follow-up of ${esc(i.follow_up_of_number)}` : ""}</p>
      <p class="small muted">Started by ${esc(i.started_by_name)} ${esc(boWhen(i.started_at))}. Finish by <b>${esc(boWhen(i.expires_at))}</b>.
        ${i.kind === "inhouse" ? "In-house inspections have no score." : "The location is not told until you submit."}</p>
      ${offline ? `<div class="note warn small">No internet: your answers and photos are kept on this phone and sent when you are back online.</div>` : ""}
    </div>
    <div id="in-points">${i.areas.map((a) => `<h3 class="bo-h">${esc(a.name)}</h3>${a.points.map((p) => inPointCard(p, ++n, pof, offline)).join("")}`).join("")}</div>
    <div class="in-sticky"><div class="in-progress"><i id="in-progress-bar"></i></div>
      <div class="in-sticky-row"><b id="in-progress-n"></b><span id="in-tally" class="in-wide"></span><span class="grow"></span>
        <button class="btn small ghost" type="button" id="in-next">Next to answer</button></div>
      <div id="in-saved" class="small muted"></div></div>
    <div class="card in-submit"><h3>Finish</h3>
      <label>Overall notes <textarea id="in-notes" rows="3" maxlength="5000" placeholder="Anything to add about the whole inspection">${esc(i._notes ?? i.notes ?? "")}</textarea></label>
      <label>Type your full name to confirm <input id="in-name" autocomplete="name" maxlength="200" placeholder="${esc(i.user_name || "")}" value="${esc(i._name || "")}"></label>
      <p class="small muted">Your name, the date and the time are recorded. Once submitted, it cannot be changed: a manager or Corporate can only add a correction note.</p>
      <p class="error" id="in-err" hidden></p>
      <div class="row-actions left"><button class="btn primary" type="button" id="in-submit">Submit</button>
        ${i.can?.cancel && !offline ? `<button class="btn danger-ghost" type="button" id="in-cancel">Cancel this inspection</button>` : ""}
        ${offline ? "" : `<button class="btn ghost" type="button" id="in-pdf">PDF so far</button>`}</div></div>`;
  inWire(body);
  inSaved();
  const pts = $("#in-points", body);
  const card = (el) => el.closest("[data-pid]");
  const point = (el) => inPoints(i).find((p) => p.id === card(el).dataset.pid);
  const redraw = (p) => {
    const el = $(`#in-pt-${CSS.escape(p.id)}`, body);
    const num = inPoints(i).indexOf(p) + 1;
    el.outerHTML = inPointCard(p, num, pof, IN.offline);
    boImages($(`#in-pt-${CSS.escape(p.id)}`, body));
  };
  const keep = (p, extra = {}) => {
    const q = inQueue(i.id);
    q.answers[p.id] = { point_id: p.id, value: p.value || "", comment: p.note ?? "", device_at: new Date().toISOString(), ...extra };
    inStore(IN_Q + i.id, q);
    inSnap(i);
    inSchedule();
  };
  pts.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-v]");
    if (b) {
      const p = point(b);
      p.value = p.value === b.dataset.v ? "" : b.dataset.v;
      p.level = inLevel(p, p.value);
      if ((p.level === "fail" || p.level === "attention") && p.comment !== "none") p._com = true;
      redraw(p);
      keep(p);
      return;
    }
    if (e.target.closest("[data-com]")) {
      const p = point(e.target);
      p._com = true;
      redraw(p);
      $(`#in-pt-${CSS.escape(p.id)} .in-com`, body)?.focus();
      return;
    }
    if (e.target.closest("[data-hist]")) { inHistory(i, point(e.target)); return; }
    if (e.target.closest("[data-photo]")) {
      const p = point(e.target);
      const file = await inPick("image/*", true);
      if (!file) return;
      if (p.photos.length >= 6) { toast("At most 6 photos on a point", true); return; }
      let data;
      try { data = await shrinkImage(file, 1600, "image/jpeg", 1_400_000); } catch (_) { toast("That photo could not be read. Take it again.", true); return; }
      const q = inQueue(i.id);
      q.photos.push({ point_id: p.id, data, device_at: new Date().toISOString() });
      if (!inStore(IN_Q + i.id, q)) return;
      p.photos.push({ local: data });
      redraw(p);
      inSnap(i);
      inSaved("saving");
      await inFlush(i.id);
      redraw(p);
      inSnap(i);
      inSaved();
    }
  });
  pts.addEventListener("change", (e) => {
    if (e.target.matches(".in-num")) {
      const p = point(e.target);
      p.value = e.target.value.trim();
      p.level = inLevel(p, p.value);
      redraw(p);
      keep(p);
    }
  });
  pts.addEventListener("input", (e) => {
    if (e.target.matches(".in-com")) {
      const p = point(e.target);
      p.note = e.target.value;
      keep(p);
    }
  });
  pts.addEventListener("focusout", (e) => {
    if (e.target.matches(".in-com")) {
      const p = point(e.target);
      const before = card(e.target).querySelector(".bad-text")?.textContent;
      const after = inMissing(p, pof).length && p.value ? "x" : undefined;
      if (!!before !== !!after) redraw(p);
    }
  });
  $("#in-notes", body).addEventListener("input", (e) => { i._notes = e.target.value; inSnap(i); });
  $("#in-name", body).addEventListener("input", (e) => { i._name = e.target.value; inSnap(i); });
  $("#in-next", body).addEventListener("click", () => {
    const p = inPoints(i).find((x) => !x.value || inMissing(x, pof).length);
    if (!p) { $("#in-notes", body).scrollIntoView({ behavior: "smooth", block: "center" }); return; }
    $(`#in-pt-${CSS.escape(p.id)}`, body).scrollIntoView({ behavior: "smooth", block: "center" });
  });
  $("#in-pdf", body)?.addEventListener("click", () => inDownload(`inspections/${i.id}/pdf`));
  $("#in-cancel", body)?.addEventListener("click", async () => {
    if (!confirm("Cancel this inspection? It is kept as cancelled, with its photos.")) return;
    try { await inPost(`inspections/${i.id}/cancel`); inForget(i.id); location.hash = inHref(); } catch (ex) { inFail(ex); }
  });
  $("#in-submit", body).addEventListener("click", async () => {
    const err = $("#in-err", body);
    err.hidden = true;
    const left = inPoints(i).filter((p) => inMissing(p, pof).length);
    if (left.length) {
      err.textContent = `${left.length === 1 ? "1 point still needs" : `${left.length} points still need`} something. Tap "Next to answer".`;
      err.hidden = false;
      return;
    }
    const name = $("#in-name", body).value.trim();
    if (!name) { err.textContent = "Type your full name to confirm."; err.hidden = false; return; }
    const btn = $("#in-submit", body);
    btn.disabled = true;
    try {
      if (!(await inFlush(i.id))) throw Object.assign(new Error("Submitting needs the internet. Everything is saved on this phone: submit when you are back online."), { offline: true });
      await api(`/api/inspection/inspections/${i.id}/submit?${boQ(inLoad(IN_SNAP + i.id)?.scope || inScope())}`, { method: "POST", body: { notes: $("#in-notes", body).value, confirm_name: name } });
      inForget(i.id);
      toast("Inspection submitted");
      IN.offline = false;
      if (state.me) route(); else location.reload();
    } catch (ex) {
      err.textContent = ex.offline ? "Submitting needs the internet. Everything is saved on this phone: submit when you are back online." : ex.message;
      err.hidden = false;
    } finally { btn.disabled = false; }
  });
}

async function inHistory(i, p) {
  try {
    const rows = await inApi(`inspections/${i.id}/history`, { point_id: p.id });
    const d = modal("This point over time", `<p><b>${esc(p.text)}</b></p>
      ${rows.length ? `<div class="in-hist">${rows.map((r) => `<div class="card in-hist-row"><div class="small"><b>${esc(r.day ? inDay(r.day) : boWhen(r.started_at))}</b> · ${esc(r.number)} ${r.kind === "surprise" ? "· surprise" : ""}${r.inspection_id === i.id ? " · this inspection" : ""}</div>
        <div>${r.level ? inLevelChip(r.level, r.value_text) : '<span class="small muted">Not answered</span>'}</div>${r.comment ? `<div class="small">${esc(r.comment)}</div>` : ""}
        <div>${r.photos.map(inThumb).join("") || '<span class="small muted">No photo</span>'}</div></div>`).join("")}</div>`
        : '<p class="muted">No earlier answers for this point at this location.</p>'}`, { wide: true });
    inWire(d);
  } catch (ex) { inFail(ex); }
}

/* ----- The result ----- */
function inResult(body, i) {
  const can = i.can, h = IN.home;
  const scored = i.score != null;
  const showWork = IN.onlyWork && (i.counts.fail || i.counts.attention);
  body.innerHTML = `<div class="card in-head">
      <h2>${esc(i.name)}</h2>
      <p>${inKind(i.kind)} ${inStatus(i)} <b>${esc(i.location)}</b> · ${esc(i.number)} · version ${i.version}${i.follow_up_of ? ` · follow-up of <a href="${inHref("inspection", i.follow_up_of)}">${esc(i.follow_up_of_number)}</a>` : ""}</p>
      <p class="small muted">By ${esc(i.started_by_name)} · started ${esc(boWhen(i.started_at))}${i.submitted_at ? ` · submitted ${esc(boWhen(i.submitted_at))} · confirmed as “${esc(i.confirm_name)}”` : ""}</p>
      ${scored ? `<div class="in-score"><div class="in-big">${inBand(i.score, i.band, i.band_color, i.failed)}</div>
        ${i.raw_score != null && i.raw_score !== i.score ? `<div class="small muted">Before the critical point rule: ${esc(inPct(i.raw_score))}</div>` : ""}
        ${i.failed ? `<div class="small bad-text">A critical point failed, so the whole inspection is marked failed.</div>` : ""}
        ${inBench(i.benchmark)}
        <div class="in-areas">${i.areas.map((a) => a.score == null ? "" : `<div class="in-area"><span>${esc(a.name)}${i.scored && a.weight !== 1 ? ` <span class="small muted">× ${a.weight}</span>` : ""}</span>
          <div class="in-meter" role="img" aria-label="${esc(a.name)} ${esc(inPct(a.score))}"><i style="width:${Math.max(0, Math.min(100, a.score))}%"></i></div><b>${esc(inPct(a.score))}</b></div>`).join("")}</div></div>`
        : i.status === "submitted" ? `${inCounts(i.counts)}${i.kind === "inhouse" ? '<p class="small muted">In-house inspections have no score, percent or ranking.</p>' : ""}` : ""}
      ${i.summary ? `<div class="note small"><b>Summary:</b> ${esc(i.summary)}</div>` : ""}
      ${i.notes ? `<p><b>Overall notes:</b> ${inLines(i.notes)}</p>` : ""}
      <div class="row-actions left">
        ${can.pdf ? `<button class="btn ghost small" type="button" id="in-pdf">PDF with photos</button>` : ""}
        ${can.follow_up ? `<button class="btn ghost small" type="button" id="in-follow">Follow-up on the failed points</button>` : ""}
        ${can.correct ? `<button class="btn ghost small" type="button" id="in-correct">Add a correction</button>` : ""}
        ${can.require_plan ? `<button class="btn ghost small" type="button" id="in-reqplan">${i.plan_required ? "Action plan not needed" : "Require an action plan"}</button>` : ""}
        ${can.cancel ? `<button class="btn danger-ghost small" type="button" id="in-cancel">Cancel it</button>` : ""}</div></div>
    ${i.plan_required ? `<div class="card in-plan"><h3>Action plan ${i.plan ? "" : '<span class="badge in-red">Needed</span>'}</h3>
      ${i.plan ? `<p>${inLines(i.plan.text)}</p><p class="small muted">Follow-up date <b>${esc(inDay(i.plan.follow_up))}</b> · ${esc(i.plan.by)}, ${esc(boWhen(i.plan.at))}</p>` : '<p class="small muted">Corporate needs an action plan with a follow-up date.</p>'}
      ${can.write_plan ? `<button class="btn ${i.plan ? "ghost" : "primary"} small" type="button" id="in-plan">${i.plan ? "Change the plan" : "Write the action plan"}</button>` : ""}</div>` : ""}
    ${i.corrections.length ? `<div class="card in-cor"><h3>Corrections</h3><ol class="bo-time">${i.corrections.map((c) => `<li><b>${esc(c.reason)}</b>
      <span class="small muted">${esc(boWhen(c.at))} · ${esc(c.by)} (${esc(c.role)})</span>
      ${c.point ? `<div class="small">${esc(c.point)}: ${esc(c.old || "—")} → <b>${esc(c.new)}</b>${c.score ? ` · score ${esc(c.score)}` : ""}</div>` : ""}${c.note ? `<div class="small">${esc(c.note)}</div>` : ""}</li>`).join("")}</ol></div>` : ""}
    ${i.follow_ups?.length ? `<p class="small">Follow-ups: ${i.follow_ups.map((f) => `<a href="${inHref("inspection", f.id)}">${esc(f.number)}</a> (${esc(h.statuses[f.status] || f.status)})`).join(", ")}</p>` : ""}
    ${i.counts.fail || i.counts.attention ? `<label class="check"><input type="checkbox" id="in-only" ${showWork ? "checked" : ""}> Only the points that failed or need attention</label>` : ""}
    ${i.areas.map((a) => {
      const pts = a.points.filter((p) => !showWork || p.level === "fail" || p.level === "attention");
      return pts.length ? `<h3 class="bo-h">${esc(a.name)}${a.score != null ? ` <span class="small muted">${esc(inPct(a.score))}</span>` : ""}</h3>
      <div class="card">${pts.map((p) => `<div class="in-row in-pt-${esc(p.level || "none")}" data-pid="${esc(p.id)}">
        <div class="in-row-main"><div>${p.critical ? '<span class="badge in-crit">Critical</span> ' : ""}<b>${esc(p.text)}</b></div>
          <div>${inLevelChip(p.level, p.value_text)} <span class="small muted">${p.answered_at ? esc(boWhen(p.answered_at)) : ""}${p.device_at && p.answered_at && Math.abs(new Date(p.device_at) - new Date(p.answered_at)) > 180000 ? ` (on the phone ${esc(boWhen(p.device_at))})` : ""}</span></div>
          ${p.note ? `<div class="small">💬 ${esc(p.note)}</div>` : ""}
          ${p.manual?.link && (p.level === "fail" || p.level === "attention") ? `<div class="small"><a href="${esc(p.manual.link)}">📘 The standard: ${esc(p.manual.title)}</a></div>` : ""}
          ${p.photos.length ? `<div class="in-tools">${p.photos.map(inThumb).join("")}</div>` : ""}</div>
        <div class="in-row-side">${p.action ? `<a class="small" href="${inHref("action", p.action.id)}">Action: ${esc(p.action.status_name)}${p.action.user_name ? " · " + esc(p.action.user_name) : ""}</a>`
          : can.actions && (p.level === "fail" || p.level === "attention") ? `<button class="btn small" type="button" data-act="${esc(p.id)}">+ Action</button>` : ""}
          ${p.photos.length || p.level === "fail" || p.level === "attention" ? `<button class="btn small ghost" type="button" data-hist="${esc(p.id)}">Over time</button>` : ""}</div></div>`).join("")}</div>` : "";
    }).join("")}`;
  inWire(body);
  $("#in-only", body)?.addEventListener("change", (e) => { IN.onlyWork = e.target.checked; inResult(body, i); });
  $("#in-pdf", body)?.addEventListener("click", () => inDownload(`inspections/${i.id}/pdf`));
  $("#in-follow", body)?.addEventListener("click", async () => {
    try { const f = await inPost("inspections", { follow_up_of: i.id, now: true }); location.hash = inHref("inspection", f.id); } catch (ex) { inFail(ex); }
  });
  $("#in-cancel", body)?.addEventListener("click", async () => {
    if (!confirm("Cancel this inspection?")) return;
    try { await inPost(`inspections/${i.id}/cancel`); route(); } catch (ex) { inFail(ex); }
  });
  $("#in-reqplan", body)?.addEventListener("click", async () => {
    try { inResult(body, await inPost(`inspections/${i.id}/require-plan`, { on: !i.plan_required })); } catch (ex) { inFail(ex); }
  });
  $("#in-plan", body)?.addEventListener("click", () => ckForm("Action plan", `
    <label class="span2">What will be done, by whom <textarea name="text" rows="6" required maxlength="5000">${esc(i.plan?.text || "")}</textarea></label>
    <label>Follow-up date <input type="date" name="follow_up" required min="${esc(inToday())}" value="${esc(i.plan?.follow_up || inAddDays(inToday(), 14))}"></label>`,
  "Send to Corporate", async (f) => { inResult(body, await inPut(`inspections/${i.id}/plan`, { text: f.text.value, follow_up: f.follow_up.value })); }));
  $("#in-correct", body)?.addEventListener("click", () => inCorrection(body, i));
  body.querySelectorAll("[data-act]").forEach((b) => b.addEventListener("click", () => inActionForm(null, i, inPoints(i).find((p) => p.id === b.dataset.act), () => inInspection(body, i.id))));
  body.querySelectorAll("[data-hist]").forEach((b) => b.addEventListener("click", () => inHistory(i, inPoints(i).find((p) => p.id === b.dataset.hist))));
}

function inCorrection(body, i) {
  const pts = inPoints(i);
  const d = ckForm("Add a correction", `
    <label class="span2">Reason (required) <input name="reason" required minlength="3" maxlength="1000"></label>
    <label class="span2">Note <textarea name="note" rows="2" maxlength="2000"></textarea></label>
    <label>Correct a point's answer (optional) <select name="pid"><option value="">No, a note only</option>${pts.map((p, n) => `<option value="${esc(p.id)}">${n + 1}. ${esc(p.text.slice(0, 70))} (${esc(p.value_text || "—")})</option>`).join("")}</select></label>
    <label id="in-cv" hidden>Corrected answer <select name="value"></select></label>
    <p class="small muted span2">The inspection itself is not changed: the correction is added to it with your name, the reason and the old answer.</p>`,
  "Add", async (f) => {
    const out = { reason: f.reason.value, note: f.note.value, point_id: f.pid.value, value: f.pid.value ? f.value.value : "" };
    inResult(body, await inPost(`inspections/${i.id}/corrections`, out));
  });
  const pid = $("[name=pid]", d), wrap = $("#in-cv", d), sel = $("[name=value]", d);
  pid.addEventListener("change", () => {
    const p = pts.find((x) => x.id === pid.value);
    wrap.hidden = !p;
    if (!p) return;
    if (p.answer === "number") { wrap.innerHTML = `Corrected number <input name="value" type="number" step="any">`; return; }
    wrap.innerHTML = `Corrected answer <select name="value">${[...Object.entries(IN.home.values[p.answer] || {}), ["na", "Not applicable"]].map(([k, v]) => `<option value="${esc(k)}" ${k === p.value ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>`;
  });
  void sel;
}

/* ---------- Corrective actions ---------- */
function inActionForm(a, insp, point, done) {
  const people = (a ? a.people : insp.people) || [];
  const v = a || { description: [point.text, point.note].filter(Boolean).join(": ").slice(0, 2000), user_id: "", priority: point.critical ? "high" : "normal",
    due_date: inAddDays(inToday(), IN.home.action_days || 7) };
  ckForm(a ? "Change the action" : "New corrective action", `
    ${point ? `<p class="span2 small muted">${esc(point.text)} — ${inLevelChip(point.level, point.value_text)}</p>` : ""}
    <label class="span2">What to do <textarea name="description" rows="3" required maxlength="2000">${esc(v.description)}</textarea></label>
    <label>Given to <select name="user_id"><option value="">Not yet</option>${people.map((u) => `<option value="${esc(u.id)}" ${u.id === v.user_id ? "selected" : ""}>${esc(u.name)} (${esc(IN.home.roles[u.role] || u.role)})</option>`).join("")}</select></label>
    <label>Due date <input type="date" name="due_date" value="${esc(v.due_date || "")}"></label>
    <label>Priority ${inSel("priority", IN.home.priorities, v.priority)}</label>
    <p class="small muted span2">The person is told. They add a comment and an after photo when it is fixed; then a manager closes it.</p>`,
  a ? "Save" : "Make the action", async (f) => {
    const out = { description: f.description.value, user_id: f.user_id.value, due_date: f.due_date.value || null, priority: f.priority.value };
    if (a) await inPut(`actions/${a.id}`, out);
    else await inPost("actions", { ...out, inspection_id: insp.id, point_id: point.id });
    toast(a ? "Saved" : "Action made");
    done();
  });
}

async function inActions(body) {
  const h = IN.home;
  const rows = await inApi("actions", { status: IN.actShow, loc: IN.actLoc });
  const shows = { "": "Open and fixed", fixed: "Fixed, to close", closed: "Closed", all: "All" };
  body.innerHTML = `<div class="bo-bar">
      <select id="in-a-show" aria-label="Show">${Object.entries(shows).map(([k, v]) => `<option value="${k}" ${k === IN.actShow ? "selected" : ""}>${v}</option>`).join("")}</select>
      ${inBrand() ? `<select id="in-a-loc" aria-label="Location"><option value="">Every location</option>${h.locations.map((l) => `<option value="${esc(l.id)}" ${l.id === IN.actLoc ? "selected" : ""}>${esc(l.name)}</option>`).join("")}</select>` : ""}
      <span class="grow"></span><button class="btn ghost small" type="button" data-x="xlsx">Excel</button><button class="btn ghost small" type="button" data-x="csv">CSV</button></div>
    <p class="small muted">Actions are made from the points marked Needs attention or Fail on an inspection's page. Surprise inspections make one for every failed point.</p>
    ${rows.length ? inActionRows(rows, inBrand()) : `<div class="table-wrap"><div class="empty">No actions here.</div></div>`}`;
  $("#in-a-show", body).addEventListener("change", (e) => { IN.actShow = e.target.value; inActions(body); });
  $("#in-a-loc", body)?.addEventListener("change", (e) => { IN.actLoc = e.target.value; inActions(body); });
  body.querySelectorAll("[data-x]").forEach((b) => b.addEventListener("click", () => inDownload("actions/export", { format: b.dataset.x, status: IN.actShow || "all", loc: IN.actLoc })));
  inRowLinks(body);
}

async function inAction(body, id) {
  const a = await inApi(`actions/${id}`);
  const can = a.can;
  body.innerHTML = `<div class="card in-head">
      <h2>${esc(a.description.slice(0, 160))}</h2>
      <p><span class="badge in-a-${esc(a.status)}">${esc(a.status_name)}</span> ${a.critical ? '<span class="badge in-crit">Critical</span>' : ""}
        <span class="badge">${esc(IN.home.priorities[a.priority])} priority</span> ${inBrand() ? `<b>${esc(a.location)}</b>` : ""}</p>
      <p>${a.user_name ? `Given to <b>${esc(a.user_name)}</b>` : '<span class="bad-text">Not given to anyone yet</span>'} · ${a.due_date ? `due <b class="${a.overdue ? "bad-text" : ""}">${esc(inDay(a.due_date))}</b>${a.overdue ? " (overdue)" : ""}` : "no due date"}</p>
      <p class="small muted">${esc(a.area)} · ${esc(a.point_text)}${a.inspection ? ` · ${a.inspection.visible ? `<a href="${inHref("inspection", a.inspection.id)}">${esc(a.inspection.number)}</a>` : esc(a.inspection.number)}` : ""}</p>
      ${a.finding ? `<div class="note small"><b>What was found:</b> ${esc(a.finding.value_text)}${a.finding.comment ? ` — ${esc(a.finding.comment)}` : ""}
        ${a.finding.photos.length ? `<div class="in-tools">${a.finding.photos.map(inThumb).join("")}</div>` : ""}</div>` : ""}
      ${a.fix_comment ? `<div class="note small"><b>Fixed:</b> ${esc(a.fix_comment)} <span class="muted">— ${esc(a.fixed_by_name)}, ${esc(boWhen(a.fixed_at))}</span>
        ${a.fix_photos.length ? `<div class="in-tools">${a.fix_photos.map(inThumb).join("")}</div>` : ""}</div>` : ""}
      ${a.repair_id ? `<p class="small">🔧 On the Repair List (Checklist module).</p>` : ""}
      ${a.checklist ? `<p class="small">✅ Added to the checklist ${esc(a.checklist.name)}: publish the checklist in the Checklist module.</p>` : ""}
      <div class="row-actions left">
        ${can.fix ? `<button class="btn primary small" type="button" id="in-fix">It is fixed</button>` : ""}
        ${can.close ? `<button class="btn ${a.status === "fixed" ? "primary" : "ghost"} small" type="button" id="in-close">Close it</button>` : ""}
        ${can.reopen ? `<button class="btn ghost small" type="button" id="in-reopen">Reopen</button>` : ""}
        ${can.edit ? `<button class="btn ghost small" type="button" id="in-edit">Change or give to someone</button>` : ""}
        ${can.repair ? `<button class="btn ghost small" type="button" id="in-repair">Send to the Repair List</button>` : ""}
        ${can.checklist ? `<button class="btn ghost small" type="button" id="in-ck">Add to a checklist</button>` : ""}</div></div>
    <h3 class="bo-h">History</h3><ol class="bo-time">${a.history.slice().reverse().map((x) => `<li><b>${esc(x.what)}</b> <span class="small muted">${esc(boWhen(x.at))} · ${esc(x.by)}</span></li>`).join("")}</ol>`;
  inWire(body);
  const again = () => inAction(body, id);
  $("#in-edit", body)?.addEventListener("click", () => inActionForm(a, null, null, again));
  $("#in-close", body)?.addEventListener("click", () => ckForm("Close the action", `<label class="span2">Note (optional) <input name="note" maxlength="1000"></label>`, "Close it",
    async (f) => { await inPost(`actions/${a.id}/close`, { note: f.note.value }); again(); }));
  $("#in-reopen", body)?.addEventListener("click", () => ckForm("Reopen the action", `<label class="span2">Why <input name="note" maxlength="1000"></label>`, "Reopen",
    async (f) => { await inPost(`actions/${a.id}/reopen`, { note: f.note.value }); again(); }));
  $("#in-repair", body)?.addEventListener("click", async () => {
    try { await inPost(`actions/${a.id}/repair`); toast("Added to the Repair List"); again(); } catch (ex) { inFail(ex); }
  });
  $("#in-ck", body)?.addEventListener("click", () => inChecklistPick((cid) => inPost(`actions/${a.id}/checklist`, { checklist_id: cid }), again));
  $("#in-fix", body)?.addEventListener("click", () => {
    const photos = [];
    const d = ckForm("It is fixed", `
      <label class="span2">What was done <textarea name="comment" rows="3" required maxlength="2000"></textarea></label>
      <div class="span2"><div class="in-tools" id="in-after"></div><button class="btn ghost small" type="button" id="in-after-add">📷 Add an after photo</button></div>
      <p class="small muted span2">A comment and an after photo are needed. A manager then closes it.</p>`,
    "Send", async (f) => {
      if (!photos.length) throw new Error("Add an after photo");
      await inPost(`actions/${a.id}/fix`, { comment: f.comment.value, photo_ids: photos.map((p) => p.id) });
      again();
    });
    $("#in-after-add", d).addEventListener("click", async () => {
      const file = await inPick("image/*", true);
      if (!file) return;
      try {
        const ph = await inUpload("after", file);
        photos.push(ph);
        $("#in-after", d).insertAdjacentHTML("beforeend", inThumb(ph));
        boImages($("#in-after", d));
      } catch (ex) { inFail(ex); }
    });
  });
}

async function inChecklistPick(send, done) {
  try {
    const lists = await api(`/api/inspection/checklists?location_id=${IN.loc}`);
    if (!lists.length) { toast("This location has no checklist of its own yet. Add one in the Checklist module.", true); return; }
    ckForm("Add to a checklist", `<label class="span2">Checklist <select name="cid">${lists.map((c) => `<option value="${esc(c.id)}">${esc(c.name)}</option>`).join("")}</select></label>
      <p class="small muted span2">It is added as a task in a section “From inspections”. Publish the checklist in the Checklist module for staff to see it.</p>`,
    "Add", async (f) => { await send(f.cid.value); toast("Added: publish the checklist to use it"); done(); });
  } catch (ex) { inFail(ex); }
}

/* ---------- Templates ---------- */
async function inTemplates(body) {
  const h = IN.home, can = h.can;
  const rows = await inApi("templates");
  const groups = [["inhouse", "In-house inspections"], ["surprise", "Corporate surprise inspections"], ["reference", "Kept for reference"]];
  const card = (t) => `<div class="card in-card ${t.status === "archived" ? "in-archived" : ""}"><a href="${inHref("template", t.id)}"><b>${esc(t.name)}</b></a>
    ${t.locked ? ' <span title="Locked by Corporate">🔒</span>' : ""}${t.status === "archived" ? ' <span class="badge">Put away</span>' : ""}
    <div class="small muted">${esc(t.about)}</div>
    <div class="small">${t.points} points${t.critical ? ` · ${t.critical} critical` : ""} · ${esc(t.areas.join(", "))}</div>
    <div class="small muted">${t.use === "inhouse" ? esc(t.who_name) + (t.monthly ? " · every month" : "") + " · " : ""}version ${t.version}${t.owner ? ` · ${esc(t.owner)}'s own` : ""}${t.locations.length ? ` · ${esc(t.locations.join(", "))}` : ""}</div>
    ${t.can.inspect ? `<button class="btn primary small" type="button" data-start="${esc(t.id)}">Start</button>` : ""}</div>`;
  body.innerHTML = `<div class="bo-bar">${can.edit_templates ? `<button class="btn primary small" type="button" id="in-new">+ New template</button>
      <button class="btn ghost small" type="button" id="in-import">Import Excel, CSV or PDF</button>` : ""}
      <span class="grow"></span><span class="small muted">Example file:</span>
      <button class="btn ghost small" type="button" data-blank="xlsx">Excel</button><button class="btn ghost small" type="button" data-blank="csv">CSV</button><button class="btn ghost small" type="button" data-blank="pdf">PDF</button></div>
    ${groups.map(([k, name]) => {
      const list = rows.filter((t) => t.use === k);
      return list.length ? `<h3 class="bo-h">${esc(name)}</h3><div class="in-cards">${list.map(card).join("")}</div>` : "";
    }).join("") || `<div class="table-wrap"><div class="empty">No templates to show.</div></div>`}
    ${h.role === "owner" && !h.owners_add ? `<p class="small muted">Corporate has not turned on owners' own templates. You can view and export every template.</p>` : ""}`;
  body.querySelectorAll("[data-start]").forEach((b) => b.addEventListener("click", () => inStart(b.dataset.start)));
  body.querySelectorAll("[data-blank]").forEach((b) => b.addEventListener("click", () => inDownload("blank", { format: b.dataset.blank })));
  $("#in-new", body)?.addEventListener("click", () => { IN.ed = null; location.hash = inHref("edit", "new"); });
  $("#in-import", body)?.addEventListener("click", inImport);
}

async function inImport() {
  const file = await inPick(".xlsx,.csv,.pdf,application/pdf,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
  if (!file) return;
  if (file.size > 4_000_000) { toast("The file is larger than 4 MB", true); return; }
  let prev;
  try {
    const res = await fetch(`/api/inspection/templates/import?${boQ({ ...inScope(), name: file.name })}`, {
      method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": "application/octet-stream" }, body: file });
    prev = await res.json();
    if (!res.ok) throw new Error(prev.detail || "The file could not be read");
  } catch (ex) { inFail(ex); return; }
  const admin = IN.home.role === "admin";
  const total = prev.areas.reduce((n, a) => n + a.points.length, 0);
  ckForm("Check the import", `
    <label class="span2">Template name <input name="name" required maxlength="160" value="${esc(prev.name)}"></label>
    ${admin ? `<label class="span2">Used for ${inSel("use", IN.home.uses, prev.only_pnf ? "inhouse" : "surprise")}</label>` : ""}
    ${prev.problems.length ? `<div class="note warn span2 small"><b>Check these rows:</b><ul>${prev.problems.map((p) => `<li>${esc(p)}</li>`).join("")}</ul></div>` : ""}
    ${!prev.only_pnf ? `<p class="small span2">Some points use answers other than Pass, Needs attention or Fail: they suit a surprise inspection. An in-house template turns them into Pass, Needs attention or Fail.</p>` : ""}
    <div class="span2 bo-scroll"><table class="mk-list"><thead><tr><th>Area</th><th>Point</th><th>Answer</th><th>Critical</th><th>Photo</th><th>Comment</th><th>Points</th></tr></thead><tbody>
      ${prev.areas.flatMap((a) => a.points.map((p) => `<tr><td class="small">${esc(a.name)}</td><td>${esc(p.text)}</td><td class="small">${esc(IN.home.answers[p.answer])}</td><td>${p.critical ? "Yes" : ""}</td>
        <td class="small">${esc(IN.home.needs[p.photo])}</td><td class="small">${esc(IN.home.needs[p.comment])}</td><td>${p.points}${p.weight !== 1 ? ` × ${p.weight}` : ""}</td></tr>`)).join("")}</tbody></table></div>
    <p class="small muted span2">${total} points in ${prev.areas.length} areas. Nothing is saved until you save it; you can change everything afterwards.</p>`,
  "Save as a template", async (f) => {
    const use = admin ? f.use.value : "inhouse";
    const areas = use === "inhouse" ? prev.areas.map((a) => ({ ...a, points: a.points.map((p) => p.answer === "pnf" ? p : { ...p, answer: "pnf", min: null, max: null, unit: "" }) })) : prev.areas;
    const t = await inPost("templates", { name: f.name.value, use, who: "either", content: { areas }, location_ids: inBrand() ? [] : [IN.loc] });
    location.hash = inHref("template", t.id);
  }, { wide: true });
}

async function inTemplate(body, id) {
  const t = await inApi(`templates/${id}`);
  const can = t.can, h = IN.home, scored = t.use === "surprise";
  body.innerHTML = `<div class="card in-head"><h2>${esc(t.name)} ${t.locked ? '<span title="Locked by Corporate">🔒</span>' : ""}</h2>
      <p><span class="badge">${esc(t.use_name)}</span> ${t.status === "archived" ? '<span class="badge">Put away</span>' : ""} version ${t.version} · ${t.points} points
        ${t.owner ? ` · ${esc(t.owner)}'s own template` : ""}${t.locations.length ? ` · ${esc(t.locations.join(", "))}` : " · every location"}</p>
      ${t.about ? `<p class="small muted">${esc(t.about)}</p>` : ""}
      <p class="small">${t.use === "inhouse" ? `${esc(t.who_name)} may do it${t.monthly ? ", every month" : ""}.` : ""}
        ${t.photo_on_fail ? " A photo is needed for every Fail." : ""}
        ${scored ? ` A failed critical point ${t.critical_rule === "fail" ? "fails the whole inspection" : `caps the score at ${t.cap_pct}%`}.` : ""}</p>
      <div class="row-actions left">
        ${can.inspect ? `<button class="btn primary small" type="button" id="in-go">Start</button>` : ""}
        ${can.plan ? `<button class="btn primary small" type="button" id="in-plan">Surprise inspection with it</button>` : ""}
        ${can.edit ? `<a class="btn ghost small" href="${inHref("edit", t.id)}">Change</a>` : ""}
        ${can.copy ? `<button class="btn ghost small" type="button" id="in-copy">Copy and edit</button>` : ""}
        ${can.checklist ? `<button class="btn ghost small" type="button" id="in-ck">Add to a checklist</button>` : ""}
        <button class="btn ghost small" type="button" data-x="xlsx">Excel</button><button class="btn ghost small" type="button" data-x="csv">CSV</button><button class="btn ghost small" type="button" data-x="pdf">PDF</button>
        <button class="btn ghost small" type="button" id="in-vers">Versions</button>
        ${can.edit ? `<button class="btn ghost small" type="button" id="in-arch">${t.status === "archived" ? "Bring back" : "Put away"}</button>` : ""}</div></div>
    ${t.content.areas.map((a) => `<h3 class="bo-h">${esc(a.name)}${scored ? ` <span class="small muted">weight ${a.weight}</span>` : ""}</h3>
      <div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Point</th><th>Answer</th><th>Photo</th><th>Comment</th>${scored ? "<th>Points</th>" : ""}</tr></thead><tbody>
      ${a.points.map((p) => `<tr><td>${p.critical ? '<span class="badge in-crit">Critical</span> ' : ""}${p.locked ? "🔒 " : ""}${esc(p.text)}
        ${p.good ? `<div class="small muted">Good: ${esc(p.good)}</div>` : ""}${p.good_photo_url ? `<img class="in-thumb" alt="Example" data-bo-src="${esc(p.good_photo_url)}" data-zoom="${esc(p.good_photo_url)}">` : ""}
        ${p.manual_title ? `<div class="small">📘 ${esc(p.manual_title)}</div>` : ""}</td>
        <td class="small">${esc(h.answers[p.answer])}${p.answer === "number" && (p.min != null || p.max != null) ? ` (${p.min ?? "…"} to ${p.max ?? "…"} ${esc(p.unit || "")})` : ""}</td>
        <td class="small">${esc(h.needs[p.photo])}</td><td class="small">${esc(h.needs[p.comment])}</td>${scored ? `<td>${p.points}${p.weight !== 1 ? ` × ${p.weight}` : ""}</td>` : ""}</tr>`).join("")}</tbody></table></div>`).join("")}`;
  inWire(body);
  $("#in-go", body)?.addEventListener("click", () => inStart(t.id));
  $("#in-plan", body)?.addEventListener("click", () => inPlanForm(confirm("Start it now? (Cancel: plan it for later)"), { tpl: t.id }));
  body.querySelectorAll("[data-x]").forEach((b) => b.addEventListener("click", () => inDownload(`templates/${t.id}/export`, { format: b.dataset.x })));
  $("#in-ck", body)?.addEventListener("click", () => inChecklistPick((cid) => inPost(`templates/${t.id}/checklist`, { checklist_id: cid }), () => {}));
  $("#in-arch", body)?.addEventListener("click", async () => {
    try { await inPost(`templates/${t.id}/archive`, { archived: t.status !== "archived" }); inTemplate(body, id); } catch (ex) { inFail(ex); }
  });
  $("#in-copy", body)?.addEventListener("click", () => {
    const own = (IN.st.locations || []).filter((l) => l.role === "owner" && l.brand_id === h.brand.id);
    ckForm("Copy and edit", `<label class="span2">Name of the copy <input name="name" required maxlength="160" value="${esc(t.name)} (copy)"></label>
      ${h.role === "owner" && own.length > 1 ? `<fieldset class="span2"><legend>For these locations</legend>${own.map((l) => `<label class="check"><input type="checkbox" name="loc" value="${esc(l.id)}" ${l.id === IN.loc ? "checked" : ""}> ${esc(l.name)}</label>`).join("")}</fieldset>` : ""}
      ${h.role === "owner" ? `<p class="small muted span2">Your copy is an in-house template for your locations. Points Corporate locked stay as they are.</p>` : ""}`,
    "Copy", async (f, form) => {
      const c = await inPost(`templates/${t.id}/copy`, { name: f.name.value, location_ids: ckChecked(form, "loc") });
      if (c.changed_answers) toast(`${c.changed_answers} point${c.changed_answers === 1 ? "" : "s"} now answer Pass, Needs attention or Fail`);
      location.hash = inHref("edit", c.id);
    });
  });
  $("#in-vers", body).addEventListener("click", async () => {
    try {
      const vs = await inApi(`templates/${t.id}/versions`);
      modal("Versions", `<ol class="bo-time">${vs.map((v) => `<li><b>Version ${v.number}</b> <span class="small muted">${esc(boWhen(v.at))} · ${esc(v.by)} · ${v.points} points</span>
        <div class="small">${v.changes.map(esc).join("<br>")}</div></li>`).join("")}</ol><p class="small muted">Each inspection keeps the version it used.</p>`);
    } catch (ex) { inFail(ex); }
  });
}

/* ----- The template editor ----- */
async function inEditPage(body, id) {
  const h = IN.home;
  const admin = h.role === "admin";
  let t;
  if (id === "new") {
    t = { name: "", about: "", use: admin ? "inhouse" : "inhouse", who: "either", monthly: false, photo_on_fail: false, critical_rule: "cap", cap_pct: 79,
      locked: false, location_ids: inBrand() ? [] : [IN.loc], content: { areas: h.areas.map((n) => ({ name: n, weight: 1, points: [] })) }, can: { edit: true } };
  } else {
    t = await inApi(`templates/${id}`);
    if (!t.can.edit) { body.innerHTML = `<div class="note warn">You cannot change this template.</div>`; return; }
  }
  const manuals = await inApi("manuals").catch(() => []);
  IN.ed = { ...t, content: JSON.parse(JSON.stringify(t.content)), manuals, id };
  inEditor(body);
}

function inEditor(body) {
  const e = IN.ed, h = IN.home, admin = h.role === "admin";
  const scored = e.use === "surprise";
  const answers = e.use === "inhouse" ? { pnf: h.answers.pnf } : h.answers;
  const own = (IN.st.locations || []).filter((l) => l.role === "owner" && l.brand_id === h.brand.id);
  const locs = admin ? h.locations : own;
  const needSel = (name, v) => inSel(name, h.needs, v);
  body.innerHTML = `<div class="card in-ed"><h2>${e.id === "new" ? "New template" : `Change ${esc(e.name)}`}</h2>
    <div class="grid">
      <label class="span2">Name <input data-f="name" required maxlength="160" value="${esc(e.name)}"></label>
      <label class="span2">What it is for <input data-f="about" maxlength="500" value="${esc(e.about)}"></label>
      ${admin ? `<label>Used for ${inSel("use", h.uses, e.use).replace("<select", '<select data-f="use"')}</label>` : ""}
      ${e.use === "inhouse" ? `<label>Who may do it ${inSel("who", h.who, e.who).replace("<select", '<select data-f="who"')}</label>
        <label class="check"><input type="checkbox" data-f="monthly" ${e.monthly ? "checked" : ""}> Due every month (with reminders)</label>` : ""}
      <label class="check"><input type="checkbox" data-f="photo_on_fail" ${e.photo_on_fail ? "checked" : ""}> A photo is needed for every Fail</label>
      ${scored ? `<label>A failed critical point <select data-f="critical_rule"><option value="cap" ${e.critical_rule === "cap" ? "selected" : ""}>caps the score</option><option value="fail" ${e.critical_rule === "fail" ? "selected" : ""}>fails the whole inspection</option></select></label>
        ${e.critical_rule === "cap" ? `<label>Highest score then (%) <input type="number" data-f="cap_pct" min="0" max="100" value="${e.cap_pct}"></label>` : ""}` : ""}
      ${admin ? `<label class="check"><input type="checkbox" data-f="locked" ${e.locked ? "checked" : ""}> 🔒 Locked: locations cannot copy it</label>` : ""}
      ${locs.length > 1 || admin ? `<fieldset class="span2"><legend>Locations ${admin ? "(none ticked: every location)" : ""}</legend><div class="bo-people">${locs.map((l) =>
        `<label class="check"><input type="checkbox" data-loc value="${esc(l.id)}" ${e.location_ids.includes(l.id) ? "checked" : ""}> ${esc(l.name)}</label>`).join("")}</div></fieldset>` : ""}
    </div></div>
    ${e.content.areas.map((a, ai) => `<div class="card in-ed-area" data-ai="${ai}">
      <div class="bo-bar"><label>Area <input data-a="name" maxlength="80" value="${esc(a.name)}" list="in-areas"></label>
        ${scored ? `<label>Weight <input type="number" data-a="weight" min="0" max="100" step="any" value="${a.weight ?? 1}" class="in-w"></label>` : ""}
        <span class="grow"></span>${a.points.some((p) => p.locked) && !admin ? "" : `<button class="btn ghost small" type="button" data-del-area>Remove the area</button>`}</div>
      ${a.points.map((p, pi) => {
        const lockedHere = p.locked && !admin;
        return `<div class="in-ed-pt ${lockedHere ? "locked" : ""}" data-pi="${pi}">
        <div class="in-ed-row"><span class="in-pt-n">${pi + 1}</span>
          <input data-p="text" maxlength="300" value="${esc(p.text)}" placeholder="The point, in plain words" ${lockedHere ? "disabled" : ""}>
          <button class="btn ghost small" type="button" data-up title="Move up" ${pi === 0 ? "disabled" : ""}>↑</button>
          ${lockedHere ? '<span title="Locked by Corporate">🔒</span>' : `<button class="btn ghost small" type="button" data-del title="Remove">✕</button>`}</div>
        <div class="in-ed-opts">
          <label>Answer <select data-p="answer" ${lockedHere ? "disabled" : ""}>${Object.entries(answers).map(([k, v]) => `<option value="${k}" ${k === p.answer ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
          <label class="check"><input type="checkbox" data-p="critical" ${p.critical ? "checked" : ""} ${lockedHere ? "disabled" : ""}> Critical</label>
          ${admin && p.critical ? `<label class="check"><input type="checkbox" data-p="locked" ${p.locked ? "checked" : ""}> 🔒 Lock</label>` : ""}
          <label>Photo ${needSel("photo", p.photo).replace("<select", `<select data-p="photo" ${lockedHere ? "disabled" : ""}`)}</label>
          <label>Comment ${needSel("comment", p.comment).replace("<select", `<select data-p="comment" ${lockedHere ? "disabled" : ""}`)}</label>
          ${scored ? `<label>Points <input type="number" data-p="points" min="0" max="100" value="${p.points ?? 1}" class="in-w"></label>
            <label>Weight <input type="number" data-p="weight" min="0.1" max="10" step="any" value="${p.weight ?? 1}" class="in-w"></label>` : ""}
          ${p.answer === "number" ? `<label>Lowest <input type="number" step="any" data-p="min" value="${p.min ?? ""}" class="in-w"></label>
            <label>Highest <input type="number" step="any" data-p="max" value="${p.max ?? ""}" class="in-w"></label>
            <label>Unit <input data-p="unit" maxlength="12" value="${esc(p.unit || "")}" class="in-w"></label>` : ""}
        </div>
        <details class="in-ed-more" ${p.good || p.good_photo_id || p.manual_id ? "open" : ""}><summary class="small">What good looks like, example photo, manual</summary>
          <label>What good looks like <input data-p="good" maxlength="500" value="${esc(p.good || "")}"></label>
          <div class="in-tools">${p.good_photo_id ? `<img class="in-thumb" alt="Example" data-bo-src="/api/inspection/files/${esc(p.good_photo_id)}">
            <button class="btn ghost small" type="button" data-nophoto>Remove the example</button>` : ""}
            <button class="btn ghost small" type="button" data-goodphoto>📷 Example photo</button></div>
          ${e.manuals.length ? `<label>Manual that explains the standard <select data-p="manual_id"><option value="">None</option>${e.manuals.map((m) => `<option value="${esc(m.id)}" ${m.id === p.manual_id ? "selected" : ""}>${esc(m.title)}</option>`).join("")}</select></label>` : ""}
        </details></div>`;
      }).join("")}
      <button class="btn ghost small" type="button" data-add-pt>+ Add a point</button></div>`).join("")}
    <datalist id="in-areas">${h.areas.map((a) => `<option>${esc(a)}</option>`).join("")}</datalist>
    <div class="bo-bar"><button class="btn ghost small" type="button" id="in-add-area">+ Add an area</button></div>
    <p class="error" id="in-ed-err" hidden></p>
    <div class="actions sticky"><span class="small muted">Every save is a new version. Inspections already done keep theirs.</span><span class="grow"></span>
      <a class="btn ghost" href="${e.id === "new" ? inHref("templates") : inHref("template", e.id)}">Cancel</a><button class="btn primary" type="button" id="in-save">Save</button></div>`;
  boImages(body);
  const area = (el) => e.content.areas[Number(el.closest("[data-ai]").dataset.ai)];
  const pt = (el) => area(el).points[Number(el.closest("[data-pi]").dataset.pi)];
  const redraw = () => { const y = window.scrollY; inEditor(body); window.scrollTo(0, y); };
  body.addEventListener("input", (ev) => {
    const x = ev.target;
    if (x.dataset.f && x.type !== "checkbox" && x.tagName !== "SELECT") e[x.dataset.f] = x.type === "number" ? Number(x.value) : x.value;
    if (x.dataset.a) area(x)[x.dataset.a] = x.type === "number" ? (x.value === "" ? 1 : Number(x.value)) : x.value;
    if (x.dataset.p && x.type !== "checkbox" && x.tagName !== "SELECT") pt(x)[x.dataset.p] = x.type === "number" ? (x.value === "" ? null : Number(x.value)) : x.value;
  });
  body.addEventListener("change", (ev) => {
    const x = ev.target;
    if (x.dataset.f && (x.type === "checkbox" || x.tagName === "SELECT")) {
      e[x.dataset.f] = x.type === "checkbox" ? x.checked : x.value;
      if (x.dataset.f === "use" && e.use === "inhouse" && e.content.areas.some((a) => a.points.some((p) => p.answer !== "pnf"))) {
        toast("In-house inspections answer Pass, Needs attention or Fail: those points were changed", true);
        e.content.areas.forEach((a) => a.points.forEach((p) => { if (p.answer !== "pnf") Object.assign(p, { answer: "pnf", min: null, max: null, unit: "" }); }));
      }
      redraw();
    }
    if (x.dataset.loc !== undefined) e.location_ids = [...body.querySelectorAll("[data-loc]:checked")].map((c) => c.value);
    if (x.dataset.p && (x.type === "checkbox" || x.tagName === "SELECT")) {
      const p = pt(x);
      p[x.dataset.p] = x.type === "checkbox" ? x.checked : (x.value || (x.dataset.p === "manual_id" ? null : x.value));
      if (x.dataset.p === "critical" && !x.checked) p.locked = false;
      if (["answer", "critical"].includes(x.dataset.p)) redraw();
    }
  });
  body.addEventListener("click", async (ev) => {
    const x = ev.target;
    if (x.closest("[data-add-pt]")) {
      area(x).points.push({ text: "", answer: "pnf", critical: false, photo: "optional", comment: "optional", good: "", good_photo_id: null, points: 1, weight: 1, min: null, max: null, unit: "", manual_id: null, locked: false });
      redraw();
      body.querySelector(`[data-ai="${x.closest("[data-ai]").dataset.ai}"] .in-ed-pt:last-of-type [data-p=text]`)?.focus();
    } else if (x.closest("[data-del]")) { area(x).points.splice(Number(x.closest("[data-pi]").dataset.pi), 1); redraw(); }
    else if (x.closest("[data-up]")) {
      const ps = area(x).points, n = Number(x.closest("[data-pi]").dataset.pi);
      [ps[n - 1], ps[n]] = [ps[n], ps[n - 1]];
      redraw();
    } else if (x.closest("[data-del-area]")) {
      const a = area(x);
      if (a.points.length && !confirm(`Remove ${a.name || "this area"} and its ${a.points.length} points?`)) return;
      e.content.areas.splice(e.content.areas.indexOf(a), 1);
      redraw();
    } else if (x.closest("[data-nophoto]")) { pt(x).good_photo_id = null; redraw(); }
    else if (x.closest("[data-goodphoto]")) {
      const p = pt(x);
      const file = await inPick("image/*");
      if (!file) return;
      try { p.good_photo_id = (await inUpload("good", file)).id; redraw(); } catch (ex) { inFail(ex); }
    }
  });
  $("#in-add-area", body).addEventListener("click", () => { e.content.areas.push({ name: "", weight: 1, points: [] }); redraw(); });
  $("#in-save", body).addEventListener("click", async () => {
    const err = $("#in-ed-err", body);
    err.hidden = true;
    const out = { name: e.name, about: e.about, use: e.use, who: e.who, monthly: !!e.monthly, photo_on_fail: !!e.photo_on_fail, critical_rule: e.critical_rule,
      cap_pct: Number(e.cap_pct) || 0, locked: !!e.locked, location_ids: e.location_ids, content: e.content };
    try {
      const r = e.id === "new" ? await inPost("templates", out) : await inPut(`templates/${e.id}`, out);
      toast(`Saved: version ${r.version}`);
      IN.ed = null;
      location.hash = inHref("template", r.id);
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
}

/* ---------- Rankings ---------- */
function inRankTable(rows, mine = []) {
  return `<div class="card bo-scroll"><table class="mk-list"><thead><tr><th class="bo-r">Rank</th><th>Location</th><th>Score</th><th class="bo-r in-wide">Inspections</th><th class="bo-r in-wide">Change</th></tr></thead><tbody>
    ${rows.map((r) => `<tr class="${mine.includes(r.location_id) ? "in-mine" : ""}"><td class="bo-r"><b>${r.rank}</b></td><td>${esc(r.name)}${mine.includes(r.location_id) ? ' <span class="small muted">(yours)</span>' : ""}</td>
      <td>${inBand(r.score, r.band, r.band_color)}</td><td class="bo-r in-wide">${r.count}</td>
      <td class="bo-r small in-wide">${r.change == null ? "—" : `${r.change > 0 ? "▲ +" : r.change < 0 ? "▼ " : ""}${esc(String(r.change))}`}</td></tr>`).join("")}</tbody></table></div>`;
}
function inRankExtras(d, mine = []) {
  return `${d.improved ? `<p>📈 <b>Most improved:</b> ${esc(d.improved.name)} (+${esc(String(d.improved.change))} points since ${esc(d.improved.previous_label)})</p>` : ""}
    ${d.best ? `<p>⭐ <b>Best score:</b> ${esc(d.best.name)} with ${esc(inPct(d.best.score))} on ${esc(inDay(d.best.day))}</p>` : ""}
    ${(d.by_area || []).length ? `<h3 class="bo-h">By area</h3><div class="in-cards">${d.by_area.map((a) => `<div class="card in-card"><b>${esc(a.name)}</b>
      <ol class="in-rank-a">${a.rows.map((r) => `<li ${r.rank ? `value="${r.rank}"` : ""} class="${mine.includes(r.location_id) ? "in-mine" : ""}">${esc(r.name)} <b>${esc(inPct(r.score))}</b></li>`).join("")}</ol>
      ${a.total ? `<div class="small muted">of ${a.total} locations</div>` : ""}</div>`).join("")}</div>` : ""}`;
}

async function inRankingCorp(body) {
  const h = IN.home, R = IN.rank;
  const r = await inApi("ranking", { template_id: R.tpl, period: R.period, day: R.day });
  const pub = await inApi("rankings");
  if (!r.templates.length) { body.innerHTML = `<div class="table-wrap"><div class="empty">No surprise inspection template yet.</div></div>`; return; }
  const d = r.ranking;
  R.tpl = d.template_id;
  body.innerHTML = `${!r.on ? `<div class="note warn">Ranking is off. Locations see nothing. Turn it on in Settings when you want it.</div>` : ""}
    <div class="bo-bar"><select id="in-r-tpl" aria-label="Template">${r.templates.map((t) => `<option value="${esc(t.id)}" ${t.id === d.template_id ? "selected" : ""}>${esc(t.name)}</option>`).join("")}</select>
      <select id="in-r-per" aria-label="Period">${Object.entries(h.periods).map(([k, v]) => `<option value="${k}" ${k === d.kind ? "selected" : ""}>${v}</option>`).join("")}</select>
      <button class="btn ghost small" type="button" data-shift="-1" aria-label="Earlier">◀</button><b>${esc(d.label)}</b>
      <button class="btn ghost small" type="button" data-shift="1" aria-label="Later">▶</button><span class="grow"></span>
      ${r.on && r.can_publish && d.rows.length ? `<button class="btn primary small" type="button" id="in-pub">${r.published_at ? "Publish again" : "Publish to the locations"}</button>` : ""}</div>
    <p class="small muted">From scored surprise inspections with this template only. In-house inspections and follow-ups never count.${d.min ? ` A location needs ${d.min} inspections in the period to be ranked.` : ""}
      Locations see: <b>${esc(h.views[r.view])}</b>.${r.published_at ? ` Published ${esc(boWhen(r.published_at))} by ${esc(r.published_by_name)}.` : ""}</p>
    ${d.rows.length ? inRankTable(d.rows) : `<div class="table-wrap"><div class="empty">No location is ranked in ${esc(d.label)} yet.</div></div>`}
    ${d.not_ranked.length ? `<p class="small muted">Not ranked (fewer than ${d.min} inspections): ${d.not_ranked.map((x) => esc(x.name)).join(", ")}</p>` : ""}
    ${d.reward && d.rows.length ? `<p>🏆 <b>Reward for the top location:</b> ${esc(d.reward)}</p>` : ""}
    ${inRankExtras(d)}
    ${pub.rankings.length ? `<h3 class="bo-h">Published</h3><div class="card bo-scroll"><table class="mk-list"><tbody>${pub.rankings.map((x) => `<tr><td><b>${esc(x.template_name)}</b> · ${esc(x.label)}</td>
      <td class="small">${x.rows[0] ? `1. ${esc(x.rows[0].name)} ${esc(inPct(x.rows[0].score))}` : ""}</td><td class="small muted">${esc(boWhen(x.published_at))} · ${esc(x.published_by_name)}</td></tr>`).join("")}</tbody></table></div>` : ""}`;
  $("#in-r-tpl", body).addEventListener("change", (e) => { R.tpl = e.target.value; inRankingCorp(body); });
  $("#in-r-per", body).addEventListener("change", (e) => { R.period = e.target.value; inRankingCorp(body); });
  body.querySelectorAll("[data-shift]").forEach((b) => b.addEventListener("click", () => {
    R.day = Number(b.dataset.shift) < 0 ? inAddDays(d.start, -1) : inAddDays(d.end, 1);
    inRankingCorp(body);
  }));
  $("#in-pub", body)?.addEventListener("click", async () => {
    if (!confirm(`Publish the ${d.label} ranking? Managers and owners are told.`)) return;
    try { await inPost("ranking/publish", { template_id: d.template_id, day: d.start }); toast("Published"); inRankingCorp(body); } catch (ex) { inFail(ex); }
  });
}

async function inRankingLoc(body) {
  const r = await inApi("rankings");
  const mine = r.mine || [];
  body.innerHTML = r.rankings.length ? r.rankings.map((d) => `<div class="card in-rank">
      <h3>${esc(d.template_name)} · ${esc(d.label)} ${d.top_is_mine ? '<span class="badge in-green">🏆 Top location</span>' : ""}</h3>
      ${d.top_is_mine && d.reward ? `<p>🏆 ${esc(d.reward)}</p>` : ""}
      ${d.view === "own" ? `<p>${d.rows.length ? d.rows.map((x) => `<b>${esc(x.name)}</b>: number <b>${x.rank}</b> of ${d.total} (${esc(inPct(x.score))})`).join("<br>") : "Your location is not ranked in this period."}</p>`
        : inRankTable(d.rows, mine) + (d.view === "top" ? `<p class="small muted">The top ${d.rows.length} of ${d.total} locations.</p>` : "")}
      ${inRankExtras(d, mine)}
      <p class="small muted">Published ${esc(boWhen(d.published_at))}. From Corporate's surprise inspections only; in-house inspections never count.</p></div>`).join("")
    : `<div class="table-wrap"><div class="empty">No ranking has been published yet.</div></div>`;
}

/* ---------- Reports: trend charts and side by side ---------- */
function inChartTip(wrap) {
  const tip = $(".in-tip", wrap);
  const cross = $(".in-cross", wrap);
  const show = (t) => {
    const r = wrap.getBoundingClientRect(), b = t.getBoundingClientRect();
    tip.textContent = t.dataset.tip;
    if (cross && t.dataset.x) { cross.setAttribute("x1", t.dataset.x); cross.setAttribute("x2", t.dataset.x); cross.setAttribute("visibility", "visible"); }
    tip.hidden = false;
    const mid = t.dataset.x ? Number(t.dataset.x) - wrap.scrollLeft : b.left + b.width / 2 - r.left;
    const x = Math.min(Math.max(mid - tip.offsetWidth / 2, 0), r.width - tip.offsetWidth);
    tip.style.left = `${x}px`;
    tip.style.top = `${t.dataset.x ? 0 : Math.max(0, b.top - r.top - tip.offsetHeight - 6)}px`;
  };
  wrap.querySelectorAll("[data-tip]").forEach((t) => {
    t.addEventListener("pointerenter", () => show(t));
    t.addEventListener("pointerdown", () => show(t));
    t.addEventListener("pointerleave", () => { tip.hidden = true; cross?.setAttribute("visibility", "hidden"); });
  });
}

/** Month labels along the bottom: the year on the first one and on each January. */
function inMonthTicks(x0, x1, room, X, y) {
  const months = [];
  const d = new Date(x0); d.setDate(1); if (d.getTime() < x0) d.setMonth(d.getMonth() + 1);
  while (d.getTime() <= x1) { months.push(new Date(d)); d.setMonth(d.getMonth() + 1); }
  const step = Math.max(1, Math.ceil(months.length / Math.max(2, Math.floor(room / 64))));
  return months.filter((_, n) => n % step === 0).map((m, n) => {
    const iso = `${m.getFullYear()}-${String(m.getMonth() + 1).padStart(2, "0")}-01`;
    const label = m.toLocaleDateString(undefined, { month: "short" }) + (n === 0 || m.getMonth() === 0 ? ` ${m.getFullYear()}` : "");
    return `<text x="${X(iso)}" y="${y}" class="in-ax" text-anchor="middle">${esc(label)}</text>`;
  }).join("");
}

/** A line chart of percents over time: one line per series, the grade bands as dashed lines,
    and a guide line with every series' value for the date under the pointer. */
function inLineChart(series, bands, width) {
  const W = Math.max(300, width), H = 240, L = 40, Rt = series.length <= 4 ? 110 : 16, T = 12, B = 28;
  const all = series.flatMap((s) => s.points);
  if (!all.length) return `<div class="empty small">No scored surprise inspection in this period.</div>`;
  const t = (iso) => new Date(iso + "T12:00:00").getTime();
  let x0 = Math.min(...all.map((p) => t(p.day))), x1 = Math.max(...all.map((p) => t(p.day)));
  if (x1 - x0 < 86400000 * 20) { x0 -= 86400000 * 10; x1 += 86400000 * 10; }
  const lo = Math.max(0, Math.floor((Math.min(...all.map((p) => p.score)) - 8) / 10) * 10);
  const tick = 100 - lo <= 30 ? 5 : 100 - lo <= 60 ? 10 : 25;
  const X = (iso) => L + ((t(iso) - x0) / (x1 - x0)) * (W - L - Rt), Y = (v) => T + (1 - (v - lo) / (100 - lo)) * (H - T - B);
  const ticks = [];
  for (let v = lo; v <= 100; v += tick) ticks.push(v);
  const grid = ticks.map((v) => `<line x1="${L}" x2="${W - Rt}" y1="${Y(v)}" y2="${Y(v)}" class="in-grid"/><text x="${L - 6}" y="${Y(v) + 4}" class="in-ax" text-anchor="end">${v}%</text>`).join("");
  const refs = (bands || []).filter((b) => b.min > lo && b.min < 100).map((b) => `<line x1="${L}" x2="${W - Rt}" y1="${Y(b.min)}" y2="${Y(b.min)}" class="in-ref"/>
    <text x="${W - Rt - 4}" y="${Y(b.min) - 3}" class="in-ax in-halo" text-anchor="end">${esc(b.name)} ${b.min}%</text>`).join("");
  const ends = [];
  const lines = series.map((s) => {
    const pts = s.points.slice().sort((a, b) => t(a.day) - t(b.day));
    const path = pts.map((p, n) => `${n ? "L" : "M"}${X(p.day).toFixed(1)},${Y(p.score).toFixed(1)}`).join("");
    const last = pts[pts.length - 1];
    if (series.length <= 4) ends.push({ y: Y(last.score), x: X(last.day), name: s.name });
    return `${pts.length > 1 ? `<path d="${path}" fill="none" stroke="${s.color}" stroke-width="2" stroke-linejoin="round"/>` : ""}
      ${pts.map((p) => `<circle cx="${X(p.day)}" cy="${Y(p.score)}" r="4" fill="${s.color}" stroke="#fff" stroke-width="2"/>`).join("")}`;
  }).join("");
  ends.sort((a, b) => a.y - b.y);
  const labels = ends.filter((e, n) => !n || e.y - ends[n - 1].y >= 14).map((e) => `<text x="${e.x + 8}" y="${e.y + 4}" class="in-lab">${esc(e.name.length > 14 ? e.name.slice(0, 13) + "…" : e.name)}</text>`).join("");
  const days = [...new Set(all.map((p) => p.day))].sort();
  const xs = days.map(X);
  const hits = days.map((d, n) => {
    const a = n ? (xs[n - 1] + xs[n]) / 2 : L, b = n < days.length - 1 ? (xs[n] + xs[n + 1]) / 2 : W - Rt;
    const tip = [inDay(d), ...series.flatMap((s) => s.points.filter((p) => p.day === d)
      .map((p) => `${s.name}: ${inPct(p.score)}${p.extra ? " · " + p.extra : ""}`))].join("\n");
    return `<rect x="${a}" y="${T}" width="${Math.max(1, b - a)}" height="${H - T - B}" fill="transparent" data-tip="${esc(tip)}" data-x="${xs[n]}"/>`;
  }).join("");
  return `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Scores over time">${grid}${refs}${inMonthTicks(x0, x1, W - L - Rt, X, H - 8)}
    <line class="in-cross" x1="0" x2="0" y1="${T}" y2="${H - B}" visibility="hidden"/>${lines}${labels}${hits}</svg>`;
}

function inBarChart(months, width) {
  const W = Math.max(300, width), H = 200, L = 34, T = 12, B = 28, R = 10;
  const max = Math.max(4, ...months.map((m) => m.needing));
  const nice = Math.ceil(max / 4) * 4;
  const slot = (W - L - R) / months.length, bw = Math.min(24, slot * 0.6);
  const Y = (v) => T + (1 - v / nice) * (H - T - B);
  const grid = [0, nice / 2, nice].map((v) => `<line x1="${L}" x2="${W - R}" y1="${Y(v)}" y2="${Y(v)}" class="in-grid"/><text x="${L - 6}" y="${Y(v) + 4}" class="in-ax" text-anchor="end">${v}</text>`).join("");
  const every = Math.ceil(months.length / Math.max(2, Math.floor((W - L) / 54)));
  const bars = months.map((m, n) => {
    const x = L + slot * n + (slot - bw) / 2, y = Y(m.needing), h = H - B - y, r = Math.min(4, h);
    const dt = new Date(m.month + "-15T12:00:00");
    const label = dt.toLocaleDateString(undefined, { month: "short" }) + (n === 0 || dt.getMonth() === 0 ? ` ${dt.getFullYear()}` : "");
    return `${m.needing ? `<path d="M${x},${H - B}V${y + r}Q${x},${y} ${x + r},${y}H${x + bw - r}Q${x + bw},${y} ${x + bw},${y + r}V${H - B}Z" fill="${IN_SERIES[0]}"/>` : ""}
      ${n % every === 0 ? `<text x="${x + bw / 2}" y="${H - 8}" class="in-ax" text-anchor="middle">${esc(label)}</text>` : ""}
      <rect x="${L + slot * n}" y="${T}" width="${slot}" height="${H - T - B}" fill="transparent" data-tip="${esc(`${label}: ${m.needing} point${m.needing === 1 ? "" : "s"} needing attention or failed, in ${m.inspections} in-house inspection${m.inspections === 1 ? "" : "s"}`)}"/>`;
  }).join("");
  return `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Points needing attention by month">${grid}${bars}</svg>`;
}
const inLegend = (series) => series.length < 2 ? "" : `<div class="in-legend">${series.map((s) => `<span><i style="background:${s.color}"></i>${esc(s.name)}</span>`).join("")}</div>`;

async function inReports(body) {
  const h = IN.home, R = IN.rep;
  const r = await inApi("reports", { months: R.months, template_id: R.tpl });
  R.tpl = r.template_id;
  const locs = r.locations;
  if (!locs.some((l) => l.id === R.loc)) R.loc = locs[0]?.id || "";
  const colorOf = Object.fromEntries(locs.map((l, n) => [l.id, IN_SERIES[n % IN_SERIES.length]]));
  const shown = locs.length <= 8 ? locs : locs.filter((l) => l.id === R.loc);
  const bySeries = shown.map((l) => ({ name: l.name, color: colorOf[l.id], points: r.surprise.filter((s) => s.location_id === l.id).map((s) => ({ day: s.day, score: s.score, extra: s.band })) })).filter((s) => s.points.length);
  const one = r.surprise.filter((s) => s.location_id === R.loc);
  const areaNames = [...new Set(one.flatMap((s) => Object.keys(s.areas)))];
  const areaSeries = areaNames.slice(0, 8).map((a, n) => ({ name: a, color: IN_SERIES[n], points: one.filter((s) => s.areas[a] != null).map((s) => ({ day: s.day, score: s.areas[a] })) }));
  const inh = r.inhouse.find((x) => x.location_id === R.loc);
  const width = Math.min(body.clientWidth || 700, 980) - 30;
  const locName = locs.find((l) => l.id === R.loc)?.name || "";
  body.innerHTML = `<div class="bo-bar">
      ${r.templates.length > 1 ? `<select id="in-rp-tpl" aria-label="Template">${r.templates.map((t) => `<option value="${esc(t.id)}" ${t.id === r.template_id ? "selected" : ""}>${esc(t.name)}</option>`).join("")}</select>` : ""}
      <select id="in-rp-m" aria-label="Period">${[6, 12, 24].map((m) => `<option value="${m}" ${m === R.months ? "selected" : ""}>Last ${m} months</option>`).join("")}</select>
      ${locs.length > 1 ? `<select id="in-rp-loc" aria-label="Location">${locs.map((l) => `<option value="${esc(l.id)}" ${l.id === R.loc ? "selected" : ""}>${esc(l.name)}</option>`).join("")}</select>` : ""}
      <span class="grow"></span><span class="small muted">Lists:</span>
      <button class="btn ghost small" type="button" data-x="inspections/export" data-f="xlsx">Inspections (Excel)</button>
      <button class="btn ghost small" type="button" data-x="actions/export" data-f="xlsx">Actions (Excel)</button>
      <button class="btn ghost small" type="button" data-x="inspections/export" data-f="csv">CSV</button></div>
    ${locs.length > 1 ? `<h3 class="bo-h">Side by side</h3>${inSide(r.side)}` : ""}
    <h3 class="bo-h">Surprise inspection score${r.templates.length === 1 ? ` · ${esc(r.templates[0].name)}` : ""}</h3>
    <div class="card in-chart">${inLegend(bySeries)}<div class="in-plot">${inLineChart(bySeries, r.bands, width)}<div class="in-tip" hidden></div></div>
      ${locs.length > 8 ? `<p class="small muted">Showing ${esc(locName)}. Choose a location above.</p>` : ""}
      <details><summary class="small">Show as a table</summary><table class="mk-list small"><thead><tr><th>Date</th><th>Location</th><th>Inspection</th><th>Score</th></tr></thead><tbody>
        ${r.surprise.map((s) => `<tr><td>${esc(inDay(s.day))}</td><td>${esc(s.location)}</td><td><a href="${inHref("inspection", s.id)}">${esc(s.number)}</a></td><td>${inBand(s.score, s.band, s.band_color)}</td></tr>`).join("") || '<tr><td colspan="4">None</td></tr>'}</tbody></table></details></div>
    <h3 class="bo-h">Each area${locs.length > 1 ? ` · ${esc(locName)}` : ""}</h3>
    <div class="card in-chart">${inLegend(areaSeries)}<div class="in-plot">${inLineChart(areaSeries, [], width)}<div class="in-tip" hidden></div></div>
      <details><summary class="small">Show as a table</summary><table class="mk-list small"><thead><tr><th>Date</th>${areaNames.map((a) => `<th>${esc(a)}</th>`).join("")}</tr></thead><tbody>
        ${one.map((s) => `<tr><td>${esc(inDay(s.day))}</td>${areaNames.map((a) => `<td>${esc(inPct(s.areas[a]))}</td>`).join("")}</tr>`).join("") || '<tr><td>None</td></tr>'}</tbody></table></details></div>
    <h3 class="bo-h">In-house inspections: points needing attention${locs.length > 1 ? ` · ${esc(locName)}` : ""}</h3>
    <div class="card in-chart"><p class="small muted">Points marked Needs attention or Fail each month. In-house inspections have no score.</p>
      <div class="in-plot">${inh ? inBarChart(inh.months, width) : ""}<div class="in-tip" hidden></div></div>
      <details><summary class="small">Show as a table</summary><table class="mk-list small"><thead><tr><th>Month</th><th class="bo-r">Inspections</th><th class="bo-r">Points needing attention or failed</th></tr></thead><tbody>
        ${(inh?.months || []).map((m) => `<tr><td>${esc(m.month)}</td><td class="bo-r">${m.inspections}</td><td class="bo-r">${m.needing}</td></tr>`).join("")}</tbody></table></details></div>`;
  body.querySelectorAll(".in-plot").forEach(inChartTip);
  $("#in-rp-tpl", body)?.addEventListener("change", (e) => { R.tpl = e.target.value; inReports(body); });
  $("#in-rp-m", body).addEventListener("change", (e) => { R.months = Number(e.target.value); inReports(body); });
  $("#in-rp-loc", body)?.addEventListener("change", (e) => { R.loc = e.target.value; inReports(body); });
  body.querySelectorAll("[data-x]").forEach((b) => b.addEventListener("click", () => inDownload(b.dataset.x, { format: b.dataset.f, status: b.dataset.x.startsWith("actions") ? "all" : "" })));
  void h;
}

/* ---------- Settings (Corporate) ---------- */
async function inSettings(body) {
  const s = await inApi("settings");
  const h = IN.home;
  const bandRow = (b) => `<div class="in-band-row"><input type="number" name="bmin" min="0" max="100" value="${b.min}" aria-label="From (%)" class="in-w">
    <input name="bname" maxlength="40" value="${esc(b.name)}" aria-label="Band name"><select name="bcolor" aria-label="Colour">${h.colors.map((c) => `<option value="${c}" ${c === b.color ? "selected" : ""}>${{ green: "Green", yellow: "Yellow", red: "Red" }[c]}</option>`).join("")}</select>
    <button class="btn ghost small" type="button" data-del-band>✕</button></div>`;
  body.innerHTML = `<form class="card in-set grid" novalidate>
    <h3 class="span2">Templates</h3>
    <label class="span2">Areas (one per line) <textarea name="areas" rows="4">${esc(s.areas.join("\n"))}</textarea></label>
    <label class="check span2"><input type="checkbox" name="owners_add" ${s.owners_add ? "checked" : ""}> Owners may add their own in-house templates (copy and edit, or new)</label>
    <h3 class="span2">In-house inspections</h3>
    <label>Monthly inspection due on day (0 = the month's last day) <input type="number" name="due_day" min="0" max="28" value="${s.due_day}"></label>
    <label>Reminder, days before <input type="number" name="remind_days" min="0" max="27" value="${s.remind_days}"></label>
    <label>A draft must be finished within (hours) <input type="number" name="draft_hours" min="1" max="168" value="${s.draft_hours}"></label>
    <label>Corrective action due after (days) <input type="number" name="action_days" min="1" max="90" value="${s.action_days}"></label>
    <h3 class="span2">Surprise inspections</h3>
    <label class="check span2"><input type="checkbox" name="scoring" ${s.scoring ? "checked" : ""}> Score surprise inspections</label>
    <fieldset class="span2"><legend>Grade bands (from this score up)</legend><div id="in-bands">${s.bands.map(bandRow).join("")}</div>
      <button class="btn ghost small" type="button" id="in-add-band">+ Add a band</button></fieldset>
    <label>Action plan needed below (%; 0 = only when Corporate asks) <input type="number" name="plan_below" min="0" max="100" value="${s.plan_below}"></label>
    <label>Remind Corporate when a location had no surprise inspection in (months; 0 = off) <input type="number" name="surprise_months" min="0" max="24" value="${s.surprise_months}"></label>
    <h3 class="span2">Ranking (surprise inspections only)</h3>
    <label class="check span2"><input type="checkbox" name="ranking" ${s.ranking ? "checked" : ""}> Rank the locations</label>
    <label>Period ${inSel("ranking_period", h.periods, s.ranking_period)}</label>
    <label>Least inspections in the period to be ranked (0 = no minimum) <input type="number" name="ranking_min" min="0" max="50" value="${s.ranking_min}"></label>
    <label>Each location sees ${inSel("ranking_view", h.views, s.ranking_view)}</label>
    <label>How many top locations to show <input type="number" name="ranking_top" min="1" max="20" value="${s.ranking_top}"></label>
    <label>Publish <select name="ranking_publish"><option value="manual" ${s.ranking_publish === "manual" ? "selected" : ""}>When Corporate chooses</option><option value="period" ${s.ranking_publish === "period" ? "selected" : ""}>At the end of each period</option></select></label>
    <label>Reward for the top location (optional) <input name="reward" maxlength="300" value="${esc(s.reward)}" placeholder="For example a team lunch"></label>
    <h3 class="span2">Alerts</h3>
    <label class="span2">Corporate's email addresses for alerts (one per line) <textarea name="emails" rows="2">${esc(s.emails.join("\n"))}</textarea></label>
    <p class="error span2" hidden></p>
    <div class="actions span2"><span class="small muted">${s.updated_by_name ? `Last saved by ${esc(s.updated_by_name)}, ${esc(boWhen(s.updated_at))}` : ""}</span><span class="grow"></span><button class="btn primary" type="submit">Save</button></div></form>`;
  const form = $("form", body);
  $("#in-add-band", body).addEventListener("click", () => $("#in-bands", body).insertAdjacentHTML("beforeend", bandRow({ min: 0, name: "", color: "yellow" })));
  $("#in-bands", body).addEventListener("click", (e) => { if (e.target.closest("[data-del-band]")) e.target.closest(".in-band-row").remove(); });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = form.elements, err = $(".error", form);
    err.hidden = true;
    const lines = (v) => v.split(/\n+/).map((x) => x.trim()).filter(Boolean);
    const out = { areas: lines(f.areas.value), owners_add: f.owners_add.checked, due_day: Number(f.due_day.value), remind_days: Number(f.remind_days.value),
      draft_hours: Number(f.draft_hours.value), action_days: Number(f.action_days.value), scoring: f.scoring.checked, plan_below: Number(f.plan_below.value),
      surprise_months: Number(f.surprise_months.value), ranking: f.ranking.checked, ranking_period: f.ranking_period.value, ranking_min: Number(f.ranking_min.value),
      ranking_view: f.ranking_view.value, ranking_top: Number(f.ranking_top.value), ranking_publish: f.ranking_publish.value, reward: f.reward.value, emails: lines(f.emails.value),
      bands: [...body.querySelectorAll(".in-band-row")].map((r) => ({ min: Number($("[name=bmin]", r).value), name: $("[name=bname]", r).value, color: $("[name=bcolor]", r).value })).filter((b) => b.name.trim()) };
    try {
      await inPut("settings", out);
      IN.home = await api(`/api/inspection/home?brand_id=${IN.brand}`);
      toast("Settings saved");
      inPage(IN.box, "settings");
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
}

/* ---------- Alerts ---------- */
async function inAlerts(body) {
  const rows = await inApi("alerts");
  const unread = rows.filter((n) => !n.read).length;
  body.innerHTML = `<div class="bo-bar"><span class="small muted">The last 60 days.</span><span class="grow"></span>
      ${unread ? `<button class="btn small" type="button" id="in-readall">Mark all read</button>` : ""}</div>
    ${rows.length ? `<div class="card"><ul class="sl-alerts">${rows.map((n) => `<li class="${n.read ? "" : "unread"}">
      <span class="sl-alert-ic">${IN_ICON[n.kind] || "🔔"}</span>
      <div><a href="${n.link ? "#" + esc(n.link) : "#"}" data-read="${n.id}">${esc(n.message)}</a>
        <div class="small muted">${esc(boWhen(n.created_at))}${n.email === "sent" ? " · emailed" : ""}</div></div></li>`).join("")}</ul></div>`
      : `<div class="table-wrap"><div class="empty">No alerts.</div></div>`}`;
  $("#in-readall", body)?.addEventListener("click", async () => {
    try { await api("/api/inspection/alerts/read", { method: "POST", body: inScope() }); route(); } catch (ex) { inFail(ex); }
  });
  body.querySelectorAll("[data-read]").forEach((a) => a.addEventListener("click", () => {
    api("/api/inspection/alerts/read", { method: "POST", body: { ...inScope(), ids: [Number(a.dataset.read)] } }).catch(() => {});
  }));
}
