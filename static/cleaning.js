/* Cleaning Schedule (Phase 1 Task Management). Uses the helpers in app.js, ckForm and ckChecked
   from checklist.js, and the picture helpers of branding-orders.js (boImages, boOpenFile, boBlob,
   boWhen, boQ, boLocName, boKeepTabInView).
   Staff: My Cleaning Tasks (by due time), before and after photos, Done or Not done, problem
   reports and AI help. Managers: equipment and tasks, today's board, review, problems, the Repair
   List, low supplies, records and settings. Owners and Corporate: every location's dashboard;
   Corporate also keeps the franchise-wide task templates. */
"use strict";

const CL = { st: null, loc: null, home: null, box: null, rec: { start: "", end: "", status: "", user: "", eq: "" } };
const CL_ICON = { reminder: "⏰", overdue: "⏰", owner_overdue: "⏰", missed: "⌛", not_done: "✗", critical: "🚨",
  low_supply: "🧴", problem: "⚠️", food_risk: "🌡", ai_request: "🤖", ai_approved: "🤖", ai_denied: "🤖", ai_fixed: "✓",
  ai_not_fixed: "🛠", repair: "🛠", repair_late: "🛠", sent_back: "↩️", assigned: "📌" };
const CL_STATUS_IC = { not_started: "○", in_progress: "◐", done: "✓", not_done: "✗", overdue: "!", missed: "✕", sent_back: "↩" };

views.cleaning = viewCleaning;
viewCleaning.module = true;

const clFail = (ex) => toast(ex.message, true);
const clApi = (path, o = {}, opts) => api(`/api/cleaning/${path}${path.includes("?") ? "&" : "?"}${boQ({ location_id: CL.loc, ...o })}`, opts);
const clPost = (path, body, o = {}) => clApi(path, o, { method: "POST", body: { location_id: CL.loc, ...(body || {}) } });
const clPut = (path, body, o = {}) => clApi(path, o, { method: "PUT", body: { location_id: CL.loc, ...(body || {}) } });
const clHref = (...p) => "#cleaning/" + [CL.loc].concat(p).filter((x) => x !== undefined && x !== "").map(encodeURIComponent).join("/");
const clN = (v) => (v ? ` <span class="count">${v}</span>` : "");
const clLines = (t) => esc(t || "").replace(/\n/g, "<br>");
const clSel = (name, map, val, blank) => `<select name="${name}">${blank !== undefined ? `<option value="">${esc(blank)}</option>` : ""}${Object.entries(map).map(([k, v]) =>
  `<option value="${esc(k)}" ${String(k) === String(val ?? "") ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>`;
const clStatus = (s, name) => `<span class="badge cl-st cl-st-${esc(s)}">${CL_STATUS_IC[s] || ""} ${esc(name || CL.home?.meta?.statuses?.[s] || s)}</span>`;
const clDay = (iso) => {
  if (!iso) return "";
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
};
const clTel = (p) => (p ? `<a class="btn small" href="tel:${esc(p.replace(/[^\d+]/g, ""))}">📞 ${esc(p)}</a>` : "");

async function clDownload(path, o = {}) {
  try {
    const res = await clApi(path, o);
    const name = (res.headers.get("content-disposition") || "").match(/filename="([^"]+)"/)?.[1] || "cleaning";
    const href = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href, download: name });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(href), 60000);
  } catch (ex) { clFail(ex); }
}

/** A photo (made smaller on the phone first) or a short video. The server stamps the time. */
async function clUpload(file, kind, scope) {
  let blob = file;
  if (/^image\//.test(file.type)) {
    try { blob = boBlob(await shrinkImage(file, 1600, "image/jpeg", 2_000_000)); } catch (_) { /* as it is */ }
  }
  if (blob.size > 4_000_000) throw new Error(/^video\//.test(file.type) ? "The video is larger than 4 MB: take a shorter one (10 to 20 seconds)" : "The photo is larger than 4 MB");
  const res = await fetch(`/api/cleaning/files?${boQ({ ...(scope || { location_id: CL.loc }), kind, device_at: String(Date.now()) })}`, {
    method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": blob.type || "application/octet-stream" }, body: blob,
  }).catch(() => { throw new Error("Photos need the internet"); });
  const j = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(j.detail || "The file could not be sent");
  return j;
}
const clPick = (kind, label, video = false) => `<label class="btn small ghost cl-cam">${label}<input type="file" data-kind="${kind}"
  accept="${video ? "image/*,video/*" : "image/*"}" ${video ? "" : 'capture="environment"'} hidden></label>`;

async function clMedia(root) {
  await boImages(root);
  for (const v of root.querySelectorAll("video[data-cl-src]")) {
    try { v.src = URL.createObjectURL(await (await api(v.dataset.clSrc)).blob()); } catch (_) { /* leave it empty */ }
  }
}

/* ---------- The page ---------- */
async function viewCleaning(box, loc = "", page = "", id = "") {
  CL.box = box;
  const st = CL.st = await api("/api/cleaning/status");
  if (!st.locations.length) {
    box.innerHTML = `<div class="crumbs"><a href="#task-management">Task Management</a> › Cleaning Schedule</div>
      <div class="page-head"><h1>Cleaning Schedule</h1></div><div class="table-wrap"><div class="empty">The Cleaning Schedule is not
      turned on at any ${st.corporate ? "" : "of your "}locations. ${st.corporate ? "Turn it on in Task Management." : "Ask an admin to turn it on."}</div></div>`;
    return;
  }
  if (loc && st.locations.some((l) => l.id === loc)) CL.loc = loc;
  else if (!st.locations.some((l) => l.id === CL.loc)) CL.loc = st.locations[0].id;
  CL.home = await clApi("home");
  const h = CL.home;
  const pages = { "": clHome, home: clHome, job: clJob, task: clFromChecklist, report: clReport, problems: clProblems,
    problem: clProblem, alerts: clAlerts, today: clHome };
  const tabs = [["home", "Today"]];
  if (h.manages) {
    Object.assign(pages, { setup: clSetup, records: clRecords, repairs: clRepairs, supplies: clSupplies, settings: clSettings });
    tabs.push(["setup", "Equipment and tasks"], ["records", "Records"]);
  }
  tabs.push(["problems", "Problems" + clN(h.problems)]);
  if (h.manages) tabs.push(["repairs", "Repair List" + clN(h.repairs)], ["supplies", "Supplies" + clN(h.supplies)]);
  if (h.oversees) { pages.overview = clOverview; tabs.push(["overview", "All locations"]); }
  if (st.corporate) { pages.templates = clTemplates; tabs.push(["templates", "Corporate templates"]); }
  if (h.manages) tabs.push(["settings", "Settings"]);
  tabs.push(["alerts", "Alerts" + clN(h.unread)]);
  const key = page in pages ? page : "";
  const active = { "": "home", today: "home", job: "home", task: "home", report: "problems", problem: "problems" }[key] ?? key;
  const picker = st.locations.length > 1 ? `<select id="cl-pick" aria-label="Location">${st.locations.map((l) =>
    `<option value="${esc(l.id)}" ${l.id === CL.loc ? "selected" : ""}>${esc(boLocName(l))}</option>`).join("")}</select>` : `<span class="muted">${esc(boLocName(h.location))}</span>`;
  box.innerHTML = `<div class="crumbs"><a href="#task-management">Task Management</a> › Cleaning Schedule</div>
    <div class="page-head"><h1>Cleaning Schedule</h1>${picker}<span class="badge role-${esc(h.role)}">${esc(h.role_name)}</span></div>
    <div class="tabs" role="tablist">${tabs.map(([k, v]) => `<a role="tab" href="${clHref(k)}" class="${k === active ? "active" : ""}">${v}</a>`).join("")}</div>
    <div id="cl-body"></div>`;
  boKeepTabInView(box);
  $("#cl-pick", box)?.addEventListener("change", (e) => { location.hash = "#cleaning/" + e.target.value; });
  await pages[key]($("#cl-body", box), id);
}
const clReload = () => route();

/* ---------- Today ---------- */
function clRows(rows, showWho = true) {
  if (!rows.length) return `<div class="table-wrap"><div class="empty">Nothing here.</div></div>`;
  return `<div class="card"><table class="mk-list cl-list"><tbody>${rows.map((j) => `<tr data-job="${esc(j.id)}" class="cl-row cl-r-${esc(j.status)}">
    <td class="cl-due mk-nowrap"><b>${esc(j.due)}</b>${j.due_from === "checklist" ? '<div class="small muted">checklist</div>' : ""}</td>
    <td><b>${esc(j.name)}</b>${j.critical ? ' <span class="badge cl-crit">🚩 Critical</span>' : ""}
      <div class="small muted">${esc(j.equipment || "")}${j.equipment && showWho ? " · " : ""}${showWho ? esc(j.user_name) : ""}${j.done_by_name ? ` · done by ${esc(j.done_by_name)} at ${esc(j.done_at)}` : ""}</div></td>
    <td class="mk-nowrap">${clStatus(j.status, j.status_name)}${j.review === "approved" ? '<div class="small muted">Approved</div>' : ""}</td></tr>`).join("")}</tbody></table></div>`;
}
function clOpenRows(root) {
  root.querySelectorAll("[data-job]").forEach((r) => r.addEventListener("click", () => { location.hash = clHref("job", r.dataset.job); }));
}

async function clHome(body) {
  const h = CL.home;
  let html = `<div class="actions cl-top"><span class="small muted">${esc(clDay(h.day))} · ${esc(h.now)}</span><span class="grow"></span>
    <a class="btn" href="${clHref("report")}">⚠️ Report a problem</a></div>
    <h2>My cleaning tasks</h2>${h.mine.length ? clRows(h.mine, false) : `<div class="table-wrap"><div class="empty">No cleaning tasks for you today.</div></div>`}`;
  if (h.board) {
    const b = h.board;
    const tiles = [["not_started", "Not started"], ["in_progress", "In progress"], ["done", "Done"], ["overdue", "Overdue"], ["missed", "Missed"], ["not_done", "Not done"]];
    html += `<h2>Today at ${esc(h.location.name)}</h2>
      <div class="stats">${tiles.map(([k, w]) => `<div class="stat static cl-stat-${k}"><b>${b[k] || 0}</b><span>${CL_STATUS_IC[k]} ${w}</span></div>`).join("")}</div>
      ${h.review || h.ai_waiting ? `<div class="note small">${h.review ? `${h.review} done task${h.review === 1 ? "" : "s"} waiting for your review. ` : ""}${h.ai_waiting
        ? `<a href="${clHref("problems")}">${h.ai_waiting} problem${h.ai_waiting === 1 ? "" : "s"} waiting for your OK to use AI help.</a>` : ""}</div>` : ""}
      <p class="small muted">Not done, missed and overdue tasks are at the top.</p>${clRows(h.today)}`;
  }
  body.innerHTML = html;
  clOpenRows(body);
}

async function clFromChecklist(body, taskId) {
  try {
    const j = await clApi(`jobs/today/${encodeURIComponent(taskId)}`);
    location.replace(clHref("job", j.id));
  } catch (ex) { body.innerHTML = `<p class="error">${esc(ex.message)}</p>`; }
}

/* ---------- One cleaning task ---------- */
function clPhotoCol(list, title, rule, edit, kind) {
  const need = rule === "required" ? '<span class="badge cl-need">Required</span>' : rule === "optional" ? '<span class="small muted">optional</span>' : "";
  if (rule === "none" && !list.length) return "";
  return `<div class="cl-photocol"><div class="cl-ph-h"><b>${title}</b> ${need}</div>
    <div class="cl-photos">${list.map((p) => `<img class="cl-thumb" alt="${title} photo" data-bo-src="${esc(p.url)}" data-open="${esc(p.url)}">`).join("") || '<div class="cl-nophoto small muted">No photo yet</div>'}</div>
    ${edit ? clPick(kind, `📷 Take ${title.toLowerCase()} photo`) : ""}</div>`;
}

async function clJob(body, id) {
  const j = await clApi(`jobs/${encodeURIComponent(id)}`);
  const can = j.can, r = j.rules || {};
  const v = j.video;
  body.innerHTML = `<div class="crumbs small"><a href="${clHref()}">Today</a> › ${esc(j.name)}</div>
    <div class="card cl-job">
      <div class="cl-job-h"><h2>${esc(j.name)}</h2>${clStatus(j.status, j.status_name)}</div>
      <p class="small muted">${j.equipment ? esc(j.equipment) + " · " : ""}${esc(clDay(j.day))} · due by <b>${esc(j.due)}</b>${j.due_from === "checklist" ? " (the checklist's time)" : ""} · ${esc(j.user_name)}${j.reassigned_by_name ? ` (moved for today by ${esc(j.reassigned_by_name)})` : ""}</p>
      ${r.critical ? '<p class="note warn small">🚩 Critical: the manager is told right away if it is not done.</p>' : ""}
      ${j.instructions || j.product ? `<div class="cl-how">${j.product ? `<p><b>Product:</b> ${esc(j.product)}</p>` : ""}${j.instructions ? `<p>${clLines(j.instructions)}</p>` : ""}</div>` : ""}
      ${j.example_photo || v ? `<div class="cl-help">${j.example_photo ? `<figure><img class="cl-ex" alt="What clean looks like" data-bo-src="${esc(j.example_photo)}" data-open="${esc(j.example_photo)}"><figcaption class="small muted">What clean looks like</figcaption></figure>` : ""}
        ${v ? `<div class="cl-video"><b>How-to video</b>${v.corporate ? ' <span class="small muted">(from Corporate)</span>' : ""}${v.file ? `<video controls playsinline preload="metadata" data-cl-src="${esc(v.file)}"></video>` : `<p><a href="${esc(v.url)}" target="_blank" rel="noopener">▶ Watch the video</a></p>`}</div>` : ""}</div>` : ""}
      <div class="cl-ba">${clPhotoCol(j.before, "Before", r.before_photo, can.do, "before")}${clPhotoCol(j.after, "After", r.after_photo, can.do, "after")}</div>
      ${can.do ? `<label class="cl-lab">Comment <span class="opt">(needed if Not done)</span><textarea id="cl-comment" rows="2" maxlength="2000">${esc(j.comment || "")}</textarea></label>
        <details class="cl-low"><summary>🧴 Low on supplies?</summary><label class="cl-lab">Which product<input id="cl-low" maxlength="200" placeholder="e.g. Degreaser"></label>
          <p class="small muted">The manager is told, and it is kept for the order sheet.</p></details>
        <div class="actions cl-act"><button class="btn primary" id="cl-done">✓ Done</button><button class="btn danger-ghost" id="cl-not">✗ Not done</button>
          <span class="grow"></span><button class="btn ghost small" id="cl-prob">⚠️ Report a problem</button></div>
        <p class="small muted">The time is taken from the system when you press Done; it cannot be typed in.</p>`
    : j.status === "done" || j.status === "not_done" ? `<div class="cl-res"><b>${j.status === "done" ? "✓ Done" : "✗ Not done"}</b> by ${esc(j.done_by_name)} at ${esc(j.done_at)}${j.comment ? `<div>💬 ${clLines(j.comment)}</div>` : ""}${j.low_supply ? `<div class="small">🧴 Low supplies: ${esc(j.low_supply)}</div>` : ""}</div>` : ""}
      ${j.review === "sent_back" && j.review_note ? `<p class="note warn small">↩️ Sent back by ${esc(j.reviewed_by_name)}: ${esc(j.review_note)}</p>` : ""}
      ${j.review === "approved" ? `<p class="small good-text">✓ Approved by ${esc(j.reviewed_by_name)} at ${esc(j.reviewed_at)}</p>` : ""}
      ${j.history.length ? `<details class="cl-hist"><summary>History (${j.history.length})</summary>${j.history.map((x) => `<div class="small">${esc(boWhen(x.at))} · ${esc(x.by)}: ${esc(x.what)}</div>`).join("")}</details>` : ""}
      ${can.review || can.correct || can.reassign ? `<div class="actions">${can.review ? '<button class="btn primary small" id="cl-ok">Approve</button><button class="btn ghost small" id="cl-back">Send back…</button>' : ""}
        ${can.correct ? '<button class="btn ghost small" id="cl-fix">Correct…</button>' : ""}${can.reassign ? '<button class="btn ghost small" id="cl-move">Give to someone else today…</button>' : ""}</div>` : ""}
    </div>`;
  await clMedia(body);
  body.querySelectorAll("[data-open]").forEach((i) => i.addEventListener("click", () => boOpenFile(i.dataset.open, "photo.jpg")));
  const before = j.before.map((p) => p.id), after = j.after.map((p) => p.id);
  body.querySelectorAll("input[type=file][data-kind]").forEach((inp) => inp.addEventListener("change", async () => {
    const f = inp.files[0];
    if (!f) return;
    try {
      toast("Sending the photo…");
      const up = await clUpload(f, inp.dataset.kind);
      (inp.dataset.kind === "before" ? before : after).push(up.id);
      await clPut(`jobs/${j.id}/photos`, { before, after });
      clJob(body, id);
    } catch (ex) { clFail(ex); }
  }));
  const finish = async (result) => {
    try {
      await clPost(`jobs/${j.id}/done`, { result, before, after, comment: $("#cl-comment", body).value.trim(),
        low_supply: $("#cl-low", body).value.trim(), device_at: String(Date.now()) });
      toast(result === "done" ? "Done ✓" : "Saved as not done. The manager is told.");
      clReload();
    } catch (ex) { clFail(ex); }
  };
  $("#cl-done", body)?.addEventListener("click", () => finish("done"));
  $("#cl-not", body)?.addEventListener("click", () => finish("not_done"));
  $("#cl-prob", body)?.addEventListener("click", () => { CL.jobForProblem = j; location.hash = clHref("report"); });
  $("#cl-ok", body)?.addEventListener("click", async () => {
    try { await clPost(`jobs/${j.id}/review`, { action: "approve" }); toast("Approved"); clJob(body, id); } catch (ex) { clFail(ex); }
  });
  $("#cl-back", body)?.addEventListener("click", () => ckForm("Send it back", `<label class="span2">Why<textarea name="note" rows="3" maxlength="1000" required></textarea></label>
    <p class="span2 small muted">${esc(j.done_by_name || j.user_name)} is told and does it again today.</p>`, "Send back", async (f) => {
    await clPost(`jobs/${j.id}/review`, { action: "send_back", note: f.note.value.trim() });
    clJob(body, id);
  }));
  $("#cl-fix", body)?.addEventListener("click", () => ckForm("Correct this task", `<label>Result${clSel("result", { done: "Done", not_done: "Not done" }, j.status === "not_done" ? "not_done" : "done")}</label><span></span>
    <label class="span2">Comment<textarea name="comment" rows="2" maxlength="2000">${esc(j.comment || "")}</textarea></label>
    <label class="span2">Reason for the correction<textarea name="reason" rows="2" maxlength="1000" required></textarea></label>
    <p class="span2 small muted">The old answer and your reason are kept.</p>`, "Save the correction", async (f) => {
    await clPost(`jobs/${j.id}/correct`, { result: f.result.value, comment: f.comment.value.trim(), reason: f.reason.value.trim() });
    clJob(body, id);
  }));
  $("#cl-move", body)?.addEventListener("click", async () => {
    const t = await clApi("tasks");
    ckForm("Give it to someone else today", `<label class="span2">Person<select name="who">${t.people.map((p) =>
      `<option value="${esc(p.id)}" ${p.id === j.user_id ? "selected" : ""}>${esc(p.name)} (${esc(p.role)})</option>`).join("")}</select></label>
      <p class="span2 small muted">For today only. The task keeps its usual person.</p>`, "Give it to them", async (f) => {
      await clPost(`jobs/${j.id}/reassign`, { user_id: f.who.value });
      clJob(body, id);
    });
  });
}

/* ---------- Problems and AI help ---------- */
async function clReport(body) {
  const eqs = await clApi("equipment");
  const job = CL.jobForProblem;
  CL.jobForProblem = null;
  const m = CL.home.meta;
  const files = [];
  body.innerHTML = `<div class="card"><h2>Report a problem</h2>
    <form class="grid" id="cl-rep" novalidate>
      <label class="span2">Equipment or area<select name="eq"><option value="">Not on the list</option>${eqs.map((e) =>
        `<option value="${esc(e.id)}" data-kind="${esc(e.kind)}" ${job?.equipment_id === e.id ? "selected" : ""}>${esc(e.name)}</option>`).join("")}</select></label>
      <label class="check span2 cl-cold" hidden><input type="checkbox" name="cold"> 🌡 It is not cooling (a food safety risk)</label>
      <label class="span2">What is wrong<textarea name="desc" rows="3" maxlength="3000" required placeholder="What you see, hear or smell"></textarea></label>
      <label>How urgent${clSel("urgency", m.urgency, "normal")}</label><span></span>
      <div class="span2"><div class="cl-photos" id="cl-rep-ph"></div>${clPick("problem", "📷 Add a photo or short video", true)}</div>
      <div class="note warn small span2">⚠️ Gas smell, smoke, a burning smell, sparks or water near electrics: stop, do not touch it, leave if needed and follow the emergency procedure.</div>
      <p class="error span2" hidden></p>
      <div class="actions span2"><span class="grow"></span><button class="btn primary" type="submit">Send to the manager</button></div></form></div>`;
  const form = $("#cl-rep", body), err = $(".error", form);
  const cold = () => { $(".cl-cold", form).hidden = !m.cold.includes(form.eq.selectedOptions[0]?.dataset.kind); };
  form.eq.addEventListener("change", cold);
  cold();
  $("input[type=file]", form).addEventListener("change", async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    try {
      const up = await clUpload(f, "problem");
      files.push(up.id);
      $("#cl-rep-ph", body).insertAdjacentHTML("beforeend", /^video/.test(up.content_type) ? '<span class="badge">🎬 Video added</span>' : `<img class="cl-thumb" alt="Photo" data-bo-src="${esc(up.url)}">`);
      boImages(body);
    } catch (ex) { clFail(ex); }
    e.target.value = "";
  });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    err.hidden = true;
    try {
      const p = await clPost("problems", { equipment_id: form.eq.value || null, job_id: job?.id || null, description: form.desc.value.trim(),
        urgency: form.urgency.value, not_cooling: !$(".cl-cold", form).hidden && form.cold.checked, files });
      toast("Sent. The manager is told.");
      location.hash = clHref("problem", p.id);
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
}

async function clProblems(body) {
  const show = CL.probShow || "open";
  const rows = await clApi("problems", { status: show });
  body.innerHTML = `<div class="actions">${clSel("pshow", { open: "Open", repair: "On the Repair List", fixed: "Fixed", closed: "Closed", all: "All" }, show)}
    <span class="grow"></span><a class="btn primary" href="${clHref("report")}">⚠️ Report a problem</a></div>
    ${rows.length ? `<div class="card"><table class="mk-list"><tbody>${rows.map((p) => `<tr data-p="${esc(p.id)}"><td><b>${esc(p.equipment || "Problem")}</b>${p.food_risk ? ' <span class="badge cl-crit">🌡 Food safety risk</span>' : ""}
      <div class="small">${esc(p.description.slice(0, 140))}</div><div class="small muted">${esc(clDay(p.day))} ${esc(p.created)} · ${esc(p.created_by_name)} · ${esc(p.urgency_name)}${p.ai_state === "requested" ? " · 🤖 waiting for AI approval" : ""}</div></td>
      <td class="mk-nowrap"><span class="badge cl-p-${esc(p.status)}">${esc(p.status_name)}</span></td></tr>`).join("")}</tbody></table></div>`
    : `<div class="table-wrap"><div class="empty">No problems here.</div></div>`}`;
  $("[name=pshow]", body).addEventListener("change", (e) => { CL.probShow = e.target.value; clProblems(body); });
  body.querySelectorAll("[data-p]").forEach((r) => r.addEventListener("click", () => { location.hash = clHref("problem", r.dataset.p); }));
}

function clCompany(c) {
  const one = (x) => `<div class="cl-co"><b>${esc(x.company)}</b>${x.contact_name ? ` · ${esc(x.contact_name)}` : ""} <span class="small muted">(${esc(x.from)})</span>
    <div class="actions">${clTel(x.phone)}${x.after_hours_phone ? clTel(x.after_hours_phone) + '<span class="small muted">after hours</span>' : ""}${x.email ? `<a class="btn small ghost" href="mailto:${esc(x.email)}">✉ ${esc(x.email)}</a>` : ""}</div>
    ${x.account_number ? `<div class="small muted">Account ${esc(x.account_number)}</div>` : ""}</div>`;
  return `<div class="cl-company"><b>Who to call: ${esc(c.problem_type)}</b>${c.companies.length ? c.companies.map(one).join("")
    : '<p class="small muted">No recommended company for this kind of problem yet. The owner can add one in the Login Vault (Service contacts).</p>'}
    ${c.backup.length ? `<details><summary class="small">Backup: Emergency Contacts</summary>${c.backup.map(one).join("")}</details>` : ""}</div>`;
}

async function clProblem(body, id) {
  const p = await clApi(`problems/${encodeURIComponent(id)}`);
  const can = p.can;
  const last = p.ai_log.filter((e) => e.who === "ai").slice(-1)[0];
  let aiBox = "";
  if (p.ai === "start" && can.use_ai) aiBox = `<button class="btn primary" id="cl-ai-start">🤖 Try to fix it with AI</button><p class="small muted">Simple, safe steps one at a time. Stop if anything feels unsafe.</p>`;
  else if (p.ai === "request" && can.use_ai) aiBox = `<button class="btn" id="cl-ai-ask">🤖 Ask the manager to use AI help</button>`;
  else if (p.ai === "wait") aiBox = `<p class="small">🤖 Waiting for the manager's OK to use AI help.</p>${can.approve_ai ? '<div class="actions"><button class="btn primary small" id="cl-ai-yes">Allow AI help</button><button class="btn ghost small" id="cl-ai-no">Not now</button></div>' : ""}`;
  else if (p.ai === "active" && can.use_ai && last) aiBox = `<div class="cl-step"><b>Step:</b> ${clLines(last.text)}</div>
    <label class="cl-lab">Anything to add <span class="opt">(optional)</span><input id="cl-ai-note" maxlength="1000"></label>
    <div class="actions"><button class="btn primary" data-ans="worked">✓ It worked</button><button class="btn" data-ans="not_worked">✗ Did not work</button>
      <button class="btn ghost" data-ans="cant">I can't do this step</button><button class="btn danger-ghost" data-ans="stop">Stop: send to the Repair List</button></div>`;
  else if (p.ai === "off" && p.status === "open") aiBox = `<p class="small muted">AI help is ${CL.home.ai.ready ? "off at this location" : "not set up"}. Call the company below and send it to the Repair List.</p>`;
  const log = p.ai_log.length ? `<details class="cl-ailog" ${p.ai_state === "done" ? "open" : ""}><summary>AI help conversation (${p.ai_log.length})</summary>${p.ai_log.map((e) =>
    `<div class="cl-msg cl-msg-${esc(e.who)}"><span class="small muted">${e.who === "ai" ? "🤖 AI" : esc(e.by || e.who)} · ${esc(boWhen(e.at))}</span><div>${clLines(e.text)}</div></div>`).join("")}</details>` : "";
  body.innerHTML = `<div class="crumbs small"><a href="${clHref("problems")}">Problems</a> › ${esc(p.equipment || "Problem")}</div>
    <div class="card"><div class="cl-job-h"><h2>${esc(p.equipment || "Problem")}</h2><span class="badge cl-p-${esc(p.status)}">${esc(p.status_name)}</span></div>
      <p class="small muted">${esc(clDay(p.day))} ${esc(p.created)} · ${esc(p.created_by_name)} · ${esc(p.urgency_name)}</p>
      ${p.food_risk ? `<div class="note warn">🌡 <b>${esc(p.food_risk_text)}</b></div>` : ""}
      <p>${clLines(p.description)}</p>
      ${p.files.length ? `<div class="cl-photos">${p.files.map((f) => `<img class="cl-thumb" alt="Photo" data-bo-src="${esc(f.url)}" data-open="${esc(f.url)}">`).join("")}</div>` : ""}
      ${p.ai_result ? `<p><b>AI help result:</b> ${p.ai_result === "fixed" ? "✓ Fixed" : "✗ Not fixed"}</p>` : ""}
      ${p.closed_note ? `<p class="small">Closed: ${esc(p.closed_note)}</p>` : ""}
      ${aiBox ? `<div class="cl-ai">${aiBox}</div>` : ""}${log}
      ${p.status !== "fixed" && p.status !== "closed" ? clCompany(p.company) : ""}
      <div class="actions">${can.repair ? '<button class="btn" id="cl-torep">🛠 Send to the Repair List</button>' : ""}${p.repair_id && can.manage ? `<a class="btn ghost" href="${clHref("repairs")}">Open the Repair List</a>` : ""}
        ${can.close ? '<span class="grow"></span><button class="btn ghost small" id="cl-close">Close…</button>' : ""}</div></div>`;
  await clMedia(body);
  body.querySelectorAll("[data-open]").forEach((i) => i.addEventListener("click", () => boOpenFile(i.dataset.open, "photo.jpg")));
  const ai = async (b, btn) => {
    if (btn) { btn.disabled = true; btn.textContent = "One moment…"; }
    try { await clPost(`problems/${p.id}/ai`, b); } catch (ex) { clFail(ex); }
    clProblem(body, id);
  };
  $("#cl-ai-start", body)?.addEventListener("click", (e) => ai({ action: "start" }, e.target));
  $("#cl-ai-ask", body)?.addEventListener("click", (e) => ai({ action: "request" }, e.target));
  $("#cl-ai-yes", body)?.addEventListener("click", (e) => ai({ action: "approve" }, e.target));
  $("#cl-ai-no", body)?.addEventListener("click", (e) => ai({ action: "deny" }, e.target));
  body.querySelectorAll("[data-ans]").forEach((b) => b.addEventListener("click", (e) =>
    ai({ action: "answer", answer: b.dataset.ans, note: $("#cl-ai-note", body)?.value.trim() || "" }, e.target)));
  $("#cl-torep", body)?.addEventListener("click", async () => {
    try { await clPost(`problems/${p.id}/repair`); toast("On the Repair List. The manager is told."); clProblem(body, id); } catch (ex) { clFail(ex); }
  });
  $("#cl-close", body)?.addEventListener("click", () => ckForm("Close this problem", `<label class="span2">Note<textarea name="note" rows="2" maxlength="1000" required></textarea></label>`,
    "Close", async (f) => { await clPost(`problems/${p.id}/close`, { note: f.note.value.trim() }); clProblem(body, id); }));
}

/* ---------- Repair List ---------- */
async function clRepairs(body) {
  const show = CL.repShow || "open";
  const data = await clApi("repairs", { status: show });
  body.innerHTML = `<div class="actions"><select id="cl-rshow"><option value="open" ${show === "open" ? "selected" : ""}>Open</option><option value="fixed" ${show === "fixed" ? "selected" : ""}>Resolved</option></select>
    <span class="small muted">The same list as the Checklist's. Open repairs are kept until they are resolved.</span></div>
    ${data.repairs.length ? data.repairs.map((r) => `<div class="card cl-rep">
      <div class="cl-job-h"><b>${esc(r.what)}</b><span class="badge ${r.status === "open" ? "cl-p-repair" : "cl-p-fixed"}">${r.status === "open" ? `Open · ${r.days_open} day${r.days_open === 1 ? "" : "s"}` : "Resolved"}</span></div>
      <p class="small muted">${esc(r.source_name || r.source)} · ${esc(r.created)} · ${esc(r.created_by_name)}${r.note ? " · " + esc(r.note) : ""}</p>
      ${r.photos.length ? `<div class="cl-photos">${r.photos.map((ph) => `<img class="cl-thumb" alt="Photo" data-bo-src="/api/cleaning/repairs/${esc(r.id)}/photos/${esc(ph)}?location_id=${esc(CL.loc)}">`).join("")}</div>` : ""}
      ${r.ai_notes ? `<details><summary class="small">AI help findings</summary><div class="small">${clLines(r.ai_notes)}</div></details>` : ""}
      ${r.calls.length ? `<div class="small"><b>Calls:</b>${r.calls.map((c) => `<div>📞 ${esc(c.when)} · ${esc(c.company)} (${esc(c.by)})${c.note ? ": " + esc(c.note) : ""}</div>`).join("")}</div>` : ""}
      ${r.status === "open" ? clCompany(r.company) + `<div class="actions"><button class="btn small" data-call="${esc(r.id)}">Record a call…</button><button class="btn primary small" data-fix="${esc(r.id)}">Resolved…</button></div>`
        : `<p class="small">✓ ${esc(r.fixed_by_name)}: ${esc(r.fixed_note)}</p>${r.fixed_photos.map((f) => `<img class="cl-thumb" alt="Service report" data-bo-src="${esc(f.url)}" data-open="${esc(f.url)}">`).join("")}`}
    </div>`).join("") : `<div class="table-wrap"><div class="empty">Nothing on the Repair List.</div></div>`}`;
  await boImages(body);
  body.querySelectorAll("[data-open]").forEach((i) => i.addEventListener("click", () => boOpenFile(i.dataset.open, "photo.jpg")));
  $("#cl-rshow", body).addEventListener("change", (e) => { CL.repShow = e.target.value; clRepairs(body); });
  const byId = Object.fromEntries(data.repairs.map((r) => [r.id, r]));
  body.querySelectorAll("[data-call]").forEach((b) => b.addEventListener("click", () => {
    const r = byId[b.dataset.call];
    ckForm("Record a call", `<label class="span2">Company called<input name="company" maxlength="200" value="${esc(r.company.companies[0]?.company || "")}" required></label>
      <label class="span2">Kind of company<select name="type">${data.problem_types.map((t) => `<option ${t === r.problem_type ? "selected" : ""}>${esc(t)}</option>`).join("")}</select></label>
      <label class="span2">Note <span class="opt">(e.g. coming tomorrow at 9)</span><input name="note" maxlength="1000"></label>
      <p class="span2 small muted">The time is taken from the system.</p>`, "Save", async (f) => {
      await clPost(`repairs/${r.id}/call`, { company: f.company.value.trim(), note: f.note.value.trim(), problem_type: f.type.value });
      clRepairs(body);
    });
  }));
  body.querySelectorAll("[data-fix]").forEach((b) => b.addEventListener("click", () => {
    const r = byId[b.dataset.fix], files = [];
    const d = ckForm("Resolved", `<label class="span2">What was done<textarea name="note" rows="3" maxlength="1000" required></textarea></label>
      <div class="span2"><div class="cl-photos" id="cl-fix-ph"></div>${clPick("report", "📷 Photo of the service report or invoice")}</div>`, "Mark resolved", async (f) => {
      await clPost(`repairs/${r.id}/resolve`, { note: f.note.value.trim(), files });
      clRepairs(body);
    });
    $("input[type=file]", d).addEventListener("change", async (e) => {
      try {
        const up = await clUpload(e.target.files[0], "report");
        files.push(up.id);
        $("#cl-fix-ph", d).insertAdjacentHTML("beforeend", `<img class="cl-thumb" alt="Report" data-bo-src="${esc(up.url)}">`);
        boImages(d);
      } catch (ex) { clFail(ex); }
    });
  }));
}

/* ---------- Equipment and tasks ---------- */
async function clSetup(body) {
  const [eqs, t] = await Promise.all([clApi("equipment", { all: "true" }), clApi("tasks", { all: "true" })]);
  CL.people = t.people;
  CL.eqs = eqs;
  const m = CL.home.meta;
  body.innerHTML = `<h2>Equipment and areas</h2>
    <div class="actions"><button class="btn primary small" id="cl-eq-add">+ Add equipment or area</button></div>
    ${eqs.length ? `<div class="card"><table class="mk-list"><tbody>${eqs.map((e) => `<tr class="${e.active ? "" : "muted"}"><td><b>${esc(e.name)}</b>${e.active ? "" : ' <span class="badge">Off</span>'}
      <div class="small muted">${esc(e.kind_name)}${e.area ? " · " + esc(e.area) : ""}${e.make || e.model ? ` · ${esc(e.make)} ${esc(e.model)}` : ""}${e.temperature_log ? " · shared with the Temperature Log" : ""}</div></td>
      <td class="mk-nowrap"><button class="btn small ghost" data-eq="${esc(e.id)}">Edit</button></td></tr>`).join("")}</tbody></table></div>` : `<div class="table-wrap"><div class="empty">Add the equipment and areas to clean first (grill, fryer, cooler, floor…).</div></div>`}
    <h2>Cleaning tasks</h2>
    <div class="actions"><button class="btn primary small" id="cl-t-add">+ Add a task</button><button class="btn small" id="cl-t-tpl">From a Corporate template…</button>
      <button class="btn small ghost" id="cl-t-imp">Import from Excel or CSV…</button></div>
    ${t.tasks.length ? `<div class="card"><table class="mk-list"><thead><tr><th>Task</th><th class="in-wide">When</th><th class="in-wide">Who</th><th></th></tr></thead><tbody>${t.tasks.map((x) => `<tr class="${x.active ? "" : "muted"}">
      <td><b>${esc(x.name)}</b>${x.critical ? ' <span class="badge cl-crit">🚩</span>' : ""}${x.active ? "" : ' <span class="badge">Off</span>'}<div class="small muted">${esc(x.equipment || "No equipment")} · before: ${esc(m.photo_rules[x.before_photo])}, after: ${esc(m.photo_rules[x.after_photo])}${x.video ? " · 🎬 video" : ""}${x.template_name ? " · from Corporate" : ""}</div>
        <div class="small in-narrow">${esc(x.schedule)} · ${esc(x.assignee || "No one assigned")}</div></td>
      <td class="small in-wide">${esc(x.schedule)}</td><td class="in-wide small">${x.assignee ? esc(x.assignee) : '<span class="bad-text">No one</span>'}</td>
      <td class="mk-nowrap"><button class="btn small ghost" data-t="${esc(x.id)}">Edit</button></td></tr>`).join("")}</tbody></table></div>`
    : `<div class="table-wrap"><div class="empty">No cleaning tasks yet.</div></div>`}`;
  $("#cl-eq-add", body).addEventListener("click", () => clEqDialog(null, body));
  body.querySelectorAll("[data-eq]").forEach((b) => b.addEventListener("click", () => clEqDialog(eqs.find((e) => e.id === b.dataset.eq), body)));
  $("#cl-t-add", body).addEventListener("click", () => clTaskDialog(null, body));
  body.querySelectorAll("[data-t]").forEach((b) => b.addEventListener("click", () => clTaskDialog(t.tasks.find((x) => x.id === b.dataset.t), body)));
  $("#cl-t-tpl", body).addEventListener("click", () => clCopyDialog(body));
  $("#cl-t-imp", body).addEventListener("click", () => clImportDialog(body));
}

function clEqDialog(e, body) {
  const m = CL.home.meta;
  let plate = e?.plate_photo_id || null;
  const d = ckForm(e ? `Edit: ${e.name}` : "Add equipment or area", `<label class="span2">Name<input name="name" maxlength="160" value="${esc(e?.name || "")}" required placeholder="e.g. Walk-in cooler 1"></label>
    <label>Type${clSel("kind", m.kinds, e?.kind || "other")}</label><label>Where in the restaurant<input name="area" maxlength="160" value="${esc(e?.area || "")}" placeholder="e.g. Back kitchen"></label>
    <label>Brand <span class="opt">(optional)</span><input name="make" maxlength="120" value="${esc(e?.make || "")}"></label><label>Model <span class="opt">(optional)</span><input name="model" maxlength="120" value="${esc(e?.model || "")}"></label>
    <div class="span2"><span class="small">Data plate photo <span class="opt">(optional, helps AI help and the technician)</span></span>
      <div class="cl-photos" id="cl-plate">${e?.plate_photo ? `<img class="cl-thumb" alt="Data plate" data-bo-src="${esc(e.plate_photo)}">` : ""}</div>${clPick("plate", "📷 Photo of the data plate")}</div>
    <p class="span2 small muted">Coolers and freezers use the same names in the Temperature Log.</p>
    ${e ? `<label class="check span2"><input type="checkbox" name="active" ${e.active ? "checked" : ""}> In use (turn off instead of deleting: its records stay)</label>` : ""}`,
  "Save", async (f) => {
    const b = { name: f.name.value.trim(), kind: f.kind.value, area: f.area.value.trim(), make: f.make.value.trim(), model: f.model.value.trim(), plate_photo: plate, manual_id: e?.manual_id || null };
    if (e) {
      await clPut(`equipment/${e.id}`, b);
      if (f.active.checked !== e.active) await clPost(`equipment/${e.id}/active`, { active: f.active.checked });
    } else await clPost("equipment", b);
    clSetup(body);
  }, { wide: true, sticky: true });
  boImages(d);
  $("input[type=file]", d).addEventListener("change", async (ev) => {
    try {
      const up = await clUpload(ev.target.files[0], "plate");
      plate = up.id;
      $("#cl-plate", d).innerHTML = `<img class="cl-thumb" alt="Data plate" data-bo-src="${esc(up.url)}">`;
      boImages(d);
    } catch (ex) { clFail(ex); }
  });
}

function clScheduleFields(t) {
  const m = CL.home.meta;
  const days = t?.days || [];
  return `<label>Repeat${clSel("repeat", m.repeats, t?.repeat || "daily")}</label><label>Due by<input type="time" name="due_time" value="${esc(t?.due_time || "22:00")}" required></label>
    <div class="span2 cl-k cl-k-weekdays cl-k-weekly"><span class="small">Days</span><div class="ck-days">${m.days.map((d, i) =>
      `<label class="check"><input type="checkbox" name="days" value="${i}" ${days.includes(i) ? "checked" : ""}> ${esc(d)}</label>`).join("")}</div></div>
    <label class="cl-k cl-k-monthly cl-k-quarterly">Day of the month<input type="number" name="month_day" min="1" max="31" value="${t?.month_day || 1}"></label>
    <label class="cl-k cl-k-custom">Every how many days<input type="number" name="every_days" min="2" max="365" value="${Math.max(2, t?.every_days || 2)}"></label>
    <label class="cl-k cl-k-quarterly cl-k-custom">Starting from<input type="date" name="start_date" value="${esc(t?.start_date || CL.home.day)}"></label>`;
}
function clScheduleSync(d) {
  const sync = () => d.querySelectorAll(".cl-k").forEach((x) => { x.hidden = !x.classList.contains("cl-k-" + $("[name=repeat]", d).value); });
  $("[name=repeat]", d).addEventListener("change", sync);
  sync();
}
const clScheduleBody = (f, form) => ({ repeat: f.repeat.value, due_time: f.due_time.value, days: ckChecked(form, "days").map(Number),
  month_day: Number(f.month_day.value || 1), every_days: Number(f.every_days.value || 2), start_date: f.start_date.value || null });
const clRulesFields = (t, m) => `<label>Before photo${clSel("before_photo", m.photo_rules, t?.before_photo || "optional")}</label>
  <label>After photo${clSel("after_photo", m.photo_rules, t?.after_photo || "required")}</label>
  <label class="check span2"><input type="checkbox" name="critical" ${t?.critical ? "checked" : ""}> 🚩 Critical: the manager is told right away if it is not done</label>`;

function clTaskDialog(t, body) {
  const m = CL.home.meta;
  let example = t?.example_photo_id || null;
  const d = ckForm(t ? `Edit: ${t.name}` : "Add a cleaning task", `<label class="span2">Task<input name="name" maxlength="200" value="${esc(t?.name || "")}" required placeholder="e.g. Clean the fryer"></label>
    <label>Equipment or area<select name="eq"><option value="">None</option>${CL.eqs.filter((e) => e.active || e.id === t?.equipment_id).map((e) =>
      `<option value="${esc(e.id)}" ${t?.equipment_id === e.id ? "selected" : ""}>${esc(e.name)}</option>`).join("")}</select></label>
    <label>Given to<select name="who"><option value="">No one yet</option>${CL.people.map((p) => `<option value="${esc(p.id)}" ${t?.assignee_id === p.id ? "selected" : ""}>${esc(p.name)} (${esc(p.role)})</option>`).join("")}</select></label>
    ${clScheduleFields(t)}${clRulesFields(t, m)}
    <label class="span2">How to do it<textarea name="instructions" rows="3" maxlength="4000">${esc(t?.instructions || "")}</textarea></label>
    <label class="span2">Product to use <span class="opt">(optional)</span><input name="product" maxlength="200" value="${esc(t?.product || "")}"></label>
    <div class="span2"><span class="small">What clean looks like <span class="opt">(optional photo)</span></span>
      <div class="cl-photos" id="cl-exph">${t?.example_photo ? `<img class="cl-thumb" alt="Example" data-bo-src="${esc(t.example_photo)}">` : ""}</div>${clPick("example", "📷 Example photo")}</div>
    ${t && CL.home.videos ? `<div class="span2"><span class="small">How-to video ${t.video ? `: ${t.video.corporate ? "Corporate's" : "set"} (by ${esc(t.video.by)})` : "<span class='opt'>(none)</span>"}</span>
      <div class="actions">${clPick("video", "🎬 Upload a short video", true)}<button type="button" class="btn small ghost" id="cl-vlink">Use a link…</button>${t.own_video ? '<button type="button" class="btn small ghost" id="cl-vdel">Remove</button>' : ""}</div></div>` : ""}
    ${t ? `<label class="check span2"><input type="checkbox" name="active" ${t.active ? "checked" : ""}> In use</label>` : ""}
    <p class="span2 small muted">Changes are logged. Today's task, if not started, follows the change.</p>`,
  "Save", async (f, form) => {
    const b = { name: f.name.value.trim(), equipment_id: f.eq.value || null, assignee_id: f.who.value || null, ...clScheduleBody(f, form),
      before_photo: f.before_photo.value, after_photo: f.after_photo.value, critical: f.critical.checked,
      instructions: f.instructions.value.trim(), product: f.product.value.trim(), example_photo: example };
    if (t) {
      await clPut(`tasks/${t.id}`, b);
      if (f.active.checked !== t.active) await clPost(`tasks/${t.id}/active`, { active: f.active.checked });
    } else await clPost("tasks", b);
    clSetup(body);
  }, { wide: true, sticky: true });
  clScheduleSync(d);
  boImages(d);
  d.querySelectorAll("input[type=file]").forEach((inp) => inp.addEventListener("change", async (ev) => {
    try {
      const up = await clUpload(ev.target.files[0], inp.dataset.kind);
      if (inp.dataset.kind === "example") {
        example = up.id;
        $("#cl-exph", d).innerHTML = `<img class="cl-thumb" alt="Example" data-bo-src="${esc(up.url)}">`;
        boImages(d);
      } else {
        await clPost(`tasks/${t.id}/video`, { file_id: up.id });
        toast("Video saved");
      }
    } catch (ex) { clFail(ex); }
  }));
  $("#cl-vlink", d)?.addEventListener("click", () => {
    const url = prompt("Video link (https://…)");
    if (url) clPost(`tasks/${t.id}/video`, { url: url.trim() }).then(() => toast("Video link saved"), clFail);
  });
  $("#cl-vdel", d)?.addEventListener("click", () => clPost(`tasks/${t.id}/video`, {}).then(() => toast("Video removed"), clFail));
}

async function clCopyDialog(body) {
  const tpls = await clApi("templates");
  if (!tpls.length) return toast("Corporate has no cleaning templates yet");
  ckForm("From a Corporate template", `<label class="span2">Template<select name="tpl">${tpls.map((x) => `<option value="${esc(x.id)}">${esc(x.name)} (${esc(x.schedule)})</option>`).join("")}</select></label>
    <label>Equipment or area<select name="eq"><option value="">None</option>${CL.eqs.filter((e) => e.active).map((e) => `<option value="${esc(e.id)}">${esc(e.name)}</option>`).join("")}</select></label>
    <label>Given to<select name="who"><option value="">No one yet</option>${CL.people.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("")}</select></label>
    <p class="span2 small muted">Corporate's how-to video shows on it. You can change the copy afterwards.</p>`, "Add it", async (f) => {
    await clPost(`templates/${f.tpl.value}/copy`, { equipment_id: f.eq.value || null, assignee_id: f.who.value || null });
    clSetup(body);
  });
}

function clImportDialog(body) {
  const d = modal("Import cleaning tasks", `<div class="grid"><p class="span2 small">Use the example file: one task per row, with made-up tasks to replace. Equipment not on the list yet is added with the tasks. A printed cleaning list in PDF works too: headings become the equipment or area (or the repeat, for Daily, Weekly or Monthly headings) and each line under them a task.</p>
    <div class="actions span2"><span class="small muted">Example:</span><button class="btn small ghost" data-blank="xlsx">Excel</button><button class="btn small ghost" data-blank="csv">CSV</button><button class="btn small ghost" data-blank="pdf">PDF</button></div>
    <label class="span2">File (Excel, CSV or PDF)<input type="file" accept=".xlsx,.csv,.pdf,application/pdf" id="cl-imp-f"></label><div class="span2" id="cl-imp-out"></div></div>`, { wide: true });
  d.querySelectorAll("[data-blank]").forEach((b) => b.addEventListener("click", () => clDownload("tasks-blank", { format: b.dataset.blank })));
  const send = async (save) => {
    const f = $("#cl-imp-f", d).files[0];
    const res = await fetch(`/api/cleaning/tasks/import?${boQ({ location_id: CL.loc, name: f.name, save: save ? "true" : "" })}`, {
      method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": "application/octet-stream" }, body: f });
    const j = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(j.detail || "The file could not be read");
    return j;
  };
  $("#cl-imp-f", d).addEventListener("change", async () => {
    const out = $("#cl-imp-out", d);
    try {
      const p = await send(false);
      out.innerHTML = `${p.problems.length ? `<div class="note warn small">${p.problems.map(esc).join("<br>")}</div>` : ""}
        ${(p.notes || []).length ? `<div class="note small">${p.notes.map(esc).join("<br>")}</div>` : ""}
        <table class="mk-list"><tbody>${p.tasks.map((t) => `<tr><td><b>${esc(t.name)}</b><div class="small muted">${esc(t.equipment || "No equipment")} · ${esc(CL.home.meta.repeats[t.repeat])} · ${esc(t.due_time)} · ${esc(t.assignee || "No one")}</div></td></tr>`).join("")}</tbody></table>
        ${p.tasks.length ? `<div class="actions"><span class="grow"></span><button class="btn primary" id="cl-imp-go">Add ${p.tasks.length} task${p.tasks.length === 1 ? "" : "s"}</button></div>` : ""}`;
      $("#cl-imp-go", out)?.addEventListener("click", async () => {
        try { const r = await send(true); toast(`${r.added} added`); d.close(); clSetup(body); } catch (ex) { clFail(ex); }
      });
    } catch (ex) { out.innerHTML = `<p class="error">${esc(ex.message)}</p>`; }
  });
}

/* ---------- Corporate templates ---------- */
async function clTemplates(body) {
  const brand = CL.st.locations.find((l) => l.id === CL.loc).brand_id;
  const rows = await api(`/api/cleaning/templates?brand_id=${brand}&all=true`);
  const m = CL.home.meta;
  body.innerHTML = `<p class="small muted">Franchise-wide cleaning tasks. Locations copy them; a how-to video you add here shows wherever the template is used.</p>
    <div class="actions"><button class="btn primary small" id="cl-tp-add">+ Add a template</button></div>
    ${rows.length ? `<div class="card"><table class="mk-list"><tbody>${rows.map((x) => `<tr class="${x.active ? "" : "muted"}"><td><b>${esc(x.name)}</b>${x.active ? "" : ' <span class="badge">Off</span>'}
      <div class="small muted">${esc(m.kinds[x.equipment_kind] || "Any equipment")} · ${esc(x.schedule)} · used at ${x.used_at} location${x.used_at === 1 ? "" : "s"}${x.video ? " · 🎬 video" : ""}</div></td>
      <td class="mk-nowrap"><button class="btn small ghost" data-tp="${esc(x.id)}">Edit</button></td></tr>`).join("")}</tbody></table></div>` : `<div class="table-wrap"><div class="empty">No templates yet.</div></div>`}`;
  const dlg = (t) => {
    let example = t?.example_photo_id || null;
    const scope = { brand_id: brand };
    const d = ckForm(t ? `Edit: ${t.name}` : "Add a template", `<label class="span2">Task<input name="name" maxlength="200" value="${esc(t?.name || "")}" required></label>
      <label class="span2">For which kind of equipment${clSel("kind", m.kinds, t?.equipment_kind || "", "Any")}</label>
      ${clScheduleFields(t)}${clRulesFields(t, m)}
      <label class="span2">How to do it<textarea name="instructions" rows="3" maxlength="4000">${esc(t?.instructions || "")}</textarea></label>
      <label class="span2">Product<input name="product" maxlength="200" value="${esc(t?.product || "")}"></label>
      <div class="span2"><span class="small">What clean looks like</span><div class="cl-photos" id="cl-tex">${t?.example_photo ? `<img class="cl-thumb" alt="Example" data-bo-src="${esc(t.example_photo)}">` : ""}</div>${clPick("example", "📷 Example photo")}</div>
      ${t ? `<div class="span2"><span class="small">How-to video${t.video ? " (set)" : ""}</span><div class="actions">${clPick("video", "🎬 Upload a short video", true)}<button type="button" class="btn small ghost" id="cl-tvl">Use a link…</button></div></div>
        <label class="check span2"><input type="checkbox" name="active" ${t.active ? "checked" : ""}> In use</label>` : ""}`,
    "Save", async (f, form) => {
      const b = { name: f.name.value.trim(), equipment_kind: f.kind.value, ...clScheduleBody(f, form), before_photo: f.before_photo.value,
        after_photo: f.after_photo.value, critical: f.critical.checked, instructions: f.instructions.value.trim(), product: f.product.value.trim(), example_photo: example };
      const opt = { method: t ? "PUT" : "POST", body: b };
      await api(`/api/cleaning/templates${t ? "/" + t.id : ""}?brand_id=${brand}`, opt);
      if (t && f.active.checked !== t.active) await api(`/api/cleaning/templates/${t.id}/active?brand_id=${brand}`, { method: "POST", body: { active: f.active.checked } });
      clTemplates(body);
    }, { wide: true, sticky: true });
    clScheduleSync(d);
    boImages(d);
    d.querySelectorAll("input[type=file]").forEach((inp) => inp.addEventListener("change", async (ev) => {
      try {
        const up = await clUpload(ev.target.files[0], inp.dataset.kind, scope);
        if (inp.dataset.kind === "example") {
          example = up.id;
          $("#cl-tex", d).innerHTML = `<img class="cl-thumb" alt="Example" data-bo-src="${esc(up.url)}">`;
          boImages(d);
        } else {
          await api(`/api/cleaning/templates/${t.id}/video?brand_id=${brand}`, { method: "POST", body: { file_id: up.id } });
          toast("Video saved");
        }
      } catch (ex) { clFail(ex); }
    }));
    $("#cl-tvl", d)?.addEventListener("click", () => {
      const url = prompt("Video link (https://…)");
      if (url) api(`/api/cleaning/templates/${t.id}/video?brand_id=${brand}`, { method: "POST", body: { url: url.trim() } }).then(() => toast("Video link saved"), clFail);
    });
  };
  $("#cl-tp-add", body).addEventListener("click", () => dlg(null));
  body.querySelectorAll("[data-tp]").forEach((b) => b.addEventListener("click", () => dlg(rows.find((x) => x.id === b.dataset.tp))));
}

/* ---------- Records ---------- */
async function clRecords(body) {
  const r = CL.rec;
  if (!r.start) { r.end = CL.home.day; r.start = CL.home.day; }
  const [eqs, t] = await Promise.all([clApi("equipment", { all: "true" }), clApi("tasks")]);
  const q = { start: r.start, end: r.end, status: r.status, user_id: r.user, equipment_id: r.eq };
  const rows = await clApi("jobs", q);
  const statuses = { ...CL.home.meta.statuses, to_review: "Waiting for review" };
  body.innerHTML = `<div class="card cl-filters grid">
      <label>From<input type="date" id="cl-f-s" value="${esc(r.start)}"></label><label>To<input type="date" id="cl-f-e" value="${esc(r.end)}"></label>
      <label>Status${clSel("st", statuses, r.status, "Any")}</label>
      <label>Person<select name="who"><option value="">Anyone</option>${t.people.map((p) => `<option value="${esc(p.id)}" ${r.user === p.id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></label>
      <label class="span2">Equipment<select name="eq"><option value="">Any</option>${eqs.map((e) => `<option value="${esc(e.id)}" ${r.eq === e.id ? "selected" : ""}>${esc(e.name)}</option>`).join("")}</select></label>
      <div class="actions span2"><span class="small muted">Records are kept 30 days.</span><span class="grow"></span>
        <button class="btn small ghost" data-x="pdf">PDF</button><button class="btn small ghost" data-x="xlsx">Excel</button><button class="btn small ghost" data-x="csv">CSV</button></div></div>
    ${rows.length ? clRows(rows.map((j) => ({ ...j, due: `${clDay(j.day)} ${j.due}` }))) : `<div class="table-wrap"><div class="empty">Nothing for these filters.</div></div>`}`;
  const go = () => {
    Object.assign(r, { start: $("#cl-f-s", body).value, end: $("#cl-f-e", body).value, status: $("[name=st]", body).value,
      user: $("[name=who]", body).value, eq: $("[name=eq]", body).value });
    clRecords(body);
  };
  body.querySelectorAll(".cl-filters input, .cl-filters select").forEach((x) => x.addEventListener("change", go));
  body.querySelectorAll("[data-x]").forEach((b) => b.addEventListener("click", () => clDownload("jobs/export", { ...q, format: b.dataset.x })));
  clOpenRows(body);
}

/* ---------- Supplies, settings, alerts, all locations ---------- */
async function clSupplies(body) {
  const d = await clApi("supplies");
  body.innerHTML = `<p class="small muted">Low supplies noticed while cleaning. ${d.order_sheet ? "" : "When the Digital Order Sheet is built, they will be added to it."}</p>
    ${d.supplies.length ? `<div class="card"><table class="mk-list"><tbody>${d.supplies.map((s) => `<tr><td><b>${esc(s.product)}</b><div class="small muted">${esc(s.at)} · ${esc(s.by_name)}</div></td>
      <td class="mk-nowrap">${s.state === "waiting" ? `<button class="btn small" data-s="${s.id}" data-v="ordered">Ordered</button><button class="btn small ghost" data-s="${s.id}" data-v="dismissed">Not needed</button>`
        : `<span class="badge">${s.state === "ordered" ? "Ordered" : "Not needed"}</span>`}</td></tr>`).join("")}</tbody></table></div>` : `<div class="table-wrap"><div class="empty">Nothing is low.</div></div>`}`;
  body.querySelectorAll("[data-s]").forEach((b) => b.addEventListener("click", async () => {
    try { await clPost(`supplies/${b.dataset.s}`, { state: b.dataset.v }); clSupplies(body); } catch (ex) { clFail(ex); }
  }));
}

async function clSettings(body) {
  const s = await clApi("settings");
  body.innerHTML = `<form class="card grid" id="cl-set" novalidate>
    <h2 class="span2">Reminders and alerts</h2>
    <label>Remind staff before the due time (minutes)<input type="number" name="remind_before" min="0" max="720" value="${s.remind_before}"></label>
    <label>Remind again every (minutes, 0 = no)<input type="number" name="remind_again" min="0" max="720" value="${s.remind_again}"></label>
    <label>Tell the owner when still not done after (minutes)<input type="number" name="owner_after" min="0" max="2880" value="${s.owner_after ?? ""}" placeholder="Never"></label>
    <label>Tell the owner again every (minutes, 0 = once)<input type="number" name="owner_repeat" min="0" max="1440" value="${s.owner_repeat}"></label>
    <label>Repair still open: tell the manager and owner after (days)<input type="number" name="repair_days" min="1" max="60" value="${s.repair_days}"></label><span></span>
    <p class="span2 small muted">Overdue tasks go to the manager. Not done at the end of the day (4 AM) is Missed. Alerts go by email and text as set in the Checklist settings.</p>
    <h2 class="span2">AI help</h2>
    ${s.ai_ready ? "" : '<p class="span2 note warn small">AI help is not set up on this server yet (the AI service key is added in Vercel). Until then, problems go straight to the Repair List.</p>'}
    <label class="check span2"><input type="checkbox" name="ai_on" ${s.ai_on ? "checked" : ""}> Staff can use "Try to fix it with AI"</label>
    <label class="check span2"><input type="checkbox" name="ai_approval" ${s.ai_approval ? "checked" : ""}> A manager must approve it first</label>
    <p class="span2 small muted">Every AI conversation is saved on the problem for you to read.</p>
    <p class="error span2" hidden></p>
    <div class="actions span2"><span class="small muted">${s.updated_by_name ? `Last changed by ${esc(s.updated_by_name)}` : ""}</span><span class="grow"></span><button class="btn primary" type="submit">Save</button></div></form>`;
  const f = $("#cl-set", body);
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const n = (x) => Number(f[x].value || 0);
    try {
      await clPut("settings", { remind_before: n("remind_before"), remind_again: n("remind_again"),
        owner_after: f.owner_after.value === "" ? null : n("owner_after"), owner_repeat: n("owner_repeat"), repair_days: n("repair_days") || 3,
        ai_on: f.ai_on.checked, ai_approval: f.ai_approval.checked });
      toast("Saved");
    } catch (ex) { $(".error", f).textContent = ex.message; $(".error", f).hidden = false; }
  });
}

async function clAlerts(body) {
  const rows = await clApi("alerts");
  body.innerHTML = `${rows.some((n) => !n.read) ? '<div class="actions"><span class="grow"></span><button class="btn small ghost" id="cl-readall">Mark all read</button></div>' : ""}
    ${rows.length ? `<div class="card"><ul class="sl-alerts">${rows.map((n) => `<li class="${n.read ? "" : "unread"}">
      <span class="sl-alert-ic">${CL_ICON[n.kind] || "🔔"}</span>
      <div><a href="${n.link ? "#" + esc(n.link) : "#"}" data-read="${n.id}">${esc(n.message)}</a>
        <div class="small muted">${esc(boWhen(n.created_at))}${n.email === "sent" ? " · emailed" : ""}${n.text === "sent" ? " · texted" : ""}</div></div></li>`).join("")}</ul></div>`
    : `<div class="table-wrap"><div class="empty">No alerts.</div></div>`}`;
  $("#cl-readall", body)?.addEventListener("click", async () => {
    try { await clPost("alerts/read", {}); clReload(); } catch (ex) { clFail(ex); }
  });
  body.querySelectorAll("[data-read]").forEach((a) => a.addEventListener("click", () => {
    clPost("alerts/read", { ids: [Number(a.dataset.read)] }).catch(() => {});
  }));
}

async function clOverview(body) {
  const d = await api("/api/cleaning/overview");
  body.innerHTML = `<p class="small muted">Today at each location, and the completion rate of the last 7 days.</p>
    <div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Location</th><th>Done today</th><th>Overdue</th><th class="in-wide">Missed</th><th>7 days</th><th class="in-wide">Problems</th><th>Repairs</th></tr></thead><tbody>
    ${d.locations.map((l) => `<tr><td><a href="#cleaning/${esc(l.id)}"><b>${esc(l.name)}</b></a></td><td>${l.today.done} of ${l.total}</td>
      <td class="${l.today.overdue ? "bad-text" : ""}">${l.today.overdue}</td><td class="in-wide">${l.today.missed}</td>
      <td>${l.rate_7d == null ? "—" : l.rate_7d + "%"}</td><td class="in-wide">${l.problems}</td><td>${l.repairs}</td></tr>`).join("")}</tbody></table></div>`;
}
