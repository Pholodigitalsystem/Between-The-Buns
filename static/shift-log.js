/* Shift Log and Team Chat (Phase 1 Task Management, module 14). Uses the helpers in app.js.
   One shift log per location (shift notes, handover note, manager log, tags, photos, sign-off and
   the next shift's acknowledgement) and the team chat (channels, threads, @mentions, Urgent,
   pins, read receipts, Acknowledge, private chats and announcements). Any note or message can
   become a task. The chat checks for new messages every few seconds while it is open.
   With no internet, the pages opened before are shown from this device, and new messages,
   notes, sign-offs and acknowledgements are kept here and sent in order when it comes back. */
"use strict";

const SL = { st: null, loc: null, home: null, box: null, offline: false, chan: null, msgs: [],
  after: null, timer: null, archived: false, syncing: false, imgs: new Map(), taskView: "mine",
  taskDone: false, mentions: new Map(), lastSearch: null };
const SL_SNAP = "rds_sl_offline";   // pages seen, kept on this device for no internet
const SL_QUEUE = "rds_sl_queue";    // messages, notes and sign-offs waiting for the internet
const SL_ICON = { urgent: "🚨", mention: "💬", reply: "↩️", handover: "🤝", flag: "🚩", late: "⏰",
  task: "✅", announcement: "📣" };
const SL_POLL_MS = 8000;

views["shift-log"] = viewShiftLog;
viewShiftLog.module = true;

const slFail = (ex) => toast(ex.message, true);
const slHref = (...p) => "#shift-log/" + [SL.loc, ...p].filter((x) => x !== undefined).map(encodeURIComponent).join("/");
const slLocName = (l) => `${l.name}${l.city && !l.name.includes(l.city) ? ` (${l.city})` : ""}`;
const slQ = (o) => new URLSearchParams(Object.entries(o).filter(([, v]) => v !== "" && v != null && v !== false)).toString();
const slPlural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
const slUtc = (iso) => iso ? new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z") : null;
const slId = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
const slCan = () => SL.home?.can || {};

/** "2:05 PM" today, "Wed Dec 17, 2:05 PM" before. */
function slWhen(iso) {
  const d = slUtc(iso);
  if (!d || isNaN(d)) return "";
  const t = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return d.toDateString() === new Date().toDateString() ? t
    : `${d.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })}, ${t}`;
}

/** The text of a message: line breaks kept, @names in bold, web links clickable. */
function slText(m) {
  let t = esc(m.text || "");
  for (const p of m.mentions || []) {
    if (p.name) t = t.split("@" + esc(p.name)).join(`<b class="sl-at">@${esc(p.name)}</b>`);
  }
  t = t.replace(/(https?:\/\/[^\s<]+)/g, '<a href="$1" target="_blank" rel="noopener">$1</a>');
  return t.replace(/\n/g, "<br>");
}

/* ---------- Saved on this device ---------- */
function slSnap() {
  try { return JSON.parse(localStorage.getItem(SL_SNAP) || "null"); } catch (_) { return null; }
}
function slSnapPut(s) {
  try { if (token) localStorage.setItem(SL_SNAP, JSON.stringify(s)); } catch (_) {
    try { // too big: keep the newest pages only
      const keys = Object.keys(s.cache || {}).sort((a, b) => (s.cache[a]._at || 0) - (s.cache[b]._at || 0));
      for (const k of keys.slice(0, Math.ceil(keys.length / 2))) delete s.cache[k];
      localStorage.setItem(SL_SNAP, JSON.stringify(s));
    } catch (_) { /* keep the last copy */ }
  }
}
/** Pages kept for no internet: the start page, today's log, and the newest messages of a channel. */
function slCacheKey(url) {
  const u = new URL(url, location.origin), p = u.pathname, q = u.searchParams;
  if (p === "/api/shift-log/status") return "status";
  if (p === "/api/shift-log/home") return "home:" + q.get("location_id");
  if (p === "/api/shift-log/log" && !q.get("day") && !q.get("archived")) return "log:" + q.get("location_id");
  if (/^\/api\/shift-log\/channels\/[^/]+\/messages$/.test(p) && !q.get("before")) return "chan:" + p.split("/")[4];
  if (p === "/api/shift-log/tasks" && ![...q.keys()].some((k) => k !== "location_id" && k !== "mine")) return "tasks:" + u.search;
  return "";
}
function slCacheSet(key, value) {
  const s = slSnap() || {};
  const me = SL.home?.me?.id || s.user_id;
  if (s.user_id && me && s.user_id !== me) Object.assign(s, { cache: {} }); // another person signed in here
  s.user_id = me || s.user_id;
  s.cache = s.cache || {};
  s.cache[key] = { ...value, _at: Date.now() };
  s.at = Date.now();
  const b = state.me?.brand;
  if (b) s.brand = { name: b.name, colour: b.colour, logo: b.logo || b.logo_url || null };
  slSnapPut(s);
}
function slCached(key) { return slSnap()?.cache?.[key] || null; }

/** GET from the server, or from this device when there is no internet. */
async function slGet(url) {
  const key = slCacheKey(url);
  try {
    const r = await api(url);
    SL.offline = false;
    if (key) slCacheSet(key, Array.isArray(r) ? { list: r } : r);
    return r;
  } catch (ex) {
    const c = ex.offline && key ? slCached(key) : null;
    if (!c) throw ex;
    SL.offline = true;
    return c.list || c;
  }
}

function slQueue() {
  try { return JSON.parse(localStorage.getItem(SL_QUEUE) || "[]"); } catch (_) { return []; }
}
function slQueuePut(q) {
  try {
    if (q.length) localStorage.setItem(SL_QUEUE, JSON.stringify(q));
    else localStorage.removeItem(SL_QUEUE);
    return true;
  } catch (_) { return false; }
}
function slUnsent() { return slQueue().length; }

/** Send it now, or keep it on this device until the internet is back. Returns the server's
    answer, or null when it was kept. */
async function slSend(url, body, what, method = "POST") {
  try {
    const r = await api(url, { method, body });
    SL.offline = false;
    return r;
  } catch (ex) {
    if (!ex.offline) throw ex;
    SL.offline = true;
    const q = slQueue();
    q.push({ url, body, method, what, at: Date.now(), user_id: SL.home?.me?.id, loc: SL.loc });
    if (!slQueuePut(q)) throw new Error("No internet, and this device has no room to keep it. Try again later.");
    toast("No internet: kept on this device. It is sent when the internet is back.");
    return null;
  }
}

/** Send what was kept, in the order it was done. mode "view": the page is being drawn. */
async function slSync(mode = "") {
  if (SL.syncing || !token || !slQueue().length) return;
  SL.syncing = true;
  let sent = 0, dropped = [];
  try {
    for (let q = slQueue(); q.length; q = slQueue()) {
      const item = q[0];
      if (item.user_id && SL.home?.me?.id && item.user_id !== SL.home.me.id) { q.shift(); slQueuePut(q); continue; }
      try {
        await api(item.url, { method: item.method || "POST", body: item.body });
        sent++;
      } catch (ex) {
        if (ex.offline) break;
        if (ex.status !== 409) dropped.push(`${item.what}: ${ex.message}`); // 409: already done
      }
      q = slQueue();
      q.shift();
      slQueuePut(q);
    }
  } finally { SL.syncing = false; }
  if (dropped.length) toast("Could not be sent:\n" + dropped.join("\n"), true);
  else if (sent && mode !== "view") toast(`${slPlural(sent, "message")} sent from this device`);
  if (sent && mode !== "view" && location.hash.startsWith("#shift-log")) route();
}

window.addEventListener("online", () => { if (state.me) slSync(); });
// Opened with no internet: app.js does not route, so this page follows the links itself.
window.addEventListener("hashchange", () => {
  if (!state.me && SL.offline && location.hash.startsWith("#shift-log")) {
    const [, ...rest] = location.hash.slice(1).split("/");
    viewShiftLog($("#content"), ...rest.map(decodeURIComponent)).catch(slFail);
  }
});
OFFLINE.push({ view: "shift-log", label: "Shift Log & Chat",
  has: () => !!(slSnap()?.cache && slSnap().cache.status),
  brand: () => slSnap()?.brand,
  show: (box) => { // the page that was open, when there is one
    SL.offline = true;
    const [view, ...rest] = location.hash.slice(1).split("/");
    viewShiftLog(box, ...(view === "shift-log" ? rest.map(decodeURIComponent) : [])).catch(slFail);
  } });

/* ---------- The page ---------- */
async function viewShiftLog(box, loc = "", page = "", a = "", b = "") {
  SL.box = box;
  clearInterval(SL.timer);
  const st = SL.st = await slGet("/api/shift-log/status");
  if (!st.locations.length) {
    box.innerHTML = `<div class="crumbs"><a href="#task-management">Task Management</a> › Shift Log</div>
      <div class="page-head"><h1>Shift Log &amp; Team Chat</h1></div><div class="table-wrap"><div class="empty">The Shift Log
      is not turned on at any of your locations. ${st.is_admin ? "Turn it on in Task Management." : "Ask an admin to turn it on."}</div></div>`;
    return;
  }
  if (loc && st.locations.some((l) => l.id === loc)) SL.loc = loc;
  else if (!st.locations.some((l) => l.id === SL.loc)) SL.loc = st.locations[0].id;
  if (slQueue().length && !SL.offline) await slSync("view");
  SL.home = await slGet(`/api/shift-log/home?location_id=${SL.loc}`);
  const can = SL.home.can;
  const pages = { "": slLog, log: slLog, chat: slChat, tasks: slTasks, search: slSearch, alerts: slAlerts,
    settings: slSettings };
  if (can.manage) pages.flagged = slFlagged;
  if (can.announce) pages.announce = slAnnounce;
  const key = page in pages ? page : "";
  box.innerHTML = slHead(key || "log") + `<div id="sl-body"></div>`;
  // On a phone the tabs scroll sideways: keep the open one in view.
  const tabBar = $(".tabs", box), on = $(".tabs a.active", box);
  if (tabBar && on) {
    const r = on.getBoundingClientRect(), bar = tabBar.getBoundingClientRect();
    if (r.right > bar.right) tabBar.scrollLeft += r.left - bar.left - 16;
  }
  $("#sl-loc", box)?.addEventListener("change", (e) => { location.hash = "#shift-log/" + encodeURIComponent(e.target.value); });
  await pages[key]($("#sl-body", box), a, b);
}

function slHead(active) {
  const st = SL.st, h = SL.home, can = h.can, c = h.counts;
  const n = (v) => v ? ` <span class="count">${v}</span>` : "";
  const tabs = [["log", "Shift log" + n(c.handover)], ["chat", "Team chat" + n(c.unread)],
    ["tasks", "Tasks" + n(c.my_tasks)]];
  if (can.manage) tabs.push(["flagged", "Flagged" + n(c.flagged)]);
  tabs.push(["search", "Search"]);
  if (can.announce) tabs.push(["announce", "Announcements"]);
  tabs.push(["alerts", "Alerts" + n(c.alerts)], ["settings", "Settings"]);
  const brands = [...new Set(st.locations.map((l) => l.brand_name))];
  const opt = (l) => `<option value="${esc(l.id)}" ${l.id === SL.loc ? "selected" : ""}>${esc(slLocName(l))}</option>`;
  const unsent = slUnsent();
  const snapAt = slSnap()?.at;
  return `<div class="crumbs"><a href="#task-management">Task Management</a> › Shift Log &amp; Team Chat</div>
    <div class="page-head"><h1>Shift Log &amp; Team Chat</h1>
      ${st.locations.length > 1 ? `<select id="sl-loc" aria-label="Location">${brands.length > 1
        ? brands.map((b) => `<optgroup label="${esc(b)}">${st.locations.filter((l) => l.brand_name === b).map(opt).join("")}</optgroup>`).join("")
        : st.locations.map(opt).join("")}</select>` : `<span class="muted">${esc(slLocName(h.location))}</span>`}
      <span class="badge role-${esc(h.role)}">${esc(h.role_name)}</span></div>
    ${SL.offline ? `<div class="note warn">📴 No internet. This is what was saved on this device${snapAt ? ` (${esc(new Date(snapAt).toLocaleString())})` : ""}.
      New messages and notes are kept here and sent when the internet is back.</div>` : ""}
    ${unsent ? `<div class="note warn">⏳ ${slPlural(unsent, "message")} waiting for the internet to be sent.
      ${SL.offline ? "" : '<button class="btn small" type="button" id="sl-sync">Send now</button>'}</div>` : ""}
    <div class="tabs" role="tablist">${tabs.map(([k, v]) =>
      `<a role="tab" href="${slHref(k)}" class="${k === active ? "active" : ""}">${v}</a>`).join("")}</div>`;
}

document.addEventListener("click", (e) => {
  if (e.target.id === "sl-sync") slSync().catch(slFail);
});

/* ---------- Messages and notes ---------- */
function slFileHtml(f) {
  if (f.type?.startsWith("image/")) {
    return `<img class="sl-img" alt="${esc(f.name)}" data-sl-file="${esc(f.id)}" src="data:image/gif;base64,R0lGODlhAQABAAAAACw=">`;
  }
  const kb = Math.max(1, Math.round((f.size || 0) / 1000));
  return `<a class="sl-file" href="#" data-sl-dl="${esc(f.id)}" data-name="${esc(f.name)}">📎 ${esc(f.name)} <span class="muted small">${kb < 1000 ? kb + " KB" : (kb / 1000).toFixed(1) + " MB"}</span></a>`;
}

function slMsgHtml(m, opts = {}) {
  const tags = (m.tags || []).map((t) => `<span class="sl-tag sl-tag-${esc(t)}">${esc(SL.home.tags[t] || t)}</span>`).join("");
  const part = m.part && m.part !== "log" ? `<span class="sl-part sl-part-${esc(m.part)}">${esc(SL.home.parts[m.part])}</span>` : "";
  const link = m.link ? (m.link.page ? `<a class="btn small ghost" href="#${esc(m.link.page)}">${esc(m.link.label || "Open")}</a>`
    : m.link.module === "shift_log" ? `<a class="btn small ghost" href="${slHref("log")}">${esc(m.link.label || "Shift log")}</a>` : "") : "";
  const pending = m.pending ? `<span class="small warn-text">⏳ Waiting for the internet</span>` : "";
  const urgent = m.urgent || (m.tags || []).includes("safety");
  const foot = m.pending || m.deleted ? "" : `<div class="sl-foot">
      ${opts.noReply ? "" : `<button class="linkish" type="button" data-sl-thread="${esc(m.id)}">${m.replies ? `💬 ${slPlural(m.replies, "reply", "replies")}` : "Reply"}</button>`}
      ${m.needs_ack ? (m.acked ? `<span class="small ok-text">✓ Acknowledged</span>`
        : `<button class="btn small primary" type="button" data-sl-ack="${esc(m.id)}">Acknowledge</button>`) : ""}
      ${m.ack_count ? `<button class="linkish small" type="button" data-sl-seen="${esc(m.id)}">${m.ack_count} acknowledged</button>`
        : m.channel_id ? `<button class="linkish small" type="button" data-sl-seen="${esc(m.id)}">Seen by</button>` : ""}
      ${urgent && SL.home.can.emergency ? `<a class="btn small ghost" href="#emergency-contacts">📞 Emergency contacts</a>` : ""}
      ${link}
      <span class="grow"></span>
      <button class="linkish sl-more" type="button" data-sl-more="${esc(m.id)}" aria-label="More for this message">⋯</button></div>`;
  return `<div class="sl-msg${urgent ? " sl-urgent" : ""}${m.mine ? " sl-mine" : ""}${m.deleted ? " sl-deleted" : ""}${m.flagged && !m.flag_done ? " sl-flagged" : ""}" data-msg="${esc(m.id)}">
    <div class="sl-msg-head"><b>${esc(m.user_name)}</b>${m.user_role ? ` <span class="small muted">${esc(m.user_role)}</span>` : ""}
      <span class="small muted" title="${esc(m.created_at ? slUtc(m.created_at).toLocaleString() : "")}">${esc(slWhen(m.created_at))}${m.device_at && Math.abs(slUtc(m.device_at) - slUtc(m.created_at)) > 120000 ? ` (written ${esc(slWhen(m.device_at))}, no internet)` : ""}</span>
      ${part}${m.urgent ? `<span class="sl-urgent-badge">URGENT</span>` : ""}${tags}
      ${m.pinned ? `<span title="Pinned by ${esc(m.pinned_by_name)}">📌</span>` : ""}
      ${m.flagged && !m.flag_done ? `<span class="small bad-text">🚩 Flagged for the manager</span>` : m.flagged ? `<span class="small muted">🚩 Done (${esc(m.flag_done_by_name)})</span>` : ""}
      ${m.tasks ? `<span class="small muted">✅ ${slPlural(m.tasks, "task")}</span>` : ""}
      ${m.edited_at && !m.deleted && m.history ? `<span class="small muted">(edited)</span>` : ""}${pending}</div>
    <div class="sl-text">${m.deleted ? `<i class="muted">Removed by a manager</i>` : slText(m)}</div>
    ${m.translated ? `<div class="sl-translated small"><b>${esc(SL.home.languages[SL.home.prefs.language] || "")}:</b> ${esc(m.translated)}</div>` : ""}
    ${(m.files || []).length ? `<div class="sl-files">${m.files.map(slFileHtml).join("")}</div>` : ""}
    ${foot}</div>`;
}

/** Photos need the sign-in, so they are fetched and shown from this device's memory. */
async function slLoadImages(root) {
  for (const img of root.querySelectorAll("img[data-sl-file]")) {
    const id = img.dataset.slFile;
    if (SL.imgs.has(id)) { img.src = SL.imgs.get(id); continue; }
    try {
      const res = await api(`/api/shift-log/files/${id}`);
      const url = URL.createObjectURL(await res.blob());
      SL.imgs.set(id, url);
      img.src = url;
    } catch (_) { img.alt = "📷 (needs the internet)"; img.classList.add("sl-img-off"); }
  }
}

async function slDownload(id, name) {
  try {
    const res = await api(`/api/shift-log/files/${id}?download=true`);
    const href = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href, download: name || "file" });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(href), 1000);
  } catch (ex) { slFail(ex); }
}

/** Buttons on messages and notes, wherever they are shown. find(id) gives the message. */
function slWireMessages(root, find, redraw) {
  slLoadImages(root);
  root.addEventListener("click", async (e) => {
    const t = e.target.closest("[data-sl-thread],[data-sl-ack],[data-sl-seen],[data-sl-more],[data-sl-dl],img[data-sl-file]");
    if (!t || !root.contains(t)) return;
    e.preventDefault();
    if (t.matches("img[data-sl-file]")) return slZoom(t.src, t.alt);
    if (t.dataset.slDl) return slDownload(t.dataset.slDl, t.dataset.name);
    const m = find(t.dataset.slThread || t.dataset.slAck || t.dataset.slSeen || t.dataset.slMore);
    if (!m) return;
    try {
      if (t.dataset.slThread) return slThread(m.id, redraw);
      if (t.dataset.slAck) {
        const r = await slSend(`/api/shift-log/messages/${m.id}/ack`, {}, "Acknowledge");
        Object.assign(m, r || { acked: true, ack_count: (m.ack_count || 0) + 1 });
        return redraw(m);
      }
      if (t.dataset.slSeen) return slSeen(m);
      if (t.dataset.slMore) return slMore(m, redraw);
    } catch (ex) { slFail(ex); }
  });
}

function slZoom(src, alt) {
  const d = modal(alt || "Photo", `<img class="sl-zoom" src="${esc(src)}" alt="${esc(alt || "")}">`, { wide: true });
  d.classList.add("sl-zoom-dlg");
}

async function slSeen(m) {
  const r = await api(`/api/shift-log/messages/${m.id}/seen`);
  const row = (x) => `<li>${esc(x.name)} <span class="muted small">${x.at ? esc(slWhen(x.at)) : ""}${x.acked_at ? " · ✓ acknowledged" : ""}</span></li>`;
  modal("Who has seen it", `${r.needs_ack ? `<p class="small">${slPlural(r.acks.length, "person has", "people have")} acknowledged it.</p>` : ""}
    <h3 class="sl-h3">Seen (${r.seen.length})</h3><ul class="sl-names">${r.seen.map(row).join("") || '<li class="muted">No one yet</li>'}</ul>
    ${r.not_seen.length ? `<h3 class="sl-h3">Not seen yet (${r.not_seen.length})</h3><ul class="sl-names">${r.not_seen.map(row).join("")}</ul>` : ""}`);
}

/** The ⋯ menu: what this person can do with the message. */
function slMore(m, redraw) {
  const can = SL.home.can;
  const acts = [];
  if (m.can_edit) acts.push(["edit", m.can_edit === "own" ? "✏️ Change it" : "✏️ Change it (with a reason)"]);
  if (can.write_log && !m.flagged) acts.push(["flag", "🚩 Flag for the manager"]);
  if (can.manage && m.flagged && !m.flag_done) acts.push(["unflag", "✓ Mark the flag done"]);
  if (can.manage) acts.push(["task", "✅ Turn into a task"]);
  if (can.manage && !m.parent_id) acts.push(["pin", m.pinned ? "📌 Unpin" : "📌 Pin to the top"]);
  if (can.manage && m.shift_id && !m.parent_id) acts.push(["archive", m.archived ? "Bring back" : "🗄 Archive"]);
  if (SL.home.translate_ready && m.text) acts.push(["translate", `🌐 Show in ${SL.home.prefs.language ? esc(SL.home.languages[SL.home.prefs.language]) : "my language"}`]);
  if (m.history && (can.manage || m.mine)) acts.push(["history", "🕘 History of changes"]);
  if (m.can_delete) acts.push(["delete", "🗑 Remove (with a reason)"]);
  if (!acts.length) return toast("Nothing more to do with this message");
  const d = modal("Message", `<div class="sl-acts">${acts.map(([k, v]) => `<button class="btn ghost" type="button" data-act="${k}">${v}</button>`).join("")}</div>`);
  d.querySelectorAll("[data-act]").forEach((b) => b.addEventListener("click", async () => {
    d.close();
    try { await slAct(b.dataset.act, m, redraw); } catch (ex) { slFail(ex); }
  }));
}

async function slAct(act, m, redraw) {
  const url = `/api/shift-log/messages/${m.id}`;
  if (act === "edit") {
    return ckForm("Change the message", `<label class="span2">Message<textarea name="text" rows="5" maxlength="4000">${esc(m.text)}</textarea></label>
      ${m.can_edit === "reason" ? `<label class="span2">Why is it being changed?<input name="reason" maxlength="500" required></label>`
        : `<p class="small muted span2">You can change your own message for ${SL.home.edit_minutes} minutes. Every version is kept.</p>`}`,
    "Save", async (f) => {
      Object.assign(m, await api(url, { method: "PUT", body: { text: f.text.value, reason: f.reason?.value || "" } }));
      redraw(m);
      toast("Changed");
    });
  }
  if (act === "delete") {
    return ckForm("Remove the message", `<p class="span2">It is hidden for everyone. Managers still see it in the history.</p>
      <label class="span2">Why is it being removed?<input name="reason" maxlength="500" required></label>`,
    "Remove", async (f) => {
      Object.assign(m, await api(`${url}?reason=${encodeURIComponent(f.reason.value)}`, { method: "DELETE" }));
      redraw(m);
      toast("Removed");
    }, { danger: true });
  }
  if (act === "history") {
    const r = await api(`${url}/history`);
    return modal("History of changes", `<ol class="sl-hist">${r.history.map((h) => `<li><b>${esc(h.action === "removed" ? "Removed" : "Changed")}</b>
      by ${esc(h.by_name)} <span class="muted small">${esc(slWhen(h.at))}</span>${h.reason ? `<div class="small">Reason: ${esc(h.reason)}</div>` : ""}
      <div class="sl-old small">Before: ${esc(h.text) || "<i>(no text)</i>"}</div></li>`).join("")}</ol>`);
  }
  if (act === "pin" || act === "archive" || act === "flag" || act === "unflag") {
    const body = act === "pin" ? { pinned: !m.pinned } : act === "archive" ? { archived: !m.archived } : { flagged: act === "flag" };
    const path = act === "unflag" ? "flag" : act;
    Object.assign(m, await api(`${url}/${path}`, { method: "POST", body }));
    toast({ pin: m.pinned ? "Pinned" : "Unpinned", archive: m.archived ? "Archived: it stays searchable" : "Brought back",
      flag: "Flagged for the manager", unflag: "Flag marked done" }[act]);
    return act === "archive" || act === "pin" ? route() : redraw(m);
  }
  if (act === "translate") {
    if (!SL.home.prefs.language) { toast("Choose your language first, under Settings", true); location.hash = slHref("settings"); return; }
    const r = await api(`${url}/translate`, { method: "POST", body: {} });
    m.translated = r.text;
    return redraw(m);
  }
  if (act === "task") return slTaskDialog(m, redraw);
}

/** A thread: the first message and its replies, with a reply box. */
async function slThread(id, redrawParent) {
  const r = await api(`/api/shift-log/messages/${id}/thread`);
  const all = [r.message, ...r.replies];
  const d = modal(`Thread · ${r.where}`, `<div class="sl-thread">${slMsgHtml(r.message, { noReply: true })}
      <div class="sl-replies">${r.replies.map((x) => slMsgHtml(x, { noReply: true })).join("") || '<p class="muted small">No replies yet.</p>'}</div></div>
    ${r.can_reply ? `<form class="sl-compose sl-compose-thread" novalidate>
      <textarea name="text" rows="2" maxlength="4000" placeholder="Reply…" required></textarea>
      <div class="sl-compose-row"><span class="grow"></span><button class="btn primary" type="submit">Reply</button></div></form>` : ""}`, { wide: true });
  const box = $(".sl-thread", d);
  const redraw = (m) => {
    const el = box.querySelector(`[data-msg="${CSS.escape(m.id)}"]`);
    if (el) { el.outerHTML = slMsgHtml(m, { noReply: true }); slLoadImages(box); }
  };
  slWireMessages(box, (i) => all.find((x) => x.id === i), redraw);
  $("form", d)?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target, text = f.text.value.trim();
    if (!text) return;
    const btn = f.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      const m = r.message;
      const clientId = "r-" + slId();
      const out = m.channel_id
        ? await slSend(`/api/shift-log/channels/${m.channel_id}/messages`, { text, parent_id: m.id, client_id: clientId, device_at: Date.now() }, "Reply")
        : await slSend("/api/shift-log/log/notes", { location_id: SL.loc, text, parent_id: m.id, client_id: clientId,
          device_at: Date.now() }, "Reply");
      const shown = out || { id: clientId, user_name: SL.home.me.name, text, created_at: new Date().toISOString(), pending: true, mine: true };
      all.push(shown);
      $(".sl-replies", d).querySelector("p.muted")?.remove();
      $(".sl-replies", d).insertAdjacentHTML("beforeend", slMsgHtml(shown, { noReply: true }));
      m.replies = (m.replies || 0) + 1;
      redrawParent?.(m);
      f.reset();
    } catch (ex) { slFail(ex); } finally { btn.disabled = false; }
  });
}

/* ---------- Photos and files ---------- */
function slDataUrlBlob(dataUrl) {
  const [head, b64] = dataUrl.split(",");
  const type = head.match(/data:([^;]+)/)?.[1] || "image/jpeg";
  const bin = atob(b64), arr = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
  return new Blob([arr], { type });
}

/** Upload the chosen photos and files; photos are made smaller first. Returns their ids. */
async function slUpload(files) {
  const ids = [];
  for (const file of [...files].slice(0, 6)) {
    let blob = file, name = file.name || "photo.jpg";
    if (/^image\/(jpeg|png|webp|heic|heif)/.test(file.type)) {
      try {
        blob = slDataUrlBlob(await shrinkImage(file, 1600, "image/jpeg", 2_000_000));
        name = name.replace(/\.(png|webp|heic|heif)$/i, ".jpg");
      } catch (_) { /* send it as it is */ }
    }
    if (blob.size > 4_000_000) throw new Error(`${name} is larger than 4 MB`);
    const res = await fetch(`/api/shift-log/files?${slQ({ location_id: SL.loc, name })}`, {
      method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": blob.type || "application/octet-stream" }, body: blob,
    }).catch(() => { throw new Error("Photos and files need the internet. Send the text now and add the photo later."); });
    const j = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(j.detail || "The file could not be sent");
    ids.push(j.id);
  }
  return ids;
}

const SL_ACCEPT = "image/*,.pdf,.doc,.docx,.xls,.xlsx,.csv,.txt,.mp4,.mov";

/* ---------- The shift log ---------- */
async function slLog(body, day = "") {
  const can = slCan();
  const q = slQ({ location_id: SL.loc, day, archived: SL.archived && can.manage });
  const log = SL.log = await slGet(`/api/shift-log/log?${q}`);
  const h = SL.home;
  const isToday = log.day === log.today;
  const hand = isToday ? h.last_handover : null;
  const all = new Map();
  const remember = (m) => { all.set(m.id, m); return m; };
  const shiftHtml = (s) => {
    const badge = s.completed ? `<span class="badge on">Signed off</span>` : s.late ? `<span class="badge cash-red">Not signed off</span>`
      : `<span class="badge st-submitted">Open</span>`;
    return `<section class="card sl-shift${s.key === log.current ? " sl-now" : ""}" data-shift="${esc(s.key)}">
      <div class="sl-shift-head"><h2>${esc(s.name)}</h2>${badge}
        <span class="small muted">${s.end_label ? `ends ${esc(s.end_label)}` : ""}${s.completed ? ` · signed off by ${esc(s.completed_by_name)} ${esc(slWhen(s.completed_at))}` : ""}</span>
        <span class="grow"></span>
        ${s.can_write ? `<button class="btn small primary" type="button" data-sl-note="${esc(s.key)}">+ Note</button>` : ""}
        ${s.can_sign_off ? `<button class="btn small" type="button" data-sl-sign="${esc(s.key)}">Sign off</button>` : ""}
        ${s.completed && can.manage ? `<button class="btn small ghost" type="button" data-sl-reopen="${esc(s.id)}">Open again</button>` : ""}</div>
      ${s.acks.length ? `<div class="small ok-text">✓ Handover acknowledged by ${s.acks.map((a) => esc(a.name)).join(", ")}</div>` : ""}
      ${s.reopened.length ? `<div class="small muted">Opened again by ${esc(s.reopened.at(-1).by_name)}: ${esc(s.reopened.at(-1).reason)}</div>` : ""}
      <div class="sl-notes">${s.notes.map((m) => slMsgHtml(remember(m))).join("") || `<p class="muted small">No notes yet.</p>`}</div></section>`;
  };
  body.innerHTML = `
    <div class="sl-daybar">
      ${log.prev ? `<a class="btn small ghost" href="${slHref("log", log.prev)}">‹ ${esc(niceDate(log.prev).replace(/, \d{4}$/, ""))}</a>` : ""}
      <h2 class="sl-day">${isToday ? "Today · " : ""}${esc(log.day_name)}</h2>
      ${log.next ? `<a class="btn small ghost" href="${slHref("log", log.next === log.today ? "" : log.next)}">${esc(log.next === log.today ? "Today" : niceDate(log.next).replace(/, \d{4}$/, ""))} ›</a>` : ""}
      <span class="grow"></span>
      ${SL.offline ? "" : `<input type="date" id="sl-day" value="${esc(log.day)}" max="${esc(log.today)}" aria-label="Go to a day">`}
      ${can.manage && !SL.offline ? `<label class="check small"><input type="checkbox" id="sl-arch" ${SL.archived ? "checked" : ""}> Show archived</label>` : ""}</div>
    ${!can.write_log ? `<p class="small muted">You can read the shift log${h.history_days ? ` for the last ${h.history_days} days` : ""} and acknowledge handover notes. Post in the <a href="${slHref("chat")}">team chat</a>.</p>` : ""}
    ${hand ? `<section class="card sl-handover${hand.shift.acked ? "" : " sl-unacked"}">
      <div class="sl-shift-head"><h2>🤝 Last handover: ${esc(hand.shift.name)}, ${esc(hand.shift.day_name)}</h2>
        <span class="small muted">signed off by ${esc(hand.shift.completed_by_name)} ${esc(slWhen(hand.shift.completed_at))}</span><span class="grow"></span>
        ${hand.shift.acked ? `<span class="small ok-text">✓ You acknowledged it</span>`
          : hand.shift.completed_by_id === h.me.id ? "" : `<button class="btn small primary" type="button" data-sl-hack="${esc(hand.shift.id)}">I have read it</button>`}</div>
      <div class="sl-notes">${hand.notes.map((m) => slMsgHtml(remember(m))).join("")}</div>
      ${hand.shift.acks.length ? `<div class="small muted">Acknowledged by ${hand.shift.acks.map((a) => esc(a.name)).join(", ")}</div>` : ""}</section>` : ""}
    ${log.pinned.length ? `<section class="card sl-pinned"><h2>📌 Pinned</h2>${log.pinned.map((m) =>
      `<div class="small muted">${esc(m.shift_name)}, ${esc(m.day_name)}</div>${slMsgHtml(remember(m))}`).join("")}</section>` : ""}
    ${log.shifts.map(shiftHtml).join("")}`;
  const redraw = (m) => {
    all.set(m.id, m);
    body.querySelectorAll(`[data-msg="${CSS.escape(m.id)}"]`).forEach((el) => { el.outerHTML = slMsgHtml(m); });
    slLoadImages(body);
  };
  slWireMessages(body, (id) => all.get(id), redraw);
  $("#sl-day", body)?.addEventListener("change", (e) => { if (e.target.value) location.hash = slHref("log", e.target.value); });
  $("#sl-arch", body)?.addEventListener("change", (e) => { SL.archived = e.target.checked; route(); });
  body.querySelectorAll("[data-sl-note]").forEach((b) => b.addEventListener("click", () =>
    slNoteDialog(log.shifts.find((s) => s.key === b.dataset.slNote), log)));
  body.querySelectorAll("[data-sl-sign]").forEach((b) => b.addEventListener("click", () =>
    slSignOff(log.shifts.find((s) => s.key === b.dataset.slSign), log)));
  body.querySelectorAll("[data-sl-reopen]").forEach((b) => b.addEventListener("click", () =>
    ckForm("Open the shift log again", `<p class="span2">The shift log can then be changed and signed off again.</p>
      <label class="span2">Why?<input name="reason" maxlength="500" required></label>`, "Open again", async (f) => {
      await api(`/api/shift-log/log/shifts/${b.dataset.slReopen}/reopen`, { method: "POST", body: { reason: f.reason.value } });
      toast("Opened again");
      route();
    })));
  body.querySelectorAll("[data-sl-hack]").forEach((b) => b.addEventListener("click", async () => {
    b.disabled = true;
    try {
      await slSend(`/api/shift-log/log/shifts/${b.dataset.slHack}/ack`, {}, "Handover acknowledged");
      b.outerHTML = `<span class="small ok-text">✓ You acknowledged it</span>`;
      SL.home.counts.handover = 0;
    } catch (ex) { b.disabled = false; slFail(ex); }
  }));
}

function slTagBoxes(on = []) {
  return `<div class="sl-tagpick">${Object.entries(SL.home.tags).map(([k, v]) =>
    `<label class="check sl-tag sl-tag-${esc(k)}"><input type="checkbox" name="tags" value="${esc(k)}" ${on.includes(k) ? "checked" : ""}> ${esc(v)}</label>`).join("")}</div>`;
}

function slNoteDialog(shift, log) {
  const can = slCan();
  const parts = Object.entries(SL.home.parts).filter(([k]) => k !== "manager" || can.manage);
  ckForm(`Note · ${shift.name} shift`, `
    <fieldset class="span2"><legend>What is it?</legend><div class="sl-parts">${parts.map(([k, v], i) =>
      `<label class="check"><input type="radio" name="part" value="${esc(k)}" ${i === 0 ? "checked" : ""}> ${esc(v)}</label>`).join("")}</div>
      <p class="small muted">${can.manage ? "The manager log is hidden from staff and supervisors. " : ""}The handover note is what the next shift must know: low stock, broken equipment, customer issues, special orders.</p></fieldset>
    <label class="span2">Note<textarea name="text" rows="5" maxlength="4000" placeholder="What happened, what is needed"></textarea></label>
    <fieldset class="span2"><legend>Tags</legend>${slTagBoxes()}</fieldset>
    <label class="span2">Photos or files<input type="file" name="files" multiple accept="${SL_ACCEPT}"></label>
    <div class="span2 sl-opts">
      ${can.manage ? "" : `<label class="check"><input type="checkbox" name="flagged"> 🚩 Flag for the manager</label>`}
      <label class="check"><input type="checkbox" name="urgent"> 🚨 Urgent (tells everyone now)</label></div>`,
  "Add note", async (f, form) => {
    const text = f.text.value.trim();
    if (!text && !f.files.files.length) throw new Error("Write the note, or add a photo");
    const files = f.files.files.length ? await slUpload(f.files.files) : [];
    const out = await slSend("/api/shift-log/log/notes", { location_id: SL.loc, day: log.day, shift_key: shift.key,
      part: form.querySelector("[name=part]:checked").value, text, tags: ckChecked(form, "tags"), files,
      flagged: !!f.flagged?.checked, urgent: f.urgent.checked, client_id: "n-" + slId(), device_at: Date.now() }, "Shift log note");
    if (out) toast("Note added");
    if (out || !SL.offline) route();
    else slAddPendingNote(shift.key, text);
  }, { wide: true });
}

/** No internet: show the kept note at once, and keep it in the saved log. */
function slAddPendingNote(shiftKey, text) {
  const m = { id: "p-" + slId(), user_name: SL.home.me.name, text, created_at: new Date().toISOString(), pending: true, mine: true, files: [] };
  const sec = SL.box.querySelector(`[data-shift="${CSS.escape(shiftKey)}"] .sl-notes`);
  sec?.querySelector("p.muted")?.remove();
  sec?.insertAdjacentHTML("beforeend", slMsgHtml(m));
  const key = "log:" + SL.loc, c = slCached(key);
  const s = c?.shifts?.find((x) => x.key === shiftKey);
  if (s) { s.notes.push(m); slCacheSet(key, c); }
}

function slSignOff(shift, log) {
  ckForm(`Sign off the ${shift.name} shift`, `
    <p class="span2">Signing off marks the shift log complete. The next shift reads the handover and acknowledges it.
      After this, only a manager can change the log.</p>
    <label class="span2">Handover note for the next shift<textarea name="handover" rows="5" maxlength="4000"
      placeholder="Low stock, broken equipment, customer issues, special orders…"></textarea></label>`,
  "Sign off", async (f) => {
    const out = await slSend("/api/shift-log/log/sign-off", { location_id: SL.loc, day: log.day, shift_key: shift.key,
      handover: f.handover.value.trim() }, "Shift sign-off");
    if (out) toast(`${shift.name} shift signed off`);
    route();
  }, { wide: true });
}

/* ---------- The team chat ---------- */
async function slChat(body, chId = "", threadId = "") {
  const h = SL.home, can = h.can;
  const chans = h.channels;
  SL.chan = chId ? chans.find((c) => c.id === chId) || null : null;
  const narrow = window.matchMedia("(max-width: 760px)").matches;
  const listHtml = () => {
    const regular = chans.filter((c) => c.mode !== "dm"), dms = chans.filter((c) => c.mode === "dm");
    const item = (c) => `<a class="sl-ch${c.id === chId ? " active" : ""}${c.unread ? " unread" : ""}" href="${slHref("chat", c.id)}" data-ch="${esc(c.id)}">
      <span class="sl-ch-name">${c.mode === "dm" ? "👤 " : c.mode === "announce" ? "📣 " : "# "}${esc(c.name)}</span>
      <span class="count" ${c.unread ? "" : "hidden"}>${c.unread}</span>
      ${c.last ? `<span class="sl-ch-last small muted">${esc(c.last.user_name)}: ${esc(c.last.text)}</span>` : ""}</a>`;
    return `<div class="sl-list-head"><b>Channels</b><span class="grow"></span>
        ${can.manage && !SL.offline ? `<button class="btn small ghost" type="button" id="sl-newch" title="Add a channel">+ Channel</button>` : ""}</div>
      ${regular.map(item).join("")}
      <div class="sl-list-head"><b>Private chats</b><span class="grow"></span>
        ${h.people.some((p) => p.can_dm) && !SL.offline ? `<button class="btn small ghost" type="button" id="sl-newdm">+ Private chat</button>` : ""}</div>
      ${dms.map(item).join("") || `<p class="small muted sl-pad">${h.people.some((p) => p.can_dm) ? "None yet." : "Private chats are for managers and owners."}</p>`}
      ${can.manage && !SL.offline ? `<a class="small sl-pad" href="#" id="sl-arch-ch">Archived channels</a>` : ""}`;
  };
  body.innerHTML = `<div class="sl-chat${chId ? " has-room" : ""}">
    <aside class="sl-list card"${narrow && chId ? " hidden" : ""}>${listHtml()}</aside>
    <section class="sl-room card"${!chId && narrow ? " hidden" : ""}>${chId ? `<div class="empty">Loading…</div>`
      : `<div class="empty">Choose a channel.</div>`}</section></div>`;
  $("#sl-newch", body)?.addEventListener("click", () => slChannelDialog(null));
  $("#sl-newdm", body)?.addEventListener("click", slDmDialog);
  $("#sl-arch-ch", body)?.addEventListener("click", (e) => { e.preventDefault(); slArchivedChannels(); });
  if (!chId) {
    if (!narrow && chans.length) location.replace(slHref("chat", chans[0].id));
    return;
  }
  if (!SL.chan) { $(".sl-room", body).innerHTML = `<div class="empty">This channel is not here any more.</div>`; return; }
  await slRoom($(".sl-room", body), SL.chan, narrow);
  if (threadId) slThread(threadId, slRedrawMsg).catch(slFail);
}

async function slRoom(room, ch, narrow) {
  const r = await slGet(`/api/shift-log/channels/${ch.id}/messages`);
  SL.msgs = r.messages;
  SL.after = r.now;
  SL.more = r.more;
  SL.mentions = new Map();
  const c = r.channel;
  const queued = slQueue().filter((q) => q.url === `/api/shift-log/channels/${ch.id}/messages` && !q.body.parent_id);
  for (const q of queued) {
    if (!SL.msgs.some((m) => m.client_id === q.body.client_id)) {
      SL.msgs.push({ id: q.body.client_id, client_id: q.body.client_id, user_name: SL.home.me.name, text: q.body.text,
        created_at: new Date(q.at).toISOString(), pending: true, mine: true, files: [], urgent: q.body.urgent });
    }
  }
  room.innerHTML = `<div class="sl-room-head">
      ${narrow ? `<a class="btn small ghost" href="${slHref("chat")}">‹ Channels</a>` : ""}
      <h2>${c.mode === "dm" ? "👤 " : c.mode === "announce" ? "📣 " : "# "}${esc(c.name)}</h2>
      <span class="small muted">${esc(c.mode === "dm" ? (c.other?.role || "Private chat") : c.mode_name)}</span>
      <span class="grow"></span>
      ${SL.offline ? "" : `<button class="btn small ghost" type="button" id="sl-info">${c.can_manage ? "People and settings" : "Who is here"}</button>`}</div>
    <div class="sl-pins" hidden></div>
    <div class="sl-scroll" id="sl-scroll">
      ${SL.more && !SL.offline ? `<div class="sl-pad"><button class="btn small ghost" type="button" id="sl-older">Show earlier messages</button></div>` : ""}
      <div id="sl-msgs">${SL.msgs.map((m) => slMsgHtml(m)).join("") || `<div class="empty sl-none">No messages yet. Say hello!</div>`}</div></div>
    ${c.can_post ? slComposer(c) : `<p class="small muted sl-pad">${c.mode === "announce"
      ? "Announcements are one-way. Tap Acknowledge to say you have read one." : c.archived ? "This channel is archived." : ""}</p>`}`;
  const scroll = $("#sl-scroll", room);
  scroll.scrollTop = scroll.scrollHeight;
  slWireMessages($("#sl-msgs", room), (id) => SL.msgs.find((m) => m.id === id), slRedrawMsg);
  $("#sl-info", room)?.addEventListener("click", () => slChannelInfo(c));
  $("#sl-older", room)?.addEventListener("click", async (e) => {
    const first = SL.msgs[0];
    try {
      const older = await api(`/api/shift-log/channels/${c.id}/messages?before=${encodeURIComponent(first.created_at)}`);
      SL.msgs = [...older.messages, ...SL.msgs];
      const hBefore = scroll.scrollHeight;
      $("#sl-msgs", room).insertAdjacentHTML("afterbegin", older.messages.map((m) => slMsgHtml(m)).join(""));
      slLoadImages($("#sl-msgs", room));
      scroll.scrollTop += scroll.scrollHeight - hBefore;
      if (!older.more) e.target.remove();
    } catch (ex) { slFail(ex); }
  });
  if (c.can_post) slWireComposer(room, c);
  if (!SL.offline) {
    slPins(room, c).catch(() => {});
    const here = location.hash;
    SL.timer = setInterval(() => {
      if (location.hash !== here) { clearInterval(SL.timer); return; }
      if (document.visibilityState === "visible") slPoll(room, c).catch(() => {});
    }, SL_POLL_MS);
  }
  const listed = SL.home.channels.find((x) => x.id === c.id);
  if (listed?.unread) {
    SL.home.counts.unread = Math.max(0, SL.home.counts.unread - 1);
    listed.unread = 0;
    const a = SL.box.querySelector(`[data-ch="${CSS.escape(c.id)}"]`);
    a?.classList.remove("unread");
    if (a) $(".count", a).hidden = true;
  }
}

async function slPins(room, c) {
  const d = await api(`/api/shift-log/channels/${c.id}`);
  const box = $(".sl-pins", room);
  if (!d.pinned.length) { box.hidden = true; return; }
  box.hidden = false;
  box.innerHTML = `<details><summary>📌 ${slPlural(d.pinned.length, "pinned message")}</summary>${d.pinned.map((m) => slMsgHtml(m)).join("")}</details>`;
  slWireMessages(box, (id) => d.pinned.find((m) => m.id === id), () => slPins(room, c));
}

function slRedrawMsg(m) {
  const i = SL.msgs.findIndex((x) => x.id === m.id);
  if (i >= 0) SL.msgs[i] = m;
  const el = SL.box.querySelector(`#sl-msgs [data-msg="${CSS.escape(m.id)}"]`);
  if (el) { el.outerHTML = slMsgHtml(m); slLoadImages($("#sl-msgs", SL.box)); }
}

function slAppend(m) {
  const list = $("#sl-msgs", SL.box);
  if (!list) return;
  list.querySelector(".sl-none")?.remove();
  const scroll = $("#sl-scroll", SL.box);
  const atEnd = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 80;
  const pendingIdx = SL.msgs.findIndex((x) => x.pending && m.client_id && x.client_id === m.client_id);
  if (pendingIdx >= 0) {
    const old = SL.msgs[pendingIdx];
    SL.msgs[pendingIdx] = m;
    const el = list.querySelector(`[data-msg="${CSS.escape(old.id)}"]`);
    if (el) el.outerHTML = slMsgHtml(m);
  } else if (SL.msgs.some((x) => x.id === m.id)) {
    return slRedrawMsg(m);
  } else {
    SL.msgs.push(m);
    list.insertAdjacentHTML("beforeend", slMsgHtml(m));
  }
  slLoadImages(list);
  if (atEnd || m.mine) scroll.scrollTop = scroll.scrollHeight;
}

async function slPoll(room, c) {
  const r = await api(`/api/shift-log/poll?${slQ({ location_id: SL.loc, channel_id: c.id, after: SL.after })}`);
  SL.after = r.now;
  for (const m of r.messages) slAppend(m);
  const counted = SL.counted || (SL.counted = new Set());
  for (const x of r.replies) {
    if (counted.has(x.id)) continue;
    counted.add(x.id);
    const p = SL.msgs.find((m) => m.id === x.parent_id);
    if (p && !x.mine) { p.replies = (p.replies || 0) + 1; slRedrawMsg(p); }
  }
  let unread = 0;
  for (const u of r.channels) {
    if (u.id === c.id) continue;
    const a = SL.box.querySelector(`[data-ch="${CSS.escape(u.id)}"]`);
    if (a) { a.classList.toggle("unread", u.unread > 0); const b = $(".count", a); b.hidden = !u.unread; b.textContent = u.unread; }
    if (u.unread) unread++;
  }
  const tabs = SL.box.querySelectorAll(".tabs a");
  const setCount = (a, n) => {
    if (!a) return;
    let b = $(".count", a);
    if (!b && n) { a.insertAdjacentHTML("beforeend", ' <span class="count"></span>'); b = $(".count", a); }
    if (b) { b.textContent = n; b.hidden = !n; }
  };
  setCount([...tabs].find((a) => a.getAttribute("href") === slHref("chat")), unread);
  setCount([...tabs].find((a) => a.getAttribute("href") === slHref("alerts")), r.alerts);
}

function slComposer(c) {
  const can = slCan();
  return `<form class="sl-compose" novalidate>
    <div class="sl-chips" hidden></div>
    <textarea name="text" rows="2" maxlength="4000" placeholder="Message ${c.mode === "dm" ? esc(c.name) : "#" + esc(c.name)}…"></textarea>
    <div class="sl-compose-row">
      <label class="btn small ghost sl-attach" title="Add photos or files">📎<input type="file" name="files" multiple accept="${SL_ACCEPT}" hidden></label>
      ${c.mode !== "dm" ? `<button class="btn small ghost" type="button" data-at title="Mention someone">@</button>` : ""}
      <label class="check small"><input type="checkbox" name="urgent"> 🚨 Urgent</label>
      ${can.manage && c.mode !== "dm" ? `<label class="check small"><input type="checkbox" name="needs_ack"> Ask for Acknowledge</label>` : ""}
      <select name="tag" aria-label="Tag" class="sl-tagsel"><option value="">Tag…</option>${Object.entries(SL.home.tags).map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join("")}</select>
      <span class="grow"></span>
      <button class="btn primary" type="submit">Send</button></div></form>`;
}

function slWireComposer(room, c) {
  const form = $(".sl-compose", room), ta = form.text;
  const chips = $(".sl-chips", form);
  const showChips = () => {
    const files = [...form.files.files];
    chips.hidden = !files.length;
    chips.innerHTML = files.map((f) => `<span class="sl-chip">📎 ${esc(f.name)}</span>`).join("") +
      (files.length ? ` <button class="linkish small" type="button" data-clear>Remove</button>` : "");
    $("[data-clear]", chips)?.addEventListener("click", () => { form.files.value = ""; showChips(); });
  };
  form.files.addEventListener("change", showChips);
  ta.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !window.matchMedia("(pointer: coarse)").matches) { e.preventDefault(); form.requestSubmit(); }
  });
  $("[data-at]", form)?.addEventListener("click", () => {
    const people = SL.home.people.filter((p) => p.id !== SL.home.me.id);
    const d = modal("Mention someone", `<div class="sl-acts">${people.map((p) => `<button class="btn ghost" type="button" data-id="${esc(p.id)}">${esc(p.name)} <span class="small muted">${esc(p.role_name)}</span></button>`).join("")}</div>`);
    d.querySelectorAll("[data-id]").forEach((b) => b.addEventListener("click", () => {
      const p = people.find((x) => x.id === b.dataset.id);
      SL.mentions.set(p.id, p.name);
      const pos = ta.selectionStart ?? ta.value.length;
      ta.value = ta.value.slice(0, pos) + `@${p.name} ` + ta.value.slice(pos);
      d.close();
      ta.focus();
    }));
  });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = ta.value.trim(), btn = form.querySelector("button[type=submit]");
    if (!text && !form.files.files.length) return;
    btn.disabled = true;
    try {
      const files = form.files.files.length ? await slUpload(form.files.files) : [];
      const mentions = [...SL.mentions].filter(([, name]) => text.includes("@" + name)).map(([id]) => id);
      const clientId = "m-" + slId();
      const body = { text, files, mentions, urgent: form.urgent.checked, needs_ack: !!form.needs_ack?.checked,
        tags: form.tag.value ? [form.tag.value] : [], client_id: clientId, device_at: Date.now() };
      const out = await slSend(`/api/shift-log/channels/${c.id}/messages`, body, "Message");
      slAppend(out || { id: clientId, client_id: clientId, user_name: SL.home.me.name, text, created_at: new Date().toISOString(),
        pending: true, mine: true, files: [], urgent: body.urgent, tags: body.tags });
      if (!out) { // keep it in the saved channel, so it shows after a reload with no internet
        const key = "chan:" + c.id, cached = slCached(key);
        if (cached) { cached.messages.push(SL.msgs.at(-1)); slCacheSet(key, cached); }
      }
      form.reset();
      SL.mentions.clear();
      showChips();
    } catch (ex) { slFail(ex); } finally { btn.disabled = false; ta.focus(); }
  });
}

async function slChannelInfo(c) {
  const d0 = await api(`/api/shift-log/channels/${c.id}`);
  if (!d0.can_manage) {
    modal(`# ${d0.name}`, `<p class="small muted">${esc(d0.mode_name)}</p><ul class="sl-names">${d0.members.map((m) =>
      `<li>${esc(m.name)} <span class="small muted">${esc(m.role_name)}</span></li>`).join("")}</ul>`);
    return;
  }
  slChannelDialog(d0);
}

/** A manager adds a channel or changes who is in it (SOP 4). */
function slChannelDialog(ch) {
  const people = SL.home.people.filter((p) => p.role !== "admin");
  const inIt = new Set((ch?.members || []).map((m) => m.id));
  const d = ckForm(ch ? `# ${ch.name}` : "Add a channel", `
    <label class="span2">Name<input name="name" maxlength="60" value="${esc(ch?.name || "")}" placeholder="Kitchen, Front Counter, Delivery…" required></label>
    <fieldset class="span2"><legend>Who is in it</legend><p class="small muted">Managers and owners can always read and post here.</p>
      <div class="sl-people">${people.map((p) => `<label class="check"><input type="checkbox" name="members" value="${esc(p.id)}" ${inIt.has(p.id) ? "checked" : ""}>
        ${esc(p.name)} <span class="small muted">${esc(p.role_name)}</span></label>`).join("")}</div></fieldset>
    ${ch ? `<div class="span2"><button class="btn small danger-ghost" type="button" data-arch>Archive this channel</button>
      <span class="small muted">It stays searchable for managers and Corporate.</span></div>` : ""}`,
  ch ? "Save" : "Add channel", async (f, form) => {
    const member_ids = ckChecked(form, "members");
    if (ch) {
      await api(`/api/shift-log/channels/${ch.id}`, { method: "PUT", body: { name: f.name.value, member_ids } });
      toast("Channel saved");
      route();
    } else {
      const c = await api("/api/shift-log/channels", { method: "POST", body: { location_id: SL.loc, name: f.name.value, member_ids } });
      toast(`#${c.name} added`);
      location.hash = slHref("chat", c.id);
    }
  }, { wide: true });
  $("[data-arch]", d)?.addEventListener("click", async () => {
    if (!confirm(`Archive #${ch.name}? No one can post in it any more.`)) return;
    try {
      await api(`/api/shift-log/channels/${ch.id}`, { method: "PUT", body: { archived: true } });
      d.close();
      toast("Archived");
      location.hash = slHref("chat");
    } catch (ex) { slFail(ex); }
  });
}

async function slArchivedChannels() {
  const rows = await api(`/api/shift-log/channels?location_id=${SL.loc}&archived=true`);
  const d = modal("Archived channels", rows.length ? `<p class="small muted">Archived channels stay searchable for managers and Corporate.</p>
    <ul class="sl-names">${rows.map((c) => `<li># ${esc(c.name)} <button class="btn small ghost" type="button" data-back="${esc(c.id)}">Bring back</button></li>`).join("")}</ul>`
    : `<p class="muted">No archived channels.</p>`);
  d.querySelectorAll("[data-back]").forEach((b) => b.addEventListener("click", async () => {
    try {
      await api(`/api/shift-log/channels/${b.dataset.back}`, { method: "PUT", body: { archived: false } });
      d.close();
      route();
    } catch (ex) { slFail(ex); }
  }));
}

function slDmDialog() {
  const people = SL.home.people.filter((p) => p.can_dm);
  const d = modal("Private chat", `<p class="small muted">Private chats are between managers and owners, or a manager or owner and a staff member.</p>
    <div class="sl-acts">${people.map((p) => `<button class="btn ghost" type="button" data-id="${esc(p.id)}">${esc(p.name)} <span class="small muted">${esc(p.role_name)}</span></button>`).join("")}</div>`);
  d.querySelectorAll("[data-id]").forEach((b) => b.addEventListener("click", async () => {
    try {
      const c = await api("/api/shift-log/dm", { method: "POST", body: { location_id: SL.loc, user_id: b.dataset.id } });
      d.close();
      location.hash = slHref("chat", c.id);
    } catch (ex) { slFail(ex); }
  }));
}

/* ---------- Tasks ---------- */
function slTaskDialog(m, redraw) {
  const can = slCan();
  const people = SL.home.people.filter((p) => p.role !== "admin");
  const due = new Date(Date.now() + 2 * 3600 * 1000);
  const pad = (n) => String(n).padStart(2, "0");
  const dueVal = `${due.getFullYear()}-${pad(due.getMonth() + 1)}-${pad(due.getDate())}T${pad(due.getHours())}:00`;
  const d = ckForm("Turn into a task", `
    <fieldset class="span2"><legend>Where does it go?</legend><div class="sl-parts">
      <label class="check"><input type="radio" name="kind" value="task" checked> A task for a person</label>
      ${can.repairs ? `<label class="check"><input type="radio" name="kind" value="repair"> The Repair List (Checklist)</label>` : ""}</div></fieldset>
    <label class="span2">Task<textarea name="text" rows="3" maxlength="1000" required>${esc((m.text || "").slice(0, 1000))}</textarea></label>
    <label data-who>Who does it<select name="user_id"><option value="">Choose…</option>${people.map((p) => `<option value="${esc(p.id)}">${esc(p.name)} (${esc(p.role_name)})</option>`).join("")}</select></label>
    <label data-who>Due<input type="datetime-local" name="due" value="${dueVal}"></label>`,
  "Make it", async (f, form) => {
    const kind = form.querySelector("[name=kind]:checked").value;
    const r = await api(`/api/shift-log/messages/${m.id}/task`, { method: "POST", body: { kind, text: f.text.value, user_id: f.user_id.value, due: f.due.value } });
    Object.assign(m, r.message);
    redraw(m);
    toast(kind === "repair" ? "Added to the Repair List" : `Task given to ${r.task.user_name}`);
  }, { wide: true });
  d.querySelectorAll("[name=kind]").forEach((r) => r.addEventListener("change", () => {
    const repair = d.querySelector("[name=kind]:checked").value === "repair";
    d.querySelectorAll("[data-who]").forEach((x) => { x.hidden = repair; });
  }));
}

async function slTasks(body) {
  const can = slCan();
  const mine = !can.manage || SL.taskView === "mine";
  const rows = await slGet(`/api/shift-log/tasks?${slQ({ location_id: SL.loc, mine, done: SL.taskDone })}`);
  body.innerHTML = `<div class="sl-bar">
      ${can.manage ? `<div class="seg"><button class="btn small ${mine ? "primary" : "ghost"}" type="button" data-view="mine">My tasks</button>
        <button class="btn small ${mine ? "ghost" : "primary"}" type="button" data-view="all">Everyone's tasks</button></div>` : "<h2 class='sl-h'>My tasks</h2>"}
      <span class="grow"></span>
      <label class="check small"><input type="checkbox" id="sl-done" ${SL.taskDone ? "checked" : ""}> Done (last 30 days)</label></div>
    ${rows.length ? `<div class="sl-tasks">${rows.map((t) => `<div class="card sl-task${t.overdue ? " sl-overdue" : ""}${t.status === "done" ? " sl-done" : ""}">
      <div class="sl-task-text">${esc(t.text)}</div>
      <div class="small muted">${mine ? "" : `For <b>${esc(t.user_name)}</b> · `}${t.due_label ? `due ${esc(t.due_label)}` : "no due time"}${t.overdue ? ' · <span class="bad-text">overdue</span>' : ""}
        · from ${esc(t.created_by_name)} ${esc(slWhen(t.created_at))}</div>
      ${t.status === "done" ? `<div class="small ok-text">✓ Done by ${esc(t.done_by_name)} ${esc(slWhen(t.done_at))}${t.done_note ? `: ${esc(t.done_note)}` : ""}</div>` : ""}
      ${t.can_close && !SL.offline ? `<div><button class="btn small ${t.status === "done" ? "ghost" : "primary"}" type="button" data-task="${esc(t.id)}" data-st="${t.status === "done" ? "open" : "done"}">${t.status === "done" ? "Open again" : "Mark done"}</button></div>` : ""}</div>`).join("")}</div>`
      : `<div class="table-wrap"><div class="empty">${SL.taskDone ? "No tasks done in the last 30 days." : "No open tasks. A manager can turn any note or message into a task (⋯ menu)."}</div></div>`}`;
  body.querySelectorAll("[data-view]").forEach((b) => b.addEventListener("click", () => { SL.taskView = b.dataset.view; route(); }));
  $("#sl-done", body).addEventListener("change", (e) => { SL.taskDone = e.target.checked; route(); });
  body.querySelectorAll("[data-task]").forEach((b) => b.addEventListener("click", () => {
    if (b.dataset.st === "open") {
      api(`/api/shift-log/tasks/${b.dataset.task}`, { method: "PUT", body: { status: "open" } }).then(() => route()).catch(slFail);
      return;
    }
    ckForm("Mark done", `<label class="span2">Note (optional)<input name="note" maxlength="1000" placeholder="What was done"></label>`, "Done", async (f) => {
      await api(`/api/shift-log/tasks/${b.dataset.task}`, { method: "PUT", body: { status: "done", note: f.note.value } });
      toast("Done");
      route();
    });
  }));
}

/* ---------- Flagged (managers) ---------- */
async function slFlagged(body) {
  const rows = await api(`/api/shift-log/flagged?location_id=${SL.loc}`);
  body.innerHTML = `<p class="small muted">Items supervisors flagged for the manager. Reply, turn them into tasks, then mark them done.</p>
    <div class="sl-flagged">${rows.map((m) => `<div class="card sl-pad"><div class="small muted">${esc(m.where)}</div>${slMsgHtml(m)}
      <button class="btn small primary" type="button" data-done="${esc(m.id)}">✓ Mark done</button></div>`).join("")
      || `<div class="table-wrap"><div class="empty">Nothing flagged.</div></div>`}</div>`;
  slWireMessages(body, (id) => rows.find((m) => m.id === id), () => route());
  body.querySelectorAll("[data-done]").forEach((b) => b.addEventListener("click", async () => {
    try {
      await api(`/api/shift-log/messages/${b.dataset.done}/flag`, { method: "POST", body: { flagged: false } });
      route();
    } catch (ex) { slFail(ex); }
  }));
}

/* ---------- Search ---------- */
async function slSearch(body) {
  const h = SL.home, s = SL.lastSearch || {};
  body.innerHTML = `<form class="card sl-search grid" novalidate>
      <label class="span2">Words<input name="q" value="${esc(s.q || "")}" placeholder="fryer, delivery, refund…" maxlength="100"></label>
      <label>Person<select name="person"><option value="">Anyone</option>${h.people.map((p) => `<option value="${esc(p.id)}" ${s.person === p.id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></label>
      <label>Tag<select name="tag"><option value="">Any tag</option>${Object.entries(h.tags).map(([k, v]) => `<option value="${esc(k)}" ${s.tag === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
      <label>From<input type="date" name="date_from" value="${esc(s.date_from || "")}"></label>
      <label>To<input type="date" name="date_to" value="${esc(s.date_to || "")}"></label>
      <label>Where<select name="where"><option value="all">Shift log and chat</option><option value="log" ${s.where === "log" ? "selected" : ""}>Shift log</option>
        <option value="chat" ${s.where === "chat" ? "selected" : ""}>Team chat</option></select></label>
      <div class="actions"><span class="grow"></span><button class="btn primary" type="submit">Search</button></div></form>
    <div id="sl-results"></div>`;
  const form = $("form", body), out = $("#sl-results", body);
  const run = async () => {
    const q = Object.fromEntries(["q", "person", "tag", "date_from", "date_to", "where"].map((k) => [k, form[k].value]));
    SL.lastSearch = q;
    try {
      const rows = await api(`/api/shift-log/search?${slQ({ location_id: SL.loc, ...q })}`);
      out.innerHTML = `<p class="small muted">${rows.length >= 100 ? "The newest 100" : slPlural(rows.length, "result")}</p>
        ${rows.map((m) => `<div class="card sl-pad sl-result"><div class="small"><a href="#${esc(m.page)}">${esc(m.where)}</a></div>${slMsgHtml(m)}</div>`).join("")}`;
      slWireMessages(out, (id) => rows.find((m) => m.id === id), () => run());
    } catch (ex) { out.innerHTML = `<p class="error">${esc(ex.message)}</p>`; }
  };
  form.addEventListener("submit", (e) => { e.preventDefault(); run(); });
  if (s.q || s.person || s.tag || s.date_from) run();
}

/* ---------- Announcements (Corporate and owners) ---------- */
async function slAnnounce(body) {
  const r = await api(`/api/shift-log/announcements?location_id=${SL.loc}`);
  body.innerHTML = `<form class="card grid sl-pad" novalidate>
      <h2 class="span2 sl-h">New announcement</h2>
      <fieldset class="span2"><legend>To</legend>
        <label class="check"><input type="checkbox" id="sl-all"> All my locations (${r.locations.length})</label>
        <div class="sl-people">${r.locations.map((l) => `<label class="check"><input type="checkbox" name="locs" value="${esc(l.id)}" ${l.id === SL.loc ? "checked" : ""}> ${esc(l.name)}</label>`).join("")}</div></fieldset>
      <label class="span2">Announcement<textarea name="text" rows="5" maxlength="4000" required></textarea></label>
      <label class="check span2"><input type="checkbox" name="ack" checked> Ask everyone to acknowledge it</label>
      <p class="small muted span2">It goes to the Announcements channel of each location. Everyone there is told in the app, and by email when email is set up. Staff can acknowledge but not reply.</p>
      <div class="actions span2"><span class="grow"></span><button class="btn primary" type="submit">Post announcement</button></div></form>
    <h2 class="sl-h">Sent</h2>
    ${r.announcements.map((a) => `<div class="card sl-pad sl-ann"><div class="small muted">${esc(slWhen(a.created_at))} · ${esc(a.by)}${a.source ? ` · from ${esc(a.source)}` : ""}</div>
      <div class="sl-text">${esc(a.text).replace(/\n/g, "<br>")}</div>
      ${a.needs_ack ? `<table class="sl-ack-table"><tbody>${a.locations.map((l) => `<tr><td>${esc(l.location)}</td>
        <td>${l.people ? `<b>${l.acked.length}</b> of ${l.people} acknowledged` : `<span class="muted">No one else works here yet</span>`}</td>
        <td class="small muted">${l.waiting.length ? `Waiting: ${l.waiting.map(esc).join(", ")}` : l.people ? "Everyone ✓" : ""}</td></tr>`).join("")}</tbody></table>` : ""}</div>`).join("")
      || `<p class="muted">No announcements yet.</p>`}`;
  const form = $("form", body);
  $("#sl-all", body).addEventListener("change", (e) => form.querySelectorAll("[name=locs]").forEach((c) => { c.checked = e.target.checked; }));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const ids = ckChecked(form, "locs");
    if (!ids.length) return toast("Choose at least one location", true);
    if (!form.text.value.trim()) return toast("Write the announcement", true);
    const btn = form.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      const out = await api("/api/shift-log/announcements", { method: "POST", body: { location_ids: ids, text: form.text.value, needs_ack: form.ack.checked } });
      toast(`Posted to ${slPlural(out.locations, "location")}`);
      route();
    } catch (ex) { slFail(ex); btn.disabled = false; }
  });
}

/* ---------- Alerts ---------- */
async function slAlerts(body) {
  const rows = await api(`/api/shift-log/alerts?location_id=${SL.loc}`);
  const unread = rows.filter((n) => !n.read).length;
  body.innerHTML = `<div class="sl-bar"><span class="small muted">The last 60 days.</span><span class="grow"></span>
      ${unread ? `<button class="btn small" type="button" id="sl-readall">Mark all read</button>` : ""}</div>
    ${rows.length ? `<div class="card"><ul class="sl-alerts">${rows.map((n) => `<li class="${n.read ? "" : "unread"}">
      <span class="sl-alert-ic">${SL_ICON[n.kind] || "🔔"}</span>
      <div><a href="${n.link ? "#" + esc(n.link) : "#"}" data-read="${n.id}">${esc(n.message)}</a>
        <div class="small muted">${esc(slWhen(n.created_at))}${n.email === "sent" ? " · emailed" : ""}${n.text === "sent" ? " · texted" : ""}</div></div></li>`).join("")}</ul></div>`
      : `<div class="table-wrap"><div class="empty">No alerts.</div></div>`}`;
  $("#sl-readall", body)?.addEventListener("click", async () => {
    try { await api("/api/shift-log/alerts/read", { method: "POST", body: { location_id: SL.loc } }); route(); } catch (ex) { slFail(ex); }
  });
  body.querySelectorAll("[data-read]").forEach((a) => a.addEventListener("click", () => {
    api("/api/shift-log/alerts/read", { method: "POST", body: { location_id: SL.loc, ids: [Number(a.dataset.read)] } }).catch(() => {});
  }));
}

/* ---------- Settings ---------- */
async function slSettings(body) {
  const h = SL.home, can = h.can, p = h.prefs;
  const ready = (on, what) => on ? `<span class="ok-text">ready</span>` : `<span class="muted">not set up yet (whoever looks after the app adds ${what} in Vercel)</span>`;
  body.innerHTML = `<form class="card grid sl-pad" id="sl-me" novalidate>
      <h2 class="span2 sl-h">My settings</h2>
      <label>Mobile number for texts<input name="phone" inputmode="tel" value="${esc(p.phone)}" placeholder="403-555-0123"></label>
      <label>Show messages in<select name="language"><option value="">The language they are written in</option>${Object.entries(h.languages).map(([k, v]) =>
        `<option value="${esc(k)}" ${p.language === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
      <label>Quiet hours from<input type="time" name="quiet_start" value="${esc(p.quiet_start)}"></label>
      <label>Quiet hours until<input type="time" name="quiet_end" value="${esc(p.quiet_end)}"></label>
      <label class="check span2"><input type="checkbox" name="urgent_text" ${p.urgent_text ? "checked" : ""}> Text me about Urgent and Safety messages (they always come, even in quiet hours)</label>
      <label class="check span2"><input type="checkbox" name="announce_email" ${p.announce_email ? "checked" : ""}> Email me announcements</label>
      <p class="small muted span2">Alerts always show in the app. Email: ${ready(h.email_ready, "the email settings")}. Texts: ${ready(h.text_ready, "the text message settings")}.
        Translation: ${ready(h.translate_ready, "GOOGLE_TRANSLATE_KEY")}.</p>
      <div class="actions span2"><span class="grow"></span><button class="btn primary" type="submit">Save my settings</button></div></form>
    ${can.manage ? `<form class="card sl-pad" id="sl-shifts" novalidate><h2 class="sl-h">The location's shifts</h2>
      <p class="small muted">Each shift has its own log. The manager is told when a shift log is not signed off by the time the shift ends.
        Times after midnight and before 4 AM count as the same night.</p>
      <div id="sl-shift-rows"></div>
      <div class="actions"><button class="btn small ghost" type="button" id="sl-add-shift">+ Add a shift</button><span class="grow"></span>
        <button class="btn primary" type="submit">Save shifts</button></div></form>` : ""}`;
  const me = $("#sl-me", body);
  me.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      h.prefs = await api("/api/shift-log/me/prefs", { method: "PUT", body: { phone: me.phone.value, language: me.language.value,
        quiet_start: me.quiet_start.value, quiet_end: me.quiet_end.value, urgent_text: me.urgent_text.checked, announce_email: me.announce_email.checked } });
      toast("Saved");
    } catch (ex) { slFail(ex); }
  });
  if (!can.manage) return;
  const rows = $("#sl-shift-rows", body);
  const row = (s) => `<div class="sl-shift-row"><input name="name" value="${esc(s.name || "")}" placeholder="Shift name" maxlength="40" aria-label="Shift name">
    <label class="small">ends <input type="time" name="end" value="${esc(s.end || "")}" aria-label="Ends at"></label>
    <input type="hidden" name="key" value="${esc(s.key || "")}">
    <button class="btn small ghost" type="button" data-rm aria-label="Remove">✕</button></div>`;
  rows.innerHTML = h.shifts.map(row).join("");
  rows.addEventListener("click", (e) => { if (e.target.matches("[data-rm]")) e.target.closest(".sl-shift-row").remove(); });
  $("#sl-add-shift", body).addEventListener("click", () => rows.insertAdjacentHTML("beforeend", row({})));
  $("#sl-shifts", body).addEventListener("submit", async (e) => {
    e.preventDefault();
    const shifts = [...rows.querySelectorAll(".sl-shift-row")].map((r) => ({ key: r.querySelector("[name=key]").value,
      name: r.querySelector("[name=name]").value, end: r.querySelector("[name=end]").value }));
    try {
      const out = await api("/api/shift-log/settings", { method: "PUT", body: { location_id: SL.loc, shifts } });
      h.shifts = out.shifts;
      rows.innerHTML = h.shifts.map(row).join("");
      toast("Shifts saved");
    } catch (ex) { slFail(ex); }
  });
}
