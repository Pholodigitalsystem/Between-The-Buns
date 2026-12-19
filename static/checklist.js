/* Checklist (Phase 1 Task Management, module 1). Uses the helpers in app.js.
   Staff fill in the checklists given to them by name: every task Done or Not done (Not done needs
   a comment), photos and comments, then submit with their initials or signature. Managers build,
   import and publish checklists, give them to people, review and sign off, and correct entries
   with a reason; owners and Corporate also see the dashboards. Reminders and overdue alerts come
   from the server. With no internet, answers, photos and the submit are kept on this device with
   the time they were done, and sent when the internet is back. */
"use strict";

const CK = { st: null, loc: null, home: null, box: null, run: null, offline: false, ed: null,
  imgs: new Map(), syncing: false, chain: Promise.resolve(), filters: {}, dash: {}, repairs: "open",
  archived: false, manuals: null };
const CK_SNAP = "rds_ck_offline";      // today's checklists, to fill in with no internet
const CK_QUEUE = "rds_ck_queue";       // what was done with no internet, waiting to be sent
const CK_PROBLEMS = "rds_ck_problems"; // what could not be sent, to show the person
const CK_PHOTOS = "rds-ck-photos";     // photos taken with no internet (Cache Storage)
const CK_STATUS = { not_started: "Not started", in_progress: "In progress", overdue: "Overdue",
  complete: "Complete", issues: "Complete with issues", missed: "Missed", sent_back: "Sent back" };
const CK_ICON = { critical: "🚩", overdue: "⏰", owner: "⏰", missed: "❌", reminder: "🔔", assigned: "📋",
  unassigned: "📋", sent_back: "↩️", issues: "⚠️", repair: "🔧", template: "📄", override: "🔒" };
const CK_FIELDS = ["text", "kind", "choices", "unit", "min", "max", "critical", "photo_required",
  "comment_required", "instructions", "points", "manual_id"];

views.checklist = viewChecklist;
viewChecklist.module = true;

const ckFail = (ex) => toast(ex.message, true);
const ckHref = (...p) => "#checklist/" + [CK.loc, ...p].map(encodeURIComponent).join("/");
const ckLocName = (l) => `${l.name}${l.city && !l.name.includes(l.city) ? ` (${l.city})` : ""}`;
const ckQ = (o) => new URLSearchParams(Object.entries(o).filter(([, v]) => v !== "" && v != null && v !== false)).toString();
const ckBadge = (r) => `<span class="badge ck-st ck-${esc(r.status)}">${esc(r.status_name || CK_STATUS[r.status] || r.status)}</span>`;
const ckLines = (t) => esc(t).replace(/\n/g, "<br>");
const ckPlural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
const ckUtc = (iso) => iso ? Date.parse(iso.endsWith("Z") ? iso : iso + "Z") : NaN;
const ckClock = (ms) => new Date(ms).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

/** "07:30" -> "7:30 AM" */
function ckHm(v) {
  if (!v) return "";
  const [h, m] = v.split(":").map(Number);
  return `${(h % 12) || 12}:${String(m).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`;
}

async function ckDownload(url) {
  try {
    const res = await api(url);
    const name = (res.headers.get("content-disposition") || "").match(/filename="([^"]+)"/)?.[1] || "checklist";
    const href = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href, download: name });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(href), 1000);
  } catch (ex) { ckFail(ex); }
}

/** A pop-up form. onSubmit(elements, form, dialog) may return false to keep it open. */
function ckForm(title, inner, label, onSubmit, opts = {}) {
  const d = modal(title, `<form class="grid" novalidate>${inner}
    <p class="error span2" hidden></p>
    <div class="actions span2${opts.sticky ? " sticky" : ""}"><span class="grow"></span>
      <button class="btn ghost" type="button" data-close>Cancel</button>
      <button class="btn ${opts.danger ? "danger-ghost" : "primary"}" type="submit">${esc(label)}</button></div></form>`,
  { wide: !!opts.wide });
  const form = $("form", d), err = $(".error", d);
  $("[data-close]", d).addEventListener("click", () => d.close());
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = form.querySelector("[type=submit]");
    btn.disabled = true;
    err.hidden = true;
    try {
      if (await onSubmit(form.elements, form, d) !== false) d.close();
    } catch (ex) {
      err.textContent = ex.message;
      err.hidden = false;
    } finally { btn.disabled = false; }
  });
  return d;
}

const ckChecked = (form, name) => [...form.querySelectorAll(`[name="${name}"]:checked`)].map((x) => x.value);
const ckDayBoxes = (name, on) => `<div class="ck-days">${CK.home.day_names.map((d, i) =>
  `<label class="check"><input type="checkbox" name="${name}" value="${i}" ${(on || []).includes(i) ? "checked" : ""}> ${esc(d)}</label>`).join("")}</div>`;

/* ---------- The page ---------- */
async function viewChecklist(box, loc = "", page = "", a = "", b = "") {
  CK.box = box;
  let st;
  try {
    st = CK.st = await api("/api/checklists/status");
  } catch (ex) {
    if (ex.offline) return ckOffline(box, page === "run" ? a : "");
    throw ex;
  }
  if (!st.locations.length) {
    box.innerHTML = `<div class="crumbs"><a href="#task-management">Task Management</a> › Checklist</div>
      <div class="page-head"><h1>Checklist</h1></div><div class="table-wrap"><div class="empty">The Checklist is not
      turned on at any of your locations. ${st.is_admin ? "Turn it on in Task Management." : "Ask an admin to turn it on."}</div></div>`;
    return;
  }
  if (loc && st.locations.some((l) => l.id === loc)) CK.loc = loc;
  else if (!st.locations.some((l) => l.id === CK.loc)) CK.loc = st.locations[0].id;
  if (ckQueue().length) await ckSync("view");
  try {
    CK.home = await api(`/api/checklists/home?location_id=${CK.loc}`);
  } catch (ex) {
    if (ex.offline) return ckOffline(box, page === "run" ? a : "");
    throw ex;
  }
  CK.offline = false;
  if (page === "run" && a) return ckRun(box, a);
  const can = CK.home.can;
  const pages = { "": ckMine, alerts: ckAlerts };
  if (can.manage) Object.assign(pages, { today: ckToday, lists: ckLists, edit: ckEdit, import: ckImport,
    records: ckRecords, repairs: ckRepairs, overrides: ckOverrides, settings: ckSettings });
  if (can.oversee) pages.dashboard = ckDashboard;
  const key = page in pages ? page : "";
  const tab = key === "edit" || key === "import" ? "lists" : key;
  box.innerHTML = ckHead(tab) + `<div id="ck-body"></div>`;
  $("#ck-loc", box)?.addEventListener("change", (e) => { location.hash = "#checklist/" + encodeURIComponent(e.target.value); });
  await pages[key]($("#ck-body", box), a, b);
}

function ckHead(active) {
  const st = CK.st, h = CK.home, can = h.can, c = h.counts;
  const n = (v) => v ? ` <span class="count">${v}</span>` : "";
  const tabs = [["", "My checklists"]];
  if (can.manage) tabs.push(["today", "Today" + n(c.review)], ["lists", "Checklists" + n(c.template_updates)],
    ["records", "Records"], ["repairs", "Repairs" + n(c.repairs)]);
  if (can.oversee) tabs.push(["dashboard", "Dashboard"]);
  tabs.push(["alerts", "Alerts" + n(c.alerts)]);
  if (can.manage) tabs.push(["overrides", "Locked items" + n(c.overrides)], ["settings", "Settings"]);
  const brands = [...new Set(st.locations.map((l) => l.brand_name))];
  const opt = (l) => `<option value="${esc(l.id)}" ${l.id === CK.loc ? "selected" : ""}>${esc(ckLocName(l))}</option>`;
  return `<div class="crumbs"><a href="#task-management">Task Management</a> › Checklist</div>
    <div class="page-head"><h1>Checklist</h1>
      ${st.locations.length > 1 ? `<select id="ck-loc" aria-label="Location">${brands.length > 1
        ? brands.map((b) => `<optgroup label="${esc(b)}">${st.locations.filter((l) => l.brand_name === b).map(opt).join("")}</optgroup>`).join("")
        : st.locations.map(opt).join("")}</select>` : `<span class="muted">${esc(ckLocName(h.location))}</span>`}
      <span class="badge role-${esc(h.role)}">${esc(h.role_name)}</span></div>
    <div class="tabs" role="tablist">${tabs.map(([k, v]) =>
      `<a role="tab" href="${k ? ckHref(k) : ckHref()}" class="${k === active ? "active" : ""}">${v}</a>`).join("")}</div>`;
}

/* ---------- My checklists ---------- */
function ckRunCard(r, offline = false) {
  const c = ckCounts(r), pct = c.total ? Math.round(100 * c.answered / c.total) : 0;
  const attrs = offline ? `href="#" data-run="${esc(r.id)}"` : `href="${ckHref("run", r.id)}"`;
  return `<a class="card ck-card ck-c-${esc(r.status)}" ${attrs}>
    <div class="ck-card-top"><b>${esc(r.name)}</b>${ckBadge(r)}</div>
    <div class="small muted">${esc(r.kind_name)} · ${offline || r.day !== CK.home?.day ? esc(niceDate(r.day)) + " · " : ""}start ${esc(r.start)} · due by <b>${esc(r.due)}</b></div>
    <div class="ck-bar" aria-hidden="true"><span style="width:${pct}%"></span></div>
    <div class="small">${c.answered} of ${ckPlural(c.total, "task")} answered${c.not_done ? ` · <span class="bad-text">${c.not_done} not done</span>` : ""}</div>
    ${r.status === "sent_back" ? `<div class="small warn-text">Sent back by ${esc(r.reviewed_by_name)}: ${esc(r.review_note)}</div>` : ""}
    ${r.local_submit ? `<div class="small warn-text">Submitted on this device: waiting for the internet to send it</div>` : ""}</a>`;
}

function ckMine(body) {
  const h = CK.home, c = h.counts;
  const tiles = h.can.manage ? `<div class="stats">
      <a class="stat ${c.review ? "warn" : ""}" href="${ckHref("today")}"><b>${c.review}</b><span>waiting for review</span></a>
      <a class="stat" href="${ckHref("today")}"><b>›</b><span>today's checklists</span></a>
      <a class="stat ${c.repairs ? "warn" : ""}" href="${ckHref("repairs")}"><b>${c.repairs}</b><span>repairs open</span></a>
      ${c.template_updates ? `<a class="stat warn" href="${ckHref("lists")}"><b>${c.template_updates}</b><span>template updates from Corporate</span></a>` : ""}</div>` : "";
  const alerts = h.alerts.slice(0, 3);
  body.innerHTML = `${ckQueueNote()}
    ${alerts.length ? `<div class="ck-alerts">${alerts.map((a) => `<div class="note ${a.kind === "critical" || a.kind === "overdue" || a.kind === "owner" ? "ck-red" : "warn"}">
      ${CK_ICON[a.kind] || "🔔"} ${esc(a.message)} <span class="small muted">· ${esc(when(a.created_at))}</span>
      ${a.run_id ? ` <a href="${ckHref("run", a.run_id)}">Open</a>` : ""}</div>`).join("")}
      ${h.counts.alerts > alerts.length ? `<a class="small" href="${ckHref("alerts")}">All ${h.counts.alerts} new alerts</a>` : ""}</div>` : ""}
    ${tiles}
    <h2 class="ck-h">${esc(h.day_name)}</h2>
    ${h.my_runs.length ? `<div class="ck-cards">${h.my_runs.map((r) => ckRunCard(r)).join("")}</div>`
      : `<div class="table-wrap"><div class="empty">No checklists for you today.${h.can.manage
        ? ` Give checklists to people from the <a href="${ckHref("lists")}">Checklists</a> tab.` : ""}</div></div>`}`;
  $("#ck-send", body)?.addEventListener("click", () => ckSync());
  $("#ck-probs-ok", body)?.addEventListener("click", () => { localStorage.removeItem(CK_PROBLEMS); route(); });
  ckSaveSnap(h.my_runs);
}

/* ---------- No internet: today's checklists kept on this device ---------- */
function ckSnap() {
  try { return JSON.parse(localStorage.getItem(CK_SNAP) || "null"); } catch (_) { return null; }
}
function ckSnapPut(s) {
  try { if (token) localStorage.setItem(CK_SNAP, JSON.stringify(s)); } catch (_) { /* full: keep the last copy */ }
}
const ckOpen = (r) => ["not_started", "in_progress", "overdue", "sent_back"].includes(r.status);

/** Keep the open checklists of today on this device (at most every 2 minutes). */
async function ckSaveSnap(runs) {
  const open = runs.filter(ckOpen);
  const old = ckSnap();
  const same = old && old.user_id === state.me?.id && old.loc === CK.loc;
  if (same && Date.now() - (old.at || 0) < 120000 && open.every((r) => old.runs[r.id])) return;
  const s = { user_id: state.me?.id, me: state.me?.name || "", loc: CK.loc, loc_name: ckLocName(CK.home.location),
    brand: state.me?.brand ? { name: state.me.brand.name, colour: state.me.brand.colour } : null,
    at: Date.now(), runs: {} };
  for (const r of open) {
    try { s.runs[r.id] = await api(`/api/checklists/runs/${r.id}`); } catch (_) { return; }
  }
  ckSnapPut(s);
}

/** A checklist just opened: keep its newest copy (only the person's own, still open). */
function ckKeepRun(r) {
  let s = ckSnap();
  if (!s || s.user_id !== state.me?.id || s.loc !== r.location_id) {
    if (!r.can.answer || !state.me) return;
    s = { user_id: state.me.id, me: state.me.name || "", loc: r.location_id, loc_name: r.location_name,
      brand: state.me.brand ? { name: state.me.brand.name, colour: state.me.brand.colour } : null, at: Date.now(), runs: {} };
  }
  if (r.can.answer) s.runs[r.id] = r;
  else delete s.runs[r.id];
  ckSnapPut(s);
}

function ckQueue() {
  try { return JSON.parse(localStorage.getItem(CK_QUEUE) || "[]"); } catch (_) { return []; }
}
function ckQueuePut(q) {
  try {
    if (q.length) localStorage.setItem(CK_QUEUE, JSON.stringify(q));
    else localStorage.removeItem(CK_QUEUE);
    return true;
  } catch (_) { return false; }
}
function ckProblems() {
  try { return JSON.parse(localStorage.getItem(CK_PROBLEMS) || "[]"); } catch (_) { return []; }
}
/** Anything done with no internet that is not sent yet (app.js asks before signing out). */
function ckUnsent() { return ckQueue().length; }

function ckQueueNote() {
  const q = ckQueue(), probs = ckProblems();
  return `${q.length ? `<div class="note warn">📴 ${ckPlural(q.length, "change")} made with no internet
      ${q.length === 1 ? "is" : "are"} saved on this device, waiting to be sent.
      <button class="btn small ghost" type="button" id="ck-send">Send now</button></div>` : ""}
    ${probs.length ? `<div class="note ck-red"><b>Some things done with no internet could not be sent:</b>
      <ul>${probs.slice(-8).map((p) => `<li>${esc(p.what)}: ${esc(p.why)}</li>`).join("")}</ul>
      <button class="btn small ghost" type="button" id="ck-probs-ok">OK</button></div>` : ""}`;
}

async function ckPhotoPut(data) {
  const key = `/ck-photo/${Date.now()}-${Math.random().toString(36).slice(2)}`;
  const c = await caches.open(CK_PHOTOS);
  await c.put(key, new Response(data, { headers: { "Content-Type": "text/plain" } }));
  return key;
}
async function ckPhotoGet(key) {
  try { const r = await (await caches.open(CK_PHOTOS)).match(key); return r ? r.text() : ""; } catch (_) { return ""; }
}
async function ckPhotoDrop(key) {
  try { await (await caches.open(CK_PHOTOS)).delete(key); } catch (_) {}
}

/** Send what was saved with no internet, in the order it was done. */
/** mode: "" (say so and redraw), "quiet" (redraw the checklist open now), "view" (the page is being drawn: nothing) */
async function ckSync(mode = "") {
  if (CK.syncing || !token) return;
  if (!ckQueue().length) return;
  CK.syncing = true;
  let sent = 0, stopped = false;
  try {
    for (let q = ckQueue(); q.length; q = ckQueue()) {
      const it = q[0];
      if (it.user_id && state.me && it.user_id !== state.me.id) { q.shift(); ckQueuePut(q); continue; }
      try {
        const base = `/api/checklists/runs/${encodeURIComponent(it.run)}`;
        if (it.op === "answer") {
          await api(`${base}/answers/${encodeURIComponent(it.task)}`, { method: "PUT", body: it.body });
        } else if (it.op === "photo") {
          const data = await ckPhotoGet(it.key);
          if (data) await api(`${base}/answers/${encodeURIComponent(it.task)}/photos`, { method: "POST", body: { data, device_at: it.device_at } });
        } else if (it.op === "submit") {
          await api(`${base}/submit`, { method: "POST", body: it.body });
        }
        sent++;
      } catch (ex) {
        if (ex.offline || ex.status === 401 || !token) { stopped = true; break; }
        const probs = ckProblems();
        probs.push({ what: `${it.name || "Checklist"}${it.text ? `, "${it.text}"` : ""}${it.op === "submit" ? " (submit)" : it.op === "photo" ? " (photo)" : ""}`, why: ex.message });
        try { localStorage.setItem(CK_PROBLEMS, JSON.stringify(probs.slice(-20))); } catch (_) {}
      }
      if (it.op === "photo") await ckPhotoDrop(it.key);
      const now = ckQueue();
      if (now[0]?.qid === it.qid) now.shift();
      ckQueuePut(now);
    }
  } finally { CK.syncing = false; }
  if (sent && !mode) toast(`Back online: ${ckPlural(sent, "change")} sent`);
  if (stopped || !sent || mode === "view" || !state.me || !location.hash.startsWith("#checklist")) return;
  CK.offline = false;
  const el = document.activeElement;
  if (el && /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) && CK.box?.contains(el)) return; // do not interrupt typing
  if (CK.run && $("#ck-sections", CK.box)) ckRun(CK.box, CK.run.id).catch(() => {});
  else if (!mode) route();
}
// Back online: send what was kept (or, if the app was opened with no internet, start it properly).
window.addEventListener("online", () => {
  if (state.me) ckSync();
  else if (token && $("#app-view") && !$("#app-view").hidden) start().catch(() => {});
});

/** No internet: the checklists saved on this device. */
function ckOffline(box, runId = "") {
  CK.offline = true;
  const s = ckSnap();
  if (runId && s?.runs?.[runId]) return ckRun(box, runId, true);
  const runs = Object.values(s?.runs || {}).map(ckLocal);
  if (!runs.length) {
    box.innerHTML = `<div class="page-head"><h1>My Checklists</h1></div><div class="note warn">📴 No internet, and no
      checklists are saved on this device. Open the Checklist once while online to keep today's checklists here.</div>`;
    return;
  }
  box.innerHTML = `<div class="page-head"><h1>My Checklists</h1><span class="muted">${esc(s.loc_name)}</span></div>
    <div class="note warn">📴 No internet. These are your checklists saved on this device (${esc(when(new Date(s.at).toISOString()))}).
      Fill them in as usual: everything is sent, with the time you did it, when the internet is back.</div>
    ${ckQueueNote()}
    <div class="ck-cards">${runs.map((r) => ckRunCard(r, true)).join("")}</div>`;
  $("#ck-send", box)?.addEventListener("click", () => ckSync());
  $("#ck-probs-ok", box)?.addEventListener("click", () => { localStorage.removeItem(CK_PROBLEMS); ckOffline(box); });
  box.querySelectorAll("[data-run]").forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault();
    ckRun(box, a.dataset.run, true);
  }));
}

OFFLINE.push({ view: "checklist", label: "My Checklists", has: () => Object.keys(ckSnap()?.runs || {}).length > 0,
  brand: () => ckSnap()?.brand, show: (box) => ckOffline(box) });

/* ---------- Doing a checklist ---------- */
const ckTasks = (r) => (r.content?.sections || []).flatMap((s) => s.tasks);
const ckTask = (id) => ckTasks(CK.run).find((t) => t.id === id);

function ckCounts(r) {
  if (!r.content) {
    const c = r.counts || {};
    return { total: c.total || 0, answered: c.answered || 0, done: c.done || 0, not_done: c.not_done || 0,
      critical_left: 0, score: c.score || 0, max: c.max_score || 0 };
  }
  const c = { total: 0, answered: 0, done: 0, not_done: 0, critical_left: 0, score: 0, max: 0 };
  for (const t of ckTasks(r)) {
    const res = t.answer?.result, pts = t.points ?? 1;
    c.total++;
    c.max += pts;
    if (!res) { c.critical_left += t.critical ? 1 : 0; continue; }
    c.answered++;
    c[res]++;
    if (res === "done") c.score += pts;
  }
  return c;
}

function ckOutOfRange(t, v) {
  if (t.kind !== "number" || v === "" || v == null) return false;
  const n = parseFloat(String(v).replace(",", "."));
  return !isNaN(n) && ((t.min != null && n < t.min) || (t.max != null && n > t.max));
}

/** The same checks as the server, so a mistake shows at once (also with no internet). */
function ckCheck(t, result, value, comment, photos) {
  if (result !== "done" && result !== "not_done") return "Mark the task Done or Not done";
  if (result === "not_done") return comment ? "" : "Not done needs a comment: write why it was not done";
  value = String(value ?? "").trim();
  if (t.kind === "number") {
    if (value === "" || isNaN(parseFloat(value.replace(",", ".")))) return "Enter the number first";
    if (ckOutOfRange(t, value) && !comment) return `${value} is outside ${t.range}: add a comment on what was done about it`;
  }
  if (t.kind === "yesno" && !["yes", "no"].includes(value.toLowerCase())) return "Answer Yes or No";
  if (t.kind === "choice" && !t.choices.some((c) => c.toLowerCase() === value.toLowerCase())) return "Choose one of the answers";
  if (t.photo_required && !photos) return "This task needs a photo before it can be marked done";
  if (t.comment_required && !comment) return "This task needs a comment before it can be marked done";
  return "";
}

/** Put one change made with no internet on top of a checklist. */
function ckOverlay(r, it, me) {
  const t = ckTasks(r).find((x) => x.id === it.task);
  if (it.op === "answer" && t) {
    t.answer = { ...(t.answer || { photos: [], history: [] }), ...it.body, pending: true, by_name: me,
      done_at: ckClock(it.body.device_at), offline: false, out_of_range: ckOutOfRange(t, it.body.value) };
  } else if (it.op === "photo" && t) {
    t.answer = t.answer || { result: "", value: "", comment: "", repair: false, photos: [], history: [], pending: true };
    t.answer.photos = [...(t.answer.photos || []), "local:" + it.key];
  } else if (it.op === "submit") {
    r.local_submit = true;
  }
}

function ckFinish(r, offline) {
  const missed = offline && !r.submitted_at && r.status !== "sent_back" && Date.now() >= ckUtc(r.missed_at);
  if (r.local_submit || missed) r.can = { ...r.can, answer: false, submit: false, reassign: false };
  const c = ckCounts(r);
  if (r.local_submit) { r.status = c.not_done ? "issues" : "complete"; r.status_name = "Submitted: waiting to send"; }
  else if (missed) { r.status = "missed"; r.status_name = CK_STATUS.missed; }
  else if (r.status === "not_started" && c.answered) { r.status = "in_progress"; r.status_name = CK_STATUS.in_progress; }
  return r;
}

/** A checklist with what was done on this device (not sent yet) on top. */
function ckLocal(r, offline = true) {
  r = JSON.parse(JSON.stringify(r));
  const me = ckSnap()?.me || state.me?.name || "";
  for (const it of ckQueue().filter((x) => x.run === r.id)) ckOverlay(r, it, me);
  return ckFinish(r, offline);
}

async function ckRun(box, id, offline = false) {
  CK.box = box;
  let r = null;
  if (!offline) {
    try { r = await api(`/api/checklists/runs/${encodeURIComponent(id)}`); } catch (ex) { if (!ex.offline) throw ex; offline = true; }
  }
  if (offline) {
    r = ckSnap()?.runs?.[id];
    if (!r) {
      box.innerHTML = `<div class="note warn">📴 No internet, and this checklist is not saved on this device.</div>`;
      return;
    }
  } else ckKeepRun(r);
  CK.offline = offline;
  CK.run = ckLocal(r, offline);
  ckDrawRun(box);
  if (!offline && r.can.answer && !r.started_at) api(`/api/checklists/runs/${r.id}/start`, { method: "POST" }).catch(() => {});
}

function ckProgressHtml(r) {
  const c = ckCounts(r), pct = c.total ? Math.round(100 * c.answered / c.total) : 0;
  return `<div class="ck-bar" aria-hidden="true"><span style="width:${pct}%"></span></div>
    <div class="small"><b>${c.answered} of ${ckPlural(c.total, "task")}</b> answered${c.done ? ` · ${c.done} done` : ""}${c.not_done
      ? ` · <span class="bad-text">${c.not_done} not done</span>` : ""}${c.critical_left && r.can.answer ? ` · <span class="bad-text">${c.critical_left} critical left</span>` : ""}${r.kind === "inspection" && c.max
      ? ` · score <b>${c.score} / ${c.max}</b> (${Math.round(100 * c.score / c.max)}%)` : ""}</div>`;
}

function ckSubmittedHtml(r) {
  if (!r.submitted_at) return "";
  const rev = r.review === "approved" ? `✔ Signed off by ${esc(r.reviewed_by_name)}, ${esc(when(r.reviewed_at))}${r.review_note ? `: ${esc(r.review_note)}` : ""}`
    : "Waiting for a manager to review";
  return `<div class="note ck-ok">✅ Submitted by ${esc(r.submitted_by_name)} at ${esc(r.submitted)}${r.late ? ' <span class="bad-text">(after the due time)</span>' : ""}${r.initials
    ? ` · initials <b>${esc(r.initials)}</b>` : ""}
    ${r.has_signature && r.signature_id ? `<div><img class="ck-sig" alt="Signature" data-ck-photo="${esc(r.signature_id)}"></div>` : ""}
    <div class="small">${rev}</div></div>`;
}

function ckIssuesHtml(r) {
  return `<div class="note ck-red"><b>Needs attention (${r.issues.length})</b><ul class="ck-issue-list">${r.issues.map((i) =>
    `<li>${i.critical ? "🚩 " : ""}<a href="#" data-goto="${esc(i.task_id)}">${esc(i.text)}</a> <span class="small muted">(${esc(i.section)})</span>:
      <b>${esc(i.what.join(", "))}</b>${i.comment ? `. “${esc(i.comment)}”` : ""}</li>`).join("")}</ul></div>`;
}

function ckSectionHtml(s) {
  return `<section class="ck-sec-run"><h2>${esc(s.name)}</h2>${s.tasks.map(ckTaskHtml).join("")}</section>`;
}

function ckTaskHtml(t) {
  const r = CK.run, a = t.answer, res = a?.result || "", edit = r.can.answer;
  const flags = `${t.critical ? '<span class="ck-flag crit">🚩 Critical</span>' : ""}${t.photo_required ? '<span class="ck-flag">📷 Photo needed</span>' : ""}${t.comment_required
    ? '<span class="ck-flag">💬 Comment needed</span>' : ""}${t.range ? `<span class="ck-flag">${esc(t.range)}</span>` : ""}${r.kind === "inspection"
    ? `<span class="ck-flag">${ckPlural(t.points ?? 1, "point")}</span>` : ""}`;
  const how = t.instructions || (t.manual && !CK.offline) ? `<details class="ck-how"><summary>How to do it</summary>
    ${t.instructions ? `<div>${ckLines(t.instructions)}</div>` : ""}${t.manual && !CK.offline ? `<a href="${esc(t.manual.link)}">📘 ${esc(t.manual.title)}</a>` : ""}</details>` : "";
  let control;
  if (t.cleaning_id) {
    const open = CK.offline ? '<p class="small muted">Cleaning tasks need the internet: open it when you are back online.</p>'
      : `<a class="btn ${res ? "ghost small" : "primary"}" href="#cleaning/${esc(CK.loc)}/task/${esc(t.cleaning_id)}">🧽 ${res ? "Open the cleaning task" : "Open the cleaning task to do it"}</a>`;
    control = `${res ? `<div class="ck-ans ck-a-${res}"><b>${res === "done" ? "✓ Done" : "✗ Not done"}</b> <span class="small muted">(in the Cleaning Schedule)</span></div>
      ${a.comment ? `<div class="ck-said">💬 ${ckLines(a.comment)}</div>` : ""}` : `<p class="small muted">A Cleaning Schedule task, with before and after photos. It is ticked here when it is done there.</p>`}
      <div class="ck-ctl">${open}</div>`;
  } else if (edit) {
    const val = a?.value || "";
    const pick = (v) => `<button type="button" class="btn ck-pick ${res === "done" && val.toLowerCase() === v.toLowerCase() ? "on" : ""}" data-val="${esc(v)}">${esc(v)}</button>`;
    const done = `<button type="button" class="btn ck-done ${res === "done" ? "on" : ""}" data-res="done">✓ Done</button>`;
    const first = t.kind === "number" ? `<span class="ck-num"><input type="text" inputmode="decimal" class="ck-val" value="${esc(val)}" aria-label="Number"
        placeholder="${esc(t.unit || "Number")}">${t.unit ? `<span>${esc(t.unit)}</span>` : ""}</span>${done}`
      : t.kind === "yesno" ? pick("Yes") + pick("No") : t.kind === "choice" ? t.choices.map(pick).join("") : done;
    control = `<div class="ck-ctl">${first}<button type="button" class="btn ck-not ${res === "not_done" ? "on" : ""}" data-res="not_done">✗ Not done</button></div>
      <textarea class="ck-comment" rows="1" maxlength="2000" aria-label="Comment"
        placeholder="Comment${t.comment_required ? " (needed)" : " (needed if Not done)"}">${esc(a?.comment || "")}</textarea>
      <div class="ck-more"><label class="check small"><input type="checkbox" class="ck-repair" ${a?.repair ? "checked" : ""}> 🔧 Repair needed</label>
        <label class="btn small ghost ck-cam">📷 Add photo<input type="file" accept="image/*" capture="environment" hidden></label></div>`;
  } else if (res) {
    control = `<div class="ck-ans ck-a-${res}"><b>${res === "done" ? "✓ Done" : "✗ Not done"}</b>${a.value ? `: ${esc(a.value)}${t.kind === "number" && t.unit ? " " + esc(t.unit) : ""}` : ""}${a.out_of_range
      ? ` <span class="bad-text">(outside ${esc(t.range)})</span>` : ""}${a.repair ? ' <span class="ck-flag">🔧 Repair needed</span>' : ""}</div>
      ${a.comment ? `<div class="ck-said">💬 ${ckLines(a.comment)}</div>` : ""}`;
  } else {
    control = `<div class="ck-ans muted">Not answered</div>`;
  }
  const photos = (a?.photos || []).map((p) => `<img class="ck-thumb" alt="Photo" data-ck-photo="${esc(p)}">`).join("");
  const meta = res ? `<div class="small muted">${esc(a.by_name || "")}${a.done_at ? " · " + esc(a.done_at) : ""}${a.offline
    ? ` (done with no internet, sent at ${esc(a.at)})` : ""}${a.pending ? " · saved on this device, not sent yet" : ""}</div>` : "";
  const hist = (a?.history || []).map((h) => `<div class="small warn-text">✎ Corrected by ${esc(h.by)} at ${esc(h.at_clock)}: ${esc(h.reason)}
    (was ${h.old?.result === "done" ? "Done" : "Not done"}${h.old?.value ? " " + esc(h.old.value) : ""}${h.old?.comment ? `, “${esc(h.old.comment)}”` : ""})</div>`).join("");
  const fix = !CK.offline && r.can.correct && res && !t.cleaning_id ? `<button type="button" class="btn small ghost ck-fix">Correct…</button>` : "";
  return `<div class="ck-task${t.critical ? " crit" : ""}${res ? " ck-r-" + res : ""}" data-task="${esc(t.id)}">
    <div class="ck-task-top"><div class="ck-text">${esc(t.text)}</div>${fix}</div>
    ${flags ? `<div class="ck-flags">${flags}</div>` : ""}${how}${control}
    ${photos ? `<div class="ck-photos">${photos}</div>` : ""}${meta}${hist}</div>`;
}

function ckSubmitHtml() {
  return `<div class="panel ck-submit"><h2>Finish and submit</h2>
    <p class="small muted">Every task must be Done or Not done. The time is taken from the system when you submit; it cannot be typed in.</p>
    <div class="form-row"><label>Your initials<input id="ck-initials" maxlength="4" autocomplete="off" autocapitalize="characters" placeholder="e.g. SM"></label></div>
    <details class="ck-signbox"><summary>Or sign with your finger</summary>
      <canvas id="ck-sign" width="600" height="180" aria-label="Sign here"></canvas>
      <div><button type="button" class="btn small ghost" id="ck-sign-clear">Clear</button></div></details>
    <button type="button" class="btn primary wide" id="ck-submit">Submit checklist</button></div>`;
}

function ckDrawRun(box) {
  const r = CK.run, can = r.can, off = CK.offline;
  const top = off ? `<p><a href="#" id="ck-off-back">‹ My Checklists</a></p>`
    : `<div class="crumbs"><a href="#task-management">Task Management</a> › <a href="${ckHref()}">Checklist</a> › ${esc(r.name)}</div>`;
  box.innerHTML = `${top}
    <div class="page-head"><h1>${esc(r.name)}</h1>${ckBadge(r)}</div>
    <p class="muted ck-sub">${esc(r.kind_name)} · ${esc(niceDate(r.day))} · ${esc(r.user_name)}${(CK.st?.locations.length || 0) > 1 ? " · " + esc(r.location_name) : ""}
      · start ${esc(r.start)} · due by <b>${esc(r.due)}</b>${r.reassigned_by_name ? ` · given to ${esc(r.user_name)} by ${esc(r.reassigned_by_name)}` : ""}</p>
    ${off ? `<div class="note warn">📴 No internet. What you do is saved on this device with the time you did it, and sent when the internet is back.</div>` : ""}
    ${r.status === "sent_back" ? `<div class="note warn">↩️ <b>Sent back by ${esc(r.reviewed_by_name)}:</b> ${esc(r.review_note)}. Fix it and submit again.</div>` : ""}
    ${ckSubmittedHtml(r)}
    ${!off && (can.review || can.correct) && r.issues?.length ? ckIssuesHtml(r) : ""}
    ${!off && can.review ? `<div class="toolbar"><button class="btn primary" type="button" id="ck-approve">Sign off…</button>
      <button class="btn danger-ghost" type="button" id="ck-sendback">Send back…</button>
      <span class="small muted">Correct an entry with the Correct button next to it.</span></div>` : ""}
    ${!off && r.links?.length ? `<div class="ck-links"><span class="small muted">Also for this checklist:</span>
      ${r.links.map((l) => `<a class="btn small ghost" href="#${esc(l.page)}">${esc(l.name)}</a>`).join("")}</div>` : ""}
    <div class="ck-progress" id="ck-prog">${ckProgressHtml(r)}</div>
    <div id="ck-sections">${r.content.sections.map(ckSectionHtml).join("")}</div>
    ${can.submit ? ckSubmitHtml() : ""}
    ${!off ? `<div class="toolbar ck-foot">${can.reassign ? `<button class="btn ghost" type="button" id="ck-cover">Give this day's checklist to someone else…</button>` : ""}
      <span class="grow"></span><span class="small muted">Download:</span>
      <button class="btn small ghost" type="button" data-exp="pdf">PDF</button><button class="btn small ghost" type="button" data-exp="xlsx">Excel</button>
      <button class="btn small ghost" type="button" data-exp="csv">CSV</button></div>` : ""}`;
  $("#ck-off-back", box)?.addEventListener("click", (e) => { e.preventDefault(); ckOffline(box); });
  $("#ck-approve", box)?.addEventListener("click", ckApprove);
  $("#ck-sendback", box)?.addEventListener("click", ckSendBack);
  $("#ck-cover", box)?.addEventListener("click", () => ckCover().catch(ckFail));
  $("#ck-submit", box)?.addEventListener("click", () => ckSubmit(box));
  box.querySelectorAll("[data-exp]").forEach((b) => b.addEventListener("click", () => ckDownload(`/api/checklists/runs/${r.id}/export.${b.dataset.exp}`)));
  box.querySelectorAll("[data-goto]").forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault();
    box.querySelector(`.ck-task[data-task="${CSS.escape(a.dataset.goto)}"]`)?.scrollIntoView({ behavior: "smooth", block: "center" });
  }));
  const cv = $("#ck-sign", box);
  if (cv) {
    ckSignPad(cv);
    $("#ck-sign-clear", box).addEventListener("click", () => ckSignPad(cv, true));
  }
  ckWireTasks(box);
  box.querySelectorAll(".ck-comment").forEach(ckGrow);
  ckLoadPhotos(box);
}

function ckGrow(ta) {
  ta.style.height = "auto";
  ta.style.height = Math.min(ta.scrollHeight + 2, 240) + "px";
}

function ckWireTasks(box) {
  const secs = $("#ck-sections", box);
  secs.addEventListener("click", (e) => {
    const el = e.target.closest(".ck-task");
    if (!el) return;
    const b = e.target.closest("[data-res],[data-val]");
    if (b && CK.run.can.answer) {
      const res = b.dataset.res || "done";
      const val = b.dataset.val ?? $(".ck-val", el)?.value ?? "";
      ckAnswer(el, res, val);
      return;
    }
    if (e.target.closest(".ck-fix")) return ckCorrect(el.dataset.task);
    const img = e.target.closest("img.ck-thumb");
    if (img?.src) modal("Photo", `<img class="photo" src="${esc(img.src)}" alt="Photo">`, { wide: true });
  });
  secs.addEventListener("change", (e) => {
    const el = e.target.closest(".ck-task");
    if (!el || !CK.run.can.answer) return;
    if (e.target.matches("input[type=file]")) return ckAddPhoto(el, e.target);
    const comment = $(".ck-comment", el);
    if (e.target.matches(".ck-repair") && e.target.checked && !comment.value.trim()) {
      e.target.checked = false;
      comment.focus();
      toast("Write what needs repairing in the comment first", true);
      return;
    }
    const t = ckTask(el.dataset.task), a = t.answer;
    if (!a?.result) return; // kept until Done or Not done is pressed
    const value = t.kind === "number" ? $(".ck-val", el).value : a.value;
    if (comment.value.trim() === (a.comment || "") && $(".ck-repair", el).checked === !!a.repair && String(value).trim() === (a.value || "")) return;
    ckAnswer(el, a.result, value);
  });
  secs.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.matches(".ck-val")) {
      e.preventDefault();
      ckAnswer(e.target.closest(".ck-task"), "done", e.target.value);
    }
  });
  secs.addEventListener("input", (e) => { if (e.target.matches(".ck-comment")) ckGrow(e.target); });
}

function ckAnswer(el, result, value) {
  const t = ckTask(el.dataset.task);
  const comment = $(".ck-comment", el).value.trim(), repair = $(".ck-repair", el).checked;
  const err = ckCheck(t, result, value, comment, (t.answer?.photos || []).length);
  if (err) {
    toast(err, true);
    if (/comment/i.test(err)) $(".ck-comment", el).focus();
    else $(".ck-val", el)?.focus();
    return;
  }
  return ckSend({ op: "answer", task: t.id, text: t.text,
    body: { result, value: t.kind === "tick" ? "" : String(value).trim(), comment, repair, device_at: Date.now() } });
}

async function ckAddPhoto(el, input) {
  const file = input.files[0];
  input.value = "";
  if (!file) return;
  const t = ckTask(el.dataset.task);
  if ((t.answer?.photos || []).length >= 6) return toast("A task can have up to 6 photos", true);
  let data;
  try { data = await shrinkImage(file, 1600, "image/jpeg", 560000); } catch (ex) { return ckFail(ex); }
  return ckSend({ op: "photo", task: t.id, text: t.text, data, device_at: Date.now() });
}

/** Send a change now, or keep it on this device when there is no internet. Changes go one at a
    time, in order; anything waiting on this device goes first. */
function ckSend(item) {
  const r = CK.run;
  item = { ...item, run: r.id, name: r.name, qid: `${Date.now()}-${Math.random().toString(36).slice(2)}`,
    user_id: state.me?.id || ckSnap()?.user_id || "", device_at: item.device_at || item.body?.device_at || Date.now() };
  CK.chain = CK.chain.then(async () => {
    if (!CK.offline && !ckQueue().length) {
      try {
        ckApply(item, await ckDirect(item));
        return;
      } catch (ex) {
        if (!ex.offline) { toast(ex.message, true); return; }
        CK.offline = true;
        toast("No internet: saved on this device. It is sent when the internet is back.", true);
      }
    }
    if (item.op === "photo") {
      if (!("caches" in window)) return toast("No internet: this device cannot keep photos. Add it when back online.", true);
      try { item.key = await ckPhotoPut(item.data); } catch (_) { return toast("This device is full: the photo was not kept", true); }
      delete item.data;
    }
    if (!ckQueuePut([...ckQueue(), item])) return toast("This device is full: that was not saved. Free some space and try again.", true);
    if (CK.run?.id === item.run) {
      ckOverlay(CK.run, item, ckSnap()?.me || state.me?.name || "");
      ckFinish(CK.run, true);
      if (item.op === "submit") { ckDrawRun(CK.box); toast("Submitted on this device: it is sent when the internet is back"); }
      else ckRedrawTask(item.task);
    }
    if (state.me && navigator.onLine) ckSync("quiet");
  }).catch(ckFail);
  return CK.chain;
}

function ckDirect(item) {
  const base = `/api/checklists/runs/${encodeURIComponent(item.run)}`;
  if (item.op === "answer") return api(`${base}/answers/${encodeURIComponent(item.task)}`, { method: "PUT", body: item.body });
  if (item.op === "photo") return api(`${base}/answers/${encodeURIComponent(item.task)}/photos`, { method: "POST", body: { data: item.data, device_at: item.device_at } });
  return api(`${base}/submit`, { method: "POST", body: item.body });
}

function ckApply(item, out) {
  if (CK.run?.id !== item.run) return;
  if (item.op === "submit") {
    CK.run = ckLocal(out, false);
    ckKeepRun(CK.run);
    ckDrawRun(CK.box);
    toast(out.counts?.not_done ? "Submitted. Your manager has been told about the tasks not done." : "Submitted. Thank you!");
    CK.box.scrollIntoView?.({ behavior: "smooth" });
    return;
  }
  const t = ckTask(item.task);
  if (!t) return;
  if (item.op === "answer") {
    t.answer = out.answer;
    Object.assign(CK.run, { counts: out.counts, status: out.status, status_name: CK_STATUS[out.status], started_at: out.started_at });
    if (item.body.result === "not_done" && t.critical) toast("Critical item not done: your manager has been told");
  } else {
    t.answer = t.answer || { result: "", value: "", comment: "", repair: false, history: [] };
    t.answer.photos = out.photos;
    toast("Photo added");
  }
  ckKeepRun(CK.run);
  ckRedrawTask(item.task);
}

function ckRedrawTask(id) {
  const box = CK.box, t = ckTask(id);
  const el = box.querySelector(`.ck-task[data-task="${CSS.escape(id)}"]`);
  if (el && t) {
    const typed = $(".ck-comment", el)?.value;
    el.outerHTML = ckTaskHtml(t);
    const now = box.querySelector(`.ck-task[data-task="${CSS.escape(id)}"]`);
    const ta = $(".ck-comment", now);
    if (ta && !t.answer?.result && typed) ta.value = typed; // a comment typed before Done or Not done
    if (ta) ckGrow(ta);
    ckLoadPhotos(now);
  }
  const p = $("#ck-prog", box);
  if (p) p.innerHTML = ckProgressHtml(CK.run);
  const b = box.querySelector(".page-head .ck-st");
  if (b) b.outerHTML = ckBadge(CK.run);
}

async function ckBlob(url) {
  if (CK.imgs.has(url)) return CK.imgs.get(url);
  try {
    const res = await api(url);
    const u = URL.createObjectURL(await res.blob());
    CK.imgs.set(url, u);
    return u;
  } catch (_) { return ""; }
}

/** Photos need the sign-in, so they are fetched and shown from memory. */
async function ckLoadPhotos(el) {
  if (!el) return;
  for (const img of el.querySelectorAll("img[data-ck-photo]:not([src]), img[data-ck-src]:not([src])")) {
    const p = img.dataset.ckPhoto;
    let src = "";
    if (p?.startsWith("local:")) src = await ckPhotoGet(p.slice(6));
    else if (!CK.offline) src = await ckBlob(img.dataset.ckSrc || `/api/checklists/runs/${CK.run.id}/photos/${p}`);
    if (src) img.src = src;
    else { img.alt = "📷"; img.classList.add("ck-nophoto"); }
  }
}

function ckSignPad(cv, clear = false) {
  const g = cv.getContext("2d");
  g.fillStyle = "#fff";
  g.fillRect(0, 0, cv.width, cv.height);
  cv.drawn = false;
  if (clear) return;
  g.lineWidth = 3;
  g.lineCap = g.lineJoin = "round";
  g.strokeStyle = "#111";
  let down = false;
  const pt = (e) => {
    const b = cv.getBoundingClientRect();
    return [(e.clientX - b.left) * cv.width / b.width, (e.clientY - b.top) * cv.height / b.height];
  };
  cv.addEventListener("pointerdown", (e) => { down = true; cv.setPointerCapture(e.pointerId); g.beginPath(); g.moveTo(...pt(e)); });
  cv.addEventListener("pointermove", (e) => { if (!down) return; g.lineTo(...pt(e)); g.stroke(); cv.drawn = true; });
  const up = () => { down = false; };
  cv.addEventListener("pointerup", up);
  cv.addEventListener("pointercancel", up);
}

function ckSubmit(box) {
  const r = CK.run, left = ckTasks(r).filter((t) => !t.answer?.result).sort((a, b) => b.critical - a.critical);
  if (left.length) {
    toast(`${ckPlural(left.length, "task")} still to mark Done or Not done${left[0].critical ? " (critical first)" : ""}: ${left.slice(0, 3).map((t) => t.text).join("; ")}`, true);
    box.querySelector(`.ck-task[data-task="${CSS.escape(left[0].id)}"]`)?.scrollIntoView({ behavior: "smooth", block: "center" });
    return;
  }
  for (const t of ckTasks(r)) {
    const a = t.answer, err = ckCheck(t, a.result, a.value, a.comment, (a.photos || []).length);
    if (err) {
      toast(`"${t.text}": ${err}`, true);
      box.querySelector(`.ck-task[data-task="${CSS.escape(t.id)}"]`)?.scrollIntoView({ behavior: "smooth", block: "center" });
      return;
    }
  }
  const initials = $("#ck-initials", box).value.replace(/[^A-Za-z]/g, "").toUpperCase().slice(0, 4);
  const cv = $("#ck-sign", box), signature = cv?.drawn ? cv.toDataURL("image/png") : null;
  if (!initials && !signature) {
    toast("Add your initials or sign first", true);
    $("#ck-initials", box).focus();
    return;
  }
  const c = ckCounts(r);
  ckForm("Submit this checklist?", `<p class="span2">${c.done} done${c.not_done ? `, <b class="bad-text">${c.not_done} not done</b> (your manager is told)` : ""}.
      Once submitted it cannot be changed; a manager can correct an entry, with a reason.</p>`, "Submit",
  () => { ckSend({ op: "submit", body: { initials, signature, device_at: Date.now() } }); });
}

/* ---------- Review: sign off, send back, correct, give to someone else ---------- */
async function ckReviewed(p, msg) {
  CK.run = ckLocal(await p, false);
  toast(msg);
  ckDrawRun(CK.box);
}

function ckApprove() {
  const r = CK.run;
  ckForm(`Sign off: ${r.name}`, `<p class="span2 small muted">${r.issues?.length ? `${ckPlural(r.issues.length, "item")} need${r.issues.length === 1 ? "s" : ""} attention (at the top). ` : ""}Your name and the time are recorded.</p>
    <label class="span2">Note <span class="opt">(optional)</span><textarea name="note" rows="2" maxlength="1000"></textarea></label>`, "Sign off",
  (f) => ckReviewed(api(`/api/checklists/runs/${r.id}/approve`, { method: "POST", body: { note: f.note.value } }), "Signed off"));
}

function ckSendBack() {
  const r = CK.run;
  ckForm(`Send back: ${r.name}`, `<p class="span2 small muted">${esc(r.user_name)} gets it back with your reason, to fix and submit again.</p>
    <label class="span2">Reason<textarea name="reason" rows="3" maxlength="1000" required placeholder="e.g. The walk-in temperature needs a photo of the thermometer"></textarea></label>`, "Send back",
  (f) => {
    if (!f.reason.value.trim()) throw new Error("Give the reason");
    return ckReviewed(api(`/api/checklists/runs/${r.id}/send-back`, { method: "POST", body: { reason: f.reason.value } }), "Sent back: they have been told");
  }, { danger: true });
}

function ckCorrect(taskId) {
  const r = CK.run, t = ckTask(taskId), a = t.answer;
  const opts = (list) => list.map((v) => `<option ${String(a.value).toLowerCase() === v.toLowerCase() ? "selected" : ""}>${esc(v)}</option>`).join("");
  const value = t.kind === "number" ? `<label class="span2">Number${t.unit ? ` (${esc(t.unit)})` : ""}<input name="val" inputmode="decimal" value="${esc(a.value)}"></label>`
    : t.kind === "yesno" ? `<label class="span2">Answer<select name="val">${opts(["Yes", "No"])}</select></label>`
    : t.kind === "choice" ? `<label class="span2">Answer<select name="val">${opts(t.choices)}</select></label>` : "";
  ckForm(`Correct: ${t.text}`, `<fieldset class="span2"><legend>Result</legend>
      <label class="check"><input type="radio" name="result" value="done" ${a.result === "done" ? "checked" : ""}> Done</label>
      <label class="check"><input type="radio" name="result" value="not_done" ${a.result === "not_done" ? "checked" : ""}> Not done</label></fieldset>
    ${value}
    <label class="span2">Comment<textarea name="comment" rows="2" maxlength="2000">${esc(a.comment)}</textarea></label>
    <label class="check span2"><input type="checkbox" name="repair" ${a.repair ? "checked" : ""}> 🔧 Repair needed</label>
    <label class="span2">Reason for the correction<input name="reason" maxlength="500" required placeholder="e.g. Ticked the wrong box"></label>
    <p class="span2 small muted">The first entry stays in the record, with your name, the time and the reason.</p>`, "Save correction",
  (f, form) => {
    if (!f.reason.value.trim()) throw new Error("Give the reason for the correction");
    return ckReviewed(api(`/api/checklists/runs/${r.id}/answers/${encodeURIComponent(t.id)}/correct`, { method: "PUT",
      body: { result: ckChecked(form, "result")[0] || "", value: form.querySelector("[name=val]")?.value || "",
        comment: f.comment.value, repair: f.repair.checked, reason: f.reason.value } }), "Corrected");
  });
}

async function ckCover() {
  const r = CK.run;
  const people = (await api(`/api/checklists/people?${ckQ({ location_id: r.location_id, checklist_id: r.checklist_id })}`)).filter((p) => p.id !== r.user_id);
  if (!people.length) return toast("There is nobody else at this location to give it to", true);
  ckForm(`Give to someone else: ${r.name}`, `<p class="span2 small muted">Only ${esc(niceDate(r.day))}. ${esc(r.user_name)} is told it was given to someone else, and the new person that it is theirs.</p>
    <label class="span2">Who does it<select name="who">${people.map((p) => `<option value="${esc(p.id)}">${esc(p.name)} (${esc(p.role_name)})</option>`).join("")}</select></label>`,
  "Give it to them", async (f) => {
    await api(`/api/checklists/assignments/${encodeURIComponent(r.assignment_id)}/cover`, { method: "POST",
      body: { location_id: r.location_id, day: r.day, user_id: f.who.value } });
    toast("Done: they have been told");
    ckRun(CK.box, r.id);
  });
}

/* ---------- Manager: today, records and the dashboard ---------- */
function ckRunRow(r, o = {}) {
  const c = ckCounts(r);
  return `<tr>${o.day ? `<td data-label="Date">${esc(niceDate(r.day))}</td>` : ""}${o.loc ? `<td data-label="Location">${esc(r.location_name)}</td>` : ""}
    <td data-label="Checklist"><a href="#checklist/${encodeURIComponent(r.location_id)}/run/${encodeURIComponent(r.id)}">${esc(r.name)}</a><div class="sub">${esc(r.kind_name)}</div></td>
    <td data-label="Person">${esc(r.user_name)}${r.reassigned_by_name ? `<div class="sub">given by ${esc(r.reassigned_by_name)}</div>` : ""}</td>
    <td data-label="Start to due">${esc(r.start)} to ${esc(r.due)}</td>
    <td data-label="Status">${ckBadge(r)}${r.late ? '<div class="sub bad-text">submitted late</div>' : ""}</td>
    <td data-label="Answered">${c.answered} of ${c.total}${c.not_done ? ` <span class="bad-text">· ${c.not_done} not done</span>` : ""}${r.kind === "inspection" && c.max
      ? `<div class="sub">score ${c.score} / ${c.max}</div>` : ""}</td>
    <td data-label="Submitted">${r.submitted_at ? `${esc(r.submitted)}<div class="sub">${esc(r.review_name)}${r.review === "approved" ? " by " + esc(r.reviewed_by_name) : ""}</div>` : "—"}</td></tr>`;
}

const ckRunTable = (rows, o = {}) => `<table class="cards"><thead><tr>${o.day ? "<th>Date</th>" : ""}${o.loc ? "<th>Location</th>" : ""}
  <th>Checklist</th><th>Person</th><th>Start to due</th><th>Status</th><th>Answered</th><th>Submitted</th></tr></thead>
  <tbody>${rows.map((r) => ckRunRow(r, o)).join("")}</tbody></table>`;

async function ckToday(body, day = "") {
  const d = await api(`/api/checklists/today?${ckQ({ location_id: CK.loc, day })}`);
  const order = ["overdue", "not_started", "in_progress", "sent_back", "issues", "complete", "missed"];
  const tone = (k) => k === "overdue" || k === "missed" ? "bad" : k === "issues" || k === "sent_back" ? "warn" : "";
  body.innerHTML = `<div class="toolbar"><label class="inline">Day <input type="date" id="ck-day" value="${esc(d.day)}"></label>
      ${d.day !== d.today ? `<a class="btn small ghost" href="${ckHref("today")}">Back to today</a>` : ""}</div>
    ${d.waiting.length ? `<h2 class="ck-h">Waiting for your review <span class="count">${d.waiting.length}</span></h2>
      <div class="table-wrap">${ckRunTable(d.waiting, { day: true })}</div>` : ""}
    <h2 class="ck-h">${d.day === d.today ? "Today" : esc(niceDate(d.day))}</h2>
    ${d.runs.length ? `<div class="stats">${order.filter((k) => d.counts[k]).map((k) =>
      `<div class="stat static ${tone(k)}"><b>${d.counts[k]}</b><span>${CK_STATUS[k]}</span></div>`).join("")}</div>
      <div class="table-wrap">${ckRunTable(d.runs)}</div>`
    : `<div class="table-wrap"><div class="empty">No checklists ${d.day === d.today ? "today" : "on this day"}.
      Publish a checklist and give it to people from the <a href="${ckHref("lists")}">Checklists</a> tab.</div></div>`}`;
  $("#ck-day", body).addEventListener("change", (e) => { if (e.target.value) location.hash = ckHref("today", e.target.value); });
}

const ckExportButtons = () => `<span class="small muted">Download:</span>
  <button class="btn small ghost" type="button" data-exp="pdf">PDF</button><button class="btn small ghost" type="button" data-exp="xlsx">Excel</button>
  <button class="btn small ghost" type="button" data-exp="csv">CSV</button>`;

async function ckRecords(body) {
  const f = CK.filters;
  if (f.location_id !== "all" || !CK.home.can.oversee) f.location_id = CK.loc;
  const q = () => ckQ({ location_id: f.location_id, date_from: f.date_from, date_to: f.date_to, checklist_id: f.checklist_id,
    user_id: f.user_id, status: f.status, review: f.review });
  const d = await api(`/api/checklists/records?${q()}`);
  const opt = (v, label, cur) => `<option value="${esc(v)}" ${v === (cur || "") ? "selected" : ""}>${esc(label)}</option>`;
  body.innerHTML = `<div class="toolbar ck-filters">
      ${CK.home.can.oversee ? `<select name="location_id" aria-label="Locations">${opt(CK.loc, "This location", f.location_id)}${opt("all", "All my locations", f.location_id)}</select>` : ""}
      <label class="inline small">From <input type="date" name="date_from" value="${esc(f.date_from || "")}"></label>
      <label class="inline small">To <input type="date" name="date_to" value="${esc(f.date_to || "")}"></label>
      <select name="checklist_id" aria-label="Checklist">${opt("", "All checklists", f.checklist_id)}${d.checklists.map((c) => opt(c.id, c.name, f.checklist_id)).join("")}</select>
      <select name="user_id" aria-label="Person">${opt("", "Everyone", f.user_id)}${d.people.map((p) => opt(p.id, p.name, f.user_id)).join("")}</select>
      <select name="status" aria-label="Status">${opt("", "Any status", f.status)}${Object.entries(d.statuses).map(([k, v]) => opt(k, v, f.status)).join("")}</select>
      <select name="review" aria-label="Review">${opt("", "Any review", f.review)}${opt("waiting", "Waiting for review", f.review)}${opt("approved", "Signed off", f.review)}</select>
      ${Object.keys(f).some((k) => k !== "location_id" && f[k]) ? `<button class="btn small ghost" type="button" id="ck-clear">Clear</button>` : ""}</div>
    <div class="toolbar"><span class="small muted">${ckPlural(d.rows.length, "checklist")}${f.date_from || f.date_to ? "" : " in the last 7 days"}.
      Records are kept ${d.keep_days} days.</span><span class="grow"></span>${d.rows.length ? ckExportButtons() : ""}</div>
    <div class="table-wrap">${d.rows.length ? ckRunTable(d.rows, { day: true, loc: f.location_id === "all" }) : `<div class="empty">No checklists match.</div>`}</div>`;
  body.querySelectorAll(".ck-filters [name]").forEach((el) => el.addEventListener("change", () => {
    f[el.name] = el.value;
    ckRecords(body).catch(ckFail);
  }));
  $("#ck-clear", body)?.addEventListener("click", () => { CK.filters = { location_id: f.location_id }; ckRecords(body).catch(ckFail); });
  body.querySelectorAll("[data-exp]").forEach((b) => b.addEventListener("click", () => ckDownload(`/api/checklists/records/export.${b.dataset.exp}?${q()}`)));
}

async function ckDashboard(body) {
  const f = CK.dash;
  const d = await api(`/api/checklists/dashboard?${ckQ({ location_id: f.scope === "here" ? CK.loc : "all", date_from: f.date_from, date_to: f.date_to })}`);
  const pct = (v) => v == null ? "—" : `${v}%`;
  const t = d.total;
  const cols = (s) => `<td data-label="Due">${s.due}</td><td data-label="Completed">${pct(s.rate)}<div class="sub">${s.submitted} of ${s.due}</div></td>
    <td data-label="On time">${pct(s.on_time)}${s.late ? `<div class="sub">${s.late} late</div>` : ""}</td>
    <td data-label="Missed" class="${s.missed ? "bad-text" : ""}">${s.missed}</td><td data-label="Overdue now" class="${s.overdue ? "warn-text" : ""}">${s.overdue}</td>
    <td data-label="Critical not done or missed" class="${s.critical_total ? "bad-text" : ""}">${s.critical_total}</td>
    <td data-label="Waiting for review">${s.waiting_review}</td><td data-label="Inspection score">${pct(s.score_pct)}</td>`;
  const head = `<th>Due</th><th>Completed</th><th>On time</th><th>Missed</th><th>Overdue now</th><th>Critical not done or missed</th><th>Waiting for review</th><th>Inspection score</th>`;
  body.innerHTML = `<div class="toolbar ck-filters">
      <select name="scope" aria-label="Locations"><option value="all">All my locations</option><option value="here" ${f.scope === "here" ? "selected" : ""}>This location</option></select>
      <label class="inline small">From <input type="date" name="date_from" value="${esc(f.date_from || d.date_from)}"></label>
      <label class="inline small">To <input type="date" name="date_to" value="${esc(f.date_to || d.date_to)}"></label></div>
    <p class="small muted">${esc(niceDate(d.date_from))} to ${esc(niceDate(d.date_to))}. Counts the checklists that were due by now. Records are kept ${d.keep_days} days.</p>
    <div class="stats">
      <div class="stat static ${t.rate != null && t.rate < 90 ? "warn" : ""}"><b>${pct(t.rate)}</b><span>completed (${t.submitted} of ${t.due})</span></div>
      <div class="stat static"><b>${pct(t.on_time)}</b><span>on time</span></div>
      <div class="stat static ${t.critical_total ? "bad" : ""}"><b>${t.critical_total}</b><span>critical items not done or missed</span></div>
      <div class="stat static ${t.missed ? "bad" : ""}"><b>${t.missed}</b><span>missed</span></div>
      <div class="stat static ${t.overdue ? "warn" : ""}"><b>${t.overdue}</b><span>overdue now</span></div>
      <div class="stat static ${t.waiting_review ? "warn" : ""}"><b>${t.waiting_review}</b><span>waiting for review</span></div>
      ${t.score_pct != null ? `<div class="stat static"><b>${t.score_pct}%</b><span>inspection score</span></div>` : ""}</div>
    <h2 class="ck-h">By location</h2>
    <div class="table-wrap"><table class="cards"><thead><tr><th>Location</th>${head}</tr></thead><tbody>${d.locations.map((l) =>
      `<tr><td data-label="Location"><a href="#checklist/${encodeURIComponent(l.id)}/today">${esc(l.name)}</a><div class="sub">${esc(l.brand_name)}</div></td>${cols(l)}</tr>`).join("")}</tbody></table></div>
    <h2 class="ck-h">By checklist</h2>
    ${d.checklists.length ? `<div class="table-wrap"><table class="cards"><thead><tr><th>Checklist</th>${head}</tr></thead><tbody>${d.checklists.map((c) =>
      `<tr><td data-label="Checklist">${esc(c.name)}<div class="sub">${esc(c.location_name)}</div></td>${cols(c)}</tr>`).join("")}</tbody></table></div>`
    : `<div class="table-wrap"><div class="empty">No checklists in these days.</div></div>`}`;
  body.querySelectorAll(".ck-filters [name]").forEach((el) => el.addEventListener("change", () => {
    f[el.name] = el.value;
    ckDashboard(body).catch(ckFail);
  }));
}

/* ---------- Repairs, alerts and locked items ---------- */
async function ckRepairs(body) {
  const list = await api(`/api/checklists/repairs?${ckQ({ location_id: CK.loc, status: CK.repairs })}`);
  const opt = (v, l) => `<option value="${v}" ${CK.repairs === v ? "selected" : ""}>${l}</option>`;
  body.innerHTML = `<div class="toolbar"><select id="ck-rs" aria-label="Show">${opt("open", "Open")}${opt("fixed", "Fixed")}${opt("all", "All")}</select>
      <span class="small muted">A task marked 🔧 Repair needed on a checklist comes here, with its comment and photos.</span></div>
    ${list.length ? `<div class="ck-cards">${list.map((x) => `<div class="card ck-card ck-rep-${esc(x.status)}">
      <div class="ck-card-top"><b>${esc(x.what)}</b><span class="badge ${x.status === "open" ? "cash-yellow" : "on"}">${x.status === "open" ? "Open" : "Fixed"}</span></div>
      ${x.note ? `<div>💬 ${ckLines(x.note)}</div>` : ""}
      ${x.photos.length ? `<div class="ck-photos">${x.photos.map((p) => `<img class="ck-thumb" alt="Photo"
        data-ck-src="/api/checklists/repairs/${encodeURIComponent(x.id)}/photos/${encodeURIComponent(p)}?location_id=${encodeURIComponent(CK.loc)}">`).join("")}</div>` : ""}
      <div class="small muted">From ${x.source === "checklist" ? `<a href="${ckHref("run", x.source_id)}">${esc(x.source_name)}</a>` : esc(x.source_name)}
        · ${esc(x.created_by_name)} · ${esc(when(x.created_at))}</div>
      ${x.status === "fixed" ? `<div class="small">✔ Fixed by ${esc(x.fixed_by_name)}, ${esc(when(x.fixed_at))}${x.fixed_note ? `: ${esc(x.fixed_note)}` : ""}</div>` : ""}
      <div class="row-actions left">${x.status === "open" ? `<button class="btn small primary" type="button" data-fixed="${esc(x.id)}">Mark fixed…</button>`
        : `<button class="btn small ghost" type="button" data-reopen="${esc(x.id)}">Open again</button>`}</div></div>`).join("")}</div>`
    : `<div class="table-wrap"><div class="empty">No ${CK.repairs === "all" ? "" : CK.repairs === "open" ? "open " : "fixed "}repairs.</div></div>`}`;
  $("#ck-rs", body).addEventListener("change", (e) => { CK.repairs = e.target.value; ckRepairs(body).catch(ckFail); });
  const put = (id, status, note = "") => api(`/api/checklists/repairs/${encodeURIComponent(id)}`, { method: "PUT", body: { location_id: CK.loc, status, note } });
  body.querySelectorAll("[data-fixed]").forEach((b) => b.addEventListener("click", () => ckForm("Mark fixed",
    `<label class="span2">What was done <span class="opt">(optional)</span><textarea name="note" rows="2" maxlength="1000"></textarea></label>`, "Mark fixed",
    async (f) => { await put(b.dataset.fixed, "fixed", f.note.value); toast("Marked fixed"); route(); })));
  body.querySelectorAll("[data-reopen]").forEach((b) => b.addEventListener("click", async () => {
    try { await put(b.dataset.reopen, "open"); toast("Open again"); route(); } catch (ex) { ckFail(ex); }
  }));
  body.addEventListener("click", (e) => {
    const img = e.target.closest("img.ck-thumb");
    if (img?.src) modal("Photo", `<img class="photo" src="${esc(img.src)}" alt="Photo">`, { wide: true });
  });
  ckLoadPhotos(body);
}

const CK_SENT = { pending: "sending", sent: "sent", failed: "could not send", "not set up": "not set up yet", "no number": "no mobile number" };

function ckMethodsText(list) {
  const names = (list || []).map((m) => CK.home.methods[m]).filter(Boolean);
  return names.length ? `${names.join(" and ")}, and in the app` : "in the app only";
}

function ckReadyNote(emailReady, textReady) {
  if (emailReady && textReady) return "";
  const what = !emailReady && !textReady ? "Email and text messages are" : !emailReady ? "Email is" : "Text messages are";
  return `<div class="note warn small">${what} not set up for the app yet, so for now ${!emailReady && !textReady ? "alerts show" : "those alerts show"}
    in the app only. Whoever looks after the app turns ${!emailReady && !textReady ? "them" : "it"} on in Vercel (DEPLOY_VERCEL.md, step 12).</div>`;
}

/** The contact form for one person: their mobile number and how they are told. */
function ckContactFields(p) {
  const own = p.notify != null, has = (m) => (own ? p.notify : []).includes(m);
  return `<label class="span2">Mobile number <span class="opt">(for text messages)</span><input name="phone" inputmode="tel" maxlength="40" value="${esc(p.phone)}" placeholder="403-555-0123"></label>
    <fieldset class="span2"><legend>Besides the app, tell ${p.self ? "me" : "them"} by</legend>
      <label class="check"><input type="radio" name="mode" value="loc" ${own ? "" : "checked"}> What the location chose</label>
      <label class="check"><input type="radio" name="mode" value="own" ${own ? "checked" : ""}> ${p.self ? "My" : "Their"} own choice:</label>
      <div class="ck-own"><label class="check"><input type="checkbox" name="m" value="email" ${has("email") ? "checked" : ""}> Email${p.email ? ` (${esc(p.email)})` : ""}</label>
        <label class="check"><input type="checkbox" name="m" value="text" ${has("text") ? "checked" : ""}> Text message</label></div></fieldset>`;
}
const ckContactBody = (form) => ({ location_id: CK.loc, phone: form.elements.phone.value,
  notify: ckChecked(form, "mode")[0] === "own" ? ckChecked(form, "m") : null });

async function ckAlerts(body) {
  const [list, me] = await Promise.all([api(`/api/checklists/alerts?location_id=${CK.loc}`), api(`/api/checklists/me/contact?location_id=${CK.loc}`)]);
  const h = CK.home;
  const open = (a) => a.run_id ? `#checklist/${encodeURIComponent(a.location_id || CK.loc)}/run/${encodeURIComponent(a.run_id)}`
    : a.checklist_id && h.can.manage ? `#checklist/${encodeURIComponent(a.location_id || CK.loc)}/edit/${encodeURIComponent(a.checklist_id)}` : "";
  body.innerHTML = `<div class="toolbar"><span class="small muted">Alerts from the last 30 days.</span><span class="grow"></span>
      ${list.some((a) => !a.read) ? `<button class="btn small ghost" type="button" id="ck-readall">Mark all as read</button>` : ""}</div>
    ${list.length ? `<div class="table-wrap"><ul class="log ck-log">${list.map((a) => `<li class="${a.read ? "" : "unread"}">
      <span class="when">${esc(when(a.created_at))}</span><div>${CK_ICON[a.kind] || "🔔"} ${esc(a.message)}${open(a) ? ` <a href="${open(a)}">Open</a>` : ""}
      ${a.corporate ? ' <span class="badge role-admin">Corporate</span>' : ""}
      ${a.email || a.text ? `<div class="small muted">${[a.email ? `Email: ${CK_SENT[a.email] || a.email}` : "", a.text ? `Text: ${CK_SENT[a.text] || a.text}` : ""].filter(Boolean).join(" · ")}</div>` : ""}</div></li>`).join("")}</ul></div>`
    : `<div class="table-wrap"><div class="empty">No alerts.</div></div>`}
    <form class="panel ck-me" novalidate><h2>How I am told</h2>
      <p class="small muted">Alerts always show here in the app. Right now you also get them by: <b>${esc(ckMethodsText(me.methods))}</b>.</p>
      ${ckReadyNote(h.email_ready, h.text_ready)}
      <div class="grid">${ckContactFields({ ...me, self: true })}</div>
      <p class="error" hidden></p><div class="actions"><button class="btn primary" type="submit">Save</button></div></form>`;
  $("#ck-readall", body)?.addEventListener("click", async () => {
    try { await api("/api/checklists/alerts/read", { method: "POST", body: { location_id: CK.loc, all: true } }); route(); } catch (ex) { ckFail(ex); }
  });
  const form = $(".ck-me", body);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/checklists/me/contact", { method: "PUT", body: ckContactBody(form) });
      toast("Saved");
      ckAlerts(body).catch(ckFail);
    } catch (ex) { $(".error", form).textContent = ex.message; $(".error", form).hidden = false; }
  });
}

async function ckOverrides(body) {
  const list = await api(`/api/checklists/overrides?location_id=${CK.loc}`);
  body.innerHTML = `<p class="small muted">${CK.home.can.admin
    ? "Critical items locked by Corporate that a location changed or removed, with the manager's reason. You are told when each one is published."
    : "Critical items locked by Corporate that were changed or removed at this location, with the reason. Corporate sees this list."}</p>
    ${list.length ? `<div class="table-wrap"><table class="cards"><thead><tr><th>When</th><th>Location</th><th>Checklist</th><th>Item</th><th>What</th><th>Reason</th><th>By</th></tr></thead>
      <tbody>${list.map((o) => `<tr><td data-label="When">${esc(when(o.at))}</td><td data-label="Location">${esc(o.location_name)}</td>
        <td data-label="Checklist">${esc(o.checklist_name)}</td><td data-label="Item">🔒 ${esc(o.task_text)}</td><td data-label="What">${esc(o.what)}</td>
        <td data-label="Reason">${esc(o.reason)}</td><td data-label="By">${esc(o.by_name)}</td></tr>`).join("")}</tbody></table></div>`
    : `<div class="table-wrap"><div class="empty">No locked items have been changed.</div></div>`}`;
}

async function ckSettings(body) {
  const s = await api(`/api/checklists/settings?location_id=${CK.loc}`);
  const rank = ["staff", "supervisor", "manager", "owner"], mine = CK.home.role;
  const may = (p) => mine === "admin" || p.id === state.me.id || rank.indexOf(p.role) < rank.indexOf(mine);
  body.innerHTML = `<form class="panel" id="ck-methods" novalidate><h2>How people are told</h2>
      <p class="small muted">Reminders, overdue alerts, critical items not done and checklists sent back always show in the app.
        Choose what else this location uses. Each person can choose for themselves under Alerts.</p>
      ${Object.entries(s.all_methods).map(([k, v]) => `<label class="check"><input type="checkbox" name="m" value="${esc(k)}" ${s.methods.includes(k) ? "checked" : ""}> ${esc(v)}</label>`).join("")}
      ${ckReadyNote(s.email_ready, s.text_ready)}
      <div class="actions"><button class="btn primary" type="submit">Save</button>${s.updated_by_name ? `<span class="small muted">Last changed by ${esc(s.updated_by_name)}</span>` : ""}</div></form>
    <h2 class="ck-h">People at this location</h2>
    <div class="table-wrap"><table class="cards"><thead><tr><th>Name</th><th>Role</th><th>Email</th><th>Mobile</th><th>Told by</th><th></th></tr></thead><tbody>
      ${s.people.map((p) => `<tr><td data-label="Name">${esc(p.name)}</td><td data-label="Role"><span class="badge role-${esc(p.role)}">${esc(p.role_name)}</span></td>
        <td data-label="Email">${esc(p.email)}</td>
        <td data-label="Mobile">${p.phone ? esc(p.phone) + (p.text_ok ? "" : ' <span class="bad-text small">not a mobile number</span>') : '<span class="muted">none</span>'}</td>
        <td data-label="Told by">${p.notify == null ? "" : '<span class="small muted">own choice: </span>'}${esc(ckMethodsText(p.methods))}${p.methods.includes("text") && !p.text_ok ? '<div class="sub bad-text">no mobile number for texts</div>' : ""}</td>
        <td>${may(p) ? `<div class="row-actions"><button class="btn small ghost" type="button" data-person="${esc(p.id)}">Change…</button></div>` : ""}</td></tr>`).join("")}
    </tbody></table></div>`;
  $("#ck-methods", body).addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/checklists/settings", { method: "PUT", body: { location_id: CK.loc, methods: ckChecked(e.target, "m") } });
      toast("Saved");
      ckSettings(body).catch(ckFail);
    } catch (ex) { ckFail(ex); }
  });
  body.querySelectorAll("[data-person]").forEach((b) => b.addEventListener("click", () => {
    const p = s.people.find((x) => x.id === b.dataset.person);
    ckForm(`How ${p.name} is told`, ckContactFields({ ...p, self: p.id === state.me.id }), "Save", async (f, form) => {
      await api(p.id === state.me.id ? "/api/checklists/me/contact" : `/api/checklists/people/${encodeURIComponent(p.id)}/contact`, { method: "PUT", body: ckContactBody(form) });
      toast("Saved");
      ckSettings(body).catch(ckFail);
    });
  }));
}

/* ---------- Checklists: the list, templates and making a new one ---------- */
function ckContentHtml(content) {
  const kinds = CK.home.kinds;
  return (content?.sections || []).map((s) => `<h3 class="ck-h3">${esc(s.name)}</h3><ol class="ck-list">${(s.tasks || []).map((t) => {
    const crit = t.critical === true || /^(yes|y|true|1|x|critical)$/i.test(String(t.critical || ""));
    const range = t.kind === "number" && (t.min != null && t.min !== "" || t.max != null && t.max !== "")
      ? `: ${t.min ?? ""} to ${t.max ?? ""} ${t.unit || ""}` : "";
    return `<li>${t.locked ? "🔒 " : ""}${esc(t.text)}${crit ? ' <span class="ck-flag crit">Critical</span>' : ""}${t.photo_required && t.photo_required !== "No" ? " 📷" : ""}${t.comment_required && t.comment_required !== "No"
      ? " 💬" : ""}${t.kind && t.kind !== "tick" ? ` <span class="ck-flag">${esc(kinds[t.kind] || t.kind)}${esc(range)}${t.kind === "choice" ? ": " + esc((t.choices || []).join(", ")) : ""}</span>` : ""}${t.instructions
      ? `<div class="small muted">${ckLines(t.instructions)}</div>` : ""}</li>`;
  }).join("")}</ol>`).join("");
}

const ckStateBadge = (c) => c.status === "archived" ? '<span class="badge off">Removed</span>'
  : c.status === "draft" ? '<span class="badge cash-yellow">Draft: not published</span>'
  : `<span class="badge on">In use · version ${c.version}</span>`;

async function ckLists(body) {
  const d = await api(`/api/checklists/checklists?${ckQ({ location_id: CK.loc, archived: CK.archived })}`);
  const admin = CK.home.can.admin;
  const updates = d.checklists.filter((c) => c.template_update);
  body.innerHTML = `<div class="toolbar">
      <button class="btn primary" type="button" id="ck-new">+ New checklist</button>
      <a class="btn ghost" href="${ckHref("import")}">⬆ Import from Excel, CSV or PDF</a><span class="grow"></span>
</div>
    ${updates.map((c) => `<div class="note warn">📄 Corporate updated the template <b>${esc(c.template_name)}</b>.
      <a href="${ckHref("edit", c.id)}">Open ${esc(c.name)}</a> to bring in the changes.</div>`).join("")}
    <h2 class="ck-h">At this location</h2>
    ${d.checklists.length ? `<div class="table-wrap"><table class="cards"><thead><tr><th>Checklist</th><th>Status</th><th>Tasks</th><th>When</th><th>Who does it</th></tr></thead><tbody>
      ${d.checklists.map((c) => `<tr><td data-label="Checklist"><a href="${ckHref("edit", c.id)}"><b>${esc(c.name)}</b></a>
          <div class="sub">${esc(c.kind_name)}${c.template_id ? " · from a franchise template" : ""}</div></td>
        <td data-label="Status">${ckStateBadge(c)}${c.status === "active" && c.has_changes ? '<div class="sub warn-text">changes not published yet</div>' : ""}</td>
        <td data-label="Tasks">${c.tasks}</td>
        <td data-label="When">${esc(c.days_text)}${c.start_time ? `<div class="sub">${ckHm(c.start_time)} to ${ckHm(c.due_time)}</div>` : ""}</td>
        <td data-label="Who does it">${c.people.length ? esc(c.people.join(", ")) : '<span class="muted">nobody yet</span>'}</td></tr>`).join("")}</tbody></table></div>`
    : `<div class="table-wrap"><div class="empty">No checklists yet. Make one, import one from a file, or copy a franchise template below.</div></div>`}
    <label class="check small ck-arch"><input type="checkbox" id="ck-arch" ${CK.archived ? "checked" : ""}> Show removed checklists</label>
    <h2 class="ck-h">Franchise templates</h2>
    <p class="small muted">Made by Corporate for every location. Copy one here, then set it to fit this location.${admin ? "" : " Critical items locked by Corporate (🔒) need a reason to change."}</p>
    ${admin ? `<div class="toolbar"><button class="btn ghost" type="button" id="ck-new-tpl">+ New franchise template</button></div>` : ""}
    ${d.templates.length ? `<div class="table-wrap"><table class="cards"><thead><tr><th>Template</th><th>Version</th><th>Tasks</th><th></th></tr></thead><tbody>
      ${d.templates.map((c) => `<tr><td data-label="Template">${admin ? `<a href="${ckHref("edit", c.id)}"><b>${esc(c.name)}</b></a>` : `<b>${esc(c.name)}</b>`}<div class="sub">${esc(c.kind_name)}</div></td>
        <td data-label="Version">${c.version ? `Version ${c.version}` : '<span class="badge cash-yellow">Draft</span>'}${admin && c.version && c.has_changes ? '<div class="sub warn-text">changes not published yet</div>' : ""}</td>
        <td data-label="Tasks">${c.tasks}</td>
        <td><div class="row-actions">${admin ? "" : `<a class="btn small ghost" href="${ckHref("edit", c.id)}">Look</a>`}
          ${!c.version ? "" : c.copied_here ? '<span class="small muted">Copied here</span>' : `<button class="btn small primary" type="button" data-copy="${esc(c.id)}">Copy to this location</button>`}</div></td></tr>`).join("")}
      </tbody></table></div>` : `<div class="table-wrap"><div class="empty">No franchise templates yet.</div></div>`}`;
  $("#ck-new", body).addEventListener("click", () => ckNewDialog(false));
  $("#ck-new-tpl", body)?.addEventListener("click", () => ckNewDialog(true));
  $("#ck-arch", body).addEventListener("change", (e) => { CK.archived = e.target.checked; ckLists(body).catch(ckFail); });
  body.querySelectorAll("[data-blank]").forEach((b) => b.addEventListener("click", () => ckDownload(`/api/checklists/import-template.${b.dataset.blank}?kind=${b.dataset.kind || "opening"}`)));
  body.querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", () => ckCopyHere(b.dataset.copy)));
}

async function ckCopyHere(id) {
  try {
    const out = await api(`/api/checklists/checklists/${encodeURIComponent(id)}/copy`, { method: "POST", body: { location_id: CK.loc } });
    toast("Copied as a draft: set the days and times, then publish");
    location.hash = ckHref("edit", out.made[0].id);
  } catch (ex) { ckFail(ex); }
}

function ckNewDialog(template) {
  ckForm(template ? "New franchise template" : "New checklist", `<label class="span2">Name<input name="cname" maxlength="160" required placeholder="e.g. Opening checklist"></label>
    <label class="span2">Type<select name="kind">${Object.entries(CK.home.types).map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join("")}</select></label>
    <p class="span2 small muted">It starts as a draft. Add the sections and tasks${template ? "" : ", set the days and times"}, then publish it.</p>`, "Make the draft",
  async (f) => {
    if (!f.cname.value.trim()) throw new Error("Give it a name");
    const c = await api("/api/checklists/checklists", { method: "POST", body: { location_id: CK.loc, template, name: f.cname.value,
      kind: f.kind.value, content: { sections: [{ id: "", name: "Tasks", tasks: [] }] } } });
    location.hash = ckHref("edit", c.id);
  });
}

/* ---------- Import from Excel, CSV or PDF, with a preview ---------- */
function ckImport(body) {
  body.innerHTML = `<p><a href="${ckHref("lists")}">‹ All checklists</a></p>
    <div class="panel"><h2>Import a checklist</h2>
      <p>Choose an Excel (.xlsx), CSV or PDF file. You see a preview first: nothing is saved until you press <b>Make the draft</b>.</p>
      <p class="small muted">Start from an example and replace its made-up tasks with your own. The Excel and CSV files hold everything
        (one row per task, with the section, critical, photo required, number ranges and more). A PDF is read as a printed list:
        the name, then each section in capitals and one task per line.</p>
      ${[["opening", "Opening checklist"], ["closing", "Closing checklist"]].map(([k, n]) => `<div class="actions ex-files"><span class="small muted">${n} example:</span>
        ${[["xlsx", "Excel"], ["csv", "CSV"], ["pdf", "PDF"]].map(([f, l]) => `<button class="btn small ghost" type="button" data-blank="${f}" data-kind="${k}">${l}</button>`).join("")}</div>`).join("")}
      <label class="btn primary ck-file">Choose a file<input type="file" id="ck-file" hidden
        accept=".xlsx,.csv,.pdf,.txt,application/pdf,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"></label>
      <div id="ck-prev"></div></div>`;
  body.querySelectorAll("[data-blank]").forEach((b) => b.addEventListener("click", () => ckDownload(`/api/checklists/import-template.${b.dataset.blank}?kind=${b.dataset.kind || "opening"}`)));
  $("#ck-file", body).addEventListener("change", (e) => {
    const f = e.target.files[0];
    e.target.value = "";
    if (f) ckImportFile(body, f);
  });
}

async function ckImportFile(body, file) {
  const prev = $("#ck-prev", body);
  if (file.size > 4e6) return toast("That file is over 4 MB. Save it smaller, or split it, and try again.", true);
  prev.innerHTML = `<p class="muted">Reading ${esc(file.name)}…</p>`;
  let res;
  try {
    res = await fetch(`/api/checklists/import?${ckQ({ location_id: CK.loc, filename: file.name })}`, { method: "POST",
      headers: { Authorization: "Bearer " + token, "Content-Type": "application/octet-stream" }, body: file });
  } catch (_) {
    prev.innerHTML = "";
    return toast("No internet connection. Try again when you are back online.", true);
  }
  if (res.status === 401) return signedOut();
  const out = await res.json().catch(() => ({}));
  if (!res.ok) {
    prev.innerHTML = `<p class="error">${esc(typeof out.detail === "string" ? out.detail : "That file could not be read")}</p>`;
    return;
  }
  const n = out.sections.reduce((a, s) => a + s.tasks.length, 0);
  prev.innerHTML = `<h3 class="ck-h3">Preview: ${ckPlural(n, "task")} in ${ckPlural(out.sections.length, "section")}</h3>
    ${out.warnings.length ? `<div class="note warn small"><ul>${out.warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul></div>` : ""}
    <form class="grid" id="ck-imp" novalidate>
      <label>Name<input name="cname" maxlength="160" value="${esc(out.name)}"></label>
      <label>Type<select name="kind">${Object.entries(CK.home.types).map(([k, v]) => `<option value="${esc(k)}" ${k === out.kind ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
      ${CK.home.can.admin ? `<label class="check span2"><input type="checkbox" name="tpl"> Make it a franchise template (for every location)</label>` : ""}
      <div class="span2 ck-preview">${ckContentHtml(out)}</div>
      <p class="error span2" hidden></p>
      <div class="actions span2"><span class="small muted">You can change everything in the next step.</span><span class="grow"></span>
        <button class="btn primary" type="submit">Make the draft</button></div></form>`;
  const form = $("#ck-imp", prev);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = $(".error", form);
    try {
      if (!form.elements.cname.value.trim()) throw new Error("Give it a name");
      const c = await api("/api/checklists/checklists", { method: "POST", body: { location_id: CK.loc, template: !!form.elements.tpl?.checked,
        name: form.elements.cname.value, kind: form.elements.kind.value, content: { sections: out.sections } } });
      toast("Draft made: check it, set the days and times, then publish");
      location.hash = ckHref("edit", c.id);
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
}

/* ---------- The builder: settings, sections and tasks, publish, versions, who does it ---------- */
async function ckEdit(body, id) {
  const c = await api(`/api/checklists/checklists/${encodeURIComponent(id)}?location_id=${CK.loc}`);
  CK.ed = { c, sections: JSON.parse(JSON.stringify(c.draft.sections)), dirty: false };
  ckDrawEdit(body);
}

window.addEventListener("beforeunload", (e) => {
  if (CK.ed?.dirty && location.hash.includes("/edit/")) { e.preventDefault(); e.returnValue = ""; }
});
window.addEventListener("hashchange", () => {
  if (CK.ed?.dirty && !location.hash.includes("/edit/")) {
    toast("The changes you did not save to the checklist were left out", true);
    CK.ed.dirty = false;
  }
});

function ckDrawEdit(body) {
  const { c } = CK.ed, can = c.can;
  const head = `<p><a href="${ckHref("lists")}">‹ All checklists</a></p>
    <div class="page-head"><h2 class="ck-title">${c.template ? "Franchise template: " : ""}${esc(c.name)}</h2>${ckStateBadge(c)}${c.version && c.has_changes
      ? '<span class="badge cash-yellow">Changes not published</span>' : ""}</div>`;
  if (!can.edit) return ckTemplateLook(body, head);
  const tplNote = c.template_of ? (c.template_update ? `<div class="note warn">📄 Corporate updated the franchise template <b>${esc(c.template_of.name)}</b>
      (now version ${c.template_of.version}; this copy is from version ${c.template_version}).
      <button class="btn small primary" type="button" id="ck-pull">Bring in the changes</button> Your own tasks stay. Check the result, then publish.</div>`
    : `<p class="small muted">Copied from the franchise template <b>${esc(c.template_of.name)}</b> (version ${c.template_version}).${c.template_locked && !CK.home.can.admin
      ? ` ${ckPlural(c.template_locked, "critical item")} 🔒 locked by Corporate: changing one needs a reason, which Corporate sees.` : ""}</p>`) : "";
  const pending = c.pending.length ? `<div class="note warn"><b>🔒 Changes to locked items, sent to Corporate when you publish:</b><ul>${c.pending.map((p) =>
    `<li>${esc(p.text)}: ${esc(p.what)}. Reason: ${esc(p.reason)} (${esc(p.by)})</li>`).join("")}</ul></div>` : "";
  const insp = c.kind === "inspection";
  body.innerHTML = `${head}${tplNote}${pending}
    <form class="panel" id="ck-settings" novalidate><h2>Settings</h2>
      <div class="grid">
        <label>Name<input name="cname" maxlength="160" value="${esc(c.name)}"></label>
        <label>Type<select name="kind">${Object.entries(CK.home.types).map(([k, v]) => `<option value="${esc(k)}" ${k === c.kind ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
        <div class="span2"><span class="ck-lab">Repeats on</span>${ckDayBoxes("days", c.days)}</div>
        <label>Time to start<input type="time" name="start_time" value="${esc(c.start_time)}"></label>
        <label>Due by<input type="time" name="due_time" value="${esc(c.due_time)}"></label>
        <p class="span2 small muted">A due time after midnight (a closing checklist due at 1:00 AM) counts for the day before.
          ${c.template ? "For a template these are suggestions: each location sets its own." : "Each person can have their own times when you give it to them."}</p></div>
      <details class="ck-rem"><summary>Reminders and alerts</summary><div class="grid">
        <label>Remind before the due time (minutes)<input type="number" name="remind_before" min="0" max="1440" value="${c.remind_before}"></label>
        <label>If not started, remind again every (minutes, 0 = no)<input type="number" name="remind_again" min="0" max="1440" value="${c.remind_again}"></label>
        <label>Tell the owner if still overdue after (minutes, empty = never)<input type="number" name="owner_after" min="0" max="2880" value="${c.owner_after ?? ""}"></label>
        <label>Then tell the owner again every (minutes, 0 = once)<input type="number" name="owner_repeat" min="0" max="10080" value="${c.owner_repeat}"></label>
        <p class="span2 small muted">At the due time the manager (and the person doing it) is told it is overdue. When the day ends it is marked Missed.</p></div></details>
      <fieldset><legend>Links to other modules</legend>${Object.entries(CK.home.links).map(([k, l]) => `<label class="check"><input type="checkbox" name="links" value="${esc(k)}"
        ${c.links.includes(k) ? "checked" : ""}> ${esc(l.name)}${!l.ready ? ' <span class="small muted">(shows once that module is built)</span>' : !l.on
          ? ' <span class="small muted">(that module is not on at this location)</span>' : ""}</label>`).join("")}</fieldset></form>
    <div class="panel"><h2>Sections and tasks</h2>
      <p class="small muted">Drag ⋮⋮ or use the arrows to change the order; critical items show first in their section. Every task can take photos and a comment;
        Details sets what is required.${insp ? " Points: a task marked Done earns its points in the inspection score." : ""}</p>
      <div id="ck-secs"></div>
      <button class="btn ghost" type="button" id="ck-add-sec">+ Add section</button></div>
    <div class="actions sticky ck-bar-edit"><span id="ck-dirty" class="small"></span><span class="grow"></span>
      ${c.version && c.has_changes ? `<button class="btn ghost" type="button" id="ck-discard">Undo unpublished changes</button>` : ""}
      <button class="btn ghost" type="button" id="ck-save">Save draft</button>
      <button class="btn primary" type="button" id="ck-publish">${c.version ? "Publish changes" : "Publish"}</button></div>
    ${ckAssignPanel(c)}${c.template ? ckCopiesPanel(c) : ""}
    <div class="panel"><h2>Versions</h2>${c.versions.length ? `<ul class="log ck-versions">${c.versions.map((v) => `<li><span class="when">${esc(when(v.published_at))}</span>
        <div><b>Version ${v.number}</b>${v.number === c.version ? ' <span class="badge on">in use</span>' : ""} · ${esc(v.published_by_name)}
          <button class="btn small ghost" type="button" data-ver="${v.number}">Look</button>
          <div class="small muted">${esc(v.changes.join("; "))}</div></div></li>`).join("")}</ul>` : '<p class="muted">Not published yet.</p>'}</div>
    <div class="panel"><h2>Download or remove</h2><div class="toolbar">${ckExportButtons()}<span class="grow"></span>
        ${c.status !== "archived" ? `<button class="btn danger-ghost" type="button" id="ck-remove">${c.version ? "Remove from use…" : "Delete the draft…"}</button>` : ""}</div>
      <p class="small muted">The download is ${c.version ? "the version in use" : "the draft (it is not published yet)"}. Removing a published checklist keeps its records and versions.</p></div>`;
  ckSecsDraw();
  ckWireEdit(body);
}

/** A manager looking at a franchise template: read it, and copy it to the location. */
function ckTemplateLook(body, head) {
  const c = CK.ed.c, here = c.copies.some((x) => x.location_id === CK.loc);
  body.innerHTML = `${head}<div class="panel"><p class="muted">${esc(c.kind_name)} · ${ckPlural(c.tasks, "task")} · from Corporate</p>
    ${ckContentHtml(c.published || c.draft)}
    <div class="actions">${here ? '<span class="muted">Already copied to this location.</span>' : c.version
      ? `<button class="btn primary" type="button" id="ck-copy-here">Copy to this location</button>` : ""}
      <span class="grow"></span>${ckExportButtons()}</div></div>`;
  $("#ck-copy-here", body)?.addEventListener("click", () => ckCopyHere(c.id));
  body.querySelectorAll("[data-exp]").forEach((b) => b.addEventListener("click", () =>
    ckDownload(`/api/checklists/checklists/${c.id}/export.${b.dataset.exp}?location_id=${CK.loc}`)));
}

function ckAssignPanel(c) {
  if (c.template) return "";
  if (!c.can.assign) return `<div class="panel"><h2>Who does it</h2><p class="muted">Publish the checklist first, then give it to people by name.</p></div>`;
  return `<div class="panel"><h2>Who does it</h2>
    ${c.assignments.length ? `<div class="table-wrap"><table class="cards"><thead><tr><th>Person</th><th>Part</th><th>Days</th><th>Time</th><th></th></tr></thead><tbody>
      ${c.assignments.map((a) => `<tr><td data-label="Person">${esc(a.user_name)}${a.user_active ? "" : ' <span class="bad-text small">(no longer active)</span>'}</td>
        <td data-label="Part">${a.sections ? esc(a.section_names.join(", ")) : "Whole checklist"}</td>
        <td data-label="Days">${esc(a.days_text)}</td><td data-label="Time">${ckHm(a.start_time)} to ${ckHm(a.due_time)}</td>
        <td><div class="row-actions"><button class="btn small ghost" type="button" data-cover="${esc(a.id)}">Cover a day…</button>
          <button class="btn small ghost" type="button" data-asg="${esc(a.id)}">Change…</button>
          <button class="btn small danger-ghost" type="button" data-unasg="${esc(a.id)}">Remove</button></div></td></tr>`).join("")}</tbody></table></div>`
    : `<p class="muted">Nobody does this checklist yet.</p>`}
    <div class="actions"><button class="btn primary" type="button" id="ck-assign">+ Give it to someone</button></div>
    <p class="small muted">To split a long checklist, give each person their sections. Each person is told when it is theirs. Away for a day? Use Cover a day.</p></div>`;
}

function ckCopiesPanel(c) {
  return `<div class="panel"><h2>Locations using this template</h2>
    ${c.copies.length ? `<div class="table-wrap"><table class="cards"><thead><tr><th>Location</th><th>Their version</th><th>From template version</th></tr></thead><tbody>
      ${c.copies.map((x) => `<tr><td data-label="Location"><a href="#checklist/${encodeURIComponent(x.location_id)}/edit/${encodeURIComponent(x.id)}">${esc(x.location_name)}</a></td>
        <td data-label="Their version">${x.version ? `Version ${x.version}` : '<span class="badge cash-yellow">Draft</span>'}</td>
        <td data-label="From template version">${x.template_version}${x.template_version < c.version ? ' <span class="warn-text small">(not updated yet)</span>' : ""}</td></tr>`).join("")}</tbody></table></div>`
    : '<p class="muted">No location has a copy yet.</p>'}
    <div class="actions">${c.version ? `<button class="btn primary" type="button" id="ck-send-locs">Send to locations…</button>`
      : '<span class="muted">Publish it first, then send it to locations.</span>'}</div>
    <p class="small muted">When you publish a new version, each location's managers are told and can bring in the changes.</p></div>`;
}

function ckSecsDraw() {
  const box = $("#ck-secs", CK.box);
  if (!box) return;
  const s = CK.ed.sections;
  box.innerHTML = s.length ? s.map((sec, si) => `<div class="ck-sec" data-si="${si}">
      <div class="ck-sec-head"><input class="ck-sec-name" value="${esc(sec.name)}" maxlength="80" aria-label="Section name" placeholder="Section name, e.g. Front of house">
        <button type="button" class="btn small ghost" data-act="sup" ${si === 0 ? "disabled" : ""} aria-label="Move the section up">↑</button>
        <button type="button" class="btn small ghost" data-act="sdown" ${si === s.length - 1 ? "disabled" : ""} aria-label="Move the section down">↓</button>
        <button type="button" class="btn small danger-ghost" data-act="sdel">Remove</button></div>
      <ol class="ck-trows" data-si="${si}">${sec.tasks.map((t, ti) => ckTaskRow(t, si, ti)).join("")}</ol>
      <div class="ck-add-task"><input class="ck-new-task" maxlength="300" placeholder="Add a task: type it and press Enter" aria-label="New task">
        <button type="button" class="btn small ghost" data-act="tadd">+ Add</button></div></div>`).join("")
    : `<p class="muted">No sections yet: add one.</p>`;
  ckDirty();
}

function ckTaskRow(t, si, ti) {
  const last = si === CK.ed.sections.length - 1 && ti === CK.ed.sections[si].tasks.length - 1;
  return `<li class="ck-trow${t.critical ? " crit" : ""}" data-si="${si}" data-ti="${ti}">
    <span class="ck-grip" draggable="true" title="Drag to move" aria-hidden="true">⋮⋮</span>
    <input class="ck-ttext" value="${esc(t.text)}" maxlength="300" aria-label="Task" placeholder="What to do">
    <span class="ck-tflags">${t.locked ? '<span title="Locked by Corporate">🔒</span>' : ""}${t.critical ? '<span class="ck-flag crit">Critical</span>' : ""}${t.photo_required
      ? '<span title="Photo needed">📷</span>' : ""}${t.comment_required ? '<span title="Comment needed">💬</span>' : ""}${t.kind && t.kind !== "tick"
      ? `<span class="ck-flag">${esc(CK.home.kinds[t.kind])}</span>` : ""}${t.instructions ? '<span title="Has instructions">ℹ️</span>' : ""}${t.manual_id
      ? '<span title="Opens a manual">📘</span>' : ""}${t.override ? '<span class="ck-flag" title="Changed from Corporate\'s version">changed</span>' : ""}</span>
    <span class="ck-tbtns"><button type="button" class="btn small ghost" data-act="tmore">Details</button>
      <button type="button" class="btn small ghost" data-act="tup" ${si === 0 && ti === 0 ? "disabled" : ""} aria-label="Move up">↑</button>
      <button type="button" class="btn small ghost" data-act="tdown" ${last ? "disabled" : ""} aria-label="Move down">↓</button>
      <button type="button" class="btn small danger-ghost" data-act="tdel" aria-label="Remove the task">✕</button></span></li>`;
}

function ckDirty(on) {
  if (on) CK.ed.dirty = true;
  const el = $("#ck-dirty", CK.box);
  if (el) el.innerHTML = CK.ed.dirty ? '<span class="warn-text">Not saved yet</span>' : CK.ed.c.has_changes && CK.ed.c.version
    ? '<span class="muted">Saved as a draft: publish for staff to use it</span>' : "";
}

function ckMoveTask(si, ti, si2, ti2) {
  const s = CK.ed.sections, [t] = s[si].tasks.splice(ti, 1);
  if (si === si2 && ti < ti2) ti2--;
  s[si2].tasks.splice(Math.max(0, Math.min(ti2, s[si2].tasks.length)), 0, t);
  ckDirty(true);
  ckSecsDraw();
}

function ckAddTask(si, focus = true) {
  const sec = CK.box.querySelector(`.ck-sec[data-si="${si}"]`), inp = $(".ck-new-task", sec);
  const text = inp.value.trim();
  if (!text) return inp.focus();
  CK.ed.sections[si].tasks.push({ id: "", text, kind: "tick", choices: [], unit: "", min: null, max: null, critical: false,
    photo_required: false, comment_required: false, instructions: "", points: 1, manual_id: null });
  ckDirty(true);
  ckSecsDraw();
  if (focus) $(".ck-new-task", CK.box.querySelector(`.ck-sec[data-si="${si}"]`))?.focus();
}

function ckWireEdit(body) {
  const c = CK.ed.c, secs = $("#ck-secs", body);
  $("#ck-settings", body).addEventListener("input", () => ckDirty(true));
  $("#ck-settings", body).addEventListener("change", () => ckDirty(true));
  secs.addEventListener("input", (e) => {
    const li = e.target.closest(".ck-trow"), sec = e.target.closest(".ck-sec");
    if (e.target.matches(".ck-ttext") && li) { CK.ed.sections[+li.dataset.si].tasks[+li.dataset.ti].text = e.target.value; ckDirty(true); }
    if (e.target.matches(".ck-sec-name") && sec) { CK.ed.sections[+sec.dataset.si].name = e.target.value; ckDirty(true); }
  });
  secs.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.matches(".ck-new-task")) { e.preventDefault(); ckAddTask(+e.target.closest(".ck-sec").dataset.si); }
    if (e.key === "Enter" && e.target.matches(".ck-ttext, .ck-sec-name")) e.preventDefault();
  });
  secs.addEventListener("click", (e) => {
    const b = e.target.closest("[data-act]");
    if (!b) return;
    const s = CK.ed.sections, sec = b.closest(".ck-sec"), si = +sec.dataset.si, li = b.closest(".ck-trow"), ti = li ? +li.dataset.ti : -1;
    const act = b.dataset.act;
    if (act === "sup" || act === "sdown") {
      const j = act === "sup" ? si - 1 : si + 1;
      [s[si], s[j]] = [s[j], s[si]];
      ckDirty(true);
      ckSecsDraw();
    } else if (act === "sdel") {
      const go = () => { s.splice(si, 1); ckDirty(true); ckSecsDraw(); };
      if (!s[si].tasks.length) go();
      else ckForm("Remove this section?", `<p class="span2">“${esc(s[si].name)}” and its ${ckPlural(s[si].tasks.length, "task")} come out of the draft.
        Nothing changes for staff until you publish.</p>`, "Remove", () => go(), { danger: true });
    } else if (act === "tadd") ckAddTask(si);
    else if (act === "tmore") ckTaskDialog(si, ti).catch(ckFail);
    else if (act === "tdel") { s[si].tasks.splice(ti, 1); ckDirty(true); ckSecsDraw(); }
    else if (act === "tup") ti > 0 ? ckMoveTask(si, ti, si, ti - 1) : ckMoveTask(si, ti, si - 1, s[si - 1].tasks.length);
    else if (act === "tdown") ti < s[si].tasks.length - 1 ? ckMoveTask(si, ti, si, ti + 2) : ckMoveTask(si, ti, si + 1, 0);
  });
  // Drag a task by its ⋮⋮ grip (the arrows do the same on a phone)
  let drag = null;
  secs.addEventListener("dragstart", (e) => {
    const li = e.target.closest?.(".ck-grip") && e.target.closest(".ck-trow");
    if (!li) return;
    drag = { si: +li.dataset.si, ti: +li.dataset.ti };
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", "task");
    e.dataTransfer.setDragImage?.(li, 12, 12);
    li.classList.add("ck-dragging");
  });
  secs.addEventListener("dragover", (e) => {
    if (!drag || !e.target.closest(".ck-trows, .ck-sec")) return;
    e.preventDefault();
    secs.querySelectorAll(".ck-over").forEach((x) => x.classList.remove("ck-over"));
    (e.target.closest(".ck-trow") || e.target.closest(".ck-sec"))?.classList.add("ck-over");
  });
  secs.addEventListener("drop", (e) => {
    if (!drag) return;
    e.preventDefault();
    const li = e.target.closest(".ck-trow"), sec = e.target.closest(".ck-sec");
    const from = drag;
    drag = null;
    if (li) ckMoveTask(from.si, from.ti, +li.dataset.si, +li.dataset.ti);
    else if (sec) ckMoveTask(from.si, from.ti, +sec.dataset.si, CK.ed.sections[+sec.dataset.si].tasks.length);
  });
  secs.addEventListener("dragend", () => {
    drag = null;
    secs.querySelectorAll(".ck-over, .ck-dragging").forEach((x) => x.classList.remove("ck-over", "ck-dragging"));
  });
  $("#ck-add-sec", body).addEventListener("click", () => {
    CK.ed.sections.push({ id: "", name: "", tasks: [] });
    ckDirty(true);
    ckSecsDraw();
    [...CK.box.querySelectorAll(".ck-sec-name")].pop()?.focus();
  });
  $("#ck-save", body).addEventListener("click", async () => {
    try { if (await ckSave(false)) toast("Draft saved. Publish when it is ready."); } catch (ex) { ckFail(ex); }
  });
  $("#ck-publish", body).addEventListener("click", () => {
    if (c.version && !c.has_changes && !CK.ed.dirty) {
      return toast(`Nothing new to publish: the tasks are the same as version ${c.version}. Days, times and reminders apply when you save.`);
    }
    ckPublishDialog(c);
  });
  $("#ck-discard", body)?.addEventListener("click", () => ckForm("Undo the unpublished changes?",
    `<p class="span2">The draft goes back to version ${c.version}, the one staff use now.</p>`, "Undo the changes", async () => {
      ckEdLoad(await api(`/api/checklists/checklists/${c.id}/discard`, { method: "POST", body: { location_id: CK.loc } }));
      toast("Changes undone");
    }, { danger: true }));
  $("#ck-remove", body)?.addEventListener("click", () => ckForm(c.version ? "Remove this checklist from use?" : "Delete this draft?",
    `<p class="span2">${c.version ? "Nobody gets it from now on and it is taken off people's lists. Its records and versions are kept."
      : "The draft is deleted. It was never published, so there are no records."}</p>`, c.version ? "Remove from use" : "Delete", async () => {
      await api(`/api/checklists/checklists/${c.id}?location_id=${CK.loc}`, { method: "DELETE" });
      CK.ed.dirty = false;
      toast(c.version ? "Removed from use" : "Draft deleted");
      location.hash = ckHref("lists");
    }, { danger: true }));
  $("#ck-pull", body)?.addEventListener("click", async () => {
    if (CK.ed.dirty) return toast("Save the draft first", true);
    try {
      ckEdLoad(await api(`/api/checklists/checklists/${c.id}/update-from-template`, { method: "POST", body: { location_id: CK.loc } }));
      toast("Changes brought in as a draft: check them, then publish");
    } catch (ex) { ckFail(ex); }
  });
  body.querySelectorAll("[data-exp]").forEach((b) => b.addEventListener("click", () =>
    ckDownload(`/api/checklists/checklists/${c.id}/export.${b.dataset.exp}?location_id=${CK.loc}`)));
  body.querySelectorAll("[data-ver]").forEach((b) => b.addEventListener("click", () => ckVersion(+b.dataset.ver).catch(ckFail)));
  $("#ck-assign", body)?.addEventListener("click", () => ckAssignDialog(null).catch(ckFail));
  body.querySelectorAll("[data-asg]").forEach((b) => b.addEventListener("click", () => ckAssignDialog(c.assignments.find((a) => a.id === b.dataset.asg)).catch(ckFail)));
  body.querySelectorAll("[data-cover]").forEach((b) => b.addEventListener("click", () => ckCoverDialog(c.assignments.find((a) => a.id === b.dataset.cover)).catch(ckFail)));
  body.querySelectorAll("[data-unasg]").forEach((b) => b.addEventListener("click", () => {
    const a = c.assignments.find((x) => x.id === b.dataset.unasg);
    ckForm(`Stop giving it to ${a.user_name}?`, `<p class="span2">${esc(a.user_name)} no longer gets ${esc(c.name)} (${esc(a.days_text)}). Checklists already done stay in the records.</p>`,
      "Remove", async () => {
        await api(`/api/checklists/assignments/${encodeURIComponent(a.id)}?location_id=${CK.loc}`, { method: "DELETE" });
        toast("Removed");
        ckEdit(body, c.id);
      }, { danger: true });
  }));
  $("#ck-send-locs", body)?.addEventListener("click", ckSendDialog);
}

function ckPublishDialog(c) {
  ckForm(c.version ? "Publish the changes?" : "Publish this checklist?",
    `<p class="span2">${c.template ? "Locations can then copy it, and those that already have a copy are told about the new version."
      : `Staff use the new version from their next checklist. ${c.version ? "Checklists already started today keep the version they started with." : "Then give it to people below."}`}
      Every version is kept.</p>`, "Publish", async () => {
      const out = await ckSave(true);
      if (!out) return false;
      toast(`Published: version ${out.version}`);
    });
}

function ckEdLoad(out) {
  CK.ed = { c: out, sections: JSON.parse(JSON.stringify(out.draft.sections)), dirty: false };
  ckDrawEdit($("#ck-body", CK.box));
}

function ckGather() {
  const f = $("#ck-settings", CK.box), el = f.elements, c = CK.ed.c;
  const num = (v, d) => v === "" ? d : Number(v);
  return { location_id: CK.loc, template: c.template, name: el.cname.value.trim(), kind: el.kind.value,
    days: ckChecked(f, "days").map(Number), start_time: el.start_time.value, due_time: el.due_time.value,
    remind_before: num(el.remind_before.value, 30), remind_again: num(el.remind_again.value, 0),
    owner_after: el.owner_after.value === "" ? null : Number(el.owner_after.value), owner_repeat: num(el.owner_repeat.value, 0),
    links: ckChecked(f, "links"), content: { sections: CK.ed.sections } };
}

/** Save the draft (asking for a reason for each locked item changed), and publish if asked. */
async function ckSave(publish) {
  const c = CK.ed.c, body = ckGather();
  if (!body.name) throw new Error("Give the checklist a name");
  if (!c.template && !CK.home.can.admin) {
    const chk = await api(`/api/checklists/checklists/${c.id}`, { method: "PUT", body: { ...body, check: true } });
    if (chk.need_reasons.length) {
      const reasons = await ckReasons(chk.need_reasons);
      if (!reasons) return null;
      body.reasons = reasons;
    }
  }
  let out = await api(`/api/checklists/checklists/${c.id}`, { method: "PUT", body });
  CK.ed.dirty = false;
  if (publish) {
    try {
      out = await api(`/api/checklists/checklists/${c.id}/publish`, { method: "POST", body: { location_id: CK.loc } });
    } catch (ex) {
      ckEdLoad(out);
      throw new Error(`Saved as a draft, but not published: ${ex.message}`);
    }
  }
  ckEdLoad(out);
  return out;
}

function ckReasons(list) {
  return new Promise((ok) => {
    let given = null;
    const d = ckForm("Locked by Corporate: give a reason", `<p class="span2 small muted">These critical items are locked by Corporate.
        Say why each one is changed or removed. Corporate sees the reason, with your name, when you publish.</p>
      ${list.map((p, i) => `<label class="span2">🔒 ${esc(p.text)} <span class="opt">(${esc(p.what)})</span>
        <textarea name="r${i}" rows="2" maxlength="500" required></textarea></label>`).join("")}`, "Save with these reasons", (f, form) => {
      const out = {};
      list.forEach((p, i) => {
        const v = form.elements["r" + i].value.trim();
        if (!v) throw new Error(`Give a reason for "${p.text}"`);
        out[p.id] = v;
      });
      given = out;
    });
    d.addEventListener("close", () => ok(given));
  });
}

async function ckManuals() {
  if (!CK.home.manuals) return null; // the Manuals Library is not on at this location
  if (CK.manuals?.loc === CK.loc) return CK.manuals.list;
  let list = null;
  try {
    const lib = await api(`/api/manuals/library?location_id=${CK.loc}`);
    list = (lib.manuals || []).filter((m) => !m.status || m.status === "live").map((m) => ({ id: m.id, title: m.title }))
      .sort((a, b) => a.title.localeCompare(b.title));
  } catch (_) { list = null; } // the Manuals Library is not on here
  CK.manuals = { loc: CK.loc, list };
  return list;
}

async function ckTaskDialog(si, ti) {
  const t = CK.ed.sections[si].tasks[ti], admin = CK.home.can.admin;
  const insp = $("#ck-settings [name=kind]", CK.box)?.value === "inspection";
  const manuals = await ckManuals();
  let cleaning = null;
  if (CK.ed.c.location_id) {
    try { cleaning = await api(`/api/cleaning/tasks-for-checklist?location_id=${CK.ed.c.location_id}`); } catch (_) { /* not turned on here */ }
  }
  const yes = (v) => v ? "checked" : "";
  const d = ckForm("Task details", `<label class="span2">Task<input name="text" maxlength="300" value="${esc(t.text)}"></label>
    <label>Answer<select name="kind">${Object.entries(CK.home.kinds).map(([k, v]) => `<option value="${esc(k)}" ${t.kind === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
    ${insp ? `<label>Points<input type="number" name="points" min="0" max="100" value="${t.points ?? 1}"></label>` : "<span></span>"}
    <label class="ck-k ck-k-number">Unit <span class="opt">(e.g. °C)</span><input name="unit" maxlength="12" value="${esc(t.unit || "")}"></label><span class="ck-k ck-k-number"></span>
    <label class="ck-k ck-k-number">Lowest that is OK<input name="lo" inputmode="decimal" value="${t.min ?? ""}"></label>
    <label class="ck-k ck-k-number">Highest that is OK<input name="hi" inputmode="decimal" value="${t.max ?? ""}"></label>
    <p class="span2 small muted ck-k ck-k-number">A number outside this range needs a comment and shows at the top of the review.</p>
    <label class="span2 ck-k ck-k-choice">Choices <span class="opt">(one per line)</span><textarea name="choices" rows="4">${esc((t.choices || []).join("\n"))}</textarea></label>
    <fieldset class="span2"><legend>Required</legend>
      <label class="check"><input type="checkbox" name="critical" ${yes(t.critical)}> 🚩 Critical: the manager is told at once if it is Not done</label>
      <label class="check"><input type="checkbox" name="photo_required" ${yes(t.photo_required)}> 📷 A photo is needed to mark it done</label>
      <label class="check"><input type="checkbox" name="comment_required" ${yes(t.comment_required)}> 💬 A comment is needed to mark it done</label>
      ${admin ? `<label class="check"><input type="checkbox" name="locked" ${yes(t.locked)}> 🔒 Locked: locations need a reason to change or remove it (critical items only)</label>` : ""}</fieldset>
    <label class="span2">How to do it <span class="opt">(optional)</span><textarea name="instructions" rows="3" maxlength="1000">${esc(t.instructions || "")}</textarea></label>
    ${manuals ? `<label class="span2">Manual to open <span class="opt">(from the Manuals Library)</span><select name="manual_id"><option value="">None</option>
      ${manuals.map((m) => `<option value="${esc(m.id)}" ${t.manual_id === m.id ? "selected" : ""}>${esc(m.title)}</option>`).join("")}</select></label>` : ""}
    ${cleaning ? `<fieldset class="span2"><legend>Cleaning Schedule</legend>
      <label>Cleaning task <span class="opt">(staff open it and take the photos there)</span><select name="cleaning_id"><option value="">None: a normal checklist task</option>
        ${cleaning.map((c) => `<option value="${esc(c.id)}" ${t.cleaning_id === c.id ? "selected" : ""}>${esc(c.name)} (${esc(c.schedule)})</option>`).join("")}</select></label>
      <label class="ck-cl">Due by<select name="cleaning_due"><option value="task" ${t.cleaning_due !== "checklist" ? "selected" : ""}>The cleaning task's own time</option>
        <option value="checklist" ${t.cleaning_due === "checklist" ? "selected" : ""}>This checklist's time</option></select></label>
      <p class="small muted ck-cl">One record: done in the Cleaning Schedule is done on this checklist too.</p></fieldset>` : ""}
    ${t.locked && !admin ? `<p class="span2 note warn small">🔒 Locked by Corporate. You can change it, but you will be asked for a reason, which Corporate sees.</p>` : ""}`,
  "Done", (f, form) => {
    const kind = f.kind.value, el = form.elements;
    const n = (v) => {
      v = v.trim().replace(",", ".");
      if (v === "") return null;
      if (isNaN(Number(v))) throw new Error("The lowest and highest values must be numbers");
      return Number(v);
    };
    const lo = kind === "number" ? n(el.lo.value) : null, hi = kind === "number" ? n(el.hi.value) : null;
    if (lo != null && hi != null && lo > hi) throw new Error("The lowest value is above the highest");
    const choices = kind === "choice" ? el.choices.value.split("\n").map((x) => x.trim()).filter(Boolean) : [];
    if (kind === "choice" && choices.length < 2) throw new Error("A choice from a list needs at least 2 choices");
    if (!el.text.value.trim()) throw new Error("Write the task");
    Object.assign(t, { text: el.text.value.trim(), kind, unit: kind === "number" ? el.unit.value.trim() : "", min: lo, max: hi, choices,
      critical: el.critical.checked, photo_required: el.photo_required.checked, comment_required: el.comment_required.checked,
      instructions: el.instructions.value.trim() });
    if (el.points) t.points = Number(el.points.value || 1);
    if (manuals) t.manual_id = el.manual_id.value || null;
    if (admin) t.locked = el.locked.checked && t.critical;
    if (cleaning) {
      t.cleaning_id = el.cleaning_id.value || null;
      t.cleaning_due = t.cleaning_id ? el.cleaning_due.value : null;
      if (t.cleaning_id) Object.assign(t, { kind: "tick", photo_required: false });
    }
    ckDirty(true);
    ckSecsDraw();
  });
  const sync = () => d.querySelectorAll(".ck-k").forEach((x) => { x.hidden = !x.classList.contains("ck-k-" + $("[name=kind]", d).value); });
  $("[name=kind]", d).addEventListener("change", sync);
  sync();
  const clSync = () => d.querySelectorAll(".ck-cl").forEach((x) => { x.hidden = !$("[name=cleaning_id]", d).value; });
  $("[name=cleaning_id]", d)?.addEventListener("change", clSync);
  if (cleaning) clSync();
}

async function ckVersion(n) {
  const c = CK.ed.c;
  const v = await api(`/api/checklists/checklists/${c.id}/versions/${n}?location_id=${CK.loc}`);
  const d = modal(`${v.name}: version ${v.number}`, `<div class="ck-version"><p class="small muted">Published ${esc(when(v.published_at))} by ${esc(v.published_by_name)}.
      ${esc(v.changes.join("; "))}</p>${ckContentHtml(v.content)}
    <div class="actions">${ckExportButtons()}</div></div>`, { wide: true });
  d.querySelectorAll("[data-exp]").forEach((b) => b.addEventListener("click", () =>
    ckDownload(`/api/checklists/checklists/${c.id}/export.${b.dataset.exp}?location_id=${CK.loc}&version=${n}`)));
}

async function ckAssignDialog(a) {
  const c = CK.ed.c;
  const people = await api(`/api/checklists/people?${ckQ({ location_id: CK.loc, checklist_id: c.id })}`);
  const secs = c.published?.sections || [];
  const split = a?.sections != null;
  ckForm(a ? `Change: ${a.user_name}` : `Give it to someone: ${c.name}`, `<label class="span2">Person<select name="who">${people.map((p) =>
      `<option value="${esc(p.id)}" ${a?.user_id === p.id ? "selected" : ""}>${esc(p.name)} (${esc(p.role_name)})</option>`).join("")}</select></label>
    ${secs.length > 1 ? `<fieldset class="span2"><legend>Which part</legend>
      <label class="check"><input type="radio" name="part" value="all" ${split ? "" : "checked"}> The whole checklist</label>
      <label class="check"><input type="radio" name="part" value="some" ${split ? "checked" : ""}> Only these sections:</label>
      <div class="ck-own">${secs.map((s) => `<label class="check"><input type="checkbox" name="secs" value="${esc(s.id)}" ${a?.sections?.includes(s.id) ? "checked" : ""}> ${esc(s.name)}</label>`).join("")}</div></fieldset>` : ""}
    <div class="span2"><span class="ck-lab">Days</span>${ckDayBoxes("days", a?.days || c.days)}</div>
    <label>Time to start<input type="time" name="start_time" value="${esc(a?.start_time || c.start_time)}"></label>
    <label>Due by<input type="time" name="due_time" value="${esc(a?.due_time || c.due_time)}"></label>
    <p class="span2 small muted">${a ? "Checklists already started keep their person and times." : "They are told it is theirs, by the app and the way they are told alerts."}</p>`,
  a ? "Save" : "Give it to them", async (f, form) => {
    const body = { location_id: CK.loc, checklist_id: c.id, user_id: f.who.value, days: ckChecked(form, "days").map(Number),
      start_time: f.start_time.value, due_time: f.due_time.value,
      sections: ckChecked(form, "part")[0] === "some" ? ckChecked(form, "secs") : null };
    await api(a ? `/api/checklists/assignments/${encodeURIComponent(a.id)}` : "/api/checklists/assignments", { method: a ? "PUT" : "POST", body });
    toast(a ? "Saved" : "Done: they have been told");
    ckEdit($("#ck-body", CK.box), c.id);
  });
}

async function ckCoverDialog(a) {
  const c = CK.ed.c;
  const people = (await api(`/api/checklists/people?${ckQ({ location_id: CK.loc, checklist_id: c.id })}`)).filter((p) => p.id !== a.user_id);
  if (!people.length) return toast("There is nobody else at this location to give it to", true);
  ckForm(`Cover a day: ${a.user_name}`, `<p class="span2 small muted">${esc(c.name)} is ${esc(a.user_name)}'s ${esc(a.days_text)}.
      Choose the day they are away and who does it instead. Both are told.</p>
    <label>Day<input type="date" name="day" value="${esc(CK.home.day)}" min="${esc(CK.home.day)}"></label>
    <label>Who does it<select name="who">${people.map((p) => `<option value="${esc(p.id)}">${esc(p.name)} (${esc(p.role_name)})</option>`).join("")}</select></label>`,
  "Give it to them", async (f) => {
    if (!f.day.value) throw new Error("Choose the day");
    await api(`/api/checklists/assignments/${encodeURIComponent(a.id)}/cover`, { method: "POST", body: { location_id: CK.loc, day: f.day.value, user_id: f.who.value } });
    toast("Done: they have been told");
  });
}

function ckSendDialog() {
  const c = CK.ed.c, have = new Set(c.copies.map((x) => x.location_id));
  const locs = CK.st.locations.filter((l) => l.brand_id === CK.home.location.brand_id);
  ckForm(`Send to locations: ${c.name}`, `<p class="span2 small muted">Each location gets its own copy of version ${c.version}, which its managers can set to fit.
      Locations where the Checklist is not on are not shown.</p>
    <fieldset class="span2"><legend>Locations</legend>${locs.map((l) => `<label class="check"><input type="checkbox" name="locs" value="${esc(l.id)}" ${have.has(l.id) ? "disabled" : ""}>
      ${esc(ckLocName(l))}${have.has(l.id) ? ' <span class="small muted">(has a copy)</span>' : ""}</label>`).join("")}</fieldset>
    <label class="check span2"><input type="checkbox" name="pub"> Publish at once, with the template's days and times (otherwise it waits as a draft for the manager)</label>`,
  "Send", async (f, form) => {
    const ids = ckChecked(form, "locs");
    if (!ids.length) throw new Error("Choose at least one location");
    const out = await api(`/api/checklists/checklists/${c.id}/copy`, { method: "POST", body: { location_id: CK.loc, location_ids: ids, publish: f.pub.checked } });
    toast(`Sent to ${ckPlural(out.made.length, "location")}`);
    ckEdit($("#ck-body", CK.box), c.id);
  });
}
