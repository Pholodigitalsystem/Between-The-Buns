/* Marketing and Social Media (Phase 1 Task Management). Uses the helpers in app.js, ckForm and
   ckChecked from checklist.js, and the picture helpers of branding-orders.js (boImages,
   boOpenFile, boBlob, boWhen, boQ).
   Locations: the 3-month promotion calendar, their posts, print and signage, special promotion
   requests, displays and results, the budget (owners) and which logins the social media team
   may use (owners). Staff and supervisors see the promotion calendar.
   Corporate and the social media team work by brand: the post calendar and the brand check,
   requests, quotes and proofs, the asset library, reports and settings. */
"use strict";

const MK = { st: null, scope: "loc", loc: null, brand: null, home: null, box: null,
  month: "", ptype: "", hide: [], postMonth: "", postShow: "", reqShow: "open", jobShow: "open",
  assetQ: "", assetKind: "", assetSeason: "", repMonth: "" };
const MK_ICON = { promotion: "📣", starting: "⏰", started: "▶️", ended: "🏁", post_review: "👀",
  post_approved: "✅", post_back: "↩️", post_change: "✏️", post_due: "⏰", request: "📝", overdue: "⏰",
  print: "🖨", display: "📷", asset: "🖼", login: "🔑", message: "💬" };
const MK_PLAT = { facebook: "f", instagram: "◎", google: "G" };

views.marketing = viewMarketing;
viewMarketing.module = true;

const mkFail = (ex) => toast(ex.message, true);
const mkBrand = () => MK.scope === "c";
const mkScope = () => (mkBrand() ? { brand_id: MK.brand } : { location_id: MK.loc });
const mkQ = (o = {}) => boQ({ ...mkScope(), ...o });
const mkApi = (path, o = {}, opts) => api(`/api/marketing/${path}${path.includes("?") ? "&" : "?"}${mkQ(o)}`, opts);
const mkPost = (path, body, o = {}) => mkApi(path, o, { method: "POST", body: body || {} });
const mkHref = (...p) => "#marketing/" + (mkBrand() ? ["c", MK.brand] : [MK.loc]).concat(p)
  .filter((x) => x !== undefined && x !== "").map(encodeURIComponent).join("/");
const mkN = (v) => v ? ` <span class="count">${v}</span>` : "";
const mkIso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const mkDate = (iso) => { const [y, m, d] = iso.split("-").map(Number); return new Date(y, m - 1, d); };
const mkDay = (iso, year = false) => iso ? mkDate(iso).toLocaleDateString(undefined,
  { weekday: "short", month: "short", day: "numeric", ...(year ? { year: "numeric" } : {}) }) : "";
const mkShort = (iso) => mkDate(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
const mkSpan = (a, b) => a === b ? mkDay(a) : `${mkDay(a)} – ${mkDay(b)}`;
const mkStatus = (s, name, kind = "post") => `<span class="badge mk-st mk-${kind}-${esc(s)}">${esc(name || s)}</span>`;
const mkLines = (t) => esc(t || "").replace(/\n/g, "<br>");
const mkSel = (name, map, val, blank) => `<select name="${name}">${blank !== undefined ? `<option value="">${esc(blank)}</option>` : ""}${Object.entries(map).map(([k, v]) =>
  `<option value="${esc(k)}" ${k === (val ?? "") ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>`;
const mkLink = (u) => /^https?:\/\//i.test(u || "") ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(u)}</a>` : esc(u || "");
const mkFileId = (url) => (url || "").split("/").pop();

/** Pictures are made smaller on the phone first; videos and PDFs go as they are (up to 4 MB). */
async function mkUpload(file, kind) {
  let blob = file, name = file.name || "photo.jpg";
  if (/^image\/(jpeg|png|webp|heic|heif)/.test(file.type)) {
    try {
      blob = boBlob(await shrinkImage(file, 1800, "image/jpeg", 2_500_000));
      name = name.replace(/\.(png|webp|heic|heif)$/i, ".jpg");
    } catch (_) { /* send it as it is */ }
  }
  if (blob.size > 4_000_000) throw new Error(`${name} is larger than 4 MB.${/^video/.test(file.type) ? " Add the video as a link instead." : ""}`);
  const res = await fetch(`/api/marketing/files?${mkQ({ kind, name })}`, {
    method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": blob.type || "application/octet-stream" }, body: blob,
  }).catch(() => { throw new Error("Files need the internet"); });
  const j = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(j.detail || "The file could not be sent");
  return j;
}
function mkPick(accept, multiple = false) {
  return new Promise((resolve) => {
    const i = Object.assign(document.createElement("input"), { type: "file", accept, multiple });
    i.addEventListener("change", () => resolve([...i.files]));
    i.click();
  });
}
function mkMedia(m) {
  if (m.link) return `<a class="mk-media link" href="${esc(m.link)}" target="_blank" rel="noopener noreferrer">▶ Video link</a>`;
  if (/^image\//.test(m.type || "")) return `<img class="mk-media" alt="" data-bo-src="${esc(m.url)}" data-zoom="${esc(m.url)}">`;
  return `<button type="button" class="mk-media file" data-open="${esc(m.url)}">${/^video/.test(m.type || "") ? "▶ Video" : "📄 File"}</button>`;
}
function mkWire(root) {
  boImages(root);
  root.addEventListener("click", (e) => {
    const o = e.target.closest("[data-open]");
    if (o) { e.preventDefault(); boOpenFile(o.dataset.open, o.dataset.name || "file"); }
    const z = e.target.closest("[data-zoom]");
    if (z) boOpenFile(z.dataset.zoom);
  });
}
function mkTimeline(rows, names) {
  return rows?.length ? `<ol class="bo-time">${rows.slice().reverse().map((t) => `<li><b>${esc(names[t.status] || t.status)}</b>
    <span class="small muted">${esc(boWhen(t.at))}${t.by ? " · " + esc(t.by) : ""}</span>${t.note ? `<div class="small">${esc(t.note)}</div>` : ""}</li>`).join("")}</ol>` : "";
}
function mkMessages(rows, can, placeholder, send) {
  const html = `<div class="bo-msgs">${(rows || []).map((m) => `<div class="bo-msg ${m.corporate ? "corp" : ""}"><div class="small muted">${esc(m.by)}${m.corporate ? " (Corporate)" : ""} · ${esc(boWhen(m.at))}</div>${m.question ? "❓ " : ""}${esc(m.text)}</div>`).join("") || '<p class="small muted">No messages yet.</p>'}</div>
    ${can ? `<form class="bo-msg-form mk-msg" novalidate><textarea name="text" rows="2" maxlength="2000" placeholder="${esc(placeholder)}" required></textarea><button class="btn" type="submit">Send</button></form>` : ""}`;
  return { html, wire(root) {
    $(".mk-msg", root)?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const text = e.target.text.value.trim();
      if (!text) return;
      try { await send(text); route(); } catch (ex) { mkFail(ex); }
    });
  } };
}

/* ---------- The page ---------- */
async function viewMarketing(box, scope = "", a = "", b = "", c = "") {
  MK.box = box;
  const st = MK.st = await api("/api/marketing/status");
  if (st.brands.length && (st.is_admin || st.is_team)) {
    MK.scope = "c";
    const want = scope === "c" ? a : "";
    MK.brand = st.brands.some((x) => x.id === want) ? want : (st.brands.some((x) => x.id === MK.brand) ? MK.brand : st.brands[0].id);
    MK.home = await api(`/api/marketing/home?brand_id=${MK.brand}`);
    return mkPage(box, scope === "c" ? b : "", scope === "c" ? c : "");
  }
  if (!st.locations.length) {
    box.innerHTML = `<div class="crumbs"><a href="#task-management">Task Management</a> › Marketing</div>
      <div class="page-head"><h1>Marketing and Social Media</h1></div><div class="table-wrap"><div class="empty">Marketing is not
      turned on at any ${st.is_admin ? "" : "of your "}locations. ${st.is_admin ? "Turn it on in Task Management." : "Ask an admin to turn it on."}</div></div>`;
    return;
  }
  MK.scope = "loc";
  if (scope && st.locations.some((l) => l.id === scope)) MK.loc = scope;
  else if (!st.locations.some((l) => l.id === MK.loc)) MK.loc = st.locations[0].id;
  MK.home = await api(`/api/marketing/home?location_id=${MK.loc}`);
  return mkPage(box, a, b);
}

async function mkPage(box, page, id) {
  const h = MK.home, can = h.can, cn = h.counts;
  const pages = { "": mkCalendar, calendar: mkCalendar, promotion: mkPromotion, alerts: mkAlerts };
  const tabs = [["calendar", "Promotions"]];
  if (can.posts) { Object.assign(pages, { posts: mkPosts, post: mkPostPage }); tabs.push(["posts", "Posts" + mkN((cn.review || 0) + (cn.changes || 0) + (cn.drafts || 0))]); }
  if (can.requests) { Object.assign(pages, { requests: mkRequests, request: mkRequestPage }); tabs.push(["requests", "Requests" + mkN(cn.requests)]); }
  if (can.print) { pages.print = mkPrint; tabs.push(["print", "Print & signage" + mkN(cn.print)]); }
  if (can.assets) { pages.assets = mkAssets; tabs.push(["assets", "Library" + mkN(cn.assets)]); }
  if (can.costs) { pages.budget = mkBudget; tabs.push(["budget", "Budget"]); }
  if (can.reports) { pages.reports = mkReports; tabs.push(["reports", "Reports"]); }
  if (can.logins) { pages.logins = mkLogins; tabs.push(["logins", "Logins"]); }
  if (can.settings) { pages.settings = mkSettings; tabs.push(["settings", "Settings"]); }
  tabs.push(["alerts", "Alerts" + mkN(cn.alerts)]);
  const key = page in pages ? page : "";
  const active = { "": "calendar", promotion: "calendar", post: "posts", request: "requests" }[key] ?? key;
  const st = MK.st;
  let picker;
  if (mkBrand()) {
    picker = st.brands.length > 1 ? `<select id="mk-pick" aria-label="Brand">${st.brands.map((b) =>
      `<option value="c/${esc(b.id)}" ${b.id === MK.brand ? "selected" : ""}>${esc(b.name)}</option>`).join("")}</select>` : `<span class="muted">${esc(h.brand.name)}</span>`;
  } else {
    picker = st.locations.length > 1 ? `<select id="mk-pick" aria-label="Location">${st.locations.map((l) =>
      `<option value="${esc(l.id)}" ${l.id === MK.loc ? "selected" : ""}>${esc(boLocName(l))}</option>`).join("")}</select>` : `<span class="muted">${esc(boLocName(h.location))}</span>`;
  }
  box.innerHTML = `<div class="crumbs"><a href="#task-management">Task Management</a> › Marketing</div>
    <div class="page-head"><h1>Marketing and Social Media</h1>${picker}
      <span class="badge role-${esc(h.role === "social" ? "social_media" : h.role)}">${esc(h.role_name)}</span></div>
    ${can.settings && !h.email_ready ? `<div class="note warn small">Email is not set up on this server, so requests and reminders are shown in the app only.</div>` : ""}
    <div class="tabs" role="tablist">${tabs.map(([k, v]) => `<a role="tab" href="${mkHref(k)}" class="${k === active ? "active" : ""}">${v}</a>`).join("")}</div>
    <div id="mk-body"></div>`;
  boKeepTabInView(box);
  $("#mk-pick", box)?.addEventListener("change", (e) => { location.hash = "#marketing/" + e.target.value; });
  await pages[key]($("#mk-body", box), id);
}

/* ---------- The 3-month promotion calendar (SOP 4) ---------- */
function mkMonthStart(iso) { const d = mkDate(iso || MK.home.today); return mkIso(new Date(d.getFullYear(), d.getMonth(), 1)); }
function mkAddMonths(iso, n) { const d = mkDate(iso); return mkIso(new Date(d.getFullYear(), d.getMonth() + n, 1)); }

async function mkCalendar(body) {
  const h = MK.home, can = h.can;
  MK.month = MK.month || mkMonthStart();
  const start = MK.month, end = mkIso(new Date(mkDate(mkAddMonths(start, 3)).getTime() - 86400000));
  const cal = await mkApi("calendar", { start, end });
  const shownKinds = Object.keys(h.kinds).filter((k) => !MK.hide.includes(k));
  const promos = cal.promotions.filter((p) => shownKinds.includes(p.kind) && (!MK.ptype || p.type === MK.ptype || p.kind !== "promotion"));
  const posts = MK.hide.includes("posts") ? [] : cal.posts;
  const holidays = MK.hide.includes("holidays") ? [] : cal.holidays;
  const staffView = !can.posts;
  const label = (iso) => mkDate(iso).toLocaleDateString(undefined, { month: "long", year: "numeric" });
  const chipsFor = [...Object.entries(h.kinds).filter(([k]) => !staffView || k === "promotion"), ["holidays", "Holidays and food days"], ...(staffView ? [] : [["posts", "Posts"]])];
  body.innerHTML = `<div class="bo-bar">
      <button class="btn small ghost" type="button" data-m="-1" aria-label="Earlier">◀</button>
      <b>${esc(label(start))} – ${esc(label(mkAddMonths(start, 2)))}</b>
      <button class="btn small ghost" type="button" data-m="1" aria-label="Later">▶</button>
      <button class="btn small ghost" type="button" data-m="0">Today</button>
      ${h.types.length && !staffView ? `<select id="mk-type" aria-label="Type"><option value="">Every type</option>${h.types.map((t) => `<option ${t === MK.ptype ? "selected" : ""}>${esc(t)}</option>`).join("")}</select>` : ""}
      <span class="grow"></span>
      ${can.plan ? `<button class="btn primary small" type="button" id="mk-add">+ Add to the calendar</button>` : ""}</div>
    <div class="bo-chips">${chipsFor.map(([k, v]) => `<label class="check mk-key mk-k-${esc(k)}"><input type="checkbox" data-hide="${esc(k)}" ${MK.hide.includes(k) ? "" : "checked"}> ${esc(v)}</label>`).join("")}
      ${!staffView && h.local_days.length ? `<span class="small muted mk-localday-key">Location post days: ${h.local_days.map((d) => esc(h.day_names[d])).join(", ")}</span>` : ""}</div>
    ${[0, 1, 2].map((n) => mkMonthGrid(mkAddMonths(start, n), promos, posts, holidays, h.local_days, !staffView)).join("")}
    <h3 class="bo-h">In these 3 months</h3>
    ${promos.length ? `<div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Dates</th><th>What</th><th>Where</th></tr></thead><tbody>
      ${promos.map((p) => `<tr data-open-p="${esc(p.id)}"><td class="mk-nowrap">${esc(mkShort(p.start_date))}${p.end_date !== p.start_date ? ` –<br>${esc(mkShort(p.end_date))}` : ""}</td>
        <td><b>${esc(p.name)}</b>${p.offer ? `<div class="small muted">${esc(p.offer)}</div>` : ""}
        <div>${p.kind !== "promotion" ? `<span class="badge mk-kind mk-k-${esc(p.kind)}">${esc(p.kind_name)}</span> ` : ""}${p.type ? `<span class="badge">${esc(p.type)}</span>` : ""}${p.kind === "promotion" && !p.published ? ` <span class="badge bo-flag">Not published</span>` : ""}</div></td>
        <td class="small">${esc(p.where)}</td></tr>`).join("")}
      </tbody></table></div>` : `<div class="table-wrap"><div class="empty">Nothing on the calendar for these months yet.</div></div>`}`;
  body.querySelectorAll("[data-m]").forEach((b) => b.addEventListener("click", () => {
    MK.month = b.dataset.m === "0" ? mkMonthStart() : mkAddMonths(MK.month, Number(b.dataset.m) * 3);
    mkCalendar(body);
  }));
  $("#mk-type", body)?.addEventListener("change", (e) => { MK.ptype = e.target.value; mkCalendar(body); });
  body.querySelectorAll("[data-hide]").forEach((c) => c.addEventListener("change", () => {
    MK.hide = c.checked ? MK.hide.filter((k) => k !== c.dataset.hide) : [...MK.hide, c.dataset.hide];
    mkCalendar(body);
  }));
  $("#mk-add", body)?.addEventListener("click", () => mkPromoForm(null));
  body.addEventListener("click", (e) => {
    const p = e.target.closest("[data-open-p]");
    if (p) { location.hash = mkHref("promotion", p.dataset.openP); return; }
    const po = e.target.closest("[data-open-post]");
    if (po) { location.hash = mkHref("post", po.dataset.openPost); return; }
    const d = e.target.closest("[data-day]");
    if (d) mkDayDialog(d.dataset.day, promos, posts, holidays);
  });
}

function mkMonthGrid(first, promos, posts, holidays, localDays, showLocal) {
  const d0 = mkDate(first), month = d0.getMonth();
  const lead = (d0.getDay() + 6) % 7; // Monday first
  const days = new Date(d0.getFullYear(), month + 1, 0).getDate();
  const today = MK.home.today;
  const cells = [];
  for (let i = 0; i < lead; i++) cells.push(`<div class="mk-cell out"></div>`);
  for (let n = 1; n <= days; n++) {
    const iso = mkIso(new Date(d0.getFullYear(), month, n));
    const wd = (new Date(d0.getFullYear(), month, n).getDay() + 6) % 7;
    const ps = promos.filter((p) => p.start_date <= iso && iso <= p.end_date);
    const hs = holidays.filter((x) => x.date === iso);
    const pp = posts.filter((x) => x.post_date === iso);
    cells.push(`<div class="mk-cell${iso === today ? " today" : ""}${showLocal && localDays.includes(wd) ? " local" : ""}" data-day="${iso}" tabindex="0" role="button" aria-label="${esc(mkDay(iso))}">
      <span class="mk-dn">${n}</span>
      ${hs.map((x) => `<span class="mk-hol" title="${esc(x.name)}">${esc(x.name)}</span>`).join("")}
      ${ps.map((p) => `<span class="mk-chip mk-k-${esc(p.kind)}${p.kind === "promotion" && !p.published ? " draft" : ""}" data-open-p="${esc(p.id)}" title="${esc(p.name)}">${esc(p.name)}</span>`).join("")}
      ${pp.length ? `<span class="mk-posts">${pp.slice(0, 4).map((x) => `<span class="mk-plat mk-ps-${esc(x.status)}" title="${esc(x.platform_name)} · ${esc(x.status_name)}">${MK_PLAT[x.platform] || "•"}</span>`).join("")}${pp.length > 4 ? `+${pp.length - 4}` : ""}</span>` : ""}</div>`);
  }
  while (cells.length % 7) cells.push(`<div class="mk-cell out"></div>`);
  const names = MK.home.day_names.map((d) => d.slice(0, 3));
  return `<h3 class="bo-h">${esc(d0.toLocaleDateString(undefined, { month: "long", year: "numeric" }))}</h3>
    <div class="mk-month">${names.map((d) => `<div class="mk-wd">${esc(d)}</div>`).join("")}${cells.join("")}</div>`;
}

function mkDayDialog(iso, promos, posts, holidays) {
  const h = MK.home, can = h.can;
  const ps = promos.filter((p) => p.start_date <= iso && iso <= p.end_date);
  const hs = holidays.filter((x) => x.date === iso);
  const pp = posts.filter((x) => x.post_date === iso);
  const wd = (mkDate(iso).getDay() + 6) % 7;
  const localOk = can.local_posts && h.local_days.includes(wd) && iso >= h.today;
  const d = modal(mkDay(iso, true), `<div class="mk-dlg">
    ${hs.map((x) => `<div class="mk-hol big">🎉 ${esc(x.name)}</div>`).join("")}
    ${ps.length ? `<ul class="mk-daylist">${ps.map((p) => `<li><a href="${mkHref("promotion", p.id)}">${esc(p.name)}</a> <span class="small muted">${esc(mkSpan(p.start_date, p.end_date))} · ${esc(p.kind_name)}</span></li>`).join("")}</ul>` : ""}
    ${pp.length ? `<h4>Posts</h4><ul class="mk-daylist">${pp.map((x) => `<li><a href="${mkHref("post", x.id)}">${esc(x.platform_name)}${x.post_time ? " " + esc(x.post_time) : ""}</a> ${mkStatus(x.status, x.status_name)} <span class="small muted">${esc(x.location)}</span><div class="small">${esc(x.caption)}</div></li>`).join("")}</ul>` : ""}
    ${!ps.length && !pp.length && !hs.length ? `<p class="muted">Nothing on this day.</p>` : ""}
    <div class="actions"><span class="grow"></span>
      ${can.plan ? `<button class="btn" type="button" data-a="promo">+ Add from this day</button>` : ""}
      ${can.make_posts || localOk ? `<button class="btn" type="button" data-a="post">+ Post on this day</button>` : ""}
      <button class="btn ghost" type="button" data-close>Close</button></div></div>`);
  $("[data-close]", d).addEventListener("click", () => d.close());
  $("[data-a=promo]", d)?.addEventListener("click", () => { d.close(); mkPromoForm(null, iso); });
  $("[data-a=post]", d)?.addEventListener("click", () => { d.close(); mkPostForm(null, { post_date: iso }); });
}

/** Corporate adds promotions, holidays, local events and blackout dates (SOP 4.2). */
function mkPromoForm(p, day) {
  const h = MK.home;
  const v = p || { kind: "promotion", start_date: day || "", end_date: day || "", location_ids: [] };
  ckForm(p ? `Change ${p.name}` : "Add to the calendar", `
    <label>What is it ${mkSel("kind", h.kinds, v.kind)}</label>
    <label>Type <input name="ptype" list="mk-types" maxlength="60" value="${esc(v.type || "")}" placeholder="For example Limited-time offer"></label>
    <datalist id="mk-types">${h.types.map((t) => `<option>${esc(t)}</option>`).join("")}</datalist>
    <label class="span2">Name <input name="name" required maxlength="200" value="${esc(v.name || "")}"></label>
    <label>Start date <input type="date" name="start_date" required value="${esc(v.start_date)}"></label>
    <label>End date <input type="date" name="end_date" required value="${esc(v.end_date)}"></label>
    <label class="span2">Offer <textarea name="offer" rows="2" maxlength="2000">${esc(v.offer || "")}</textarea></label>
    <label class="span2">Items and prices <textarea name="items" rows="2" maxlength="4000">${esc(v.items || "")}</textarea></label>
    <label>Rules <textarea name="rules" rows="2" maxlength="4000">${esc(v.rules || "")}</textarea></label>
    <label>Not included <textarea name="exclusions" rows="2" maxlength="2000">${esc(v.exclusions || "")}</textarea></label>
    <fieldset class="span2"><legend>Locations (none ticked: every location)</legend><div class="bo-people">${h.locations.map((l) =>
      `<label class="check"><input type="checkbox" name="loc" value="${esc(l.id)}" ${v.location_ids.includes(l.id) ? "checked" : ""}> ${esc(l.name)}</label>`).join("")}</div></fieldset>
    <label>Stock to order ahead <input name="stock_items" maxlength="2000" value="${esc(v.stock_items || "")}" placeholder="For example brioche buns, cheddar"></label>
    <label>Review link (Google, for printed QR codes) <input name="review_link" maxlength="500" value="${esc(v.review_link || "")}" placeholder="https://"></label>
    <label class="span2">Notes for the locations <textarea name="notes" rows="2" maxlength="4000">${esc(v.notes || "")}</textarea></label>
    ${p ? "" : `<p class="small muted span2">A promotion is a draft until you publish it; holidays, events and blackout dates show at once.</p>`}`,
  p ? "Save" : "Add", async (f, form) => {
    const out = { kind: f.kind.value, ptype: f.ptype.value, name: f.name.value, start_date: f.start_date.value, end_date: f.end_date.value,
      offer: f.offer.value, items: f.items.value, rules: f.rules.value, exclusions: f.exclusions.value, location_ids: ckChecked(form, "loc"),
      stock_items: f.stock_items.value, review_link: f.review_link.value, notes: f.notes.value };
    if (!out.start_date || !out.end_date) throw new Error("Choose the dates");
    const r = p ? await mkApi(`promotions/${p.id}`, {}, { method: "PUT", body: out }) : await mkPost("promotions", out);
    toast(p ? "Saved" : "Added");
    location.hash = mkHref("promotion", r.id);
    route();
  }, { wide: true });
}

/* ---------- One promotion ---------- */
async function mkPromotion(body, id) {
  const h = MK.home, can = h.can, corp = h.role === "admin";
  const p = await mkApi(`promotions/${id}`);
  const isPromo = p.kind === "promotion";
  const started = p.start_date <= h.today;
  const disp = !mkBrand() ? (p.displays || [])[0] : null;
  const res = !mkBrand() ? (p.results || [])[0] : null;
  body.innerHTML = `<p><a href="${mkHref("calendar")}">← Calendar</a></p>
    <div class="bo-head"><h2>${esc(p.name)}</h2>${p.kind !== "promotion" ? `<span class="badge mk-kind mk-k-${esc(p.kind)}">${esc(p.kind_name)}</span>` : ""}
      ${p.type ? `<span class="badge">${esc(p.type)}</span>` : ""}${isPromo && !p.published ? `<span class="badge bo-flag">Not published</span>` : ""}</div>
    ${p.clashes?.length ? `<div class="note warn">⚠️ On the same dates: ${p.clashes.map(esc).join("; ")}</div>` : ""}
    ${corp ? `<div class="bo-acts">
      ${isPromo ? (p.published ? `<button class="btn" type="button" data-a="unpublish">Take off the calendar</button>` : `<button class="btn primary" type="button" data-a="publish">Publish to the locations</button>`) : ""}
      ${p.request_id ? "" : `<button class="btn" type="button" data-a="edit">Change</button>`}
      ${!p.request_id && !(isPromo && p.published) ? `<button class="btn danger-ghost" type="button" data-a="delete">Remove</button>` : ""}
      ${can.make_posts && isPromo ? `<button class="btn" type="button" data-a="newpost">+ Post for this promotion</button>` : ""}</div>`
      : can.make_posts && isPromo ? `<div class="bo-acts"><button class="btn" type="button" data-a="newpost">+ Post for this promotion</button></div>` : ""}
    <div class="bo-cols"><div class="card bo-pad bo-info"><dl>
      <dt>Dates</dt><dd>${esc(mkDay(p.start_date, true))} to ${esc(mkDay(p.end_date, true))}</dd>
      <dt>Where</dt><dd>${esc(p.where)}</dd>
      ${p.offer ? `<dt>Offer</dt><dd>${mkLines(p.offer)}</dd>` : ""}
      ${p.items ? `<dt>Items and prices</dt><dd>${mkLines(p.items)}</dd>` : ""}
      ${p.rules ? `<dt>Rules</dt><dd>${mkLines(p.rules)}</dd>` : ""}
      ${p.exclusions ? `<dt>Not included</dt><dd>${mkLines(p.exclusions)}</dd>` : ""}
      ${p.stock_items ? `<dt>Order ahead</dt><dd>${esc(p.stock_items)}</dd>` : ""}
      ${p.review_link ? `<dt>Review link</dt><dd>${mkLink(p.review_link)}</dd>` : ""}
      ${p.notes ? `<dt>Notes</dt><dd>${mkLines(p.notes)}</dd>` : ""}
      ${p.request ? `<dt>Request</dt><dd><a href="${mkHref("request", p.request.id)}">${esc(p.request.number)}</a></dd>` : ""}
    </dl></div><div>
    ${isPromo && can.enter_results && !mkBrand() ? `<div class="card bo-pad"><h3 class="bo-h">In the restaurant</h3>
      <div class="mk-disp">
        <div>${disp?.up_at ? `✅ Materials up · ${esc(disp.up_by)}, ${esc(boWhen(disp.up_at))}` : `<button class="btn small" type="button" data-d="up">Tick: materials are up</button>`}</div>
        <div>${disp?.down_at ? `✅ Taken down · ${esc(disp.down_by)}, ${esc(boWhen(disp.down_at))}` : disp?.up_at ? `<button class="btn small" type="button" data-d="down">Tick: materials are taken down</button>` : `<span class="small muted">Take them down on the end date.</span>`}</div>
        <div class="bo-thumbs">${(disp?.photos || []).map((u) => `<img alt="Display photo" data-bo-src="${esc(u)}" data-zoom="${esc(u)}">`).join("")}</div>
        <button class="btn small ghost" type="button" data-d="photo">📷 Add display photos for Corporate</button></div>
      ${started ? `<form class="mk-result" novalidate><h4>How it went</h4>
        <label>Number redeemed or sold <input type="number" name="redeemed" min="0" inputmode="numeric" value="${res?.redeemed ?? ""}"></label>
        <label>Notes <textarea name="note" rows="2" maxlength="2000">${esc(res?.note || "")}</textarea></label>
        <div class="actions"><span class="small muted">${res ? `Saved by ${esc(res.by)}, ${esc(boWhen(res.at))}` : ""}</span><span class="grow"></span><button class="btn" type="submit">Save</button></div></form>`
        : `<p class="small muted">Enter how it went once it has started.</p>`}</div>` : ""}
    ${p.posts?.length ? `<div class="card bo-pad"><h3 class="bo-h">Posts</h3>${mkPostRows(p.posts)}</div>` : ""}
    ${p.print_jobs?.length ? `<div class="card bo-pad"><h3 class="bo-h">Print and signage</h3><ul class="mk-daylist">${p.print_jobs.map((j) =>
      `<li><a href="${mkHref("print", j.id)}">${esc(j.number)} ${esc(j.item_name)}</a> ${mkStatus(j.status, j.status_name, "job")}${mkBrand() ? ` <span class="small muted">${esc(j.location)}</span>` : ""}</li>`).join("")}</ul></div>` : ""}
    </div></div>
    ${mkBrand() && corp && isPromo && (p.displays?.length || p.results?.length) ? `<h3 class="bo-h">Locations</h3><div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Location</th><th>Materials</th><th>Photos</th><th>Redeemed</th></tr></thead><tbody>
      ${[...new Set([...(p.displays || []).map((x) => x.location_id), ...(p.results || []).map((x) => x.location_id)])].map((lid) => {
        const dd = p.displays.find((x) => x.location_id === lid), rr = p.results.find((x) => x.location_id === lid);
        return `<tr><td>${esc((dd || rr).location)}</td><td class="small">${dd?.up_at ? "Up " + esc(boWhen(dd.up_at)) : "—"}${dd?.down_at ? "<br>Down " + esc(boWhen(dd.down_at)) : ""}</td>
          <td><div class="bo-thumbs">${(dd?.photos || []).map((u) => `<img alt="" data-bo-src="${esc(u)}" data-zoom="${esc(u)}">`).join("")}</div></td>
          <td>${rr ? `${rr.redeemed ?? "—"}${rr.note ? `<div class="small muted">${esc(rr.note)}</div>` : ""}` : "—"}</td></tr>`;
      }).join("")}</tbody></table></div>` : ""}
    ${p.costs ? `<h3 class="bo-h">Spending ${p.spent ? `· ${esc(p.spent)}` : ""}</h3>${mkCostTable(p.costs)}
      <button class="btn small" type="button" data-a="cost">+ Add spending</button>` : ""}`;
  mkWire(body);
  const act = async (a) => {
    try {
      if (a === "edit") return mkPromoForm({ ...p, type: p.type });
      if (a === "newpost") return mkPostForm(null, { promotion_id: p.id, post_date: p.start_date >= h.today ? p.start_date : h.today });
      if (a === "cost") return mkCostForm(p.id);
      if (a === "delete") {
        if (!confirm(`Remove ${p.name}?`)) return;
        await mkApi(`promotions/${p.id}`, {}, { method: "DELETE" });
        location.hash = mkHref("calendar");
        return;
      }
      if (a === "publish") {
        return ckForm(`Publish ${p.name}`, `<p class="span2">The managers and owners of ${esc(p.where)} are told, and the promotion shows on their calendar.</p>
          ${p.shift_log_on ? `<label class="check span2"><input type="checkbox" name="announce" checked> Also post it in the Shift Log's Announcements, for every shift to read</label>` : ""}`,
        "Publish", async (f) => {
          await mkPost(`promotions/${p.id}/publish`, { on: true, announce: !!f.announce?.checked });
          toast("Published");
          route();
        });
      }
      if (a === "unpublish") {
        if (!confirm("Take it off the locations' calendar?")) return;
        await mkPost(`promotions/${p.id}/publish`, { on: false });
        route();
      }
    } catch (ex) { mkFail(ex); }
  };
  body.querySelectorAll("[data-a]").forEach((b) => b.addEventListener("click", () => act(b.dataset.a)));
  body.querySelectorAll("[data-d]").forEach((b) => b.addEventListener("click", async () => {
    try {
      let photo_ids = [];
      if (b.dataset.d === "photo") {
        const files = await mkPick("image/*", true);
        if (!files.length) return;
        toast("Sending…");
        for (const f of files.slice(0, 6)) photo_ids.push((await mkUpload(f, "display")).id);
      }
      await mkPost(`promotions/${p.id}/display`, { step: b.dataset.d, photo_ids });
      toast("Saved");
      route();
    } catch (ex) { mkFail(ex); }
  }));
  $(".mk-result", body)?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      await mkApi(`promotions/${p.id}/result`, {}, { method: "PUT", body: { redeemed: f.redeemed.value === "" ? null : Number(f.redeemed.value), note: f.note.value } });
      toast("Saved");
      route();
    } catch (ex) { mkFail(ex); }
  });
}

/* ---------- Posts (SOP 5) ---------- */
function mkPostRows(rows, withDate = true) {
  return `<ul class="mk-postlist">${rows.map((x) => `<li><a href="${mkHref("post", x.id)}" class="mk-postrow">
    <span class="bo-mini">${x.thumb ? `<img alt="" data-bo-src="${esc(x.thumb)}">` : `<span class="mk-plat big">${MK_PLAT[x.platform] || "•"}</span>`}</span>
    <span class="grow"><b>${esc(x.platform_name)}</b>${withDate ? ` · ${esc(mkDay(x.post_date))}` : ""}${x.post_time ? ` ${esc(x.post_time)}` : ""}
      ${x.kind === "local" ? `<span class="badge">Location post</span>` : ""} ${mkStatus(x.status, x.status_name)}${x.change_open ? ` <span class="badge bo-flag">Change asked</span>` : ""}
      <span class="small muted">${esc(x.location)}${x.promotion ? " · " + esc(x.promotion) : ""}</span>
      <span class="small mk-cap">${esc(x.caption) || '<i class="muted">No caption yet</i>'}</span></span></a></li>`).join("")}</ul>`;
}

async function mkPosts(body) {
  const h = MK.home, can = h.can;
  MK.postMonth = MK.postMonth || h.today.slice(0, 7);
  const from = MK.postMonth + "-01";
  const to = mkIso(new Date(mkDate(mkAddMonths(from, 1)).getTime() - 86400000));
  const q = MK.postShow === "changes" ? { status: "changes" } : MK.postShow ? { status: MK.postShow } : {};
  const rows = await mkApi("posts", MK.postShow && MK.postShow !== "posted" ? q : { date_from: from, date_to: to, ...q });
  const chip = (k, v) => `<button class="btn small ${MK.postShow === k ? "primary" : "ghost"}" type="button" data-show="${k}">${esc(v)}</button>`;
  const byDay = {};
  rows.forEach((r) => (byDay[r.post_date] = byDay[r.post_date] || []).push(r));
  body.innerHTML = `<div class="bo-bar">
      <input type="month" id="mk-month" value="${esc(MK.postMonth)}" aria-label="Month" ${MK.postShow && MK.postShow !== "posted" ? "disabled" : ""}>
      <span class="grow"></span>
      ${can.make_posts ? `<button class="btn primary small" type="button" id="mk-new">+ New post</button>` : ""}
      ${can.local_posts ? `<button class="btn primary small" type="button" id="mk-new">+ Location post</button>` : ""}
      ${can.posts ? `<button class="btn small ghost" type="button" id="mk-caps">Caption templates</button>` : ""}</div>
    <div class="bo-chips">${chip("", "This month")}${chip("draft", "Drafts")}${chip("review", "In review")}${chip("approved", "Approved")}${chip("scheduled", "Scheduled")}${chip("posted", "Posted")}${chip("changes", "Change asked")}</div>
    ${can.local_posts ? `<div class="note small">Your location posts its own content on ${h.local_days.map((d) => esc(h.day_names[d])).join(" and ") || "the days Corporate chooses"}. Corporate approves every post before it goes up.</div>` : ""}
    ${rows.length ? Object.entries(byDay).map(([d, list]) => `<h3 class="bo-h">${esc(mkDay(d, true))}</h3><div class="card">${mkPostRows(list, false)}</div>`).join("")
      : `<div class="table-wrap"><div class="empty">No posts here.</div></div>`}`;
  boImages(body);
  $("#mk-month", body).addEventListener("change", (e) => { MK.postMonth = e.target.value || h.today.slice(0, 7); mkPosts(body); });
  body.querySelectorAll("[data-show]").forEach((b) => b.addEventListener("click", () => { MK.postShow = b.dataset.show; mkPosts(body); }));
  $("#mk-new", body)?.addEventListener("click", () => mkPostForm(null, {}));
  $("#mk-caps", body)?.addEventListener("click", () => mkCaptionsDialog());
}

async function mkCaptionsDialog(onPick) {
  try {
    const rows = await mkApi("captions");
    const d = modal("Caption templates", `<div class="mk-dlg">${rows.length ? rows.map((c) => `<div class="card bo-pad"><b>${esc(c.name)}</b>
      <div class="small mk-pre">${mkLines(c.text)}</div>${onPick ? `<button class="btn small" type="button" data-pick="${esc(c.id)}">Use this</button>` : ""}</div>`).join("")
      : `<p class="muted">Corporate has not added caption templates yet${MK.home.can.settings ? " (Settings)" : ""}.</p>`}
      <div class="actions"><span class="grow"></span><button class="btn ghost" type="button" data-close>Close</button></div></div>`, { wide: true });
    $("[data-close]", d).addEventListener("click", () => d.close());
    d.querySelectorAll("[data-pick]").forEach((b) => b.addEventListener("click", () => { onPick(rows.find((c) => c.id === b.dataset.pick).text); d.close(); }));
  } catch (ex) { mkFail(ex); }
}

/** Make or change a post: platform, date and time, caption, hashtags, pictures, short videos
    or a video link (SOP 5.2). */
async function mkPostForm(post, preset = {}) {
  const h = MK.home;
  let promos = [];
  try { promos = await mkApi("promotions", { show: "upcoming" }); } catch (_) { /* none */ }
  const v = post || { platform: "facebook", post_date: preset.post_date || "", post_time: "", caption: "", hashtags: "", media: [],
    promotion_id: preset.promotion_id || "", location_id: "", has_people: false, kind: mkBrand() ? "brand" : "local" };
  const media = (v.media || []).map((m) => ({ ...m }));
  const plats = v.kind === "local" ? h.platforms : h.platforms;
  const d = ckForm(post ? "Change the post" : v.kind === "local" ? "New location post" : "New post", `
    <label>Platform ${mkSel("platform", plats, v.platform)}</label>
    ${mkBrand() ? `<label>For ${mkSel("location_id", Object.fromEntries(h.locations.map((l) => [l.id, l.name])), v.location_id || "", "All locations")}</label>` : "<span></span>"}
    <label>Date <input type="date" name="post_date" required value="${esc(v.post_date)}"></label>
    <label>Time <input type="time" name="post_time" value="${esc(v.post_time || "")}"></label>
    ${v.kind === "local" ? `<p class="small muted span2">Location posts are on ${h.local_days.map((x) => esc(h.day_names[x])).join(" and ") || "the days Corporate chooses"} only.</p>` : ""}
    <label class="span2">Promotion ${mkSel("promotion_id", Object.fromEntries(promos.map((p) => [p.id, `${p.name} (${mkSpan(p.start_date, p.end_date)})`])), v.promotion_id || "", "None")}</label>
    <label class="span2">Caption <textarea name="caption" rows="5" maxlength="5000">${esc(v.caption || "")}</textarea></label>
    <div class="span2"><button class="btn small ghost" type="button" data-caps>Use a caption template</button></div>
    <label class="span2">Hashtags <input name="hashtags" maxlength="1000" value="${esc(v.hashtags || "")}" placeholder="#BetweenTheBuns"></label>
    <fieldset class="span2"><legend>Pictures and videos</legend><div class="mk-medialist"></div>
      <div class="bo-acts"><button class="btn small" type="button" data-up>📷 Add a picture or short video</button>
        <button class="btn small ghost" type="button" data-lib>From the library</button></div>
      <div class="bo-msg-form"><input name="vlink" placeholder="Or a video link: https://…" maxlength="500"><button class="btn small" type="button" data-addlink>Add link</button></div>
      <p class="small muted">Up to 4 MB each. A longer video: add its link (Google Drive, Dropbox, YouTube…).</p></fieldset>
    <label class="check span2"><input type="checkbox" name="has_people" ${v.has_people ? "checked" : ""}> People can be recognized in the pictures (their consent is recorded before approval)</label>`,
  post ? "Save" : "Save as draft", async (f) => {
    if (!f.post_date.value) throw new Error("Choose the date");
    const out = { platform: f.platform.value, location_id: f.location_id?.value || null, promotion_id: f.promotion_id.value || null,
      post_date: f.post_date.value, post_time: f.post_time.value, caption: f.caption.value, hashtags: f.hashtags.value,
      media: media.map((m) => (m.link ? { link: m.link } : { file_id: m.file_id })), has_people: f.has_people.checked };
    const r = post ? await mkApi(`posts/${post.id}`, {}, { method: "PUT", body: out }) : await mkPost("posts", out);
    toast(post && post.status !== r.status ? "Saved. It needs Corporate's approval again." : "Saved");
    location.hash = mkHref("post", r.id);
    route();
  }, { wide: true, sticky: true });
  const list = $(".mk-medialist", d);
  const draw = () => {
    list.innerHTML = media.length ? media.map((m, n) => `<span class="mk-mitem">${mkMedia(m)}<button class="btn small ghost" type="button" data-rm="${n}" aria-label="Remove">✕</button></span>`).join("") : `<span class="small muted">None yet.</span>`;
    boImages(list);
  };
  draw();
  list.addEventListener("click", (e) => { const b = e.target.closest("[data-rm]"); if (b) { media.splice(Number(b.dataset.rm), 1); draw(); } });
  $("[data-caps]", d).addEventListener("click", () => mkCaptionsDialog((text) => { const c = d.querySelector("[name=caption]"); c.value = c.value ? c.value + "\n\n" + text : text; }));
  $("[data-up]", d).addEventListener("click", async () => {
    const files = await mkPick("image/*,video/mp4,video/quicktime", true);
    for (const f of files) {
      try { const r = await mkUpload(f, "media"); media.push({ file_id: r.id, url: r.url, type: r.type }); draw(); } catch (ex) { mkFail(ex); }
    }
  });
  $("[data-addlink]", d).addEventListener("click", () => {
    const i = d.querySelector("[name=vlink]");
    if (!/^https?:\/\/\S+$/i.test(i.value.trim())) return toast("The link must start with https://", true);
    media.push({ link: i.value.trim(), type: "link" });
    i.value = "";
    draw();
  });
  $("[data-lib]", d).addEventListener("click", async () => {
    try {
      const r = await mkApi("assets");
      const pics = r.assets.filter((a) => a.file && a.approved);
      const l = modal("From the library", `<div class="mk-dlg"><div class="mk-assets">${pics.map((a) => `<button type="button" class="card mk-asset" data-a="${esc(a.id)}">
        ${/^image\//.test(a.file_type) ? `<span class="bo-photo"><img alt="" data-bo-src="${esc(a.file)}"></span>` : `<span class="bo-photo"><span>📄</span></span>`}<span class="small">${esc(a.name)}</span></button>`).join("") || '<p class="muted">No approved files yet.</p>'}</div>
        <div class="actions"><span class="grow"></span><button class="btn ghost" type="button" data-close>Close</button></div></div>`, { wide: true });
      boImages(l);
      $("[data-close]", l).addEventListener("click", () => l.close());
      l.querySelectorAll("[data-a]").forEach((b) => b.addEventListener("click", () => {
        const a = pics.find((x) => x.id === b.dataset.a);
        media.push({ file_id: mkFileId(a.file), url: a.file, type: a.file_type });
        draw();
        l.close();
      }));
    } catch (ex) { mkFail(ex); }
  });
}

async function mkPostPage(body, id) {
  const h = MK.home;
  const p = await mkApi(`posts/${id}`);
  const c = p.can;
  body.innerHTML = `<p><a href="${mkHref("posts")}">← Posts</a></p>
    <div class="bo-head"><h2>${esc(p.platform_name)} · ${esc(mkDay(p.post_date, true))}${p.post_time ? " " + esc(p.post_time) : ""}</h2>
      ${mkStatus(p.status, p.status_name)}${p.kind === "local" ? `<span class="badge">Location post</span>` : ""}${p.change_open ? `<span class="badge bo-flag">Change asked</span>` : ""}</div>
    <div class="bo-acts">
      ${c.edit ? `<button class="btn" type="button" data-a="edit">Change</button>` : ""}
      ${c.review ? `<button class="btn primary" type="button" data-a="review">Send to Corporate for review</button>` : ""}
      ${c.approve ? `<button class="btn primary" type="button" data-a="approve">Brand check and approve</button>` : ""}
      ${c.send_back ? `<button class="btn" type="button" data-a="back">Send back with a note</button>` : ""}
      ${c.schedule ? `<button class="btn primary" type="button" data-a="scheduled">Mark scheduled</button>` : ""}
      ${c.posted ? `<button class="btn ${c.schedule ? "" : "primary"}" type="button" data-a="posted">Mark posted</button>` : ""}
      ${c.results ? `<button class="btn" type="button" data-a="results">Enter results</button>` : ""}
      ${c.change_done ? `<button class="btn" type="button" data-a="done">The change is done</button>` : ""}
      ${c.edit ? `<button class="btn ghost" type="button" data-a="consent">Photo consent</button>` : ""}
      ${c.delete ? `<button class="btn danger-ghost" type="button" data-a="delete">Remove</button>` : ""}</div>
    ${p.has_people && !p.consent ? `<div class="note warn">People are in the pictures: record their consent before it can be approved.</div>` : ""}
    <div class="bo-cols"><div>
      <div class="card bo-pad"><div class="mk-mediagrid">${p.media.map(mkMedia).join("") || '<span class="small muted">No pictures.</span>'}</div>
        <div class="mk-pre">${mkLines(p.caption) || '<i class="muted">No caption yet</i>'}</div>
        ${p.hashtags ? `<div class="small mk-tags">${esc(p.hashtags)}</div>` : ""}</div>
      <div class="card bo-pad bo-info"><dl>
        <dt>For</dt><dd>${esc(p.location)}</dd>
        ${p.promotion ? `<dt>Promotion</dt><dd><a href="${mkHref("promotion", p.promotion_id)}">${esc(p.promotion)}</a></dd>` : ""}
        <dt>Made by</dt><dd>${esc(p.created_by_name)}</dd>
        ${p.check?._by ? `<dt>Brand check</dt><dd>✅ ${esc(p.check._by)}, ${esc(boWhen(p.check._at))}</dd>` : ""}
        ${p.consent ? `<dt>Consent</dt><dd>${esc(p.consent.names)} · ${esc(p.consent.how)}${p.consent.given_on ? ", " + esc(mkDay(p.consent.given_on, true)) : ""}${p.consent.file ? ` · <a href="#" data-open="${esc(p.consent.file)}" data-name="consent">form</a>` : ""}</dd>` : ""}
        ${p.results ? `<dt>Results</dt><dd>${["reach", "likes", "comments", "shares", "clicks"].filter((k) => p.results[k] != null).map((k) => `${esc(k)} ${p.results[k]}`).join(" · ")}${p.results.note ? `<div class="small muted">${esc(p.results.note)}</div>` : ""}</dd>` : ""}
      </dl></div></div>
      <div><h3 class="bo-h">Notes and changes</h3>
        <div class="bo-msgs">${p.notes.map((n) => `<div class="bo-msg ${n.change ? "mk-change" : ""}"><div class="small muted">${esc(n.by)}${n.role ? ` (${esc(n.role)}${n.location ? ", " + esc(n.location) : ""})` : ""} · ${esc(boWhen(n.at))}</div>${n.change ? "✏️ " : ""}${esc(n.text)}</div>`).join("") || '<p class="small muted">No notes.</p>'}</div>
        ${c.note ? `<form class="mk-note" novalidate><textarea name="text" rows="2" maxlength="2000" placeholder="A note, or what should change (a wrong price, a wrong date…)" required></textarea>
          <div class="bo-acts"><label class="check"><input type="checkbox" name="change" ${mkBrand() ? "" : "checked"}> This needs a change</label><span class="grow"></span><button class="btn" type="submit">Add</button></div></form>` : ""}
        <h3 class="bo-h">Timeline</h3>${mkTimeline(p.timeline, h.post_statuses)}</div></div>`;
  mkWire(body);
  const step = async (status, extra = {}) => { await mkPost(`posts/${p.id}/status`, { status, ...extra }); toast(h.post_statuses[status]); route(); };
  body.querySelectorAll("[data-a]").forEach((b) => b.addEventListener("click", async () => {
    const a = b.dataset.a;
    try {
      if (a === "edit") return mkPostForm(p);
      if (a === "review") return step("review");
      if (a === "scheduled" || a === "posted") return step(a);
      if (a === "done") { await mkPost(`posts/${p.id}/change-done`); return route(); }
      if (a === "delete") { if (confirm("Remove this draft?")) { await mkApi(`posts/${p.id}`, {}, { method: "DELETE" }); location.hash = mkHref("posts"); } return; }
      if (a === "back") return ckForm("Send back", `<label class="span2">What needs to change <textarea name="note" rows="3" required maxlength="2000"></textarea></label>`,
        "Send back", async (f) => { await step("draft", { note: f.note.value }); });
      if (a === "approve") return ckForm("Brand check", `<p class="span2 small">Tick each line after checking the post.</p>
        ${p.check_items.map((i, n) => `<label class="check span2"><input type="checkbox" name="ck" value="${n}"> ${esc(i)}</label>`).join("")}
        ${p.has_people ? `<p class="span2 small">${p.consent ? `✅ Consent recorded: ${esc(p.consent.names)}` : "⚠️ People are in the pictures and no consent is recorded."}</p>` : ""}
        <label class="span2">Note (optional) <input name="note" maxlength="2000"></label>`, "Approve", async (f, form) => {
        const ticked = ckChecked(form, "ck").map(Number);
        if (ticked.length < p.check_items.length) throw new Error("Tick every line of the brand check");
        await step("approved", { note: f.note.value, check: Object.fromEntries(p.check_items.map((i) => [i, true])) });
      });
      if (a === "results") return ckForm("Results", `${["reach", "likes", "comments", "shares", "clicks"].map((k) => `<label>${esc(k[0].toUpperCase() + k.slice(1))} <input type="number" min="0" inputmode="numeric" name="${k}" value="${p.results?.[k] ?? ""}"></label>`).join("")}
        <label class="span2">Note <input name="note" maxlength="1000" value="${esc(p.results?.note || "")}"></label>`, "Save", async (f) => {
        const n = (k) => (f[k].value === "" ? null : Number(f[k].value));
        await mkPost(`posts/${p.id}/results`, { reach: n("reach"), likes: n("likes"), comments: n("comments"), shares: n("shares"), clicks: n("clicks"), note: f.note.value });
        route();
      });
      if (a === "consent") return mkConsentForm(p.consent, p.has_people, async (out) => { await mkPost(`posts/${p.id}/consent`, out); route(); });
    } catch (ex) { mkFail(ex); }
  }));
  $(".mk-note", body)?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    if (!f.text.value.trim()) return;
    try { await mkPost(`posts/${p.id}/notes`, { text: f.text.value.trim(), change: f.change.checked }); toast(f.change.checked ? "Corporate and the social media team are told" : "Added"); route(); } catch (ex) { mkFail(ex); }
  });
}

/** Photo consent: who is in the picture and how they agreed (SOP 14.7). */
function mkConsentForm(c, people, save) {
  const v = c || {};
  let fileId = v.file_id || null;
  const d = ckForm("Photo consent", `
    <label class="check span2"><input type="checkbox" name="has_people" ${people !== false ? "checked" : ""}> People can be recognized in the pictures</label>
    <label class="span2">Who is in them <input name="names" maxlength="1000" value="${esc(v.names || "")}" placeholder="For example Kim (staff), a guest at table 4"></label>
    <label>How they agreed <select name="how">${["Signed consent form", "By email", "By text message", "Said yes, recorded by the manager"].map((x) => `<option ${x === v.how ? "selected" : ""}>${esc(x)}</option>`).join("")}</select></label>
    <label>On <input type="date" name="given_on" value="${esc(v.given_on || "")}"></label>
    <div class="span2"><button class="btn small ghost" type="button" data-up>📎 Attach the form (photo or PDF)</button> <span class="small muted" data-fname>${fileId ? "Attached" : ""}</span></div>`,
  "Save", async (f) => {
    await save({ has_people: f.has_people.checked, names: f.names.value, how: f.how.value, given_on: f.given_on.value || null, file_id: fileId });
  });
  $("[data-up]", d).addEventListener("click", async () => {
    const [file] = await mkPick("image/*,application/pdf");
    if (!file) return;
    try { fileId = (await mkUpload(file, "consent")).id; $("[data-fname]", d).textContent = file.name; } catch (ex) { mkFail(ex); }
  });
}

/* ---------- Spending (SOP 14.6) ---------- */
function mkCostTable(rows, del = false) {
  if (!rows.length) return `<p class="small muted">No spending recorded.</p>`;
  const admin = MK.home.role === "admin";
  return `<div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Date</th><th>What</th><th>Location</th><th>Paid by</th><th class="bo-r">Amount</th>${del ? "<th></th>" : ""}</tr></thead><tbody>
    ${rows.map((c) => `<tr><td>${esc(mkDay(c.spent_on, true))}</td><td>${esc(c.what)}${del && c.promotion ? `<div class="small muted">${esc(c.promotion)}</div>` : ""}${c.by ? `<div class="small muted">${esc(c.by)}</div>` : ""}</td>
      <td class="small">${esc(c.location)}</td><td class="small">${c.paid_by === "corporate" ? "Corporate" : "Location"}</td><td class="bo-r">${esc(c.amount)}</td>
      ${del ? `<td>${admin || !c.source ? `<button class="btn small ghost" type="button" data-del-cost="${esc(c.id)}" aria-label="Remove">✕</button>` : ""}</td>` : ""}</tr>`).join("")}</tbody></table></div>`;
}

async function mkCostForm(promotionId) {
  const h = MK.home, admin = h.role === "admin";
  let promos = [];
  try { promos = await mkApi("promotions", { show: "all" }); } catch (_) { /* none */ }
  ckForm("Add spending", `
    <label class="span2">What <input name="what" required maxlength="200" placeholder="For example window decals, a boosted post"></label>
    <label>Amount ($) <input name="amount" required inputmode="decimal" placeholder="0.00"></label>
    <label>Date <input type="date" name="spent_on" value="${esc(h.today)}"></label>
    <label class="span2">Promotion ${mkSel("promotion_id", Object.fromEntries(promos.map((p) => [p.id, `${p.name} (${mkSpan(p.start_date, p.end_date)})`])), promotionId || "", "None")}</label>
    ${admin ? `<label>Location ${mkSel("location_id", Object.fromEntries(h.locations.map((l) => [l.id, l.name])), "", "Brand-wide")}</label>
      <label>Paid by <select name="paid_by"><option value="corporate">Corporate</option><option value="location">The location</option></select></label>` : ""}`,
  "Add", async (f) => {
    await mkPost("costs", { what: f.what.value, amount: f.amount.value, spent_on: f.spent_on.value || null, promotion_id: f.promotion_id.value || null,
      location_id: f.location_id?.value || null, paid_by: f.paid_by?.value || "location" });
    toast("Added");
    route();
  });
}

async function mkBudget(body) {
  const r = await mkApi("costs");
  body.innerHTML = `<div class="bo-bar"><span class="small muted">${mkBrand() ? "Every location's marketing spending." : "This location's marketing spending: special promotions, print and signage."}</span>
      <span class="grow"></span><button class="btn primary small" type="button" id="mk-add">+ Add spending</button></div>
    <div class="bo-stats"><div class="card bo-pad"><div class="small muted">In all</div><b>${esc(r.total)}</b></div></div>
    ${r.by_promotion.length ? `<h3 class="bo-h">By promotion</h3><div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Promotion</th><th class="bo-r">Location</th><th class="bo-r">Corporate</th><th class="bo-r">Total</th></tr></thead><tbody>
      ${r.by_promotion.map((x) => `<tr><td>${x.promotion_id ? `<a href="${mkHref("promotion", x.promotion_id)}">${esc(x.promotion)}</a>` : esc(x.promotion)}</td><td class="bo-r">${esc(x.location)}</td><td class="bo-r">${esc(x.corporate)}</td><td class="bo-r"><b>${esc(x.total)}</b></td></tr>`).join("")}</tbody></table></div>` : ""}
    <h3 class="bo-h">Every cost</h3>${mkCostTable(r.rows, true)}`;
  $("#mk-add", body).addEventListener("click", () => mkCostForm(""));
  body.querySelectorAll("[data-del-cost]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("Remove this cost?")) return;
    try { await mkApi(`costs/${b.dataset.delCost}`, {}, { method: "DELETE" }); route(); } catch (ex) { mkFail(ex); }
  }));
}

/* ---------- Special promotion requests (SOP 7 and 8) ---------- */
async function mkRequests(body) {
  const h = MK.home, can = h.can;
  const rows = await mkApi("requests", { show: MK.reqShow });
  const chip = (k, v) => `<button class="btn small ${MK.reqShow === k ? "primary" : "ghost"}" type="button" data-show="${k}">${esc(v)}</button>`;
  body.innerHTML = `<div class="bo-bar">${chip("open", "Open")}${h.role !== "social" ? chip("waiting", "Waiting for an answer") : ""}${chip("done", "Finished")}${chip("all", "All")}
      <span class="grow"></span>${can.request ? `<button class="btn primary small" type="button" id="mk-new">+ New request</button>` : ""}</div>
    ${can.request ? `<div class="note small">Ask at least ${h.lead_months} month${h.lead_months === 1 ? "" : "s"} before the start date. Corporate answers within ${h.answer_days} business days.
      The location pays for its own special promotions: the owner approves the cost. Nothing is posted, printed or ordered before Corporate approves.</div>` : ""}
    ${h.role === "social" ? `<div class="note small">Approved requests from the locations, with the posts they need.</div>` : ""}
    ${rows.length ? `<div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Number</th><th>Promotion</th><th>Dates</th>${mkBrand() ? "<th>Location</th>" : ""}<th>Status</th></tr></thead><tbody>
      ${rows.map((r) => `<tr data-open="${esc(r.id)}"><td>${esc(r.number)}</td><td><b>${esc(r.name)}</b><div class="small muted">${esc(r.created_by_name)}</div></td>
        <td class="small">${esc(mkSpan(r.start_date, r.end_date))}</td>${mkBrand() ? `<td class="small">${esc(r.location)}</td>` : ""}
        <td>${mkStatus(r.status, r.status_name, "req")}${r.late ? ` <span class="badge bo-flag">Short notice</span>` : ""}${r.needs_owner ? ` <span class="badge bo-flag">Owner to approve the cost</span>` : ""}${r.resubmitted ? ` <span class="badge">Changed</span>` : ""}
          ${["submitted", "review"].includes(r.status) && r.answer_by ? `<div class="small muted">Answer by ${esc(mkDay(r.answer_by))}</div>` : ""}</td></tr>`).join("")}</tbody></table></div>`
      : `<div class="table-wrap"><div class="empty">No requests here.</div></div>`}`;
  body.querySelectorAll("[data-show]").forEach((b) => b.addEventListener("click", () => { MK.reqShow = b.dataset.show; mkRequests(body); }));
  body.querySelectorAll("[data-open]").forEach((r) => r.addEventListener("click", () => { location.hash = mkHref("request", r.dataset.open); }));
  $("#mk-new", body)?.addEventListener("click", () => mkRequestForm(null));
}

async function mkRequestForm(r) {
  const h = MK.home;
  let items = [];
  try { items = (await mkApi("print-items")).filter((i) => i.active); } catch (_) { /* none */ }
  const v = r || { posts: [], prints: [], files: [], budget_cents: 0 };
  const files = (v.files || []).map((x) => ({ ...x }));
  const t = mkDate(h.today);
  const earliest = mkIso(new Date(t.getFullYear(), t.getMonth() + h.lead_months, t.getDate()));
  const postRow = (p = {}) => `<div class="bo-size-row mk-need" data-post><select name="pplat">${["facebook", "instagram"].map((k) => `<option value="${k}" ${p.platform === k ? "selected" : ""}>${esc(h.platforms[k])}</option>`).join("")}</select>
    <input type="number" name="pcount" min="1" max="30" value="${p.count || 1}" aria-label="How many posts" class="bo-qty"><input name="pnote" maxlength="300" placeholder="Note" value="${esc(p.note || "")}"><button class="btn small ghost" type="button" data-rm-row aria-label="Remove">✕</button></div>`;
  const printRow = (p = {}) => `<div class="bo-size-row mk-need" data-print><select name="pitem">${items.map((i) => `<option value="${esc(i.id)}" ${p.item_id === i.id ? "selected" : ""}>${esc(i.name)}${i.size ? ` (${esc(i.size)})` : ""}</option>`).join("")}</select>
    <input type="number" name="pqty" min="1" value="${p.qty || 1}" aria-label="Quantity" class="bo-qty"><input name="pnote2" maxlength="300" placeholder="Size or note" value="${esc(p.note || p.size || "")}"><button class="btn small ghost" type="button" data-rm-row aria-label="Remove">✕</button></div>`;
  const d = ckForm(r ? `Change ${r.number}` : "New special promotion request", `
    <label class="span2">Promotion name <input name="name" required maxlength="200" value="${esc(v.name || "")}"></label>
    <label>Start date <input type="date" name="start_date" required value="${esc(v.start_date || "")}" min="${esc(h.today)}"></label>
    <label>End date <input type="date" name="end_date" required value="${esc(v.end_date || "")}"></label>
    <label class="check span2 mk-late" hidden><input type="checkbox" name="late_ok" ${v.late ? "checked" : ""}> It starts in less than ${h.lead_months} month${h.lead_months === 1 ? "" : "s"}: ask Corporate to decide if it can still run</label>
    <label class="span2">Offer <textarea name="offer" rows="2" required maxlength="2000">${esc(v.offer || "")}</textarea></label>
    <label class="span2">Products and prices <textarea name="products" rows="2" maxlength="4000">${esc(v.products || "")}</textarea></label>
    <label>Reason or goal <textarea name="reason" rows="2" maxlength="2000">${esc(v.reason || "")}</textarea></label>
    <label>Who it is for <textarea name="audience" rows="2" maxlength="1000">${esc(v.audience || "")}</textarea></label>
    <fieldset class="span2"><legend>Posts needed</legend><div data-posts>${(v.posts || []).map(postRow).join("")}</div><button class="btn small ghost" type="button" data-add-post>+ Add posts</button></fieldset>
    <fieldset class="span2"><legend>Print and signage needed</legend><div data-prints>${(v.prints || []).map(printRow).join("")}</div>${items.length ? `<button class="btn small ghost" type="button" data-add-print>+ Add an item</button>` : ""}</fieldset>
    <label>Budget ($, paid by the location) <input name="budget" inputmode="decimal" value="${v.budget_cents ? (v.budget_cents / 100).toFixed(2) : ""}" placeholder="0.00"></label>
    <div><span class="small">Pictures or files</span><div class="mk-rfiles small"></div><button class="btn small ghost" type="button" data-up>📎 Attach</button></div>
    ${r && ["approved", "changed", "scheduled"].includes(r.status) ? `<p class="note warn span2 small">It is approved: a change goes back to Corporate for approval.</p>` : ""}`,
  r ? "Save and send" : "Send to Corporate", async (f, form) => {
    const out = { name: f.name.value, start_date: f.start_date.value, end_date: f.end_date.value, offer: f.offer.value, products: f.products.value,
      reason: f.reason.value, audience: f.audience.value, budget: f.budget.value, late_ok: f.late_ok.checked, file_ids: files.map((x) => x.id),
      posts: [...form.querySelectorAll("[data-post]")].map((x) => ({ platform: x.querySelector("[name=pplat]").value, count: Number(x.querySelector("[name=pcount]").value) || 1, note: x.querySelector("[name=pnote]").value })),
      prints: [...form.querySelectorAll("[data-print]")].map((x) => ({ item_id: x.querySelector("[name=pitem]").value, qty: Number(x.querySelector("[name=pqty]").value) || 1, note: x.querySelector("[name=pnote2]").value })) };
    if (!out.start_date || !out.end_date) throw new Error("Choose the dates");
    const res = r ? await mkApi(`requests/${r.id}`, {}, { method: "PUT", body: out }) : await mkPost("requests", out);
    toast(`${res.number} sent to Corporate`);
    location.hash = mkHref("request", res.id);
    route();
  }, { wide: true, sticky: true });
  const late = $(".mk-late", d), start = d.querySelector("[name=start_date]");
  const lateCheck = () => { late.hidden = !(start.value && start.value < earliest); };
  start.addEventListener("change", lateCheck);
  lateCheck();
  const fl = $(".mk-rfiles", d);
  const drawFiles = () => { fl.innerHTML = files.map((x, n) => `<span class="mk-mitem">${esc(x.name)} <button class="btn small ghost" type="button" data-rmf="${n}" aria-label="Remove">✕</button></span>`).join(""); };
  drawFiles();
  fl.addEventListener("click", (e) => { const b = e.target.closest("[data-rmf]"); if (b) { files.splice(Number(b.dataset.rmf), 1); drawFiles(); } });
  $("[data-up]", d).addEventListener("click", async () => {
    for (const file of await mkPick("image/*,application/pdf", true)) {
      try { const x = await mkUpload(file, "request"); files.push({ id: x.id, name: x.name }); drawFiles(); } catch (ex) { mkFail(ex); }
    }
  });
  $("[data-add-post]", d).addEventListener("click", () => $("[data-posts]", d).insertAdjacentHTML("beforeend", postRow()));
  $("[data-add-print]", d)?.addEventListener("click", () => $("[data-prints]", d).insertAdjacentHTML("beforeend", printRow()));
  d.addEventListener("click", (e) => { const b = e.target.closest("[data-rm-row]"); if (b) b.parentElement.remove(); });
}

async function mkRequestPage(body, id) {
  const h = MK.home, corp = h.role === "admin";
  const r = await mkApi(`requests/${id}`);
  const c = r.can;
  const msgs = mkMessages(r.messages, c.message, corp ? "Message the location" : "Message Corporate about this request",
    (text) => mkPost(`requests/${r.id}/messages`, { text }));
  body.innerHTML = `<p><a href="${mkHref("requests")}">← Requests</a></p>
    <div class="bo-head"><h2>${esc(r.number)} · ${esc(r.name)}</h2>${mkStatus(r.status, r.status_name, "req")}
      ${r.late ? `<span class="badge bo-flag">Short notice</span>` : ""}${r.needs_owner ? `<span class="badge bo-flag">Owner to approve the cost</span>` : ""}</div>
    ${r.clashes?.length ? `<div class="note warn">⚠️ On the same dates: ${r.clashes.map(esc).join("; ")}</div>` : ""}
    ${r.answer_note && ["declined", "approved", "changed"].includes(r.status) ? `<div class="note ${r.status === "declined" ? "ck-red" : "ck-ok"}">Corporate: ${esc(r.answer_note)}</div>` : ""}
    <div class="bo-acts">
      ${c.answer ? `${r.status === "submitted" ? `<button class="btn" type="button" data-a="review">Mark under review</button>` : ""}
        <button class="btn primary" type="button" data-a="approve">Approve</button><button class="btn" type="button" data-a="change">Approve with changes</button>
        <button class="btn" type="button" data-a="question">Ask a question</button><button class="btn danger-ghost" type="button" data-a="decline">Decline</button>` : ""}
      ${c.owner_ok ? `<button class="btn primary" type="button" data-a="owner">Approve the cost (${esc(r.budget)})</button>` : ""}
      ${c.edit ? `<button class="btn" type="button" data-a="edit">${r.status === "declined" ? "Change and send again" : "Change"}</button>` : ""}
      ${c.withdraw ? `<button class="btn danger-ghost" type="button" data-a="withdraw">Withdraw</button>` : ""}
      ${r.promotion_id ? `<a class="btn ghost" href="${mkHref("promotion", r.promotion_id)}">On the calendar →</a>` : ""}</div>
    <div class="bo-cols"><div class="card bo-pad bo-info"><dl>
      ${mkBrand() ? `<dt>Location</dt><dd>${esc(r.location)}</dd>` : ""}
      <dt>Dates</dt><dd>${esc(mkDay(r.start_date, true))} to ${esc(mkDay(r.end_date, true))}</dd>
      <dt>Offer</dt><dd>${mkLines(r.offer)}</dd>
      ${r.products ? `<dt>Products and prices</dt><dd>${mkLines(r.products)}</dd>` : ""}
      ${r.reason ? `<dt>Reason or goal</dt><dd>${mkLines(r.reason)}</dd>` : ""}
      ${r.audience ? `<dt>Who it is for</dt><dd>${mkLines(r.audience)}</dd>` : ""}
      ${r.posts.length ? `<dt>Posts</dt><dd>${r.posts.map((p) => `${p.count} × ${esc(h.platforms[p.platform] || p.platform)}${p.note ? ` (${esc(p.note)})` : ""}`).join("<br>")}</dd>` : ""}
      ${r.prints.length ? `<dt>Print</dt><dd>${r.prints.map((p) => `${p.qty} × ${esc(p.name)}${p.note ? ` (${esc(p.note)})` : ""}${p.how === "order" ? ` <span class="small muted">(Branding Orders)</span>` : ""}`).join("<br>")}</dd>` : ""}
      ${r.budget !== undefined ? `<dt>Budget</dt><dd>${esc(r.budget)}${r.owner_ok ? ` <span class="small ok-text">✅ approved by ${esc(r.owner_ok.by)}</span>` : ""}</dd>` : ""}
      ${r.files.length ? `<dt>Files</dt><dd>${r.files.map((f) => `<a href="#" data-open="${esc(f.url)}" data-name="${esc(f.name)}">${esc(f.name)}</a>`).join("<br>")}</dd>` : ""}
      <dt>Sent by</dt><dd>${esc(r.created_by_name)}, ${esc(boWhen(r.created_at))}</dd>
      ${["submitted", "review"].includes(r.status) ? `<dt>Answer by</dt><dd>${esc(mkDay(r.answer_by, true))}</dd>` : ""}
    </dl></div>
    <div><h3 class="bo-h">Messages</h3>${msgs.html}<h3 class="bo-h">Timeline</h3>${mkTimeline(r.timeline, h.request_statuses)}</div></div>`;
  mkWire(body);
  msgs.wire(body);
  const answer = async (out) => { await mkPost(`requests/${r.id}/answer`, out); toast("Saved. The location is told."); route(); };
  body.querySelectorAll("[data-a]").forEach((b) => b.addEventListener("click", async () => {
    const a = b.dataset.a;
    try {
      if (a === "edit") return mkRequestForm(r);
      if (a === "review") return answer({ action: "review" });
      if (a === "owner") { await mkPost(`requests/${r.id}/owner-ok`); toast("Cost approved"); return route(); }
      if (a === "withdraw") { if (confirm("Withdraw this request?")) { await mkPost(`requests/${r.id}/withdraw`); route(); } return; }
      if (a === "question") return ckForm("Ask a question", `<label class="span2">Question <textarea name="note" rows="3" required maxlength="2000"></textarea></label>`, "Send", (f) => answer({ action: "question", note: f.note.value }));
      if (a === "decline") return ckForm("Decline", `<label class="span2">Reason <textarea name="note" rows="3" required maxlength="2000"></textarea></label>
        <p class="small muted span2">The location can change it and send it again.</p>`, "Decline", (f) => answer({ action: "decline", note: f.note.value }), { danger: true });
      if (a === "approve") return ckForm("Approve", `<p class="span2">It goes on ${esc(r.location)}'s promotion calendar${r.posts.length ? ", its posts go to the social media team" : ""}${r.prints.length ? " and the print items are opened for quotes" : ""}.</p>
        <label class="span2">Comment (optional) <textarea name="note" rows="2" maxlength="2000"></textarea></label>`, "Approve", (f) => answer({ action: "approve", note: f.note.value }));
      if (a === "change") return ckForm("Approve with changes", `
        <label class="span2">Name <input name="name" maxlength="200" value="${esc(r.name)}"></label>
        <label>Start date <input type="date" name="start_date" value="${esc(r.start_date)}"></label><label>End date <input type="date" name="end_date" value="${esc(r.end_date)}"></label>
        <label class="span2">Offer <textarea name="offer" rows="2" maxlength="2000">${esc(r.offer)}</textarea></label>
        <label class="span2">Products and prices <textarea name="products" rows="2" maxlength="4000">${esc(r.products)}</textarea></label>
        <label class="span2">What was changed and why <textarea name="note" rows="2" required maxlength="2000"></textarea></label>`, "Approve with changes",
      (f) => answer({ action: "change", note: f.note.value, name: f.name.value, start_date: f.start_date.value || null, end_date: f.end_date.value || null, offer: f.offer.value, products: f.products.value }), { wide: true });
    } catch (ex) { mkFail(ex); }
  }));
}

/* ---------- Print and signage (SOP 6) ---------- */
async function mkPrint(body, id) {
  if (id) return mkJobPage(body, id);
  const h = MK.home, corp = h.role === "admin";
  const [items, jobs] = await Promise.all([mkApi("print-items", corp ? { all: true } : {}), mkApi("print-jobs", { show: MK.jobShow })]);
  const chip = (k, v) => `<button class="btn small ${MK.jobShow === k ? "primary" : "ghost"}" type="button" data-show="${k}">${esc(v)}</button>`;
  const jobTable = jobs.length ? `<div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Number</th><th>Item</th>${corp ? "<th>Location</th>" : ""}<th>Status</th></tr></thead><tbody>
    ${jobs.map((j) => `<tr data-job="${esc(j.id)}"><td>${esc(j.number)}<div class="small muted">${esc(boWhen(j.created_at))}</div></td><td><b>${esc(j.qty)} × ${esc(j.item_name)}</b>${j.size ? `<div class="small muted">${esc(j.size)}</div>` : ""}</td>
      ${corp ? `<td class="small">${esc(j.location)}</td>` : ""}<td>${mkStatus(j.status, j.status_name, "job")}${j.quote !== "$0.00" ? `<div class="small muted">${esc(j.quote)}</div>` : ""}${j.proof_state === "sent" ? ` <span class="badge bo-flag">Proof to check</span>` : ""}</td></tr>`).join("")}</tbody></table></div>`
    : `<div class="table-wrap"><div class="empty">Nothing here.</div></div>`;
  const card = (i) => `<button type="button" class="card bo-item" data-item="${esc(i.id)}">
    <div class="bo-photo">${i.photo ? `<img alt="" data-bo-src="${esc(i.photo)}">` : `<span>🖨</span>`}</div>
    <div class="bo-item-body"><div class="bo-item-name">${esc(i.name)}</div><div class="small muted">${esc(i.size)}</div>
      ${i.price ? `<div><b>${esc(i.price)}</b></div>` : ""}<div>${i.how === "order" ? `<span class="badge bo-custom">Branding Orders</span>` : `<span class="badge">Quote first</span>`}${!i.active ? ` <span class="badge bo-flag">Hidden</span>` : ""}</div></div></button>`;
  body.innerHTML = corp ? `<div class="bo-bar">${chip("open", "Open")}${chip("done", "Finished")}${chip("all", "All")}</div>${jobTable}
      <div class="bo-bar"><h3 class="bo-h grow">Print catalog</h3><button class="btn primary small" type="button" id="mk-additem">+ Add an item</button></div>
      <div class="bo-grid">${items.map(card).join("")}</div>`
    : `<div class="note small">Standard items (flyers, posters, table tents…) are ordered in Branding Orders. Large formats and signage get a quote first: the owner approves the cost, the location checks the proof, and Corporate approves it before printing.</div>
      <div class="bo-grid">${items.map(card).join("")}</div>
      <div class="bo-bar"><h3 class="bo-h grow">Your print and signage requests</h3>${chip("open", "Open")}${chip("done", "Finished")}${chip("all", "All")}</div>${jobTable}`;
  boImages(body);
  body.querySelectorAll("[data-show]").forEach((b) => b.addEventListener("click", () => { MK.jobShow = b.dataset.show; mkPrint(body); }));
  body.querySelectorAll("[data-job]").forEach((r) => r.addEventListener("click", () => { location.hash = mkHref("print", r.dataset.job); }));
  body.querySelectorAll("[data-item]").forEach((b) => b.addEventListener("click", () => {
    const i = items.find((x) => x.id === b.dataset.item);
    return corp ? mkItemForm(i) : mkItemDialog(i);
  }));
  $("#mk-additem", body)?.addEventListener("click", () => mkItemForm(null));
}

function mkItemDialog(i) {
  const h = MK.home;
  const viaBo = i.how === "order";
  const d = modal(i.name, `<div class="bo-detail">
    <div class="bo-photo big">${i.photo ? `<img alt="" data-bo-src="${esc(i.photo)}">` : `<span>🖨</span>`}</div>
    <div>${i.size ? `<div><b>Size:</b> ${esc(i.size)}</div>` : ""}${i.use ? `<div><b>Use:</b> ${esc(i.use)}</div>` : ""}
      ${i.price ? `<div><b>Price:</b> ${esc(i.price)}</div>` : ""}${i.lead_time ? `<div><b>Lead time:</b> ${esc(i.lead_time)}</div>` : ""}
      ${i.rules ? `<div class="note small">${mkLines(i.rules)}</div>` : ""}
      ${i.template ? `<button class="btn small ghost" type="button" data-open="${esc(i.template)}" data-name="${esc(i.name)} template">📄 Template</button>` : ""}
      ${i.site_check ? `<div class="small muted">Needs a site check, an installation date and permits before production.</div>` : ""}</div></div>
    <div class="actions" style="padding:0 22px 18px"><span class="grow"></span><button class="btn ghost" type="button" data-close>Close</button>
      ${viaBo ? (h.branding_on && i.bo_item_id ? `<button class="btn primary" type="button" data-bo>Order in Branding Orders</button>` : `<span class="small muted">Ordered through Branding Orders${h.branding_on ? "" : " (not on at this location)"}.</span>`)
        : `<button class="btn primary" type="button" data-quote>Ask for a quote</button>`}</div>`, { wide: true });
  mkWire(d);
  $("[data-close]", d).addEventListener("click", () => d.close());
  $("[data-bo]", d)?.addEventListener("click", () => { d.close(); if (typeof BO !== "undefined") { BO.search = i.bo_item_name || i.name; BO.filter = ""; } location.hash = `#branding-orders/${encodeURIComponent(MK.loc)}/catalog`; });
  $("[data-quote]", d)?.addEventListener("click", () => { d.close(); mkJobForm(i); });
}

async function mkJobForm(i) {
  const h = MK.home;
  let promos = [];
  try { promos = await mkApi("promotions", { show: "upcoming" }); } catch (_) { /* none */ }
  ckForm(`Quote for ${i.name}`, `
    <label>Size <input name="size" maxlength="120" value="${esc(i.size)}"></label>
    <label>Quantity <input type="number" name="qty" min="1" value="1" inputmode="numeric"></label>
    ${i.fields.map((f) => `<label class="span2">${esc(f)} <input data-field="${esc(f)}" required maxlength="500"></label>`).join("")}
    <label class="span2">Promotion ${mkSel("promotion_id", Object.fromEntries(promos.map((p) => [p.id, p.name])), "", "None")}</label>
    <label>Needed by <input type="date" name="needed_by" min="${esc(h.today)}"></label>
    <label>How ${mkSel("way", { delivery: "Delivered", pickup: "Picked up", install: "Installed by the supplier" }, i.site_check ? "install" : "delivery")}</label>
    <label class="span2">Address <input name="address" maxlength="500" value="${esc(h.location.address)}"></label>
    <label class="span2">Details (where it goes, measurements, wording) <textarea name="notes" rows="3" maxlength="2000"></textarea></label>
    <p class="small muted span2">Corporate sends a quote. Nothing is made before the owner approves the cost.</p>`,
  "Ask for a quote", async (f, form) => {
    const fields = Object.fromEntries([...form.querySelectorAll("[data-field]")].map((x) => [x.dataset.field, x.value.trim()]));
    const r = await mkPost("print-jobs", { item_id: i.id, size: f.size.value, qty: Number(f.qty.value) || 1, fields, notes: f.notes.value,
      promotion_id: f.promotion_id.value || null, needed_by: f.needed_by.value || null, method: f.way.value, address: f.address.value });
    toast(`${r.number} sent to Corporate`);
    location.hash = mkHref("print", r.id);
  }, { wide: true });
}

async function mkJobPage(body, id) {
  const h = MK.home, corp = h.role === "admin";
  const j = await mkApi(`print-jobs/${id}`);
  const c = j.can;
  const ways = { delivery: "Delivered", pickup: "Picked up", install: "Installed by the supplier" };
  const msgs = mkMessages(j.messages, c.message, corp ? "Message the location" : "Message Corporate", (text) => mkPost(`print-jobs/${j.id}/messages`, { text }));
  body.innerHTML = `<p><a href="${mkHref("print")}">← Print and signage</a></p>
    <div class="bo-head"><h2>${esc(j.number)} · ${esc(j.qty)} × ${esc(j.item_name)}</h2>${mkStatus(j.status, j.status_name, "job")}</div>
    ${j.reason && ["declined", "cancelled"].includes(j.status) ? `<div class="note ck-red">${esc(j.reason)}</div>` : ""}
    <div class="bo-acts">
      ${c.quote ? `<button class="btn primary" type="button" data-a="quote">${j.status === "quoted" ? "Change the quote" : "Send the quote"}</button>` : ""}
      ${c.approve_cost ? `<button class="btn primary" type="button" data-a="costok">Approve the cost (${esc(j.quote)})</button><button class="btn" type="button" data-a="costno">Do not approve</button>` : ""}
      ${c.proof ? `<button class="btn ${c.quote ? "" : "primary"}" type="button" data-a="proof">${j.proof ? "Send a new proof" : "Send the proof"}</button>` : ""}
      ${c.check_proof ? `<button class="btn primary" type="button" data-a="proofok">The details on the proof are right</button><button class="btn" type="button" data-a="proofno">Ask for a change</button>` : ""}
      ${c.approve_proof ? `<button class="btn primary" type="button" data-a="proofapprove">Brand check and approve for printing</button>` : ""}
      ${c.site ? `<button class="btn" type="button" data-a="site">Site check, installation and permits</button>` : ""}
      ${c.step ? `<button class="btn primary" type="button" data-a="step">Mark: ${esc(h.job_statuses[j.next])}</button>` : ""}
      ${c.receive ? `<button class="btn primary" type="button" data-a="receive">Confirm we received it</button>` : ""}
      ${c.decline ? `<button class="btn danger-ghost" type="button" data-a="decline">Decline</button>` : ""}
      ${c.cancel ? `<button class="btn danger-ghost" type="button" data-a="cancel">Cancel</button>` : ""}</div>
    ${j.proof_state === "changes" ? `<div class="note warn">The location asked for a change on the proof: ${esc(j.proof_note)}</div>` : ""}
    <div class="bo-cols"><div class="card bo-pad bo-info"><dl>
      ${corp ? `<dt>Location</dt><dd>${esc(j.location)}</dd>` : ""}
      <dt>Item</dt><dd>${esc(j.item_name)}${j.size ? ` · ${esc(j.size)}` : ""}</dd>
      ${Object.entries(j.fields).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}
      ${j.notes ? `<dt>Details</dt><dd>${mkLines(j.notes)}</dd>` : ""}
      <dt>How</dt><dd>${esc(ways[j.method] || j.method)}${j.address ? `<div class="small muted">${esc(j.address)}</div>` : ""}</dd>
      ${j.needed_by ? `<dt>Needed by</dt><dd>${esc(mkDay(j.needed_by, true))}</dd>` : ""}
      ${j.promotion ? `<dt>Promotion</dt><dd><a href="${mkHref("promotion", j.promotion_id)}">${esc(j.promotion)}</a></dd>` : ""}
      ${j.quote_cents ? `<dt>Quote</dt><dd><b>${esc(j.quote)}</b>${j.quote_note ? `<div class="small">${esc(j.quote_note)}</div>` : ""}${j.quote_file ? `<a href="#" data-open="${esc(j.quote_file)}" data-name="quote">Open the quote</a>` : ""}</dd>` : ""}
      ${j.cost_ok_by ? `<dt>Cost approved</dt><dd>${esc(j.cost_ok_by)}, ${esc(boWhen(j.cost_ok_at))}</dd>` : ""}
      ${j.proof ? `<dt>Proof</dt><dd><a href="#" data-open="${esc(j.proof)}" data-name="proof">Open the proof</a> · ${esc({ sent: "to check by the location", checked: "checked by the location", changes: "change asked", approved: "approved for printing" }[j.proof_state] || "")}</dd>` : ""}
      ${j.site_check ? `<dt>Site</dt><dd>Site check ${esc(mkDay(j.site_check_date, true) || "to be set")}<br>Installation ${esc(mkDay(j.install_date, true) || "to be set")}<br>Permits: ${esc(h.permits[j.permit] || "—")}</dd>` : ""}
      ${j.received_at ? `<dt>Received</dt><dd>${esc(j.signed_name)}, ${esc(boWhen(j.received_at))}</dd>` : ""}
      ${j.rules ? `<dt>Rules</dt><dd class="small">${mkLines(j.rules)}</dd>` : ""}
      ${j.template ? `<dt>Template</dt><dd><a href="#" data-open="${esc(j.template)}" data-name="template">Open</a></dd>` : ""}
    </dl></div><div><h3 class="bo-h">Messages</h3>${msgs.html}<h3 class="bo-h">Timeline</h3>${mkTimeline(j.timeline, h.job_statuses)}</div></div>`;
  mkWire(body);
  msgs.wire(body);
  const go = async (path, out, opts) => { await mkApi(`print-jobs/${j.id}/${path}`, {}, { method: opts || "POST", body: out }); toast("Saved"); route(); };
  const fileStep = (title, kind, path) => {
    let fid = null;
    const d = ckForm(title, `<div class="span2"><button class="btn small" type="button" data-up>📎 Choose the file (PDF or picture)</button> <span class="small muted" data-fname></span></div>
      <label class="span2">Note <input name="note" maxlength="1000"></label>`, "Send", async (f) => {
      if (!fid) throw new Error("Choose the file");
      await go(path, { file_id: fid, note: f.note.value });
    });
    $("[data-up]", d).addEventListener("click", async () => {
      const [file] = await mkPick("application/pdf,image/*");
      if (!file) return;
      try { fid = (await mkUpload(file, kind)).id; $("[data-fname]", d).textContent = file.name; } catch (ex) { mkFail(ex); }
    });
  };
  body.querySelectorAll("[data-a]").forEach((b) => b.addEventListener("click", async () => {
    const a = b.dataset.a;
    try {
      if (a === "quote") {
        let fid = null;
        const d = ckForm("Quote", `<label>Price ($) <input name="price" required inputmode="decimal" value="${j.quote_cents ? (j.quote_cents / 100).toFixed(2) : ""}"></label><span></span>
          <label class="span2">Note <textarea name="note" rows="2" maxlength="2000">${esc(j.quote_note || "")}</textarea></label>
          <div class="span2"><button class="btn small ghost" type="button" data-up>📎 Attach the supplier's quote</button> <span class="small muted" data-fname></span></div>`,
        "Send the quote", async (f) => { await go("quote", { price: f.price.value, note: f.note.value, file_id: fid }); });
        $("[data-up]", d).addEventListener("click", async () => {
          const [file] = await mkPick("application/pdf,image/*");
          if (file) try { fid = (await mkUpload(file, "quote")).id; $("[data-fname]", d).textContent = file.name; } catch (ex) { mkFail(ex); }
        });
        return;
      }
      if (a === "costok") return confirm(`Approve ${j.quote} for ${j.item_name}? It is added to this location's marketing spending.`) && go("cost", { ok: true });
      if (a === "costno") return ckForm("Do not approve", `<label class="span2">Why <textarea name="note" rows="2" maxlength="1000"></textarea></label>`, "Do not approve", (f) => go("cost", { ok: false, note: f.note.value }), { danger: true });
      if (a === "proof") return fileStep("Proof", "proof", "proof");
      if (a === "proofok") return go("proof-answer", { ok: true });
      if (a === "proofno") return ckForm("Ask for a change", `<label class="span2">What should change <textarea name="note" rows="3" required maxlength="1000"></textarea></label>`, "Send", (f) => go("proof-answer", { ok: false, note: f.note.value }));
      if (a === "proofapprove") return ckForm("Brand check", `${j.check_items.map((x, n) => `<label class="check span2"><input type="checkbox" name="ck" value="${n}"> ${esc(x)}</label>`).join("")}`,
        "Approve for printing", async (f, form) => {
          if (ckChecked(form, "ck").length < j.check_items.length) throw new Error("Tick every line of the brand check");
          await go("proof-answer", { ok: true, check: Object.fromEntries(j.check_items.map((x) => [x, true])) });
        });
      if (a === "site") return ckForm("Site check, installation and permits", `
        <label>Site check <input type="date" name="s" value="${esc(j.site_check_date || "")}"></label>
        <label>Installation <input type="date" name="i" value="${esc(j.install_date || "")}"></label>
        <label class="span2">Permits ${mkSel("permit", h.permits, j.permit)}</label>`, "Save", (f) => go("site", { site_check_date: f.s.value || null, install_date: f.i.value || null, permit: f.permit.value }, "PUT"));
      if (a === "step") return go("status", { status: j.next });
      if (a === "receive") return ckForm("Received", `<label class="span2">Your name <input name="signed" required maxlength="120"></label>
        <label class="span2">Note (anything wrong?) <input name="note" maxlength="1000"></label>`, "Confirm", (f) => go("receive", { signed_name: f.signed.value, note: f.note.value }));
      if (a === "decline" || a === "cancel") return ckForm(a === "decline" ? "Decline" : "Cancel", `<label class="span2">Reason <textarea name="reason" rows="2" ${a === "decline" ? "required" : ""} maxlength="1000"></textarea></label>`,
        a === "decline" ? "Decline" : "Cancel the request", (f) => go(a, { reason: f.reason.value }), { danger: true });
    } catch (ex) { mkFail(ex); }
  }));
}

/** Corporate keeps the print catalog: sizes, uses, prices, lead times, rules, photos and
    templates (SOP 6.1 and 6.4). */
async function mkItemForm(i) {
  let boItems = [];
  try { boItems = await api(`/api/branding/catalog?brand_id=${MK.brand}`); } catch (_) { /* Branding Orders not on */ }
  const v = i || { how: "quote", fields: [], active: true, sort: 0 };
  const files = { photo_id: v.photo_id || null, template_id: v.template_id || null };
  const d = ckForm(i ? `Change ${i.name}` : "Add a print item", `
    <label class="span2">Name <input name="name" required maxlength="200" value="${esc(v.name || "")}"></label>
    <label>Size <input name="size" maxlength="120" value="${esc(v.size || "")}"></label>
    <label>Use <input name="use" maxlength="300" value="${esc(v.use || "")}"></label>
    <label>Price <input name="price" maxlength="120" value="${esc(v.price || "")}" placeholder="For example $80 per 250, or Quote"></label>
    <label>Lead time <input name="lead_time" maxlength="80" value="${esc(v.lead_time || "")}" placeholder="For example 7 business days"></label>
    <label>How it is ordered ${mkSel("how", { order: "In Branding Orders", quote: "Quote first (large formats, signage)" }, v.how)}</label>
    <label>Branding Orders item <select name="bo_item_id"><option value="">—</option>${boItems.map((b) => `<option value="${esc(b.id)}" ${b.id === v.bo_item_id ? "selected" : ""}>${esc(b.name)}</option>`).join("")}</select></label>
    <label class="span2">Rules (placement, logo, sizes) <textarea name="rules" rows="2" maxlength="4000">${esc(v.rules || "")}</textarea></label>
    <label class="span2">Details the location fills in (one per line) <textarea name="fields" rows="2">${esc((v.fields || []).join("\n"))}</textarea></label>
    <div class="span2 bo-acts"><button class="btn small ghost" type="button" data-up="photo_id">📷 Photo</button><span class="small muted" data-f="photo_id">${files.photo_id ? "Added" : ""}</span>
      <button class="btn small ghost" type="button" data-up="template_id">📄 Template</button><span class="small muted" data-f="template_id">${files.template_id ? "Added" : ""}</span></div>
    <label class="check"><input type="checkbox" name="site_check" ${v.site_check ? "checked" : ""}> Needs a site check and permits</label>
    <label class="check"><input type="checkbox" name="active" ${v.active ? "checked" : ""}> Shown to the locations</label>
    <label>Order in the list <input type="number" name="sort" value="${v.sort || 0}"></label>`,
  "Save", async (f) => {
    const out = { name: f.name.value, size: f.size.value, use: f.use.value, price: f.price.value, lead_time: f.lead_time.value, how: f.how.value,
      bo_item_id: f.bo_item_id.value || null, rules: f.rules.value, fields: f.fields.value.split("\n").map((x) => x.trim()).filter(Boolean),
      site_check: f.site_check.checked, active: f.active.checked, sort: Number(f.sort.value) || 0, ...files };
    if (i) await mkApi(`print-items/${i.id}`, {}, { method: "PUT", body: out }); else await mkPost("print-items", out);
    toast("Saved");
    route();
  }, { wide: true });
  d.querySelectorAll("[data-up]").forEach((b) => b.addEventListener("click", async () => {
    const k = b.dataset.up;
    const [file] = await mkPick(k === "photo_id" ? "image/*" : "application/pdf,image/*,.ai,.eps,.svg,.zip");
    if (!file) return;
    try { files[k] = (await mkUpload(file, k === "photo_id" ? "photo" : "template")).id; $(`[data-f=${k}]`, d).textContent = file.name; } catch (ex) { mkFail(ex); }
  }));
}

/* ---------- The asset library (SOP 10) ---------- */
async function mkAssets(body) {
  const h = MK.home, can = h.can;
  const r = await mkApi("assets", { q: MK.assetQ, kind: MK.assetKind, season: MK.assetSeason });
  body.innerHTML = `<div class="bo-bar"><input type="search" id="mk-q" placeholder="Search names, tags, seasons" value="${esc(MK.assetQ)}" aria-label="Search">
      <select id="mk-kind" aria-label="Type"><option value="">Every type</option>${Object.entries(h.asset_kinds).map(([k, v]) => `<option value="${esc(k)}" ${k === MK.assetKind ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>
      ${r.seasons.length ? `<select id="mk-season" aria-label="Season"><option value="">Every season</option>${r.seasons.map((s) => `<option ${s === MK.assetSeason ? "selected" : ""}>${esc(s)}</option>`).join("")}</select>` : ""}
      <span class="grow"></span>${can.add_assets ? `<button class="btn primary small" type="button" id="mk-add">+ Add a file</button>` : ""}</div>
    ${!mkBrand() ? `<div class="note small">Approved logos, photos, captions and templates from Corporate. Use only these.</div>` : ""}
    ${r.assets.length ? `<div class="mk-assets">${r.assets.map((a) => `<button type="button" class="card mk-asset" data-a="${esc(a.id)}">
      <span class="bo-photo">${a.file && /^image\//.test(a.file_type) ? `<img alt="" data-bo-src="${esc(a.file)}">` : `<span>${a.link ? "🔗" : "📄"}</span>`}</span>
      <span class="mk-asset-b"><b>${esc(a.name)}</b><span class="small muted">${esc(a.kind_name)}${a.season ? " · " + esc(a.season) : ""}${a.version > 1 ? ` · v${a.version}` : ""}</span>
      ${a.approved ? "" : `<span class="badge bo-flag">Waiting for approval</span>`}</span></button>`).join("")}</div>`
      : `<div class="table-wrap"><div class="empty">No files${MK.assetQ || MK.assetKind || MK.assetSeason ? " match" : " yet"}.</div></div>`}`;
  boImages(body);
  let t;
  $("#mk-q", body).addEventListener("input", (e) => { clearTimeout(t); t = setTimeout(() => { MK.assetQ = e.target.value; mkAssets(body).then(() => { const q = $("#mk-q", body); q.focus(); q.setSelectionRange(q.value.length, q.value.length); }); }, 400); });
  $("#mk-kind", body).addEventListener("change", (e) => { MK.assetKind = e.target.value; mkAssets(body); });
  $("#mk-season", body)?.addEventListener("change", (e) => { MK.assetSeason = e.target.value; mkAssets(body); });
  $("#mk-add", body)?.addEventListener("click", () => mkAssetForm(null));
  body.querySelectorAll("[data-a]").forEach((b) => b.addEventListener("click", () => mkAssetDialog(r.assets.find((a) => a.id === b.dataset.a))));
}

function mkAssetDialog(a) {
  const h = MK.home, corp = h.role === "admin", side = mkBrand();
  const d = modal(a.name, `<div class="bo-detail">
    <div class="bo-photo big">${a.file && /^image\//.test(a.file_type) ? `<img alt="" data-bo-src="${esc(a.file)}" data-zoom="${esc(a.file)}">` : `<span>${a.link ? "🔗" : "📄"}</span>`}</div>
    <div><div class="small muted">${esc(a.kind_name)}${a.season ? " · " + esc(a.season) : ""} · version ${a.version}</div>
      ${a.description ? `<p class="small">${mkLines(a.description)}</p>` : ""}${a.tags ? `<div class="small mk-tags">${esc(a.tags)}</div>` : ""}
      ${a.promotion ? `<div class="small">For ${esc(a.promotion)}</div>` : ""}
      <div class="small muted">Added by ${esc(a.created_by_name)}, ${esc(boWhen(a.created_at))}${a.approved ? ` · approved by ${esc(a.approved_by)}` : " · waiting for approval"}</div>
      ${a.has_people && a.consent ? `<div class="small">Consent: ${esc(a.consent.names)} (${esc(a.consent.how)})</div>` : ""}
      ${a.file ? `<button class="btn small" type="button" data-open="${esc(a.file)}" data-name="${esc(a.file_name)}">⬇ Open or download</button>` : ""}
      ${a.link ? `<div>${mkLink(a.link)}</div>` : ""}</div></div>
    <div class="actions" style="padding:0 22px 18px;flex-wrap:wrap">
      ${side && corp && !a.approved ? `<button class="btn primary" type="button" data-x="approve">Approve</button>` : ""}
      ${side ? `<button class="btn" type="button" data-x="version">New version</button><button class="btn ghost" type="button" data-x="versions">Old versions</button>` : ""}
      ${side && (corp || !a.approved) ? `<button class="btn ghost" type="button" data-x="edit">Change</button><button class="btn danger-ghost" type="button" data-x="delete">Remove</button>` : ""}
      <span class="grow"></span><button class="btn ghost" type="button" data-close>Close</button></div>`, { wide: true });
  mkWire(d);
  $("[data-close]", d).addEventListener("click", () => d.close());
  d.querySelectorAll("[data-x]").forEach((b) => b.addEventListener("click", async () => {
    const x = b.dataset.x;
    try {
      if (x === "approve") { await mkPost(`assets/${a.id}/approve`); d.close(); toast("Approved: the locations can use it"); return route(); }
      if (x === "edit") { d.close(); return mkAssetForm(a); }
      if (x === "delete") { if (confirm(corp ? "Remove this file and all its versions?" : "Remove this file?")) { await mkApi(`assets/${a.id}`, {}, { method: "DELETE" }); d.close(); route(); } return; }
      if (x === "versions") {
        const vs = await mkApi(`assets/${a.id}/versions`);
        d.close();
        const v = modal(`${a.name}: versions`, `<div class="mk-dlg"><ul class="mk-daylist">${vs.map((y) => `<li>Version ${y.version} · ${esc(boWhen(y.created_at))} · ${esc(y.created_by_name)}
          ${y.current ? ' <span class="badge">In use</span>' : y.replaced_at ? ` <span class="small muted">replaced ${esc(boWhen(y.replaced_at))}</span>` : ' <span class="badge bo-flag">Waiting</span>'}
          ${y.file ? ` <a href="#" data-open="${esc(y.file)}" data-name="${esc(y.file_name)}">open</a>` : y.link ? ` ${mkLink(y.link)}` : ""}${y.description ? `<div class="small muted">${esc(y.description)}</div>` : ""}</li>`).join("")}</ul>
          <div class="actions"><span class="grow"></span><button class="btn ghost" type="button" data-close>Close</button></div></div>`);
        mkWire(v);
        $("[data-close]", v).addEventListener("click", () => v.close());
        return;
      }
      if (x === "version") {
        d.close();
        let fid = null;
        const f2 = ckForm(`New version of ${a.name}`, `<div class="span2"><button class="btn small" type="button" data-up>📎 Choose the file</button> <span class="small muted" data-fname></span></div>
          <label class="span2">Or a link <input name="link" maxlength="500" placeholder="https://"></label>
          <label class="span2">What changed <input name="note" maxlength="500"></label>
          ${corp ? "" : `<p class="small muted span2">Corporate approves it; the current version stays in use until then.</p>`}`, "Add the version", async (f) => {
          await mkPost(`assets/${a.id}/version`, { file_id: fid, link: f.link.value, note: f.note.value });
          toast("Added");
          route();
        });
        $("[data-up]", f2).addEventListener("click", async () => {
          const [file] = await mkPick("*/*");
          if (file) try { fid = (await mkUpload(file, "asset")).id; $("[data-fname]", f2).textContent = file.name; } catch (ex) { mkFail(ex); }
        });
      }
    } catch (ex) { mkFail(ex); }
  }));
}

async function mkAssetForm(a) {
  const h = MK.home;
  let promos = [];
  try { promos = await mkApi("promotions", { show: "all" }); } catch (_) { /* none */ }
  let fid = null;
  const v = a || { kind: "menu_photo" };
  const d = ckForm(a ? `Change ${a.name}` : "Add a file to the library", `
    <label>Type ${mkSel("kind", h.asset_kinds, v.kind)}</label>
    <label>Season <input name="season" maxlength="60" value="${esc(v.season || "")}" placeholder="For example Summer 2026"></label>
    <label class="span2">Name <input name="name" required maxlength="200" value="${esc(v.name || "")}"></label>
    <label class="span2">Description <textarea name="description" rows="2" maxlength="2000">${esc(v.description || "")}</textarea></label>
    <label>Tags <input name="tags" maxlength="300" value="${esc(v.tags || "")}" placeholder="burger, patio"></label>
    <label>Promotion ${mkSel("promotion_id", Object.fromEntries(promos.map((p) => [p.id, p.name])), v.promotion_id || "", "None")}</label>
    ${a ? "" : `<div class="span2"><button class="btn small" type="button" data-up>📎 Choose the file (up to 4 MB)</button> <span class="small muted" data-fname></span></div>
      <label class="span2">Or a link (a video or a large file) <input name="link" maxlength="500" placeholder="https://"></label>
      <label class="check span2"><input type="checkbox" name="people"> People can be recognized in it</label>
      <label>Who <input name="names" maxlength="1000"></label>
      <label>How they agreed <select name="how"><option>Signed consent form</option><option>By email</option><option>By text message</option><option>Said yes, recorded by the manager</option></select></label>
      ${h.role === "social" ? `<p class="small muted span2">Corporate approves it before the locations see it.</p>` : ""}`}`,
  a ? "Save" : "Add", async (f) => {
    const base = { kind: f.kind.value, season: f.season.value, name: f.name.value, description: f.description.value, tags: f.tags.value, promotion_id: f.promotion_id.value || null };
    if (a) await mkApi(`assets/${a.id}`, {}, { method: "PUT", body: base });
    else await mkPost("assets", { ...base, file_id: fid, link: f.link.value,
      consent: f.people.checked ? { has_people: true, names: f.names.value, how: f.how.value } : null });
    toast("Saved");
    route();
  }, { wide: true });
  $("[data-up]", d)?.addEventListener("click", async () => {
    const [file] = await mkPick("*/*");
    if (!file) return;
    try {
      fid = (await mkUpload(file, "asset")).id;
      $("[data-fname]", d).textContent = file.name;
      const n = d.querySelector("[name=name]");
      if (!n.value) n.value = file.name.replace(/\.[^.]+$/, "");
    } catch (ex) { mkFail(ex); }
  });
}

/* ---------- Reports (SOP 11) ---------- */
async function mkReports(body) {
  const h = MK.home;
  MK.repMonth = MK.repMonth || h.today.slice(0, 7);
  const r = await mkApi("reports", { month: MK.repMonth });
  const t = r.totals;
  const stat = (k, v) => `<div class="card bo-pad"><div class="small muted">${esc(k)}</div><b>${esc(String(v))}</b></div>`;
  body.innerHTML = `<div class="bo-bar"><input type="month" id="mk-rm" value="${esc(MK.repMonth)}" aria-label="Month"><span class="grow"></span>
      <button class="btn small" type="button" id="mk-csv">⬇ Spreadsheet (CSV)</button></div>
    <div class="bo-stats">${stat("Promotions", t.promotions)}${stat("Posts", t.posts)}${stat("Reach", t.reach)}${stat("Likes", t.likes)}${stat("Comments", t.comments)}${stat("Shares", t.shares)}${stat("Clicks", t.clicks)}${stat("Spending", t.spend)}</div>
    <h3 class="bo-h">By location</h3><div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Location</th><th>Promotions (redeemed)</th><th class="bo-r">Posts</th><th class="bo-r">Reach</th><th class="bo-r">Clicks</th><th class="bo-r">Spending</th></tr></thead><tbody>
      ${r.locations.map((l) => `<tr><td>${esc(l.location)}</td><td class="small">${l.promotions.map((p) => `${esc(p.name)}: <b>${p.redeemed ?? "not entered"}</b>${p.note ? ` <span class="muted">(${esc(p.note)})</span>` : ""}`).join("<br>") || "—"}</td>
        <td class="bo-r">${l.posts}${l.local_posts ? ` <span class="small muted">(${l.local_posts} own)</span>` : ""}</td><td class="bo-r">${l.reach}</td><td class="bo-r">${l.clicks}</td><td class="bo-r">${esc(l.spend)}</td></tr>`).join("")}</tbody></table></div>
    ${r.promotions.length ? `<h3 class="bo-h">By promotion</h3><div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Promotion</th><th>Where</th><th class="bo-r">Redeemed</th><th class="bo-r">Posts</th><th class="bo-r">Reach</th><th class="bo-r">Spending</th></tr></thead><tbody>
      ${r.promotions.map((p) => `<tr><td><a href="${mkHref("promotion", p.id)}">${esc(p.name)}</a><div class="small muted">${esc(mkSpan(p.start_date, p.end_date))}</div></td><td class="small">${esc(p.where)}</td>
        <td class="bo-r">${p.redeemed}${p.results ? ` <span class="small muted">(${p.results} location${p.results === 1 ? "" : "s"})</span>` : ""}</td><td class="bo-r">${p.posts}</td><td class="bo-r">${p.reach}</td><td class="bo-r">${esc(p.spend)}</td></tr>`).join("")}</tbody></table></div>` : ""}`;
  $("#mk-rm", body).addEventListener("change", (e) => { MK.repMonth = e.target.value || h.today.slice(0, 7); mkReports(body); });
  $("#mk-csv", body).addEventListener("click", async () => {
    try {
      const res = await mkApi("reports.csv", { month: MK.repMonth });
      const href = URL.createObjectURL(await res.blob());
      const a = Object.assign(document.createElement("a"), { href, download: `marketing-report-${MK.repMonth}.csv` });
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(href), 60000);
    } catch (ex) { mkFail(ex); }
  });
}

/* ---------- Platform logins for the social media team (SOP 5.6 and 9.5) ---------- */
async function mkLogins(body) {
  const h = MK.home;
  if (h.role === "owner") {
    let rows;
    try { rows = await mkApi("logins"); } catch (ex) {
      body.innerHTML = `<div class="table-wrap"><div class="empty">${esc(ex.message)}. The social media team uses logins you share from the Login Vault.</div></div>`;
      return;
    }
    body.innerHTML = `<div class="note small">The Facebook, Instagram and Google logins are kept in the <a href="#login-vault">Login Vault</a>. Tick the ones the social media team may use.
        They see the username and can show the password; every time is logged with their name. Untick to stop sharing.</div>
      ${rows.length ? `<div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Login</th><th>Username</th><th>Shared with the team</th></tr></thead><tbody>
        ${rows.map((x) => `<tr><td><b>${esc(x.name)}</b><div class="small muted">${esc(x.category)}${x.site ? " · " + esc(x.site) : ""}</div></td><td class="small">${esc(x.username)}</td>
          <td><label class="check"><input type="checkbox" data-share="${esc(x.entry_id)}" ${x.shared ? "checked" : ""}> ${x.shared ? `Shared${x.shared_by ? " by " + esc(x.shared_by) : ""}` : "Not shared"}</label></td></tr>`).join("")}</tbody></table></div>`
        : `<div class="table-wrap"><div class="empty">The Login Vault has no logins yet.</div></div>`}`;
    body.querySelectorAll("[data-share]").forEach((c) => c.addEventListener("change", async () => {
      try { await mkPost("logins/share", { entry_id: c.dataset.share, on: c.checked }); toast(c.checked ? "Shared with the social media team" : "Not shared any more"); mkLogins(body); }
      catch (ex) { c.checked = !c.checked; mkFail(ex); }
    }));
    return;
  }
  const rows = await mkApi("logins");
  body.innerHTML = `<div class="note small">Logins the locations' owners shared with you. Each time you show or copy a password it is logged with your name. Never write passwords down or share them.</div>
    ${rows.length ? `<div class="mk-logins">${rows.map((x) => `<div class="card bo-pad"><b>${esc(x.name)}</b><div class="small muted">${esc(x.location)} · ${esc(x.category)}</div>
      ${x.username ? `<div>Username: <code>${esc(x.username)}</code> <button class="btn small ghost" type="button" data-copyu="${esc(x.username)}">Copy</button></div>` : ""}
      ${x.link ? `<div class="small">${mkLink(/^https?:/i.test(x.link) ? x.link : "https://" + x.link)}</div>` : x.site ? `<div class="small">${esc(x.site)}</div>` : ""}
      ${x.has_password ? `<div class="bo-acts"><span class="mk-secret" data-sec="${esc(x.id)}">••••••••</span>
        <button class="btn small" type="button" data-reveal="${esc(x.id)}">Show</button><button class="btn small" type="button" data-copy="${esc(x.id)}">Copy password</button></div>` : ""}</div>`).join("")}</div>`
      : `<div class="table-wrap"><div class="empty">No logins are shared with you yet. Ask the location's owner.</div></div>`}`;
  body.querySelectorAll("[data-copyu]").forEach((b) => b.addEventListener("click", () => navigator.clipboard.writeText(b.dataset.copyu).then(() => toast("Copied"))));
  const secret = async (id, action) => (await mkPost(`logins/${id}/secret`, { action })).value;
  body.querySelectorAll("[data-reveal]").forEach((b) => b.addEventListener("click", async () => {
    try {
      const v = await secret(b.dataset.reveal, "reveal");
      const s = body.querySelector(`[data-sec="${b.dataset.reveal}"]`);
      s.textContent = v;
      setTimeout(() => { s.textContent = "••••••••"; }, 30000);
    } catch (ex) { mkFail(ex); }
  }));
  body.querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(await secret(b.dataset.copy, "copy"));
      toast("Password copied. It is cleared from the clipboard in 30 seconds.");
      setTimeout(() => navigator.clipboard.writeText("").catch(() => {}), 30000);
    } catch (ex) { mkFail(ex); }
  }));
}

/* ---------- Settings (Corporate) ---------- */
async function mkSettings(body) {
  const s = await mkApi("settings");
  const caps = await mkApi("captions");
  body.innerHTML = `<form class="card bo-pad grid" id="mk-set" novalidate>
      <label class="span2">Corporate email addresses for requests and quotes (one per line) <textarea name="emails" rows="2">${esc(s.emails.join("\n"))}</textarea></label>
      <fieldset class="span2"><legend>Days the locations post their own content</legend><div class="ck-days">${s.day_names.map((d, n) =>
        `<label class="check"><input type="checkbox" name="day" value="${n}" ${s.local_days.includes(n) ? "checked" : ""}> ${esc(d)}</label>`).join("")}</div></fieldset>
      <label>Requests: months ahead <input type="number" name="lead" min="0" max="6" value="${s.lead_months}"></label>
      <label>Answer within (business days) <input type="number" name="answer" min="1" max="20" value="${s.answer_days}"></label>
      <label>Tell the locations this many days before a promotion starts <input type="number" name="start" min="1" max="30" value="${s.start_days}"></label><span></span>
      <label>Promotion types (one per line) <textarea name="types" rows="6">${esc(s.types.join("\n"))}</textarea></label>
      <label>Brand check before approving a post or proof (one per line) <textarea name="check" rows="6">${esc(s.brand_check.join("\n"))}</textarea></label>
      <p class="error span2" hidden></p>
      <div class="actions span2"><span class="grow"></span><button class="btn primary" type="submit">Save</button></div></form>
    <h3 class="bo-h">Social media team</h3>
    <div class="card bo-pad">${s.team.length ? s.team.map((u) => `<div>${esc(u.name)} <span class="small muted">${esc(u.email)}</span></div>`).join("") : `<span class="muted">No one yet.</span>`}
      <p class="small muted">Add them under <a href="#people">People</a> with the role <b>Social media team</b>: they see Marketing only, for every location of the brand.</p></div>
    <div class="bo-bar"><h3 class="bo-h grow">Caption templates</h3><button class="btn small" type="button" id="mk-addcap">+ Add a template</button></div>
    ${caps.length ? caps.map((c) => `<div class="card bo-pad"><div class="bo-acts"><b class="grow">${esc(c.name)}</b><button class="btn small ghost" type="button" data-cap="${esc(c.id)}">Change</button>
      <button class="btn small danger-ghost" type="button" data-delcap="${esc(c.id)}">Remove</button></div><div class="small mk-pre">${mkLines(c.text)}</div></div>`).join("") : `<p class="small muted">None yet.</p>`}`;
  const f = $("#mk-set", body);
  const lines = (t) => t.split("\n").map((x) => x.trim()).filter(Boolean);
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = $(".error", f);
    err.hidden = true;
    try {
      await mkApi("settings", {}, { method: "PUT", body: { emails: lines(f.emails.value), local_days: ckChecked(f, "day").map(Number),
        lead_months: Number(f.lead.value), answer_days: Number(f.answer.value), start_days: Number(f.start.value), types: lines(f.types.value), brand_check: lines(f.check.value) } });
      toast("Saved");
      MK.home = await api(`/api/marketing/home?brand_id=${MK.brand}`);
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
  const capForm = (c) => ckForm(c ? "Change the template" : "Caption template", `<label class="span2">Name <input name="name" required maxlength="120" value="${esc(c?.name || "")}"></label>
    <label class="span2">Text <textarea name="text" rows="6" required maxlength="5000">${esc(c?.text || "")}</textarea></label>`, "Save", async (x) => {
    const out = { name: x.name.value, text: x.text.value };
    if (c) await mkApi(`captions/${c.id}`, {}, { method: "PUT", body: out }); else await mkPost("captions", out);
    mkSettings(body);
  }, { wide: true });
  $("#mk-addcap", body).addEventListener("click", () => capForm(null));
  body.querySelectorAll("[data-cap]").forEach((b) => b.addEventListener("click", () => capForm(caps.find((c) => c.id === b.dataset.cap))));
  body.querySelectorAll("[data-delcap]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("Remove this template?")) return;
    try { await mkApi(`captions/${b.dataset.delcap}`, {}, { method: "DELETE" }); mkSettings(body); } catch (ex) { mkFail(ex); }
  }));
}

/* ---------- Alerts ---------- */
async function mkAlerts(body) {
  const rows = await mkApi("alerts");
  const unread = rows.filter((n) => !n.read).length;
  body.innerHTML = `<div class="bo-bar"><span class="small muted">The last 60 days.</span><span class="grow"></span>
      ${unread ? `<button class="btn small" type="button" id="mk-readall">Mark all read</button>` : ""}</div>
    ${rows.length ? `<div class="card"><ul class="sl-alerts">${rows.map((n) => `<li class="${n.read ? "" : "unread"}">
      <span class="sl-alert-ic">${MK_ICON[n.kind] || "🔔"}</span>
      <div><a href="${n.link ? "#" + esc(n.link) : "#"}" data-read="${n.id}">${esc(n.message)}</a>
        <div class="small muted">${esc(boWhen(n.created_at))}${n.email === "sent" ? " · emailed" : ""}</div></div></li>`).join("")}</ul></div>`
      : `<div class="table-wrap"><div class="empty">No alerts.</div></div>`}`;
  $("#mk-readall", body)?.addEventListener("click", async () => {
    try { await api("/api/marketing/alerts/read", { method: "POST", body: mkScope() }); route(); } catch (ex) { mkFail(ex); }
  });
  body.querySelectorAll("[data-read]").forEach((a) => a.addEventListener("click", () => {
    api("/api/marketing/alerts/read", { method: "POST", body: { ...mkScope(), ids: [Number(a.dataset.read)] } }).catch(() => {});
  }));
}
