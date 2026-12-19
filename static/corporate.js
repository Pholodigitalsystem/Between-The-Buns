/* Corporate Panel: head office's workspace for a brand. Uses the helpers in app.js (api, esc, modal,
   toast, icon, money, niceDate, when, shrinkImage) and boBlob from branding-orders.js.
   Sections: Overview, Inspections (scored, with the brand's checklist), Corporate inventory and Brand
   orders (the Branding Orders catalog, stock and orders), Marketing (the Marketing module's calendar,
   requests and posts), New openings (the 153-task opening checklist), Agreements and manuals,
   Locations, and Team and access (corporate editors only).
   A Corporate team member sees only the sections and locations a corporate editor gave them. */
"use strict";

const CP = { st: null, brand: "", b: null, box: null, imgs: new Map(), ins: null, tplE: null, team: null };
views.corporate = viewCorporate;

const cpFail = (ex) => toast(ex.message, true);
const cpQ = (o) => Object.entries(o).filter(([, v]) => v !== undefined && v !== null && v !== "")
  .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`).join("&");
const cpGet = (path, o = {}) => api(`/api/corporate/${path}?${cpQ({ brand_id: CP.brand, ...o })}`);
const cpSend = (method, path, body, o = {}) => api(`/api/corporate/${path}${Object.keys(o).length ? "?" + cpQ(o) : ""}`,
  { method, body });
const cpHref = (...p) => "#corporate/" + [CP.brand, ...p].filter((x) => x !== undefined && x !== "").map(encodeURIComponent).join("/");
const LV_RANK = { none: 0, view: 1, edit: 2, full: 3 };
const cpCan = (section, need = "view") => LV_RANK[CP.b?.levels?.[section] || "none"] >= LV_RANK[need];
const cpN = (v) => (v ? ` <span class="count">${v}</span>` : "");
const cpPct = (v) => (v == null ? "—" : `${Number(v).toFixed(Number.isInteger(Number(v)) ? 0 : 1)}%`);
const cpGrade = (g) => (g ? `<span class="badge co-${esc(g.tone)}">${esc(g.name)}</span>` : "");
const cpBarTone = (p) => (p == null ? "" : p >= 85 ? "good" : p >= 70 ? "warn" : "bad");
const cpBar = (label, pct, extra = "") => `<div class="co-bar"><span class="co-bar-l">${label}</span>
  <span class="co-bar-t"><i class="co-${cpBarTone(pct)}" style="width:${Math.max(2, pct || 0)}%"></i></span>
  <b>${cpPct(pct)}</b>${extra}</div>`;
const cpTable = (head, rows, empty = "Nothing here yet.") => rows.length
  ? `<div class="card bo-scroll"><table class="mk-list"><thead><tr>${head.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead>
    <tbody>${rows.join("")}</tbody></table></div>` : `<div class="table-wrap"><div class="empty">${empty}</div></div>`;
const cpOpts = (obj, cur, blank = "") => (blank ? `<option value="">${esc(blank)}</option>` : "") + (Array.isArray(obj)
  ? obj.map((v) => `<option value="${esc(v)}" ${v === cur ? "selected" : ""}>${esc(v)}</option>`)
  : Object.entries(obj).map(([k, v]) => `<option value="${esc(k)}" ${k === cur ? "selected" : ""}>${esc(v)}</option>`)).join("");
const cpDaysTo = (iso) => (iso ? Math.round((new Date(iso + "T12:00") - new Date(today() + "T12:00")) / 864e5) : null);
const cpDue = (iso) => {
  const n = cpDaysTo(iso);
  if (n == null) return "";
  return n < 0 ? `<span class="badge co-bad">${-n}d overdue</span>` : n <= 14 ? `<span class="badge co-warn">in ${n}d</span>`
    : `<span class="badge">${esc(niceDate(iso))}</span>`;
};

/* ---------- Pictures and files need the sign-in, so they are fetched ---------- */
async function cpImages(root) {
  for (const img of root.querySelectorAll("img[data-co-src]")) {
    const src = img.dataset.cpSrc;
    if (CP.imgs.has(src)) { img.src = CP.imgs.get(src); continue; }
    try {
      const url = URL.createObjectURL(await (await api(src)).blob());
      CP.imgs.set(src, url);
      img.src = url;
    } catch (_) { img.alt = "📷"; }
  }
}
async function cpDownload(src, name) {
  try {
    const href = URL.createObjectURL(await (await api(src)).blob());
    const a = Object.assign(document.createElement("a"), { href, download: name || "" });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(href), 30000);
  } catch (ex) { cpFail(ex); }
}
async function cpUpload(file, kind) {
  let blob = file, name = file.name || "photo.jpg";
  if (kind === "photo" && /^image\//.test(file.type)) {
    try { blob = boBlob(await shrinkImage(file, 1600, "image/jpeg", 2_000_000)); name = name.replace(/\.(png|webp|heic|heif)$/i, ".jpg"); }
    catch (_) { /* send it as it is */ }
  }
  if (blob.size > 15_000_000) throw new Error(`${name} is larger than 15 MB`);
  const res = await fetch(`/api/corporate/files?${cpQ({ brand_id: CP.brand, kind, name })}`, {
    method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": blob.type || "application/octet-stream" }, body: blob,
  }).catch(() => { throw new Error("Files need the internet"); });
  const j = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(j.detail || "The file could not be sent");
  return j;
}

/* ---------- The page ---------- */
const CP_TABS = [["", "Overview", null], ["inspections", "Inspections", "inspections"], ["inventory", "Inventory", "inventory"],
  ["orders", "Brand orders", "orders"], ["marketing", "Marketing", "marketing"], ["openings", "New openings", "openings"],
  ["library", "Agreements & manuals", "library"], ["locations", "Locations", "locations"], ["team", "Team & access", "team"]];

async function viewCorporate(box, brand = "", page = "", a = "", b = "") {
  CP.box = box;
  const st = CP.st = await api("/api/corporate/status");
  if (!st.brands.length) {
    box.innerHTML = `<div class="page-head"><h1>Corporate Panel</h1></div><div class="table-wrap"><div class="empty">
      ${state.me.role === "corporate" ? "Corporate has not given you access yet, or the panel is paused for you. Ask your brand's admin."
        : state.me.is_master ? "No brand has taken the Corporate Panel yet. Open a brand and its <b>Corporate Panel</b> tab to add it."
        : "None of your brands has taken the Corporate Panel yet. Ask the main admin to add it to the brand's plan."}</div></div>`;
    return;
  }
  CP.brand = st.brands.some((x) => x.id === brand) ? brand : (st.brands.some((x) => x.id === CP.brand) ? CP.brand : st.brands[0].id);
  CP.b = st.brands.find((x) => x.id === CP.brand);
  const pages = { "": cpOverview, inspections: cpInspections, inspect: cpInspect, report: cpReport, checklist: cpChecklist,
    inventory: cpInventory, orders: cpOrders, marketing: cpMarketing, openings: cpOpenings, opening: cpOpening,
    library: cpLibrary, locations: cpLocations, team: cpTeam };
  const tabOf = { inspect: "inspections", report: "inspections", checklist: "inspections", opening: "openings" };
  const key = page in pages ? page : "";
  const active = tabOf[key] || key;
  const allowed = CP_TABS.filter(([k, , sec]) => !sec || (sec === "team" ? CP.b.editor : cpCan(sec)));
  if (!allowed.some(([k]) => k === active)) { location.replace(cpHref()); return; }
  box.innerHTML = `<div class="cp"><header class="cp-band"><div class="cp-top">
        <div class="cp-mark">${esc(CP.b.name)} <span>Corporate</span></div>
        ${st.brands.length > 1 ? `<select id="co-brand" aria-label="Brand">${st.brands.map((x) =>
          `<option value="${esc(x.id)}" ${x.id === CP.brand ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select>` : ""}
        <span class="cp-who">${esc(state.me.name || "")} · ${esc(st.member ? st.member.title : "Corporate editor")}</span></div>
      <nav class="tabs cp-tabs" role="tablist">${allowed.map(([k, v]) =>
        `<a role="tab" href="${cpHref(k)}" class="${k === active ? "active" : ""}">${esc(v)}</a>`).join("")}</nav></header>
    <div id="co-page" class="cp-body"></div></div>`;
  $("#co-brand", box)?.addEventListener("change", (e) => { location.hash = "#corporate/" + encodeURIComponent(e.target.value); });
  const bar = $(".tabs", box), on = $(".tabs a.active", box);
  if (bar && on && on.getBoundingClientRect().right > bar.getBoundingClientRect().right) bar.scrollLeft += on.offsetLeft - 16;
  const inner = $("#co-page", box);
  try { await pages[key](inner, a, b); } catch (ex) { inner.innerHTML = `<p class="error">${esc(ex.message)}</p>`; }
}

/* ---------- Overview ---------- */
async function cpOverview(box) {
  const o = await cpGet("overview");
  const kpi = (v, label) => `<div class="card co-kpi"><b>${v}</b><span>${esc(label)}</span></div>`;
  const kpis = [];
  if ("network_score" in o) kpis.push(kpi(cpPct(o.network_score), "Network inspection score (latest per location)"), kpi(o.recent, "Inspections in the last 90 days"));
  if ("orders_new" in o || "requests" in o) kpis.push(kpi((o.orders_new || 0) + (o.orders_cancel || 0) + (o.requests || 0), "Requests waiting for Corporate"));
  if ("openings" in o) kpis.push(kpi(o.openings, "Openings in progress"));
  const cards = [];
  if (o.leaderboard) cards.push(`<div class="card co-wide"><h3>Inspection leaderboard</h3>${o.leaderboard.length
    ? `<div class="co-bars">${o.leaderboard.map((r, i) => cpBar(`${i + 1}. ${esc(r.location)}`, r.score, cpGrade(r.grade))).join("")}</div>`
    : `<p class="muted">No scored inspections yet. <a href="${cpHref("inspect", "new")}">Start one</a>.</p>`}</div>`);
  if (o.due) cards.push(`<div class="card"><h3>Due for inspection</h3>${o.due.length ? `<ul class="co-list">${o.due.slice(0, 10).map((d) =>
    `<li><span>${esc(d.location)}</span><small class="muted">${d.last ? "Last " + esc(niceDate(d.last)) : "Never inspected"}</small></li>`).join("")}</ul>`
    : '<p class="muted">Every location was inspected in the last 90 days.</p>'}</div>`);
  const wait = [];
  if ("orders_new" in o) wait.push([cpHref("orders"), "Brand orders to approve", o.orders_new], [cpHref("orders"), "Cancel requests", o.orders_cancel]);
  if ("low_stock" in o) wait.push([cpHref("inventory"), "Corporate items low or out", o.low_stock.length]);
  if ("requests" in o) wait.push([cpHref("marketing"), "Promotion requests", o.requests], [cpHref("marketing"), "Posts to approve", o.posts_review]);
  if (wait.length) cards.push(`<div class="card"><h3>Waiting on Corporate</h3><ul class="co-list">${wait.map(([h, l, n]) =>
    `<li><a href="${h}">${esc(l)}</a><span class="badge ${n ? "co-warn" : ""}">${n}</span></li>`).join("")}
    ${o.requests_late ? `<li><a href="${cpHref("marketing")}">Requests past their answer date</a><span class="badge co-bad">${o.requests_late}</span></li>` : ""}</ul></div>`);
  if (o.milestones) cards.push(`<div class="card"><h3>Opening milestones</h3>${o.milestones.length ? `<ul class="co-list">${o.milestones.map((t) =>
    `<li><a href="${cpHref("opening", t.opening_id)}">${esc(t.title)}<br><small class="muted">${esc(t.opening)}</small></a>${cpDue(t.due)}</li>`).join("")}</ul>`
    : '<p class="muted">No open milestones.</p>'}</div>`);
  if (o.renewals) cards.push(`<div class="card"><h3>Documents to renew</h3>${o.renewals.length ? `<ul class="co-list">${o.renewals.map((d) =>
    `<li><a href="${cpHref("library")}">${esc(d.title)}</a>${cpDue(d.renewal)}</li>`).join("")}</ul>` : '<p class="muted">Nothing renewing soon.</p>'}</div>`);
  box.innerHTML = `<div class="co-kpis">${kpis.join("")}</div><div class="co-grid">${cards.join("")}</div>
    ${!cards.length ? '<div class="table-wrap"><div class="empty">Nothing to show here for your access yet.</div></div>' : ""}`;
}

/* ---------- Inspections ---------- */
async function cpInspections(box) {
  const want = CP.filterLoc || "";
  const [rows, locs] = await Promise.all([cpGet("inspections", { location_id: want }), cpGet("locations").catch(() => [])]);
  const locOpts = locs.length ? locs : [...new Map(rows.map((r) => [r.location_id, { id: r.location_id, name: r.location }])).values()];
  box.innerHTML = `<div class="actions co-acts">
      <label>Show <select id="co-iloc">${cpOpts(Object.fromEntries(locOpts.map((l) => [l.id, l.name])), want, "All locations")}</select></label>
      <span class="grow"></span>
      <button class="btn small ghost" id="co-csv">${icon("download")} Export CSV</button>
      ${cpCan("inspections", "full") ? `<a class="btn small ghost" href="${cpHref("checklist")}">Edit checklist</a>` : ""}
      ${cpCan("inspections", "edit") ? `<a class="btn small primary" href="${cpHref("inspect", "new")}">${icon("plus")} Start inspection</a>` : ""}</div>
    <p class="muted small co-key">${cpGrade({ name: "Excellent 90%+", tone: "good" })} ${cpGrade({ name: "Meets standard 80–89%", tone: "good" })}
      ${cpGrade({ name: "Needs improvement 70–79%", tone: "warn" })} ${cpGrade({ name: "Below standard under 70%", tone: "bad" })}</p>
    ${cpTable(["Date", "Location", "Type", "Inspector", "Score", "Status", ""], rows.map((r) => `<tr>
      <td>${esc(niceDate(r.day))}</td><td><b>${esc(r.location)}</b>${r.latest ? ' <span class="badge">Latest</span>' : ""}</td>
      <td>${esc(r.kind)}</td><td>${esc(r.inspector)}</td>
      <td>${r.status === "submitted" ? `<b>${cpPct(r.score)}</b> ${cpGrade(r.grade)}` : "—"}</td>
      <td>${r.status === "submitted" ? "Submitted" : '<span class="badge co-warn">Draft</span>'}</td>
      <td><a class="btn small ghost" href="${cpHref(r.status === "submitted" ? "report" : "inspect", r.id)}">${r.status === "submitted" ? "View" : "Continue"}</a></td></tr>`),
      "No corporate inspections yet. Start one on a phone or tablet at the location.")}`;
  $("#co-iloc", box).addEventListener("change", (e) => { CP.filterLoc = e.target.value; cpInspections(box); });
  $("#co-csv", box).addEventListener("click", () => cpDownload(`/api/corporate/inspections.csv?${cpQ({ brand_id: CP.brand, location_id: want })}`,
    `corporate-inspections-${today()}.csv`));
}

function cpScore(tpl, answers) {
  let got = 0, mx = 0, fails = 0, crit = 0, done = 0, total = 0;
  const secs = (tpl.sections || []).map((s) => {
    let sg = 0, sm = 0;
    for (const p of s.points) {
      total++;
      const r = answers[p.id]?.r;
      if (!["yes", "no", "na"].includes(r)) continue;
      done++;
      if (r === "na") continue;
      sm += p.weight; mx += p.weight;
      if (r === "yes") { sg += p.weight; got += p.weight; } else { fails++; if (p.critical) crit++; }
    }
    return { id: s.id, name: s.name, pct: sm ? Math.round((sg / sm) * 1000) / 10 : null };
  });
  const have = secs.filter((x) => x.pct != null).map((x) => x.pct);
  let score = tpl.scoring === "points" ? (mx ? Math.round((got / mx) * 1000) / 10 : null)
    : (have.length ? Math.round((have.reduce((a, b) => a + b, 0) / have.length) * 10) / 10 : null);
  if (score != null && crit && tpl.critical_rule === "zero") score = 0;
  const grade = score == null ? null : crit ? { name: "Critical fail", tone: "bad" } : score >= 90 ? { name: "Excellent", tone: "good" }
    : score >= 80 ? { name: "Meets standard", tone: "good" } : score >= 70 ? { name: "Needs improvement", tone: "warn" } : { name: "Below standard", tone: "bad" };
  return { score, secs, fails, crit, done, total, grade };
}

const CP_KEEP = (id) => `co-ins-${CP.brand}-${id}`;
function cpKeep() { try { localStorage.setItem(CP_KEEP(CP.ins.id || "new"), JSON.stringify(CP.ins)); } catch (_) { /* full */ } }
function cpForget(id) { try { localStorage.removeItem(CP_KEEP(id || "new")); } catch (_) { /* nothing */ } }

async function cpInspect(box, id = "new") {
  if (!cpCan("inspections", "edit")) { location.replace(cpHref("inspections")); return; }
  const locs = await cpGet("locations").catch(() => []);
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem(CP_KEEP(id)) || "null"); } catch (_) { saved = null; }
  if (id === "new") {
    const tpl = (await cpGet("template")).template;
    CP.ins = saved && saved.brand === CP.brand ? saved : { id: "", brand: CP.brand, tpl, answers: {}, sc: {},
      hdr: { location_id: "", day: today(), kind: "Surprise", inspector: state.me.name || "", manager_on_duty: "", email: "", notes: "", reinspect: "" } };
  } else {
    const i = await api(`/api/corporate/inspections/${encodeURIComponent(id)}`);
    CP.ins = saved && saved.id === i.id ? saved : { id: i.id, brand: CP.brand, tpl: i.tpl, answers: i.answers, sc: i.sc,
      hdr: { location_id: i.location_id, day: i.day, kind: i.kind, inspector: i.inspector, manager_on_duty: i.manager_on_duty,
        email: i.email, notes: i.notes, reinspect: i.reinspect } };
  }
  const S = CP.ins, t = S.tpl, h = S.hdr;
  const point = (p) => {
    const a = S.answers[p.id] || {};
    return `<div class="co-pt ${esc(a.r || "")}" id="pt-${esc(p.id)}"><div class="co-pt-t"><b>${esc(p.text)}</b>
      ${p.critical ? '<span class="badge co-bad">Critical</span>' : ""}${p.required ? '<span class="badge co-warn">Required</span>' : ""}
      <small class="muted">weight ${esc(p.weight)}</small></div>
      <div class="co-seg" role="group">${[["yes", "Yes"], ["no", "No"], ["na", "N/A"]].map(([v, l]) =>
        `<button type="button" data-p="${esc(p.id)}" data-r="${v}" class="${a.r === v ? "on " + v : ""}" aria-pressed="${a.r === v}">${l}</button>`).join("")}</div>
      <textarea data-n="${esc(p.id)}" rows="1" placeholder="Comment (optional)">${esc(a.n || "")}</textarea>
      <div class="co-phs">${(a.ph || []).map((f) => `<img alt="Photo" data-co-src="/api/corporate/files/${esc(f)}">`).join("")}
        <label class="btn small ghost file">${icon("upload")} Photo<input type="file" accept="image/*" data-ph="${esc(p.id)}" hidden></label></div></div>`;
  };
  box.innerHTML = `<div class="crumbs"><a href="${cpHref("inspections")}">Inspections</a> › ${esc(t.name)}</div>
    <form id="co-hdr" class="card grid" novalidate>
      <label>Location<select name="location_id" required>${cpOpts(Object.fromEntries(locs.map((l) => [l.id, l.name])), h.location_id, "Choose a location")}</select></label>
      <label>Inspection date<input type="date" name="day" value="${esc(h.day)}"></label>
      <label>Visit type<select name="kind">${cpOpts(["Surprise", "Scheduled", "Follow-up", "Pre-opening"], h.kind)}</select></label>
      <label>Inspector name<input name="inspector" value="${esc(h.inspector)}" maxlength="200"></label>
      <label>Manager on duty<input name="manager_on_duty" value="${esc(h.manager_on_duty)}" maxlength="200"></label>
      <label>Email for a copy <span class="opt">(optional)</span><input type="email" name="email" value="${esc(h.email)}" placeholder="name@btbrestaurants.com"></label>
    </form>
    <div class="co-scorebar" id="co-sbar"></div>
    ${t.sections.map((s) => `<h2 class="co-sec">${esc(s.name)} <small class="muted" id="ss-${esc(s.id)}"></small></h2>
      <div class="co-pts">${s.points.map(point).join("")}</div>
      ${s.comment ? `<label class="co-sc">Overall ${esc(s.name.toLowerCase())} comments ${s.comment === "required" ? '<span class="badge co-warn">Required</span>' : '<span class="opt">(optional)</span>'}
        <textarea data-sc="${esc(s.id)}" rows="3" placeholder="Enter your comments here…">${esc(S.sc[s.id] || "")}</textarea></label>` : ""}`).join("")}
    <div class="card grid co-end">
      <label class="span2">Overall notes for the franchisee<textarea id="co-notes" rows="3">${esc(h.notes)}</textarea></label>
      <label>Re-inspection by <span class="opt">(optional)</span><input type="date" id="co-reinspect" value="${esc(h.reinspect)}"></label>
      <p class="error span2" hidden id="co-err"></p>
      <div class="actions span2"><button class="btn primary" type="button" id="co-submit">Submit inspection</button>
        <button class="btn ghost" type="button" id="co-draft">Save draft</button><span class="grow"></span>
        <button class="btn ghost" type="button" id="co-close">Close</button></div></div>`;
  const bar = () => {
    const r = cpScore(t, S.answers);
    $("#co-sbar", box).innerHTML = `${r.secs.map((x) => `<span>${esc(x.name)} <b>${cpPct(x.pct)}</b></span>`).join("")}
      <span class="co-big">Overall <b>${cpPct(r.score)}</b></span>${cpGrade(r.grade)}<span class="small">${r.done}/${r.total} answered</span>`;
    for (const s of t.sections) {
      const x = r.secs.find((y) => y.id === s.id);
      $(`#ss-${CSS.escape(s.id)}`, box).textContent = x?.pct == null ? "" : cpPct(x.pct);
    }
  };
  bar();
  cpImages(box);
  $("#co-hdr", box).addEventListener("input", (e) => { h[e.target.name] = e.target.value; cpKeep(); });
  $("#co-notes", box).addEventListener("input", (e) => { h.notes = e.target.value; cpKeep(); });
  $("#co-reinspect", box).addEventListener("input", (e) => { h.reinspect = e.target.value; cpKeep(); });
  box.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-r]");
    if (!btn) return;
    const a = S.answers[btn.dataset.p] ||= {};
    a.r = a.r === btn.dataset.r ? "" : btn.dataset.r;
    const el = $(`#pt-${CSS.escape(btn.dataset.p)}`, box);
    el.className = `co-pt ${a.r || ""}`;
    el.querySelectorAll("button[data-r]").forEach((b) => { const on = b.dataset.r === a.r; b.className = on ? "on " + a.r : ""; b.setAttribute("aria-pressed", on); });
    bar(); cpKeep();
  });
  box.addEventListener("input", (e) => {
    if (e.target.dataset.n) { (S.answers[e.target.dataset.n] ||= {}).n = e.target.value; cpKeep(); }
    if (e.target.dataset.sc) { S.sc[e.target.dataset.sc] = e.target.value; cpKeep(); }
  });
  box.addEventListener("change", async (e) => {
    const pid = e.target.dataset?.ph;
    if (!pid) return;
    for (const f of e.target.files) {
      try {
        const up = await cpUpload(f, "photo");
        ((S.answers[pid] ||= {}).ph ||= []).push(up.id);
        const img = Object.assign(document.createElement("img"), { alt: "Photo" });
        img.dataset.cpSrc = `/api/corporate/files/${up.id}`;
        e.target.closest(".co-phs").prepend(img);
        cpImages(e.target.closest(".co-phs")); cpKeep();
      } catch (ex) { cpFail(ex); }
    }
    e.target.value = "";
  });
  const send = async (submit) => {
    const err = $("#co-err", box);
    err.hidden = true;
    if (!h.location_id) { err.textContent = "Choose the location first"; err.hidden = false; return; }
    const r = cpScore(t, S.answers);
    if (submit && r.done < r.total && !confirm(`${r.total - r.done} point(s) are not answered. They won't count toward the score. Submit anyway?`)) return;
    const body = { brand_id: CP.brand, ...h, answers: S.answers, sc: S.sc, submit };
    try {
      const out = S.id ? await cpSend("PUT", `inspections/${encodeURIComponent(S.id)}`, body) : await cpSend("POST", "inspections", body);
      cpForget(S.id); cpForget("new");
      toast(submit ? "Inspection submitted" : "Draft saved");
      location.hash = cpHref(submit ? "report" : "inspect", out.id);
      if (!submit && S.id) route();
    } catch (ex) { err.textContent = ex.message; err.hidden = false; err.scrollIntoView({ block: "center" }); }
  };
  $("#co-submit", box).addEventListener("click", () => send(true));
  $("#co-draft", box).addEventListener("click", () => send(false));
  $("#co-close", box).addEventListener("click", () => {
    if (confirm("Close this inspection? Answers not saved as a draft stay on this device until you come back.")) location.hash = cpHref("inspections");
  });
}

function cpReportText(i) {
  const g = i.grade?.name || "";
  let t = `BETWEEN THE BUNS — ${i.kind.toUpperCase()} INSPECTION\n${i.location} · ${niceDate(i.day)}\nInspector: ${i.inspector || "—"}`
    + `${i.manager_on_duty ? " · Manager on duty: " + i.manager_on_duty : ""}\n\nSCORE: ${cpPct(i.score)} (${g})\n`;
  t += i.sections.map((s) => `  ${s.name}: ${cpPct(s.pct)}`).join("\n") + "\n\nCORRECTIVE ACTIONS\n";
  for (const s of i.tpl.sections) for (const p of s.points) {
    const a = i.answers[p.id];
    if (a?.r === "no") t += `- ${p.critical ? "[CRITICAL] " : ""}${p.text}${a.n ? " — " + a.n : ""}\n`;
  }
  for (const s of i.tpl.sections) if (i.sc[s.id]) t += `\n${s.name.toUpperCase()} COMMENTS\n${i.sc[s.id]}\n`;
  if (i.reinspect) t += `\nRe-inspection by ${niceDate(i.reinspect)}\n`;
  if (i.notes) t += `\nNOTES\n${i.notes}\n`;
  return t;
}

async function cpReport(box, id) {
  const i = await api(`/api/corporate/inspections/${encodeURIComponent(id)}`);
  const hist = (await cpGet("inspections", { location_id: i.location_id })).filter((x) => x.status === "submitted").reverse().slice(-6);
  const fails = [];
  for (const s of i.tpl.sections) for (const p of s.points) if (i.answers[p.id]?.r === "no") fails.push({ s, p, a: i.answers[p.id] });
  const ans = { yes: ["Yes", "co-good"], no: ["No", "co-bad"], na: ["N/A", ""] };
  box.innerHTML = `<div class="crumbs"><a href="${cpHref("inspections")}">Inspections</a> › ${esc(i.location)}</div>
    <div class="page-head"><div><p class="muted">${esc(i.kind)} inspection · ${esc(niceDate(i.day))}</p><h2>${esc(i.location)}</h2>
      <p>Inspector ${esc(i.inspector || "—")}${i.manager_on_duty ? " · Manager on duty " + esc(i.manager_on_duty) : ""}</p></div>
      <div class="actions"><button class="btn small ghost" id="co-copy">Copy report</button>
        <button class="btn small ghost" id="co-csv1">${icon("download")} CSV</button>
        ${cpCan("inspections", "edit") ? `<a class="btn small" href="${cpHref("inspect", i.id)}">${icon("pencil")} Edit</a>
          <button class="btn small danger-ghost" id="co-del">Delete</button>` : ""}</div></div>
    <div class="co-grid"><div class="card"><div class="co-score">${cpPct(i.score)}</div><p>${cpGrade(i.grade)} ${i.fails} fail${i.fails === 1 ? "" : "s"}
      ${i.critical ? ` · <b class="co-badtext">${i.critical} critical</b>` : ""}</p>
      ${i.reinspect ? `<p class="small">Re-inspection by <b>${esc(niceDate(i.reinspect))}</b></p>` : ""}
      ${i.email ? `<p class="small">Copy for <b>${esc(i.email)}</b>: <a href="mailto:${encodeURIComponent(i.email)}?subject=${encodeURIComponent(`Inspection — ${i.location} — ${niceDate(i.day)}`)}&body=${encodeURIComponent(cpReportText(i).slice(0, 1800))}">open an email</a></p>` : ""}</div>
      <div class="card"><h3>By section</h3><div class="co-bars">${i.sections.map((s) => cpBar(esc(s.name), s.pct)).join("")}</div></div>
      ${hist.length > 1 ? `<div class="card"><h3>Score history</h3><div class="co-bars">${hist.map((h) => cpBar(esc(niceDate(h.day)), h.score)).join("")}</div></div>` : ""}</div>
    <h2 class="co-sec">Corrective actions</h2>
    ${fails.length ? `<div class="co-pts">${fails.map(({ s, p, a }) => `<div class="co-pt no"><div class="co-pt-t"><b>${esc(p.text)}</b>
      ${p.critical ? '<span class="badge co-bad">Critical</span>' : ""}<small class="muted">${esc(s.name)}</small></div>
      ${a.n ? `<p>${esc(a.n)}</p>` : ""}<div class="co-phs">${(a.ph || []).map((f) => `<img alt="Photo" data-co-src="/api/corporate/files/${esc(f)}">`).join("")}</div></div>`).join("")}</div>`
      : '<p class="muted">No failed points.</p>'}
    ${i.tpl.sections.filter((s) => i.sc[s.id]).map((s) => `<h2 class="co-sec">${esc(s.name)} comments</h2><p class="co-pre">${esc(i.sc[s.id])}</p>`).join("")}
    ${i.notes ? `<h2 class="co-sec">Notes</h2><p class="co-pre">${esc(i.notes)}</p>` : ""}
    <details class="card"><summary><b>Full checklist</b></summary>${i.tpl.sections.map((s) => `<h3>${esc(s.name)}</h3><ul class="co-list">${s.points.map((p) => {
      const a = i.answers[p.id] || {}, [l, c] = ans[a.r] || ["Not answered", ""];
      return `<li><span>${esc(p.text)}${a.n ? `<br><small class="muted">${esc(a.n)}</small>` : ""}</span><span class="badge ${c}">${l}</span></li>`;
    }).join("")}</ul>`).join("")}</details>`;
  cpImages(box);
  $("#co-copy", box).addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(cpReportText(i)); toast("Report copied: paste it into an email or a text"); } catch (_) { toast("Copy was blocked", true); }
  });
  $("#co-csv1", box).addEventListener("click", () => cpDownload(`/api/corporate/inspections/${i.id}/csv`, `inspection-${i.day}.csv`));
  $("#co-del", box)?.addEventListener("click", async () => {
    if (!confirm("Delete this inspection for good?")) return;
    try { await cpSend("DELETE", `inspections/${i.id}`); toast("Deleted"); location.hash = cpHref("inspections"); } catch (ex) { cpFail(ex); }
  });
}

async function cpChecklist(box) {
  if (!cpCan("inspections", "full")) { location.replace(cpHref("inspections")); return; }
  const r = await cpGet("template");
  CP.tplE = structuredClone(r.template);
  const draw = () => {
    const t = CP.tplE, total = t.sections.reduce((a, s) => a + s.points.reduce((b, p) => b + Number(p.weight || 0), 0), 0);
    box.innerHTML = `<div class="crumbs"><a href="${cpHref("inspections")}">Inspections</a> › Checklist</div>
      <p class="muted">${t.sections.length} sections · ${t.sections.reduce((a, s) => a + s.points.length, 0)} points · total weight ${total}.
        Changes apply to new inspections; past reports keep the checklist they were scored on.
        ${r.updated_by ? `Last changed by ${esc(r.updated_by)} ${esc(when(r.updated_at))}.` : ""}</p>
      <div class="card grid"><label>Checklist name<input data-t="name" value="${esc(t.name)}"></label>
        <label>Overall score<select data-t="scoring">${cpOpts({ sections: "Average of the section scores", points: "All weights added together" }, t.scoring)}</select></label>
        <label>When a critical point fails<select data-t="critical_rule">${cpOpts({ flag: "Flag it, keep the score", zero: "Score the inspection 0%" }, t.critical_rule)}</select></label></div>
      ${t.sections.map((s, si) => `<div class="card co-edsec"><div class="actions"><input class="co-secname" data-s="${si}" data-f="name" value="${esc(s.name)}" aria-label="Section name">
          <label class="small">Comment box <select data-s="${si}" data-f="comment">${cpOpts({ "": "None", optional: "Optional", required: "Required" }, s.comment || "")}</select></label>
          <button class="btn small danger-ghost" type="button" data-delsec="${si}">Remove section</button></div>
        ${s.points.map((p, pi) => `<div class="co-edpt"><input data-s="${si}" data-p="${pi}" data-f="text" value="${esc(p.text)}" aria-label="Point">
          <label class="small">Weight <input type="number" step="0.5" min="0" max="20" data-s="${si}" data-p="${pi}" data-f="weight" value="${esc(p.weight)}"></label>
          <label class="check small"><input type="checkbox" data-s="${si}" data-p="${pi}" data-f="required" ${p.required ? "checked" : ""}> Required</label>
          <label class="check small"><input type="checkbox" data-s="${si}" data-p="${pi}" data-f="critical" ${p.critical ? "checked" : ""}> Critical</label>
          <button class="btn small ghost" type="button" data-delpt="${si}:${pi}" aria-label="Remove point">×</button></div>`).join("")}
        <button class="btn small ghost" type="button" data-addpt="${si}">${icon("plus")} Add point</button></div>`).join("")}
      <div class="actions"><button class="btn ghost" type="button" id="co-addsec">${icon("plus")} Add section</button>
        <button class="btn ghost" type="button" id="co-reset">Restore the starter checklist</button><span class="grow"></span>
        <button class="btn primary" type="button" id="co-savetpl">Save checklist</button></div>`;
  };
  draw();
  const t = () => CP.tplE;
  box.addEventListener("input", (e) => {
    const d = e.target.dataset, v = e.target.type === "checkbox" ? e.target.checked : e.target.value;
    if (d.t) t()[d.t] = v;
    else if (d.p !== undefined) t().sections[d.s].points[d.p][d.f] = d.f === "weight" ? Number(v) : v;
    else if (d.s !== undefined) t().sections[d.s][d.f] = v;
  });
  box.addEventListener("change", (e) => { const d = e.target.dataset; if (d.t) t()[d.t] = e.target.value; else if (d.s !== undefined && d.p === undefined) t().sections[d.s][d.f] = e.target.value; });
  box.addEventListener("click", async (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    const d = b.dataset;
    if (d.addpt !== undefined) { t().sections[d.addpt].points.push({ id: "p" + Date.now().toString(36), text: "New point", weight: 1, required: false, critical: false }); draw(); }
    else if (d.delpt) { const [s, p] = d.delpt.split(":"); t().sections[s].points.splice(p, 1); draw(); }
    else if (d.delsec !== undefined) { if (confirm("Remove this section and its points?")) { t().sections.splice(d.delsec, 1); draw(); } }
    else if (b.id === "co-addsec") { t().sections.push({ id: "s" + Date.now().toString(36), name: "New section", comment: "", points: [{ id: "p" + Date.now().toString(36), text: "New point", weight: 1, required: false, critical: false }] }); draw(); }
    else if (b.id === "co-reset") { if (confirm("Replace the checklist on this page with the starter checklist? Nothing is saved until you press Save.")) { CP.tplE = structuredClone(r.default); draw(); } }
    else if (b.id === "co-savetpl") {
      try { await cpSend("PUT", "template", { brand_id: CP.brand, template: t() }); toast("Checklist saved"); location.hash = cpHref("inspections"); } catch (ex) { cpFail(ex); }
    }
  });
}

/* ---------- Corporate inventory and brand orders (the Branding Orders catalog, stock and orders) ---------- */
async function cpInventory(box) {
  const r = await cpGet("inventory");
  const low = r.items.filter((x) => x.active && ["low", "out"].includes(x.state));
  const value = r.items.reduce((a, x) => a + (x.value || 0), 0);
  const groups = {};
  for (const it of r.items) (groups[it.category] ||= []).push(it);
  const tone = { in_stock: "co-good", low: "co-warn", out: "co-bad", made_to_order: "" };
  box.innerHTML = `<div class="actions co-acts"><p class="muted grow">Head office's stock of corporate-only items: gift cards, uniforms, packaging,
      equipment and print. Locations order them in Branding Orders; counted stock goes down when an order is ready or shipped.</p>
      ${r.manage ? `<a class="btn small primary" href="#branding-orders/c/${esc(CP.brand)}/stock">Count or change stock</a>
        <a class="btn small ghost" href="#branding-orders/c/${esc(CP.brand)}/catalog">Catalog and upload</a>` : ""}</div>
    <div class="co-kpis"><div class="card co-kpi"><b>${r.items.length}</b><span>Items</span></div>
      <div class="card co-kpi"><b>${low.length}</b><span>Low or out of stock</span></div>
      <div class="card co-kpi"><b>${money(value)}</b><span>Value of counted stock (at location price)</span></div></div>
    ${low.length ? `<div class="note warn"><b>Reorder:</b> ${low.map((x) => esc(x.name) + (x.total != null ? ` (${x.total} left)` : "")).join(" · ")}</div>` : ""}
    ${Object.entries(groups).map(([g, items]) => `<h2 class="co-sec">${esc(g)}</h2>${cpTable(["Item", "On hand", "Low at", "Price", "State"], items.map((x) => `<tr>
      <td><b>${esc(x.name)}</b>${x.active ? "" : ' <span class="badge">Hidden</span>'}<br><small class="muted">${esc(x.sell_by)}${x.code ? " · " + esc(x.code) : ""}</small></td>
      <td>${x.counted ? `<b>${x.total}</b>${x.options.length > 1 ? `<br><small>${x.options.map((o) => `${esc(o.option)}: <b>${o.count}</b>`).join(" · ")}</small>` : ""}` : '<span class="muted">Not counted</span>'}</td>
      <td>${x.counted ? esc(x.low_at) : ""}</td><td>${money(x.price)}</td>
      <td><span class="badge ${tone[x.state] || ""}">${esc(r.states[x.state] || x.state)}</span></td></tr>`))}`).join("")
      || '<div class="table-wrap"><div class="empty">No items yet. Corporate adds them in Branding Orders → Catalog.</div></div>'}`;
}

async function cpOrders(box, show = "open") {
  const r = await cpGet("orders", { show });
  const tabs = [["open", "Open"], ["approve", "To approve"], ["cancel", "Cancel requests"], ["all", "All"]];
  box.innerHTML = `<div class="actions co-acts"><div class="co-chips">${tabs.map(([k, l]) =>
      `<a class="btn small ${k === show ? "primary" : "ghost"}" href="${cpHref("orders", k)}">${l}</a>`).join("")}</div><span class="grow"></span>
      ${r.manage ? `<a class="btn small ghost" href="#branding-orders/c/${esc(CP.brand)}/orders">Open Branding Orders</a>` : ""}</div>
    <p class="muted small">Orders come from the locations' Branding Orders. ${r.manage ? "Open an order to approve it, set the delivery fee and move it through each step."
      : "You can see them here; approving them needs Full access on Brand orders."}</p>
    ${cpTable(["Order", "Location", "Items", "Method", "Total", "Status", ""], r.orders.map((o) => `<tr>
      <td><b>${esc(o.number)}</b><br><small class="muted">${esc(when(o.placed_at))}${o.placed_by ? " · " + esc(o.placed_by) : ""}</small></td>
      <td>${esc(o.location)}${o.needed_by ? `<br><small class="muted">Needed by ${esc(niceDate(o.needed_by))}</small>` : ""}</td>
      <td><small>${o.lines.map((l) => `${l.qty} × ${esc(l.name)}${l.option ? " (" + esc(l.option) + ")" : ""}`).join("<br>")}</small></td>
      <td>${o.method === "pickup" ? "Pickup" : "Delivery"}</td><td>${money(o.total)}${o.over_budget ? '<br><span class="badge co-warn">Over budget</span>' : ""}</td>
      <td><span class="badge ${o.status === "submitted" ? "co-warn" : ["delivered", "closed"].includes(o.status) ? "co-good" : ["rejected", "cancelled"].includes(o.status) ? "co-bad" : ""}">${esc(o.status_name)}</span>
        ${o.cancel_request ? '<br><span class="badge co-bad">Cancel requested</span>' : ""}</td>
      <td>${r.manage ? `<a class="btn small ghost" href="#branding-orders/c/${esc(CP.brand)}/order/${esc(o.id)}">Open</a>` : ""}</td></tr>`), "No orders here.")}`;
}

/* ---------- Marketing (the Marketing and Social Media module) ---------- */
async function cpMarketing(box) {
  const r = await cpGet("marketing");
  const mkLink = (page, id) => r.manage ? `#marketing/c/${encodeURIComponent(CP.brand)}/${page}/${encodeURIComponent(id)}` : "";
  const months = [];
  const start = new Date(r.from + "T12:00");
  for (let i = 0; i < 3; i++) {
    const m = new Date(start.getFullYear(), start.getMonth() + i, 1);
    const a = m.toLocaleDateString("en-CA"), b = new Date(m.getFullYear(), m.getMonth() + 1, 0).toLocaleDateString("en-CA");
    months.push({ name: m.toLocaleDateString(undefined, { month: "long", year: "numeric" }),
      promos: r.promotions.filter((p) => p.start <= b && p.end >= a), posts: r.posts.filter((p) => p.date >= a && p.date <= b) });
  }
  const open = r.requests.filter((x) => ["submitted", "review"].includes(x.status));
  const link = (href, html) => (href ? `<a href="${href}">${html}</a>` : html);
  box.innerHTML = `<div class="actions co-acts"><p class="muted grow">The next three months of promotions and posts, and the locations' special
      promotion requests (at least one month ahead; Corporate answers within 2 business days).</p>
      ${r.manage ? `<a class="btn small ghost" href="#marketing/c/${esc(CP.brand)}/calendar">Open Marketing</a>` : ""}</div>
    <div class="co-grid">${months.map((m) => `<div class="card"><h3>${esc(m.name)}</h3>
      <p class="small muted">Promotions</p>${m.promos.length ? `<ul class="co-list">${m.promos.map((p) =>
        `<li>${link(mkLink("promotion", p.id), `<b>${esc(p.name)}</b>`)}<small class="muted">${esc(niceDate(p.start))} – ${esc(niceDate(p.end))}<br>${esc(p.where)}</small></li>`).join("")}</ul>`
        : '<p class="small muted">None planned.</p>'}
      <p class="small muted">Social posts</p>${m.posts.length ? `<ul class="co-list">${m.posts.map((p) =>
        `<li>${link(mkLink("post", p.id), `${esc(niceDate(p.date))} · ${esc(p.platform)}<br><small class="muted">${esc(p.caption)}</small>`)}<span class="badge ${p.status === "review" ? "co-warn" : ""}">${esc(p.status_name)}</span></li>`).join("")}</ul>`
        : '<p class="small muted">No posts.</p>'}</div>`).join("")}</div>
    <h2 class="co-sec">Location requests${cpN(open.length)}</h2>
    ${cpTable(["Request", "Location", "Runs", "Print", "Answer by", "Status"], r.requests.map((x) => `<tr>
      <td>${link(mkLink("request", x.id), `<b>${esc(x.name)}</b>`)}<br><small class="muted">${esc(x.number)}</small></td><td>${esc(x.location)}</td>
      <td>${esc(niceDate(x.start))} – ${esc(niceDate(x.end))}</td><td><small>${x.prints.map(esc).join("<br>")}</small></td>
      <td>${x.answer_by ? `<span class="${x.late ? "co-badtext" : ""}">${esc(niceDate(x.answer_by))}</span>` : ""}</td>
      <td><span class="badge ${["submitted", "review"].includes(x.status) ? "co-warn" : x.status === "declined" ? "co-bad" : "co-good"}">${esc(x.status_name)}</span></td></tr>`),
      "No promotion requests from your locations.")}`;
}

/* ---------- New openings ---------- */
async function cpOpenings(box, sub = "") {
  if (sub === "new") return cpOpeningForm(box, null);
  const rows = await cpGet("openings");
  box.innerHTML = `<div class="actions co-acts"><p class="muted grow">Every new location gets the Between the Buns opening checklist
      (${CP.st.task_count} tasks in 18 sections) with a vendor contact on each task.</p>
      ${cpCan("openings", "edit") ? `<a class="btn small primary" href="${cpHref("openings", "new")}">${icon("plus")} Add new location</a>` : ""}</div>
    ${rows.length ? `<div class="co-grid">${rows.map((o) => {
      const n = cpDaysTo(o.target);
      return `<a class="card co-open" href="${cpHref("opening", o.id)}"><div class="actions"><h3>${esc(o.name)}</h3><span class="grow"></span>
        <span class="badge ${o.stage === "opened" ? "co-good" : ""}">${esc(CP.st.stages[o.stage] || o.stage)}</span></div>
        <p class="small muted">${esc([o.details.city, o.details.province].filter(Boolean).join(", "))}${o.details.franchisee ? " · " + esc(o.details.franchisee) : ""}</p>
        <div class="co-prog"><i style="width:${o.progress}%"></i></div>
        <p class="small">${o.progress}% done${o.target ? ` · Opening ${esc(niceDate(o.target))}` : ""}${n != null && o.stage !== "opened"
          ? (n >= 0 ? ` · <b>${n} days to go</b>` : ` · <b class="co-badtext">${-n} days past</b>`) : ""}
          ${o.overdue ? ` · <span class="badge co-bad">${o.overdue} overdue</span>` : ""} · ${o.contacts_saved} contacts</p></a>`;
    }).join("")}</div>` : '<div class="table-wrap"><div class="empty">No openings yet.</div></div>'}`;
}

const CP_DETAILS = [["city", "Town / city"], ["province", "Province"], ["address", "Address"], ["franchisee", "Franchisee"],
  ["franchisee_phone", "Franchisee phone", "tel"], ["franchisee_email", "Franchisee email", "email"], ["landlord", "Landlord / property manager"],
  ["landlord_phone", "Landlord phone", "tel"], ["landlord_email", "Landlord email", "email"]];
const CP_TARGETS = [["lease", "Lease signed", "date"], ["possession", "Possession / keys", "date"], ["equipment", "Equipment delivered", "date"],
  ["hiring", "Hiring complete", "date"], ["training", "Training starts", "date"], ["soft_opening", "Soft opening", "date"],
  ["budget", "Setup budget ($)", "number"], ["weekly_sales", "Weekly sales target, first 90 days ($)", "number"], ["staff", "Staff to hire", "number"]];

function cpOpeningForm(box, o) {
  const d = o?.details || {}, t = o?.targets || {}, ro = !cpCan("openings", "edit");
  box.innerHTML = `${o ? "" : `<div class="crumbs"><a href="${cpHref("openings")}">New openings</a> › Add a new location</div>`}
    <form class="card grid" id="co-of" novalidate>
      <label>Location name<input name="name" required maxlength="200" value="${esc(o?.name)}" placeholder="e.g. Hague"></label>
      <label>Stage<select name="stage">${cpOpts(CP.st.stages, o?.stage || "planning")}</select></label>
      <label>Target opening date<input type="date" name="target" value="${esc(o?.target)}"></label>
      ${CP_DETAILS.map(([k, l, ty]) => `<label>${esc(l)}<input name="d_${k}" type="${ty || "text"}" value="${esc(d[k])}"></label>`).join("")}
      <h3 class="span2">Targets to achieve</h3>
      ${CP_TARGETS.map(([k, l, ty]) => `<label>${esc(l)}<input name="t_${k}" type="${ty}" value="${esc(t[k])}"></label>`).join("")}
      <label class="span2">Notes<textarea name="d_notes" rows="3">${esc(d.notes)}</textarea></label>
      <p class="error span2" hidden></p>
      ${ro ? "" : `<div class="actions span2"><button class="btn primary" type="submit">${o ? "Save details" : "Create opening"}</button>
        ${o && cpCan("openings", "full") ? '<span class="grow"></span><button class="btn danger-ghost" type="button" id="co-odel">Delete opening</button>' : ""}</div>`}</form>`;
  const f = $("#co-of", box);
  if (ro) f.querySelectorAll("input,select,textarea").forEach((x) => { x.disabled = true; });
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const v = Object.fromEntries(new FormData(f));
    const body = { brand_id: CP.brand, name: v.name, stage: v.stage, target: v.target, details: {}, targets: {} };
    for (const [k, x] of Object.entries(v)) { if (k.startsWith("d_")) body.details[k.slice(2)] = x; if (k.startsWith("t_")) body.targets[k.slice(2)] = x; }
    if (o && o.target && v.target && v.target !== o.target) body.move_dates = confirm(`The opening date changed. Move the open pre-opening and opening-day tasks to match ${niceDate(v.target)}?`);
    try {
      const out = o ? await cpSend("PUT", `openings/${o.id}`, body) : await cpSend("POST", "openings", body);
      toast(o ? `Saved${out.moved ? ` · ${out.moved} task dates moved` : ""}` : `Opening created with ${out.total} checklist tasks`);
      location.hash = cpHref("opening", out.id, o ? "info" : "");
      if (o) route();
    } catch (ex) { const p = $(".error", f); p.textContent = ex.message; p.hidden = false; }
  });
  $("#co-odel", box)?.addEventListener("click", async () => {
    if (!confirm("Delete this opening and its checklist?")) return;
    try { await cpSend("DELETE", `openings/${o.id}`); location.hash = cpHref("openings"); } catch (ex) { cpFail(ex); }
  });
}

async function cpOpening(box, id, tab = "check") {
  const o = CP.op = await api(`/api/corporate/openings/${encodeURIComponent(id)}`);
  const n = cpDaysTo(o.target), edit = cpCan("openings", "edit");
  const tabs = [["check", "Checklist"], ["contacts", "Contacts"], ["info", "Location & targets"]];
  box.innerHTML = `<div class="crumbs"><a href="${cpHref("openings")}">New openings</a> › ${esc(o.name)}</div>
    <div class="card co-ohead"><div><h2>${esc(o.name)}</h2><p class="muted">${esc([o.details.city, o.details.province].filter(Boolean).join(", "))}
      ${o.target ? ` · Opening <b>${esc(niceDate(o.target))}</b>${n != null && o.stage !== "opened" ? ` (${n >= 0 ? n + " days to go" : -n + " days past"})` : ""}` : ""}</p></div>
      <div class="co-ometer"><b>${o.progress}%</b><div class="co-prog"><i style="width:${o.progress}%"></i></div>
      <small>${o.done} of ${o.total} done · <b class="co-badtext">${o.overdue}</b> overdue · ${o.contacts_saved} contacts</small></div></div>
    <div class="tabs">${tabs.map(([k, l]) => `<a href="${cpHref("opening", o.id, k)}" class="${k === tab ? "active" : ""}">${l}</a>`).join("")}</div>
    <div id="co-otab"></div>`;
  const inner = $("#co-otab", box);
  if (tab === "info") return cpOpeningForm(inner, o);
  if (tab === "contacts") return cpContacts(inner, o, edit);
  if (!o.tasks.length) {
    inner.innerHTML = `<div class="table-wrap"><div class="empty">This opening doesn't have its checklist yet.
      ${edit ? '<br><button class="btn primary" id="co-build">Create the opening checklist</button>' : ""}</div></div>`;
    $("#co-build", inner)?.addEventListener("click", async () => { try { await cpSend("POST", `openings/${o.id}/checklist`); route(); } catch (ex) { cpFail(ex); } });
    return;
  }
  cpChecklistTab(inner, o, edit);
}

function cpChecklistTab(box, o, edit) {
  CP.opF ||= "all";
  const q = (CP.opQ || "").toLowerCase(), f = CP.opF, now = today();
  const late = (t) => !t.done && t.due && t.due < now;
  const groups = [];
  for (const t of o.tasks) { let g = groups.find((x) => x[0] === t.section); if (!g) groups.push(g = [t.section, []]); g[1].push(t); }
  const taskRow = (t) => {
    const meta = [];
    if (t.company || t.contact) meta.push(esc([t.company, t.contact].filter(Boolean).join(" — ")));
    if (t.phone) meta.push(esc(t.phone));
    if (t.due && !t.done) meta.push(cpDue(t.due));
    if (t.done && t.done_by) meta.push("Done by " + esc(t.done_by) + (t.done_on ? " " + esc(niceDate(t.done_on)) : ""));
    if (t.notes) meta.push("Has comment");
    if (!meta.length && t.hint) meta.push(`<span class="badge">${esc(t.hint)}</span>`);
    const tel = String(t.phone || "").replace(/[^\d+]/g, "");
    return `<div class="co-task ${t.done ? "done" : ""}" id="tk-${esc(t.id)}">
      <div class="co-task-row"><input type="checkbox" data-done="${esc(t.id)}" ${t.done ? "checked" : ""} ${edit ? "" : "disabled"} aria-label="Done: ${esc(t.title)}">
        <button type="button" class="co-task-t" data-open="${esc(t.id)}" aria-expanded="${CP.opKey === t.id}"><span>${esc(t.title)}${t.custom ? ' <span class="badge">Added</span>' : ""}</span>
          ${meta.length ? `<small class="muted">${meta.join(" · ")}</small>` : ""}</button></div>
      ${CP.opKey === t.id ? `<form class="grid co-task-ed" data-task="${esc(t.id)}">
        <label>Company${t.hint ? ` (${esc(t.hint)})` : ""}<input name="company" value="${esc(t.company)}" placeholder="${esc(t.hint || "Company")}"></label>
        <label>Contact name<input name="contact" value="${esc(t.contact)}"></label>
        <label>Phone<input name="phone" type="tel" value="${esc(t.phone)}"></label>
        <label>Email<input name="email" type="email" value="${esc(t.email)}"></label>
        <label>Deadline<input name="due" type="date" value="${esc(t.due)}"></label>
        <label>Done by<input name="done_by" value="${esc(t.done_by)}" placeholder="Staff name"></label>
        <label class="span2">Comments<textarea name="notes" rows="2">${esc(t.notes)}</textarea></label>
        <div class="actions span2">${tel ? `<a class="btn small primary" href="tel:${esc(tel)}">Call ${esc(t.phone)}</a><a class="btn small ghost" href="sms:${esc(tel)}">Text</a>` : ""}
          <span class="grow"></span>${edit ? `<button class="btn small primary" type="submit">Save</button>` : ""}
          ${edit && t.custom ? `<button class="btn small danger-ghost" type="button" data-rm="${esc(t.id)}">Remove item</button>` : ""}</div></form>` : ""}</div>`;
  };
  box.innerHTML = `<div class="actions co-acts"><input type="search" id="co-opq" placeholder="Search tasks, names, phone…" value="${esc(CP.opQ || "")}" class="grow">
      ${[["all", "All"], ["todo", "To do"], ["late", "Overdue"]].map(([k, l]) => `<button class="btn small ${f === k ? "primary" : "ghost"}" data-f="${k}">${l}</button>`).join("")}</div>
    ${groups.map(([sec, list]) => {
      const vis = list.filter((t) => (f !== "todo" || !t.done) && (f !== "late" || late(t))
        && (!q || [t.title, t.hint, t.company, t.contact, t.phone, t.notes].join(" ").toLowerCase().includes(q)));
      if (!vis.length && (f !== "all" || q)) return "";
      const sd = list.filter((t) => t.done).length;
      const open = (CP.opOpen ||= {})[sec] ?? (!!q || f !== "all" || list.some((t) => t.id === CP.opKey));
      return `<details class="card co-osec" data-sec="${esc(sec)}" ${open ? "open" : ""}><summary><b>${esc(sec)}</b><span class="co-prog small-prog"><i style="width:${list.length ? (sd / list.length) * 100 : 0}%"></i></span>
        <small>${sd}/${list.length}</small></summary>${vis.map(taskRow).join("")}
        ${edit && f === "all" && !q ? `<form class="actions co-addtask" data-sec="${esc(sec)}"><input name="title" placeholder="Add an item to this section" class="grow">
          <button class="btn small ghost" type="submit">Add</button></form>` : ""}</details>`;
    }).join("") || '<p class="muted">Nothing matches.</p>'}`;
  const redraw = () => route();  // the progress at the top changes too
  $("#co-opq", box).addEventListener("input", (e) => { CP.opQ = e.target.value; clearTimeout(cpChecklistTab.t);
    cpChecklistTab.t = setTimeout(() => { cpChecklistTab(box, o, edit); const n = $("#co-opq", box); n.focus(); n.setSelectionRange(n.value.length, n.value.length); }, 300); });
  box.querySelectorAll("button[data-f]").forEach((b) => b.addEventListener("click", () => { CP.opF = b.dataset.f; cpChecklistTab(box, o, edit); }));
  box.querySelectorAll("details.co-osec").forEach((d) => d.addEventListener("toggle", () => { (CP.opOpen ||= {})[d.dataset.sec] = d.open; }));
  box.querySelectorAll("[data-open]").forEach((b) => b.addEventListener("click", () => { CP.opKey = CP.opKey === b.dataset.open ? null : b.dataset.open; cpChecklistTab(box, o, edit); }));
  box.querySelectorAll("[data-done]").forEach((c) => c.addEventListener("change", async () => {
    try { await cpSend("PUT", `openings/${o.id}/tasks/${c.dataset.done}`, { done: c.checked }); await redraw(); } catch (ex) { cpFail(ex); c.checked = !c.checked; }
  }));
  box.querySelectorAll("form[data-task]").forEach((fm) => fm.addEventListener("submit", async (e) => {
    e.preventDefault();
    try { await cpSend("PUT", `openings/${o.id}/tasks/${fm.dataset.task}`, Object.fromEntries(new FormData(fm))); toast("Saved"); CP.opKey = null; await redraw(); }
    catch (ex) { cpFail(ex); }
  }));
  box.querySelectorAll("[data-rm]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("Remove this item and anything saved on it?")) return;
    try { await cpSend("DELETE", `openings/${o.id}/tasks/${b.dataset.rm}`); CP.opKey = null; await redraw(); } catch (ex) { cpFail(ex); }
  }));
  box.querySelectorAll("form.co-addtask").forEach((fm) => fm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const title = fm.title.value.trim();
    if (!title) return;
    try { await cpSend("POST", `openings/${o.id}/tasks`, { section: fm.dataset.sec, title }); (CP.opOpen ||= {})[fm.dataset.sec] = true; await redraw(); } catch (ex) { cpFail(ex); }
  }));
}

function cpContacts(box, o, edit) {
  const fromTasks = o.tasks.filter((t) => t.company || t.contact || t.phone);
  const groups = {};
  for (const t of fromTasks) (groups[t.section.replace(/^\d+\.\s*/, "")] ||= []).push(t);
  const call = (p) => { const tel = String(p || "").replace(/[^\d+]/g, ""); return tel ? `<a class="btn small primary" href="tel:${esc(tel)}">Call ${esc(p)}</a> <a class="btn small ghost" href="sms:${esc(tel)}">Text</a>` : ""; };
  box.innerHTML = `<div class="actions co-acts"><p class="muted grow">Vendors saved on checklist tasks show here by themselves. Add anyone else below.</p>
      <button class="btn small ghost" id="co-ccopy">Copy contact list</button></div>
    ${Object.entries(groups).map(([g, ts]) => `<h2 class="co-sec">${esc(g)}</h2><div class="co-grid">${ts.map((t) => `<div class="card">
      <b>${esc(t.company || t.contact || "—")}</b><p class="small muted">${esc(t.title)}${t.company && t.contact ? " · " + esc(t.contact) : ""}</p>
      <div class="actions">${call(t.phone)}<a class="btn small ghost" href="${cpHref("opening", o.id, "check")}" data-goto="${esc(t.id)}">Open task</a></div>
      ${t.email ? `<p class="small">${esc(t.email)}</p>` : ""}</div>`).join("")}</div>`).join("")}
    <h2 class="co-sec">Other contacts</h2>
    <div id="co-others">${o.contacts.length ? cpTable(["What for", "Company", "Contact", "Phone", "Email", "Notes", ""], o.contacts.map((c, i) => `<tr>
      ${["what", "company", "contact", "phone", "email", "notes"].map((k) => `<td><input data-c="${i}" data-k="${k}" value="${esc(c[k])}" ${edit ? "" : "disabled"} aria-label="${k}"></td>`).join("")}
      <td>${edit ? `<button class="btn small ghost" data-cdel="${i}" aria-label="Remove">×</button>` : ""}</td></tr>`)) : '<p class="muted">None yet.</p>'}</div>
    ${edit ? `<div class="actions">${CP.st.quick_contacts.map((q) => `<button class="btn small ghost" data-cadd="${esc(q)}">+ ${esc(q)}</button>`).join("")}
      <button class="btn small ghost" data-cadd="">+ Other</button><span class="grow"></span><button class="btn small primary" id="co-csave">Save contacts</button></div>` : ""}`;
  const list = o.contacts.map((c) => ({ ...c }));
  box.querySelectorAll("input[data-c]").forEach((i) => i.addEventListener("input", () => { list[i.dataset.c][i.dataset.k] = i.value; }));
  const save = async () => { try { CP.op = await cpSend("PUT", `openings/${o.id}/contacts`, { contacts: list }); toast("Contacts saved"); cpContacts(box, CP.op, edit); } catch (ex) { cpFail(ex); } };
  box.querySelectorAll("[data-cadd]").forEach((b) => b.addEventListener("click", () => { list.push({ what: b.dataset.cadd, company: "", contact: "", phone: "", email: "", notes: "" }); save(); }));
  box.querySelectorAll("[data-cdel]").forEach((b) => b.addEventListener("click", () => { if (confirm("Remove this contact?")) { list.splice(Number(b.dataset.cdel), 1); save(); } }));
  $("#co-csave", box)?.addEventListener("click", save);
  box.querySelectorAll("[data-goto]").forEach((a) => a.addEventListener("click", () => { CP.opKey = a.dataset.goto; CP.opF = "all"; CP.opQ = ""; }));
  $("#co-ccopy", box).addEventListener("click", async () => {
    const lines = [...fromTasks.map((t) => `${t.title}: ${[t.company, t.contact, t.phone, t.email].filter(Boolean).join(", ")}`),
      ...o.contacts.map((c) => `${c.what || "Contact"}: ${[c.company, c.contact, c.phone, c.email].filter(Boolean).join(", ")}`)];
    try { await navigator.clipboard.writeText(`${o.name} — vendor contacts\n\n${lines.join("\n")}`); toast("Contact list copied"); } catch (_) { toast("Copy was blocked", true); }
  });
}

/* ---------- Agreements and manuals ---------- */
async function cpLibrary(box) {
  const [docs, locs] = await Promise.all([cpGet("docs"), cpGet("locations").catch(() => [])]);
  const q = (CP.libQ || "").toLowerCase(), cat = CP.libC || "";
  const shown = docs.filter((d) => (!cat || d.category === cat) && (!q || [d.title, d.notes, d.location, d.file?.name].join(" ").toLowerCase().includes(q)));
  const groups = {};
  for (const d of shown) (groups[d.category_name] ||= []).push(d);
  const full = cpCan("library", "full");
  box.innerHTML = `<div class="actions co-acts"><input type="search" id="co-libq" placeholder="Search documents" value="${esc(CP.libQ || "")}" class="grow">
      <select id="co-libc" aria-label="Category">${cpOpts(CP.st.doc_categories, cat, "All categories")}</select>
      ${full ? `<button class="btn small primary" id="co-up">${icon("upload")} Upload document</button>` : ""}</div>
    ${Object.entries(groups).map(([g, ds]) => `<h2 class="co-sec">${esc(g)}${cpN(ds.length)}</h2>${cpTable(["Document", "Location", "Renewal", ""], ds.map((d) => `<tr>
      <td><b>${esc(d.title)}</b><br><small class="muted">${d.version ? "v" + esc(d.version) + " · " : ""}${d.effective ? "Effective " + esc(niceDate(d.effective)) + " · " : ""}${esc(d.file?.name || "")}</small>
        ${d.notes ? `<br><small>${esc(d.notes)}</small>` : ""}</td><td>${esc(d.location)}</td>
      <td>${d.renewal ? (d.renewal_state === "expired" ? '<span class="badge co-bad">Expired</span>' : d.renewal_state === "soon" ? cpDue(d.renewal) : esc(niceDate(d.renewal))) : ""}</td>
      <td class="nowrap"><button class="btn small ghost" data-open="${esc(d.id)}">Open</button>${full ? ` <button class="btn small ghost" data-edit="${esc(d.id)}">Edit</button>` : ""}</td></tr>`))}`).join("")
      || `<div class="table-wrap"><div class="empty">${docs.length ? "Nothing matches." : "No documents yet. Upload franchise agreements, manuals, leases and brand standards."}</div></div>`}`;
  $("#co-libq", box).addEventListener("input", (e) => { CP.libQ = e.target.value; clearTimeout(cpLibrary.t);
    cpLibrary.t = setTimeout(async () => { await cpLibrary(box); const n = $("#co-libq", box); n.focus(); n.setSelectionRange(n.value.length, n.value.length); }, 350); });
  $("#co-libc", box).addEventListener("change", (e) => { CP.libC = e.target.value; cpLibrary(box); });
  box.querySelectorAll("[data-open]").forEach((b) => b.addEventListener("click", () => {
    const d = docs.find((x) => x.id === b.dataset.open);
    if (d?.file) cpDownload(d.file.url, d.file.name);
  }));
  $("#co-up", box)?.addEventListener("click", () => cpDocDialog(null, locs, () => cpLibrary(box)));
  box.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => cpDocDialog(docs.find((x) => x.id === b.dataset.edit), locs, () => cpLibrary(box))));
}

function cpDocDialog(doc, locs, done) {
  const d = modal(doc ? "Edit document" : "Upload a document", `<form class="grid" novalidate>
    <label class="span2">${doc ? `File: <b>${esc(doc.file?.name || "")}</b> · replace it (optional)` : "File"}<input type="file" name="file"></label>
    <label class="span2">Title<input name="title" maxlength="200" value="${esc(doc?.title)}" placeholder="e.g. Franchise Agreement — Melfort"></label>
    <label>Category<select name="category">${cpOpts(CP.st.doc_categories, doc?.category || "agreements")}</select></label>
    <label>Location<select name="location_id">${cpOpts(Object.fromEntries(locs.map((l) => [l.id, l.name])), doc?.location_id || "", "All locations")}</select></label>
    <label>Version<input name="version" maxlength="40" value="${esc(doc?.version)}"></label>
    <label>Effective / signed<input type="date" name="effective" value="${esc(doc?.effective)}"></label>
    <label>Expiry / renewal<input type="date" name="renewal" value="${esc(doc?.renewal)}"></label>
    <label class="span2">Notes (term, renewal options, key clauses)<textarea name="notes" rows="3">${esc(doc?.notes)}</textarea></label>
    <p class="muted small span2">Renewal reminders: franchise agreements 3 months ahead, leases 6 months, everything else 90 days.</p>
    <p class="error span2" hidden></p>
    <div class="actions span2">${doc ? '<button class="btn danger-ghost" type="button" data-del>Delete</button>' : ""}<span class="grow"></span>
      <button class="btn primary" type="submit">${doc ? "Save" : "Upload"}</button></div></form>`);
  const f = $("form", d), err = $(".error", d);
  f.file.addEventListener("change", () => { if (!f.title.value && f.file.files[0]) f.title.value = f.file.files[0].name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " "); });
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    err.hidden = true;
    try {
      const v = Object.fromEntries(new FormData(f));
      let file_id = "";
      if (f.file.files[0]) file_id = (await cpUpload(f.file.files[0], "doc")).id;
      else if (!doc) throw new Error("Choose a file");
      const body = { brand_id: CP.brand, title: v.title, category: v.category, location_id: v.location_id, version: v.version,
        effective: v.effective, renewal: v.renewal, notes: v.notes, file_id };
      if (doc) await cpSend("PUT", `docs/${doc.id}`, body); else await cpSend("POST", "docs", body);
      toast("Document saved"); d.close(); done();
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
  $("[data-del]", d)?.addEventListener("click", async () => {
    if (!confirm(`Delete "${doc.title}" and its file for good?`)) return;
    try { await cpSend("DELETE", `docs/${doc.id}`); d.close(); done(); } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
}

/* ---------- Locations ---------- */
async function cpLocations(box) {
  const rows = await cpGet("locations");
  box.innerHTML = `<p class="muted">${state.me.is_admin ? `Locations are added and changed on the <a href="#brand/${esc(CP.brand)}/locations">brand page</a>.`
      : "The locations you cover."}</p>
    ${cpTable(["Location", "Prov.", "Contact", "Status", "Latest score"], rows.map((l) => `<tr>
      <td><b>${esc(l.name)}</b><br><small class="muted">${esc([l.address, l.city].filter(Boolean).join(", "))}</small></td><td>${esc(l.province)}</td>
      <td><small>${esc([l.contact_name, l.phone, l.contact_email].filter(Boolean).join(" · "))}</small></td>
      <td>${esc(state.options?.statuses?.[l.status] || l.status)}</td><td>${l.score != null ? `${cpPct(l.score)} ${cpGrade(l.grade)}` : ""}</td></tr>`), "No locations.")}`;
}

/* ---------- Team and access (corporate editors) ---------- */
async function cpTeam(box) {
  if (!CP.b.editor) { location.replace(cpHref()); return; }
  const t = CP.team = await cpGet("team");
  const lvShort = { none: "—", view: "View", edit: "Edit", full: "Full" };
  const lvTone = { full: "co-good", edit: "co-warn", view: "", none: "" };
  box.innerHTML = `<div class="actions co-acts"><p class="muted grow">Brand admins are <b>corporate editors</b>: full access, and the only ones who change this page.
      Everyone else on the Corporate team gets only the parts and locations you set here. Those covering <b>every location</b> also work as
      Corporate in the matching Task Management module (Full on Inspections, Brand orders, Marketing or Agreements & manuals; Edit on
      Inspections makes them a Corporate inspector there).</p>
      <button class="btn small primary" id="co-tadd">${icon("plus")} Add team member</button></div>
    <p class="small muted">${Object.entries(CP.st.level_names).filter(([k]) => k !== "none").map(([k, v]) => `<b>${esc(lvShort[k])}</b>: ${esc(v)}`).join(" · ")}</p>
    ${cpTable(["Person", "Role", "Locations", ...CP.st.sections.map(([, l]) => l), ""], t.members.map((m) => `<tr class="${m.active ? "" : "muted"}">
      <td><b>${esc(m.name)}</b><br><small class="muted">${esc(m.email)}</small>${m.active ? "" : ' <span class="badge co-bad">Paused</span>'}</td>
      <td>${esc(m.title)}</td><td><small>${m.locs.length ? esc(m.location_names.join(", ")) : "All locations"}</small></td>
      ${CP.st.sections.map(([k]) => `<td><span class="badge ${lvTone[m.levels[k]]}">${lvShort[m.levels[k]]}</span></td>`).join("")}
      <td><button class="btn small ghost" data-edit="${esc(m.id)}">Edit</button></td></tr>`),
      "No team members yet. Add your directors, area managers and others.")}
    ${t.log.length ? `<details class="card"><summary><b>Access changes</b></summary><ul class="co-list">${t.log.map((l) =>
      `<li><span>${esc(l.change)}</span><small class="muted">${esc(l.by)} · ${esc(when(l.at))}</small></li>`).join("")}</ul></details>` : ""}`;
  $("#co-tadd", box).addEventListener("click", () => cpMemberDialog(null, () => cpTeam(box)));
  box.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => cpMemberDialog(t.members.find((m) => m.id === b.dataset.edit), () => cpTeam(box))));
}

function cpMemberDialog(m, done) {
  const st = CP.st, t = CP.team;
  const a = m ? { title: m.title, levels: { ...m.levels }, locs: [...m.locs], active: m.active }
    : { title: "Area manager", levels: { ...st.presets["Area manager"] }, locs: [], active: true };
  const d = modal(m ? `Access: ${m.name}` : "Add a team member", `<form class="grid" novalidate>
    ${m ? "" : `<label>Name<input name="name" maxlength="200" required></label><label>Email<input name="email" type="email" required></label>
      <label class="span2">Password <span class="opt">(at least 10 characters; give it to them in person)</span><input name="password" type="password" autocomplete="new-password" minlength="10"></label>`}
    <label>Role<select name="title">${cpOpts(Object.keys(st.presets), Object.keys(st.presets).includes(a.title) ? a.title : "Custom")}</select></label>
    <label>Status<select name="active">${cpOpts({ yes: "Active", no: "Paused — no access" }, a.active ? "yes" : "no")}</select></label>
    <p class="muted small span2">Picking a role fills in the access below. You can then change any part.</p>
    <div class="span2 co-lvls" id="co-lvls"></div>
    <fieldset class="span2"><legend>Locations</legend><label class="check"><input type="checkbox" id="co-all" ${a.locs.length ? "" : "checked"}> All locations (directors, head office)</label>
      <div class="co-locs" id="co-locs">${["SK", "AB", "MB", "BC", "ON"].map((pv) => {
        const ls = t.locations.filter((l) => l.province === pv);
        return ls.length ? `<div><b class="small">${esc(state.options?.provinces?.[pv] || pv)}</b>${ls.map((l) =>
          `<label class="check"><input type="checkbox" value="${esc(l.id)}" ${a.locs.includes(l.id) ? "checked" : ""}> ${esc(l.name)}</label>`).join("")}</div>` : "";
      }).join("")}${(() => { const ls = t.locations.filter((l) => !["SK", "AB", "MB", "BC", "ON"].includes(l.province));
        return ls.length ? `<div>${ls.map((l) => `<label class="check"><input type="checkbox" value="${esc(l.id)}" ${a.locs.includes(l.id) ? "checked" : ""}> ${esc(l.name)}</label>`).join("")}</div>` : ""; })()}</div>
      <p class="muted small">A person limited to some locations works in the Corporate Panel only, and sees only those locations there.</p></fieldset>
    <p class="error span2" hidden></p>
    <div class="actions span2"><span class="grow"></span><button class="btn primary" type="submit">${m ? "Save access" : "Add to the team"}</button></div></form>`, { wide: true });
  const f = $("form", d), err = $(".error", d);
  const drawLv = () => {
    $("#co-lvls", d).innerHTML = st.sections.map(([k, l]) => `<div class="co-lvl"><b>${esc(l)}</b><span class="co-seg">${st.levels.map((v) =>
      `<button type="button" data-k="${k}" data-v="${v}" class="${a.levels[k] === v ? "on yes" : ""}">${{ none: "None", view: "View", edit: "Edit", full: "Full" }[v]}</button>`).join("")}</span></div>`).join("");
  };
  const drawLocs = () => { $("#co-locs", d).classList.toggle("off", !a.locs.length && $("#co-all", d).checked); $("#co-locs", d).querySelectorAll("input").forEach((c) => { c.disabled = $("#co-all", d).checked; }); };
  drawLv(); drawLocs();
  $("#co-lvls", d).addEventListener("click", (e) => { const b = e.target.closest("button[data-k]"); if (!b) return; a.levels[b.dataset.k] = b.dataset.v; drawLv(); });
  f.title.addEventListener("change", () => { a.title = f.title.value; a.levels = { ...st.presets[a.title] }; if (a.title === "Director") { $("#co-all", d).checked = true; drawLocs(); } drawLv(); });
  $("#co-all", d).addEventListener("change", drawLocs);
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    err.hidden = true;
    const locs = $("#co-all", d).checked ? [] : [...$("#co-locs", d).querySelectorAll("input:checked")].map((c) => c.value);
    if (!$("#co-all", d).checked && !locs.length) { err.textContent = "Tick at least one location, or All locations"; err.hidden = false; return; }
    if (!Object.values(a.levels).some((v) => v !== "none")) { err.textContent = "Give them access to at least one part"; err.hidden = false; return; }
    const body = { title: f.title.value, levels: a.levels, locs, active: f.active.value === "yes" };
    try {
      if (m) await cpSend("PUT", `team/${m.id}`, body, { brand_id: CP.brand });
      else await cpSend("POST", "team", { ...body, brand_id: CP.brand, name: f.name.value, email: f.email.value, password: f.password.value });
      toast(m ? "Access saved" : "Added to the Corporate team"); d.close(); done();
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
}

/* ---------- The brand page's Corporate Panel tab (the main admin adds it to the brand's plan) ---------- */
async function renderCorporatePlan(box, b) {
  const can = state.me.is_master;
  const p = can ? await api(`/api/corporate/plan?brand_id=${encodeURIComponent(b.id)}`) : null;
  const st = await api("/api/corporate/status");
  const on = can ? p.taken : st.brands.some((x) => x.id === b.id);
  box.innerHTML = `<div class="card co-plan"><h3>${icon("corporate")} Corporate Panel</h3>
    <p>Head office's workspace for ${esc(b.name)}: scored corporate inspections with the brand's checklist, corporate inventory and brand orders,
      marketing approvals, new location openings with the ${st.task_count}-task opening checklist, the agreements and manuals library, and the
      Corporate team (area managers, directors...) with the access each one has.</p>
    <p><b>${on ? "Taken" : "Not taken"}</b>${on ? ` · <a href="#corporate/${esc(b.id)}">Open the Corporate Panel</a>` : ""}</p>
    ${can ? `<button class="btn ${on ? "danger-ghost" : "primary"}" id="co-plan">${on ? "Take it away" : "Add it to the brand's plan"}</button>`
      : '<p class="muted small">Only the main admin adds it to a brand\'s plan.</p>'}</div>`;
  $("#co-plan", box)?.addEventListener("click", async () => {
    if (on && !confirm("Take the Corporate Panel away from this brand? Nothing is deleted; it comes back when it is added again.")) return;
    try { await api("/api/corporate/plan", { method: "PUT", body: { brand_id: b.id, taken: !on } }); toast(on ? "Taken away" : "Added to the plan"); renderCorporatePlan(box, b); }
    catch (ex) { cpFail(ex); }
  });
}
