/* Compliance Folder (Phase 1 Task Management, module 8). Uses the helpers in app.js.
   Six folders, each document with its expiry or due date and status; reminders in the app;
   nothing is ever deleted (an owner can only move a document to the archive). */
"use strict";

const CF = { ov: null, loc: null, tab: null, box: null, rec: { archived: true }, showAllPeriods: false,
  showOldPolicies: false };
const CF_TABS = { dashboard: "Dashboard", certs: "Staff certificates", licenses: "Licenses",
  safety: "Safety services", insurance: "Insurance", tax: "Tax filings", registry: "Corporate registry",
  reminders: "Reminders", records: "Records", settings: "Settings" };
const CF_WORD = { ok: "cf-ok", done: "cf-ok", soon: "cf-soon", bad: "cf-bad", missing: "cf-missing", info: "cf-info" };

views.compliance = viewCompliance;
viewCompliance.module = true;

const cfLoc = () => CF.ov.locations.find((l) => l.id === CF.loc);
const cfDate = (iso) => iso ? new Date(String(iso).slice(0, 10) + "T12:00").toLocaleDateString(undefined,
  { month: "short", day: "numeric", year: "numeric" }) : "—";
const cfFail = (ex) => toast(ex.message, true);

function cfDays(st) {
  if (!st || st.days == null) return "";
  const n = Math.abs(st.days), s = n === 1 ? "" : "s";
  return st.days > 0 ? `in ${n} day${s}` : st.days === 0 ? "today" : `${n} day${s} ago`;
}

function cfBadge(st, withDays = true) {
  if (!st) return "";
  const days = withDays && ["soon", "bad"].includes(st.bucket) ? ` · ${cfDays(st)}` : "";
  return `<span class="badge ${CF_WORD[st.bucket] || "cf-info"}">${esc(st.label)}${esc(days)}</span>`;
}

function cfTabs() {
  const l = cfLoc(), can = l.can, role = l.role;
  const t = [];
  if (["owner", "manager", "corporate"].includes(role)) t.push("dashboard");
  if (can.view.staff_certs) t.push("certs");
  for (const k of ["licenses", "safety", "insurance", "tax"]) if (can.view[k]) t.push(k);
  if (role === "owner" || role === "corporate" || can.view.registry) t.push("registry");
  if (["owner", "manager", "staff"].includes(role)) t.push("reminders");
  if (role !== "staff") t.push("records");
  if (role === "owner") t.push("settings");
  return t;
}

async function viewCompliance(box, tab) {
  CF.box = box;
  if (tab) CF.tab = tab;
  CF.ov = await api("/api/compliance/overview");
  const head = `<div class="crumbs"><a href="#task-management">Task Management</a> › Compliance Folder</div>`;
  if (!CF.ov.locations.length) {
    box.innerHTML = head + `<div class="table-wrap"><div class="empty">The Compliance Folder is not turned on at any
      of your locations${CF.ov.role === "accountant" ? ", or the owner has not given you Tax Filings yet" : ""}.
      ${CF.ov.role === "corporate" ? "Turn it on in Task Management." : ""}</div></div>`;
    return;
  }
  if (!cfLoc()) CF.loc = CF.ov.locations[0].id;
  const tabs = cfTabs();
  if (!tabs.length) {
    box.innerHTML = head + `<div class="table-wrap"><div class="empty">Nothing here is open to you yet. The owner
      can give you access under Settings.</div></div>`;
    return;
  }
  if (!tabs.includes(CF.tab)) CF.tab = tabs[0];
  const l = cfLoc(), role = l.role;
  const brands = [...new Set(CF.ov.locations.map((x) => x.brand_name))];
  const opt = (x) => `<option value="${esc(x.id)}" ${x.id === CF.loc ? "selected" : ""}>${esc(x.name)}</option>`;
  const roleName = { corporate: "Corporate", owner: "Owner", manager: "Manager", staff: "Staff",
    accountant: "Accountant" }[role];
  const label = (k) => k === "certs" && role === "staff" ? "My certificates" : CF_TABS[k];
  const badge = (k) => k === "reminders" && CF.ov.reminders_unread ? ` <span class="count">${CF.ov.reminders_unread}</span>` : "";
  box.innerHTML = head + `
    <div class="page-head"><h1>Compliance Folder</h1>
      ${CF.ov.locations.length > 1 ? `<select id="cf-loc" aria-label="Location">${brands.length > 1
        ? brands.map((b) => `<optgroup label="${esc(b)}">${CF.ov.locations.filter((x) => x.brand_name === b).map(opt).join("")}</optgroup>`).join("")
        : CF.ov.locations.map(opt).join("")}</select>` : `<span class="muted">${esc(l.name)}</span>`}
      <span class="badge role-${role === "corporate" ? "admin" : esc(role)}">${roleName}</span></div>
    <div class="tabs" role="tablist">${tabs.map((k) =>
      `<a role="tab" href="#compliance/${k}" class="${k === CF.tab ? "active" : ""}">${esc(label(k))}${badge(k)}</a>`).join("")}</div>
    <div id="cf-body"></div>`;
  $("#cf-loc", box)?.addEventListener("change", (e) => { CF.loc = e.target.value; viewCompliance(box); });
  const render = { dashboard: cfDashboard, certs: cfCerts, licenses: cfLicenses, safety: cfSafety,
    insurance: cfInsurance, tax: cfTax, registry: cfRegistry, reminders: cfReminders, records: cfRecords,
    settings: cfSettings }[CF.tab];
  const body = $("#cf-body", box);
  try { await render(body); } catch (ex) { body.innerHTML = `<p class="error">${esc(ex.message)}</p>`; }
}

const cfRedraw = () => viewCompliance(CF.box);

/* ---------- Files ---------- */
async function cfShrink(file) {
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise((ok, bad) => {
      const i = new Image();
      i.onload = () => ok(i);
      i.onerror = () => bad(new Error("That file is not a photo or a PDF"));
      i.src = url;
    });
    const scale = Math.min(1, 2200 / Math.max(img.naturalWidth, img.naturalHeight)); // readable, not huge
    const c = document.createElement("canvas");
    c.width = Math.round(img.naturalWidth * scale);
    c.height = Math.round(img.naturalHeight * scale);
    c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
    let q = 0.82, blob = await new Promise((ok) => c.toBlob(ok, "image/jpeg", q));
    while (blob.size > 1_500_000 && q > 0.4) { q -= 0.12; blob = await new Promise((ok) => c.toBlob(ok, "image/jpeg", q)); }
    return blob;
  } finally { URL.revokeObjectURL(url); }
}

async function cfUpload(file, read = "") {
  let blob = file, type = file.type;
  if (type === "application/pdf") {
    if (file.size > CF.ov.max_file_mb * 1e6) throw new Error(`The PDF is larger than ${CF.ov.max_file_mb} MB. Save it smaller, or take a photo of each page.`);
  } else {
    blob = await cfShrink(file);
    type = "image/jpeg";
  }
  const res = await fetch(`/api/compliance/files?location_id=${encodeURIComponent(CF.loc)}&filename=${encodeURIComponent(file.name || "document")}&read=${read}`,
    { method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": type }, body: blob });
  if (!res.ok) {
    let msg = res.statusText;
    try { const j = await res.json(); if (typeof j.detail === "string") msg = j.detail; } catch (_) {}
    throw new Error(msg || "The file could not be sent");
  }
  return res.json();
}

function cfFileField(label = "The document", required = true) {
  return `<div class="span2 photo-row cf-file"><span>${esc(label)} ${required ? "" : '<span class="opt">(optional)</span>'}</span>
    <span data-fstate class="muted small">No file yet</span>
    <label class="btn small ghost file">Choose PDF or photo<input type="file" accept="application/pdf,image/*" hidden></label>
    <input type="hidden" name="file_id"></div>`;
}

function cfWireFile(form, read = "", onRead = null) {
  const input = form.querySelector(".cf-file input[type=file]");
  if (!input) return;
  input.addEventListener("change", async () => {
    const file = input.files[0];
    if (!file) return;
    const st = form.querySelector("[data-fstate]"), btn = form.querySelector("button[type=submit]");
    st.textContent = read ? "Sending and reading…" : "Sending…";
    if (btn) btn.disabled = true;
    try {
      const r = await cfUpload(file, read);
      form.querySelector("[name=file_id]").value = r.id;
      st.textContent = `✓ ${file.name} (${Math.max(1, Math.round(r.size / 1024))} KB)`;
      if (onRead && r.reading) onRead(r.reading);
    } catch (ex) {
      st.textContent = "No file yet";
      cfFail(ex);
    } finally { if (btn) btn.disabled = false; input.value = ""; }
  });
}

async function cfOpenDoc(id, type) {
  const w = type && type.startsWith("image/") ? null : window.open("", "_blank");
  try {
    const res = await api(`/api/compliance/docs/${id}/file`);
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    if (w) w.location.href = url;
    else modal("Document", `<img class="cf-photo" src="${url}" alt="Document">`, { wide: true });
    setTimeout(() => URL.revokeObjectURL(url), 120000);
  } catch (ex) { if (w) w.close(); cfFail(ex); }
}

/** A pop-up form: onSave(form) does the work; the window closes and the page redraws after. */
function cfDialog(title, inner, onSave, { wide = false, save = "Save", after = cfRedraw } = {}) {
  const d = modal(title, `<form class="grid" novalidate>${inner}
    <p class="error span2" hidden></p>
    <div class="actions span2"><span class="grow"></span>
      <button class="btn ghost" type="button" data-cancel>Cancel</button>
      <button class="btn primary" type="submit">${esc(save)}</button></div></form>`, { wide });
  const f = d.querySelector("form"), err = f.querySelector(".error");
  f.querySelector("[data-cancel]").addEventListener("click", () => d.close());
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    err.hidden = true;
    const btn = f.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      const msg = await onSave(f);
      d.close();
      if (msg) toast(msg);
      if (after) after();
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
    finally { btn.disabled = false; }
  });
  return d;
}

const cfVal = (f, k) => f.querySelector(`[name=${k}]`)?.value ?? "";
const cfIn = (name, label, value = "", extra = "") => {
  const wide = extra.includes('class="span2"');
  return `<label${wide ? ' class="span2"' : ""}>${label}<input name="${name}" value="${esc(value ?? "")}" ${extra.replace('class="span2"', "")}></label>`;
};
const cfDateIn = (name, label, value = "", extra = "") =>
  `<label>${label}<input type="date" name="${name}" value="${esc(value ?? "")}" ${extra}></label>`;

function cfDocList(docs, { remove = false, empty = "No documents yet.", compact = false } = {}) {
  if (compact) {
    const cur = (docs || []).filter((d) => d.current && d.has_file);
    return cur.length ? `<span class="row-actions left">${cur.map((d) => `<button class="btn small ghost" type="button" data-open="${esc(d.id)}"
      data-type="${esc(d.file_type)}" title="${esc(d.title)}">${esc(d.type_name)}</button>`).join("")}</span>` : `<span class="muted">${esc(empty)}</span>`;
  }
  if (!docs?.length) return `<p class="muted small">${esc(empty)}</p>`;
  return `<ul class="cf-docs">${docs.map((d) => `<li class="${d.current ? "" : "old"}">
    <span><b>${esc(d.title || d.type_name)}</b> <span class="muted small">${esc(d.type_name)}${d.number ? " · No. " + esc(d.number) : ""}
      ${d.issue_date ? " · " + cfDate(d.issue_date) : ""}${d.expiry_date ? " → " + cfDate(d.expiry_date) : ""}</span>
      <span class="sub small">Uploaded ${when(d.uploaded_at)} by ${esc(d.uploaded_by_name)}${d.current ? "" :
        ` · <span class="warn-text">Archived</span> ${esc(d.archived_reason || "")}`}</span></span>
    <span class="row-actions">${d.has_file ? `<button class="btn small ghost" type="button" data-open="${esc(d.id)}" data-type="${esc(d.file_type)}">Open</button>` : ""}
      ${remove && d.current ? `<button class="btn small danger-ghost" type="button" data-archive-doc="${esc(d.id)}">Archive</button>` : ""}</span></li>`).join("")}</ul>`;
}

function cfWireDocs(el) {
  el.querySelectorAll("[data-open]").forEach((b) => b.addEventListener("click", () => cfOpenDoc(b.dataset.open, b.dataset.type)));
  el.querySelectorAll("[data-archive-doc]").forEach((b) => b.addEventListener("click", async () => {
    const reason = prompt("Why should this document move to the archive? It is kept there, never deleted.");
    if (!reason) return;
    try { await api(`/api/compliance/docs/${b.dataset.archiveDoc}/remove`, { method: "POST", body: { reason } }); toast("Moved to the archive"); cfRedraw(); }
    catch (ex) { cfFail(ex); }
  }));
}

/* ---------- One item: details, versions, history ---------- */
async function cfItem(id) {
  let it;
  try { it = await api(`/api/compliance/items/${id}`); } catch (ex) { return cfFail(ex); }
  const f = it.fields || {};
  const rows = [["Status", cfBadge(it.st)], ["Number", esc(it.number)], ["Issued / start", cfDate(it.issue_date)],
    [it.folder === "safety" ? "Next due" : it.folder === "tax" || it.folder === "registry" ? "Due" : "Expires", cfDate(it.due_date)],
    ["Done / filed", it.done_date ? cfDate(it.done_date) : ""], ["Person", esc(it.person_name)],
    ["Location", esc(it.location_name)], ["Company", esc(it.entity_name)],
    ["Authority", esc(f.authority)], ["Renewal cost", esc(f.renewal_cost)], ["Insurer", esc(f.insurer)],
    ["Premium", esc(f.premium)], ["Balance due", cfDate(f.balance_due)], ["Payment due", f.payment_due ? cfDate(f.payment_due) : ""],
    ["First reminder", `${it.lead_days} days before`], ["Notes", esc(it.notes)]]
    .filter(([, v]) => v && v !== "—");
  const d = modal(it.name, `<div class="cf-detail">
    <div class="vt-grid">${rows.map(([k, v]) => `<div><span>${esc(k)}</span>${v}</div>`).join("")}</div>
    <h3>Documents (every version is kept)</h3>${cfDocList(it.docs, { remove: it.can.remove })}
    <h3>History</h3>${it.history.length ? `<ul class="log">${it.history.map((h) =>
      `<li><span class="muted small">${when(h.at)}</span><span><b>${esc(h.by)}</b> ${esc(h.summary)}${h.old ? `<span class="cf-line">Before: ${esc(Object.entries(h.old).map(([k, v]) => `${k.replace(/_/g, " ")}: ${typeof v === "object" && v ? JSON.stringify(v) : v ?? "—"}`).join("; "))}</span>` : ""}</span></li>`).join("")}</ul>`
      : '<p class="muted small">Nothing yet.</p>'}
    <div class="actions"><span class="grow"></span>${it.can.edit && it.kind !== "year_end" ? '<button class="btn ghost" type="button" data-edit>Correct details</button>' : ""}
      <button class="btn primary" type="button" data-close>Close</button></div></div>`, { wide: true });
  cfWireDocs(d);
  d.querySelector("[data-close]").addEventListener("click", () => d.close());
  d.querySelector("[data-edit]")?.addEventListener("click", () => { d.close(); cfEditItem(it); });
}

function cfEditItem(it) {
  const f = it.fields || {};
  const date = (k, label, v) => cfDateIn(k, label, v);
  let inner = "";
  if (["other_license", "year_end_other"].includes(it.kind)) inner += cfIn("name", "Name", it.name, 'class="span2" maxlength="150"');
  if (["staff_certs", "licenses", "insurance"].includes(it.folder)) inner += cfIn("number", "Number", it.number, 'maxlength="120"');
  if (["staff_certs", "licenses", "insurance"].includes(it.folder)) inner += date("issue_date", it.folder === "insurance" ? "Policy period start" : "Issue date", it.issue_date);
  inner += date("due_date", { staff_certs: "Expiry date", licenses: "Expiry date", insurance: "Renewal date",
    safety: "Next due date", tax: "Due date", registry: "Annual filing due date" }[it.folder], it.due_date);
  if (it.folder === "licenses") inner += cfIn("authority", "Issuing authority", f.authority) + cfIn("renewal_cost", "Renewal cost", f.renewal_cost);
  if (it.folder === "insurance") inner += cfIn("insurer", "Insurer", f.insurer) + cfIn("premium", "Premium", f.premium) +
    cfIn("broker_name", "Broker", f.broker_name) + cfIn("broker_contact", "Broker phone or email", f.broker_contact) +
    cfIn("claims_contact", "Claims line", f.claims_contact) + date("period_end", "Policy period end", f.period_end);
  if (it.kind === "t2") inner += date("balance_due", "Balance due date", f.balance_due) + date("balance_paid_date", "Balance paid on", f.balance_paid_date);
  if (["gst", "pst"].includes(it.kind)) inner += date("payment_due", "Payment due date (if different)", f.payment_due);
  if (it.kind === "fin_statements") inner += date("prepared_date", "Prepared on", f.prepared_date) + date("approved_date", "Approved on", f.approved_date);
  inner += `<label class="span2">Notes<textarea name="notes" rows="2" maxlength="2000">${esc(it.notes)}</textarea></label>
    <p class="muted small span2">Every change is kept in the history, with the value before.</p>`;
  cfDialog(`Correct: ${it.name}`, inner, async (form) => {
    const values = {};
    form.querySelectorAll("input[name], textarea[name]").forEach((i) => { if (i.name !== "file_id") values[i.name] = i.value; });
    await api(`/api/compliance/items/${it.id}`, { method: "PUT", body: { values } });
    return "Saved";
  });
}

function cfAddDoc(it, { coverage = null, types = null } = {}) {
  const list = (types || CF.ov.folder_docs[it.folder]).filter((t) => !["certificate", "license"].includes(t));
  cfDialog(`Add a document: ${it.name}`, `
    <label>Kind of document<select name="doc_type">${list.map((t) => `<option value="${t}">${esc(CF.ov.doc_types[t])}</option>`).join("")}</select></label>
    ${cfIn("title", 'Title <span class="opt">(optional)</span>', "", 'maxlength="200"')}
    ${cfIn("number", 'Number <span class="opt">(optional)</span>', "", 'maxlength="120"')}
    ${cfDateIn("issue_date", 'Date <span class="opt">(optional)</span>')}
    ${cfFileField()}
    <label class="span2">Notes <span class="opt">(optional)</span><textarea name="notes" rows="2" maxlength="2000"></textarea></label>`,
  async (f) => {
    await api(`/api/compliance/items/${it.id}/docs`, { method: "POST", body: { file_id: cfVal(f, "file_id"),
      doc_type: cfVal(f, "doc_type"), title: cfVal(f, "title"), number: cfVal(f, "number"),
      issue_date: cfVal(f, "issue_date") || null, notes: cfVal(f, "notes"), coverage_id: coverage } });
    return "Document saved";
  });
  cfWireFile(document.querySelector("dialog[open] form"));
}

/* ---------- Dashboard ---------- */
async function cfDashboard(body) {
  const l = cfLoc();
  const [all, d] = await Promise.all([api("/api/compliance/dashboard"), api(`/api/compliance/dashboard?location_id=${CF.loc}`)]);
  const c = d.counts;
  const open = d.flags.filter((f) => ["bad", "soon", "missing"].includes(f.bucket));
  const groups = Object.keys(CF.ov.folders).filter((k) => open.some((f) => f.folder === k));
  const tabOf = { staff_certs: "certs", licenses: "licenses", safety: "safety", insurance: "insurance", tax: "tax", registry: "registry" };
  const month = new Date(d.month + "-15").toLocaleDateString(undefined, { month: "long", year: "numeric" });
  const check = (k, who) => d.checks[k] ? `<span class="badge cf-ok">Done</span> by ${esc(d.checks[k].done_by_name)}, ${when(d.checks[k].done_at)}
      (${d.checks[k].open_count} open then)` : `<span class="badge cf-soon">Not done yet</span>`;
  const sideBySide = all.locations.length > 1 || all.entities.length;
  body.innerHTML = `
    ${all.my_tasks.length ? `<div class="card panel"><h2>Given to you</h2><ul class="log">${all.my_tasks.map((t) =>
      `<li><span class="muted small">Fix by ${cfDate(t.due)}</span><span><b>${esc(t.title)}</b> <span class="sub small">from ${esc(t.created_by_name)}${t.note ? " · " + esc(t.note) : ""}</span></span></li>`).join("")}</ul></div>` : ""}
    ${sideBySide ? `<div class="table-wrap cf-side"><table class="cards"><thead><tr><th>Location or company</th><th>Expired or overdue</th>
      <th>Expiring or due soon</th><th>Missing</th><th>Monthly check (${esc(month)})</th></tr></thead><tbody>
      ${all.locations.map((r) => `<tr class="${r.id === CF.loc ? "sel" : ""}"><td data-label="Location"><a href="#" data-pick="${esc(r.id)}"><b>${esc(r.name)}</b></a> <span class="sub">${esc(r.city)}</span></td>
        ${cfCountCells(r.counts)}<td data-label="Monthly check">${r.checked_at ? `<span class="badge cf-ok">Done</span> ${when(r.checked_at)}` : '<span class="badge cf-soon">Not yet</span>'}</td></tr>`).join("")}
      ${all.entities.map((e) => `<tr><td data-label="Company"><a href="#" data-entity="${esc(e.id)}"><b>${esc(e.name)}</b></a> <span class="sub">Company</span></td>
        ${cfCountCells(e.counts)}<td></td></tr>`).join("")}</tbody></table></div>
      <div class="toolbar"><span class="grow"></span><button class="btn ghost" type="button" id="cf-report">Download compliance report (CSV)</button></div>` : ""}
    <div class="page-head"><h2>${esc(d.name)}</h2></div>
    <div class="stats">
      <div class="stat static ${c.bad ? "bad" : ""}"><b>${c.bad}</b><span>Expired or overdue</span></div>
      <div class="stat static ${c.soon ? "warn" : ""}"><b>${c.soon}</b><span>Expiring or due soon</span></div>
      <div class="stat static ${c.missing ? "warn" : ""}"><b>${c.missing}</b><span>Missing</span></div>
      <div class="stat static"><b>${c.ok}</b><span>Up to date</span></div></div>
    <div class="card panel cf-check"><b>Monthly compliance check, ${esc(month)}</b>
      <div class="small">Manager: ${check("manager")}</div><div class="small">Owner's review: ${check("owner")}</div>
      ${d.can_check ? `<button class="btn ghost small" type="button" id="cf-check">Mark my ${l.role === "owner" ? "review" : "check"} for ${esc(month)} done</button>` : ""}
      <p class="muted small">Each month the manager clears every Expired, Expiring soon and Missing item, and the owner reviews all
        locations and companies. Anything still open is given to a named person with a date.</p></div>
    ${open.length ? groups.map((g) => `<h3 class="vt-cat">${esc(CF.ov.folders[g])}</h3><div class="table-wrap"><table class="cards"><tbody>
      ${open.filter((f) => f.folder === g).map((f) => `<tr><td data-label="Item"><b>${esc(f.title)}</b> <span class="sub">${esc(f.who)}</span></td>
        <td data-label="Status">${cfBadge(f)}${f.unconfirmed ? ` <span class="badge cf-soon">${f.unconfirmed} to confirm</span>` : ""}</td>
        <td data-label="Date">${f.date ? cfDate(f.date) : "—"}</td>
        <td data-label="Given to">${f.task ? `${esc(f.task.assigned_name)}, by ${cfDate(f.task.due)}` : '<span class="muted">—</span>'}</td>
        <td class="row-actions"><a class="btn small ghost" href="#compliance/${tabOf[f.folder]}">Open</a>
          ${d.can_assign ? `<button class="btn small ghost" type="button" data-assign="${esc(f.key)}">Give to…</button>` : ""}</td></tr>`).join("")}
      </tbody></table></div>`).join("") : `<div class="table-wrap"><div class="empty">Nothing is expired, due soon or missing here. 👍</div></div>`}`;
  body.querySelectorAll("[data-pick]").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); CF.loc = a.dataset.pick; cfRedraw(); }));
  body.querySelectorAll("[data-entity]").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); cfEntityFlags(a.dataset.entity); }));
  $("#cf-report", body)?.addEventListener("click", () => cfDownload("/api/compliance/report.csv"));
  $("#cf-check", body)?.addEventListener("click", async () => {
    if (open.length && !confirm(`${open.length} item(s) are still open. Mark the check done anyway? Give each open item to someone with a date.`)) return;
    try { await api("/api/compliance/checks", { method: "POST", body: { location_ids: [CF.loc] } }); toast("Monthly check recorded"); cfRedraw(); }
    catch (ex) { cfFail(ex); }
  });
  body.querySelectorAll("[data-assign]").forEach((b) => b.addEventListener("click", () =>
    cfAssign(d.flags.find((f) => f.key === b.dataset.assign), { location_id: CF.loc })));
}

function cfCountCells(c) {
  const cell = (n, cls, label) => `<td data-label="${label}">${n ? `<span class="badge ${cls}">${n}</span>` : '<span class="muted">0</span>'}</td>`;
  return cell(c.bad, "cf-bad", "Expired or overdue") + cell(c.soon, "cf-soon", "Expiring or due soon") + cell(c.missing, "cf-missing", "Missing");
}

async function cfEntityFlags(id) {
  try {
    const d = await api(`/api/compliance/dashboard?entity_id=${id}`);
    const open = d.flags.filter((f) => ["bad", "soon", "missing"].includes(f.bucket));
    const m = modal(d.name, `${open.length ? `<table class="cards"><tbody>${open.map((f) => `<tr><td><b>${esc(f.title)}</b>
      <span class="sub">${esc(CF.ov.folders[f.folder])}</span></td><td>${cfBadge(f)}</td><td>${f.date ? cfDate(f.date) : "—"}</td>
      <td>${f.task ? `${esc(f.task.assigned_name)}, by ${cfDate(f.task.due)}` : ""}</td>
      <td class="row-actions">${d.can_assign ? `<button class="btn small ghost" type="button" data-assign="${esc(f.key)}">Give to…</button>` : ""}</td></tr>`).join("")}</tbody></table>`
      : '<p class="muted">Nothing is overdue, due soon or missing for this company.</p>'}<div class="actions"><span class="grow"></span>
      <button class="btn primary" type="button" data-close>Close</button></div>`, { wide: true });
    m.querySelector("[data-close]").addEventListener("click", () => m.close());
    m.querySelectorAll("[data-assign]").forEach((b) => b.addEventListener("click", () => {
      m.close(); cfAssign(d.flags.find((f) => f.key === b.dataset.assign), { entity_id: id });
    }));
  } catch (ex) { cfFail(ex); }
}

async function cfAssign(flag, where) {
  let people = [];
  try {
    if (where.entity_id) {
      const e = CF.ov.entities.find((x) => x.id === where.entity_id);
      const ids = (e?.location_ids || []).filter((id) => CF.ov.locations.find((l) => l.id === id)?.role === "owner");
      const seen = new Set();
      for (const id of ids) {
        for (const p of await api(`/api/compliance/people?location_id=${id}`)) {
          if (["owner", "manager", "accountant"].includes(p.role) && !seen.has(p.id)) { seen.add(p.id); people.push(p); }
        }
      }
    } else people = await api(`/api/compliance/people?location_id=${CF.loc}`);
  } catch (ex) { return cfFail(ex); }
  if (!people.length) return toast("Nobody to give it to yet", true);
  cfDialog(`Give to someone: ${flag.title}`, `<p class="span2 muted small">${esc(flag.who)} · ${esc(flag.label)}</p>
    <label>Person<select name="assigned_to">${people.map((p) => `<option value="${esc(p.id)}">${esc(p.name)} (${esc(p.role)})</option>`).join("")}</select></label>
    ${cfDateIn("due", "Fix by", daysAgo(-7), "required")}
    <label class="span2">Note <span class="opt">(optional)</span><input name="note" maxlength="1000"></label>`,
  async (f) => {
    await api("/api/compliance/tasks", { method: "POST", body: { flag_key: flag.key, folder: flag.folder,
      title: `${flag.title} (${flag.who})`, assigned_to: cfVal(f, "assigned_to"), due: cfVal(f, "due"),
      note: cfVal(f, "note"), ...where } });
    return "Given";
  });
}

async function cfDownload(path) {
  try {
    const res = await api(path);
    const name = (res.headers.get("content-disposition") || "").match(/filename="([^"]+)"/)?.[1] || "compliance.csv";
    const url = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href: url, download: name });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (ex) { cfFail(ex); }
}

/* ---------- Staff certificates ---------- */
async function cfCerts(body) {
  const l = cfLoc(), d = await api(`/api/compliance/certs?location_id=${CF.loc}`);
  const kinds = Object.keys(CF.ov.certs);
  const staff = l.role === "staff";
  const slot = (p, k) => {
    const it = p.slots[k], req = d.required.includes(k);
    const st = it ? it.st : req ? { bucket: "missing", label: "Missing" } : null;
    const doc = it?.docs?.[0];
    return `<div class="cf-slot">${st ? cfBadge(st) : '<span class="muted small">Not required</span>'}
      ${it ? `<span class="small">Expires ${cfDate(it.due_date)}${it.number ? ` · No. ${esc(it.number)}` : ""}</span>` : ""}
      <span class="row-actions left">
        ${(staff || d.can_edit) ? `<button class="btn small ${it ? "ghost" : "primary"}" type="button" data-up="${esc(p.id)}" data-kind="${k}">${it ? "Renew" : "Upload"}</button>` : ""}
        ${doc ? `<button class="btn small ghost" type="button" data-open="${esc(doc.id)}" data-type="${esc(doc.file_type)}">Open</button>` : ""}
        ${it ? `<button class="btn small ghost" type="button" data-item="${esc(it.id)}">Details</button>` : ""}</span></div>`;
  };
  body.innerHTML = `
    <p class="muted">${staff ? "Your Food Safe, First Aid and WHMIS certificates. Upload a photo or PDF with its expiry date; you get a reminder before it expires."
      : "Each employee has three slots: Food Safe, First Aid and WHMIS. Reminders go to the employee, the manager and the owner. A renewed certificate replaces the old one, which is kept in the archive."}</p>
    ${staff ? `<div class="cf-cards">${kinds.map((k) => `<div class="card panel"><h3>${esc(CF.ov.certs[k])}</h3>${slot(d.people[0] || { slots: {} }, k)}</div>`).join("")}</div>`
    : `<div class="table-wrap"><table class="cards"><thead><tr><th>Person</th>${kinds.map((k) => `<th>${esc(CF.ov.certs[k])}</th>`).join("")}</tr></thead><tbody>
      ${d.people.map((p) => `<tr><td data-label="Person"><b>${esc(p.name)}</b> <span class="sub">${esc(p.role)}</span></td>
        ${kinds.map((k) => `<td data-label="${esc(CF.ov.certs[k])}">${slot(p, k)}</td>`).join("")}</tr>`).join("")
        || `<tr><td colspan="4" class="empty">No managers, supervisors or staff at this location yet.</td></tr>`}</tbody></table></div>
      ${d.left.length ? `<p class="muted small">Left (certificates archived, kept under Records): ${d.left.map((p) => esc(p.name)).join(", ")}</p>` : ""}`}
    <p class="muted small">For WHMIS, enter the expiry on the certificate, or the renewal date set by company policy if none is shown.</p>`;
  cfWireDocs(body);
  body.querySelectorAll("[data-item]").forEach((b) => b.addEventListener("click", () => cfItem(b.dataset.item)));
  body.querySelectorAll("[data-up]").forEach((b) => b.addEventListener("click", () => {
    const p = d.people.find((x) => x.id === b.dataset.up);
    cfCertDialog(p, b.dataset.kind);
  }));
}

function cfCertDialog(p, kind) {
  const it = p.slots[kind], name = CF.ov.certs[kind];
  cfDialog(`${it ? "Renew" : "Upload"} ${name}: ${p.name}`, `
    ${cfIn("number", 'Certificate number <span class="opt">(optional)</span>', "", 'maxlength="120"')}
    ${cfDateIn("issue_date", 'Issue date <span class="opt">(optional)</span>')}
    ${cfDateIn("expiry_date", "Expiry date", "", "required")}
    ${kind === "whmis" ? '<p class="muted small">No expiry on the certificate? Enter the renewal date set by company policy.</p>' : "<span></span>"}
    ${cfFileField("The certificate")}
    <label class="span2">Notes <span class="opt">(optional)</span><input name="notes" maxlength="2000"></label>
    ${it ? '<p class="muted small span2">The current certificate moves to the archive. It is never deleted.</p>' : ""}`,
  async (f) => {
    await api("/api/compliance/certs", { method: "POST", body: { location_id: CF.loc, person_id: p.id, kind,
      number: cfVal(f, "number"), issue_date: cfVal(f, "issue_date") || null, expiry_date: cfVal(f, "expiry_date"),
      file_id: cfVal(f, "file_id"), notes: cfVal(f, "notes") } });
    return `${name} saved`;
  });
  cfWireFile(document.querySelector("dialog[open] form"));
}

/* ---------- Licenses ---------- */
async function cfLicenses(body) {
  const d = await api(`/api/compliance/licenses?location_id=${CF.loc}`);
  const card = (kind, it, title) => {
    const f = it?.fields || {}, doc = it?.docs?.[0];
    return `<div class="card panel cf-card"><div class="vt-top"><h3>${esc(title)}</h3>${cfBadge(it ? it.st : { bucket: "missing", label: "Missing" })}</div>
      ${it ? `<div class="vt-grid"><div><span>Number</span>${esc(it.number) || "—"}</div><div><span>Issuing authority</span>${esc(f.authority) || "—"}</div>
        <div><span>Issued</span>${cfDate(it.issue_date)}</div><div><span>Expires</span>${cfDate(it.due_date)}</div>
        <div><span>Renewal cost</span>${esc(f.renewal_cost) || "—"}</div><div><span>Uploaded</span>${doc ? `${when(doc.uploaded_at)} by ${esc(doc.uploaded_by_name)}` : "—"}</div></div>`
        : '<p class="muted small">Not uploaded yet.</p>'}
      <div class="row-actions left">${d.can_edit ? `<button class="btn small ${it ? "ghost" : "primary"}" type="button" data-up="${kind}" data-id="${esc(it?.id || "")}">${it ? "Renew" : "Upload"}</button>` : ""}
        ${doc ? `<button class="btn small ghost" type="button" data-open="${esc(doc.id)}" data-type="${esc(doc.file_type)}">Open</button>` : ""}
        ${it ? `<button class="btn small ghost" type="button" data-item="${esc(it.id)}">Details</button>` : ""}</div></div>`;
  };
  body.innerHTML = `<p class="muted">One entry per location for each license. Reminders go to the manager and the owner, 2 months
      before expiry. Print the current license and display it where required.</p>
    <div class="cf-cards">${Object.entries(CF.ov.licenses).map(([k, n]) => card(k, d.standard[k], n)).join("")}
      ${d.other.map((it) => card("other_license", it, it.name)).join("")}</div>
    ${d.can_edit ? '<button class="btn ghost" type="button" id="cf-other">+ Add another license (e.g. liquor)</button>' : ""}`;
  cfWireDocs(body);
  body.querySelectorAll("[data-item]").forEach((b) => b.addEventListener("click", () => cfItem(b.dataset.item)));
  body.querySelectorAll("[data-up]").forEach((b) => b.addEventListener("click", () => {
    const it = b.dataset.id ? [...Object.values(d.standard), ...d.other].find((x) => x && x.id === b.dataset.id) : null;
    cfLicenseDialog(b.dataset.up, it);
  }));
  $("#cf-other", body)?.addEventListener("click", () => cfLicenseDialog("other_license", null));
}

function cfLicenseDialog(kind, it) {
  const f = it?.fields || {};
  const name = kind === "other_license" ? it?.name || "" : CF.ov.licenses[kind];
  cfDialog(`${it ? "Renew" : "Upload"} ${name || "a license"}`, `
    ${kind === "other_license" ? cfIn("name", "Name of the license", name, 'class="span2" required maxlength="120" placeholder="e.g. Liquor license"') : ""}
    ${cfIn("number", "License number", "", 'maxlength="120"')}
    ${cfIn("authority", "Issuing authority", f.authority, 'maxlength="200" placeholder="e.g. City of Calgary"')}
    ${cfDateIn("issue_date", "Issue date")}
    ${cfDateIn("expiry_date", "Expiry date", "", "required")}
    ${cfIn("renewal_cost", 'Renewal cost <span class="opt">(optional)</span>', f.renewal_cost, 'maxlength="40"')}
    ${cfFileField("The license")}
    <label class="span2">Notes <span class="opt">(optional, e.g. renewal contact)</span><input name="notes" maxlength="2000"></label>`,
  async (form) => {
    await api("/api/compliance/licenses", { method: "POST", body: { location_id: CF.loc, kind, item_id: it?.id || null,
      name: cfVal(form, "name"), number: cfVal(form, "number"), authority: cfVal(form, "authority"),
      issue_date: cfVal(form, "issue_date") || null, expiry_date: cfVal(form, "expiry_date"),
      renewal_cost: cfVal(form, "renewal_cost"), file_id: cfVal(form, "file_id"), notes: cfVal(form, "notes") } });
    return "License saved";
  });
  cfWireFile(document.querySelector("dialog[open] form"));
}

/* ---------- Safety services ---------- */
/** The Primary contact in Emergency Contacts for this service (when that module is on). */
function cfEcPrimary(e) {
  if (!e) return "";
  const link = `<a href="#emergency-contacts/contacts/${esc(e.category)}">Emergency Contacts</a>`;
  if (!e.company) return `<div class="cf-provider small muted">No contact for this service in ${link} yet.</div>`;
  const ph = e.phone || e.after_hours_phone;
  return `<div class="cf-provider"><b>Primary in ${link}</b> ${esc(e.company)}${e.contact_name ? ", " + esc(e.contact_name) : ""}
    ${ph ? `· <a href="tel:${esc(ph.replace(/[^0-9+]/g, ""))}">${esc(ph)}</a>` : ""}${e.count > 1 ? ` <span class="muted small">(+${e.count - 1} backup${e.count > 2 ? "s" : ""})</span>` : ""}</div>`;
}

async function cfSafety(body) {
  const d = await api(`/api/compliance/services?location_id=${CF.loc}`);
  body.innerHTML = `<p class="muted">Fire safety and hood cleaning are due twice a year, grease trap cleaning every 3 months.
    A service is Done once its report or receipt is uploaded with the service date; the next due date is then set by itself.</p>
    <div class="cf-cards">${d.services.map((s) => {
      const p = s.fields.provider || {}, last = s.docs.find((x) => x.id === s.fields.last_doc_id) || s.docs[0];
      return `<div class="card panel cf-card"><div class="vt-top"><h3>${esc(s.name)}</h3>${cfBadge(s.st)}</div>
        <div class="vt-grid"><div><span>Next due</span>${cfDate(s.due_date)}</div><div><span>Last done</span>${cfDate(s.done_date)}</div>
          ${s.fields.last_result ? `<div><span>Result</span>${esc(s.fields.last_result)}</div>` : ""}
          ${s.fields.last_issues ? `<div><span>Issues found</span>${esc(s.fields.last_issues)}</div>` : ""}</div>
        <div class="cf-provider"><b>Provider</b> ${p.company ? `${esc(p.company)}${p.contact ? ", " + esc(p.contact) : ""}<br>
          ${p.phone ? `<a href="tel:${esc(p.phone.replace(/[^0-9+]/g, ""))}">${esc(p.phone)}</a>` : ""} ${p.email ? `· <a href="mailto:${esc(p.email)}">${esc(p.email)}</a>` : ""}
          ${p.account ? `· Account ${esc(p.account)}` : ""}` : '<span class="muted">Not entered yet</span>'}</div>
        ${cfEcPrimary(s.ec_primary)}
        <div class="row-actions left">${d.can_edit ? `<button class="btn small primary" type="button" data-done="${esc(s.id)}">Record a service</button>
          <button class="btn small ghost" type="button" data-prov="${esc(s.id)}">${p.company ? "Change provider" : "Add provider"}</button>
          ${!s.done_date ? `<button class="btn small ghost" type="button" data-due="${esc(s.id)}">Set next due date</button>` : ""}` : ""}
          ${last ? `<button class="btn small ghost" type="button" data-open="${esc(last.id)}" data-type="${esc(last.file_type)}">Last report</button>` : ""}
          <button class="btn small ghost" type="button" data-item="${esc(s.id)}">History</button></div></div>`;
    }).join("")}</div>`;
  cfWireDocs(body);
  const find = (id) => d.services.find((s) => s.id === id);
  body.querySelectorAll("[data-item]").forEach((b) => b.addEventListener("click", () => cfItem(b.dataset.item)));
  body.querySelectorAll("[data-due]").forEach((b) => b.addEventListener("click", () => cfEditItem(find(b.dataset.due))));
  body.querySelectorAll("[data-prov]").forEach((b) => b.addEventListener("click", () => {
    const s = find(b.dataset.prov), p = s.fields.provider || {};
    cfDialog(`Provider: ${s.name}`, `${cfIn("company", "Company", p.company, 'required maxlength="200"')}
      ${cfIn("contact", "Contact name", p.contact, 'maxlength="200"')}${cfIn("phone", "Phone", p.phone, 'type="tel" maxlength="60"')}
      ${cfIn("email", "Email", p.email, 'type="email" maxlength="200"')}${cfIn("account", 'Account or customer number <span class="opt">(optional)</span>', p.account, 'maxlength="100"')}
      <p class="muted small span2">Reminders always show the current details. The old ones stay in the history.</p>`,
    async (f) => {
      const body2 = {};
      ["company", "contact", "phone", "email", "account"].forEach((k) => { body2[k] = cfVal(f, k); });
      await api(`/api/compliance/items/${s.id}/provider`, { method: "PUT", body: body2 });
      return "Provider saved";
    });
  }));
  body.querySelectorAll("[data-done]").forEach((b) => b.addEventListener("click", () => {
    const s = find(b.dataset.done);
    cfDialog(`Record: ${s.name}`, `${cfDateIn("service_date", "Service date", today(), `required max="${today()}"`)}
      <label>Kind of record<select name="doc_type"><option value="report">Service report</option><option value="receipt">Service receipt or record</option></select></label>
      ${cfIn("result", s.kind === "hood_cleaning" ? "Result" : 'Result <span class="opt">(optional)</span>', "", 'class="span2" maxlength="300"')}
      <label class="span2">Issues found <span class="opt">(optional)</span><textarea name="issues" rows="2" maxlength="2000"></textarea></label>
      ${cfFileField("The report or receipt")}`,
    async (f) => {
      const r = await api(`/api/compliance/items/${s.id}/service`, { method: "POST", body: {
        service_date: cfVal(f, "service_date"), doc_type: cfVal(f, "doc_type"), result: cfVal(f, "result"),
        issues: cfVal(f, "issues"), file_id: cfVal(f, "file_id") } });
      return `Done. Next due ${cfDate(r.due_date)}`;
    });
    cfWireFile(document.querySelector("dialog[open] form"));
  }));
}

/* ---------- Insurance ---------- */
async function cfInsurance(body) {
  const l = cfLoc();
  const d = await api(`/api/compliance/insurance?location_id=${CF.loc}&archived=${CF.showOldPolicies}`);
  const owner = d.can_edit;
  body.innerHTML = `
    <div class="toolbar"><p class="muted grow">Policies for ${esc(l.name)}${d.entity_name ? ` and its company, ${esc(d.entity_name)}` : ""}.
      Renewal reminders go to the owner and the manager 3 months before.</p>
      <label class="check"><input type="checkbox" id="cf-old" ${CF.showOldPolicies ? "checked" : ""}> Show old policies</label>
      ${owner ? '<button class="btn primary" type="button" id="cf-addpol">+ Add policy</button>' : ""}</div>
    <p class="note">The coverage summary is a quick guide and does not replace the policy. Figures the system read from the
      policy say <b>Unconfirmed</b> until the owner checks each one against the policy.</p>
    ${d.policies.length ? d.policies.map((p) => cfPolicyCard(p, owner)).join("")
      : `<div class="table-wrap"><div class="empty">No insurance policy yet.${owner ? " Add the policy: the system reads it and suggests the coverages." : ""}</div></div>`}`;
  cfWireDocs(body);
  $("#cf-old", body).addEventListener("change", (e) => { CF.showOldPolicies = e.target.checked; cfRedraw(); });
  $("#cf-addpol", body)?.addEventListener("click", () => cfPolicyDialog(null, d));
  const pol = (id) => d.policies.find((p) => p.id === id);
  body.querySelectorAll("[data-item]").forEach((b) => b.addEventListener("click", () => cfItem(b.dataset.item)));
  body.querySelectorAll("[data-renew]").forEach((b) => b.addEventListener("click", () => cfPolicyDialog(pol(b.dataset.renew), d)));
  body.querySelectorAll("[data-adddoc]").forEach((b) => b.addEventListener("click", () => cfAddDoc(pol(b.dataset.adddoc))));
  body.querySelectorAll("[data-addcov]").forEach((b) => b.addEventListener("click", () => cfCoverageDialog(pol(b.dataset.addcov), null)));
  body.querySelectorAll("[data-cov]").forEach((b) => b.addEventListener("click", () => {
    const p = pol(b.dataset.pol);
    cfCoverageDialog(p, p.coverages.find((c) => c.id === b.dataset.cov));
  }));
  body.querySelectorAll("[data-covdocs]").forEach((b) => b.addEventListener("click", () => {
    const p = pol(b.dataset.pol);
    const doc = p.docs.find((x) => x.id === b.dataset.covdocs);
    if (doc) cfOpenDoc(doc.id, doc.file_type);
  }));
}

function cfPolicyCard(p, owner) {
  const f = p.fields || {}, cur = p.status !== "replaced";
  return `<div class="card panel cf-policy ${cur ? "" : "off"}"><div class="vt-top"><h3>${esc(p.name)}</h3>
      ${cur ? cfBadge(p.st) : '<span class="badge off">Replaced</span>'}<span class="muted small">${p.entity_name ? `Company: ${esc(p.entity_name)}` : esc(p.location_name)}</span></div>
    <div class="vt-grid"><div><span>Insurer</span>${esc(f.insurer)}</div><div><span>Policy number</span>${esc(p.number) || "—"}</div>
      <div><span>Policy period</span>${cfDate(p.issue_date)} to ${cfDate(f.period_end)}</div><div><span>Renewal</span>${cfDate(p.due_date)}</div>
      <div><span>Premium</span>${esc(f.premium) || "—"}</div><div><span>Broker</span>${esc(f.broker_name) || "—"} ${esc(f.broker_contact)}</div>
      ${f.claims_contact ? `<div><span>Claims line</span>${esc(f.claims_contact)}</div>` : ""}</div>
    <h4>Coverages</h4>
    ${p.coverages.length ? `<div class="table-wrap"><table class="cards cf-cov"><thead><tr><th>Coverage</th><th>Limit</th><th>Deductible</th>
      <th>Conditions and notes</th><th>Who to call and claim steps</th><th></th></tr></thead><tbody>
      ${p.coverages.map((c) => `<tr><td data-label="Coverage"><b>${esc(c.name)}</b><br>${c.confirmed ? '<span class="badge cf-ok">Confirmed</span>'
          : '<span class="badge cf-soon">Unconfirmed</span>'}</td>
        <td data-label="Limit">${esc(c.limit) || "—"}</td><td data-label="Deductible"><b>${esc(c.deductible) || "—"}</b></td>
        <td data-label="Conditions">${esc(c.notes) || '<span class="muted">—</span>'}${c.source_text && !c.confirmed ? `<span class="cf-line">Read from: “${esc(c.source_text)}”</span>` : ""}
          ${c.doc_ids.map((id) => { const doc = p.docs.find((x) => x.id === id); return doc ? `<br><button class="btn small ghost" type="button" data-covdocs="${esc(id)}" data-pol="${esc(p.id)}">${esc(doc.title)}</button>` : ""; }).join("")}</td>
        <td data-label="Who to call">${esc(c.who_to_call) || '<span class="muted">—</span>'}${c.claim_steps ? `<span class="cf-line">${esc(c.claim_steps)}</span>` : ""}</td>
        <td class="row-actions">${owner && cur ? `<button class="btn small ${c.confirmed ? "ghost" : "primary"}" type="button" data-cov="${esc(c.id)}" data-pol="${esc(p.id)}">${c.confirmed ? "Edit" : "Check and confirm"}</button>` : ""}</td></tr>`).join("")}
      </tbody></table></div>` : '<p class="muted small">No coverage lines yet.</p>'}
    <h4>Documents</h4>${cfDocList(p.docs, { remove: owner && cur })}
    <div class="row-actions left">${owner && cur ? `<button class="btn small ghost" type="button" data-addcov="${esc(p.id)}">+ Coverage line</button>
      <button class="btn small ghost" type="button" data-adddoc="${esc(p.id)}">+ Document</button>
      <button class="btn small ghost" type="button" data-renew="${esc(p.id)}">Renew</button>` : ""}
      <button class="btn small ghost" type="button" data-item="${esc(p.id)}">History</button></div></div>`;
}

function cfPolicyDialog(old, ins) {
  const f = old?.fields || {};
  const l = cfLoc();
  let suggested = [];
  const d = cfDialog(old ? `Renew ${old.name}` : "Add an insurance policy", `
    ${!old && ins.entity_id ? `<label class="span2">Held by<select name="place"><option value="loc">${esc(l.name)} (this location)</option>
      <option value="entity">${esc(ins.entity_name)} (the company, for all its locations)</option></select></label>` : ""}
    ${cfFileField("The policy (a PDF can be read for you)")}
    <p class="span2 muted small" data-read></p>
    ${cfIn("insurer", "Insurer", f.insurer, 'required maxlength="200"')}${cfIn("number", "Policy number", "", 'maxlength="120"')}
    ${cfDateIn("period_start", "Policy period start")}${cfDateIn("period_end", "Policy period end")}
    ${cfDateIn("renewal_date", "Renewal date", "", "required")}${cfIn("premium", "Premium", "", 'maxlength="40"')}
    ${cfIn("broker_name", "Broker", f.broker_name, 'maxlength="200"')}${cfIn("broker_contact", "Broker phone or email", f.broker_contact, 'maxlength="300"')}
    ${cfIn("claims_contact", 'Claims line <span class="opt">(optional)</span>', f.claims_contact, 'class="span2" maxlength="300"')}
    <div class="span2" data-sugg></div>
    ${old ? '<p class="muted small span2">The old policy is kept as Replaced. If no coverages are read from the new policy, the old lines are copied over as Unconfirmed, to check against it.</p>' : ""}`,
  async (form) => {
    const entity = form.querySelector("[name=place]")?.value === "entity";
    const keep = [...form.querySelectorAll("[data-keep]")].filter((c) => c.checked).map((c) => suggested[+c.dataset.keep]);
    const body = { location_id: entity ? null : (old ? old.location_id : CF.loc) || null,
      entity_id: entity ? ins.entity_id : old?.entity_id || null, insurer: cfVal(form, "insurer"),
      number: cfVal(form, "number"), period_start: cfVal(form, "period_start") || null,
      period_end: cfVal(form, "period_end") || null, renewal_date: cfVal(form, "renewal_date") || null,
      premium: cfVal(form, "premium"), broker_name: cfVal(form, "broker_name"), broker_contact: cfVal(form, "broker_contact"),
      claims_contact: cfVal(form, "claims_contact"), file_id: cfVal(form, "file_id"),
      coverages: keep.map((c) => ({ ...c, suggested: true, confirmed: false })) };
    if (!body.location_id && !body.entity_id) body.location_id = CF.loc;
    await api(`/api/compliance/policies${old ? `?renew_of=${old.id}` : ""}`, { method: "POST", body });
    return old ? "Policy renewed" : "Policy added";
  }, { wide: true });
  const form = d.querySelector("form");
  cfWireFile(form, "policy", (r) => {
    const note = form.querySelector("[data-read]");
    const set = (k, v) => { const i = form.querySelector(`[name=${k}]`); if (i && v && !i.value) { i.value = v; i.classList.add("suggested"); } };
    const fl = r.fields || {};
    set("insurer", fl.insurer); set("number", fl.number); set("period_start", fl.period_start);
    set("period_end", fl.period_end); set("renewal_date", fl.period_end); set("premium", fl.premium); set("broker_name", fl.broker_name);
    suggested = r.coverages || [];
    note.innerHTML = r.problem ? `<span class="warn-text">${esc(r.problem)}</span>` : suggested.length || Object.keys(fl).length
      ? "Read from the policy: the highlighted fields and the coverages below are <b>suggestions</b>. Check each against the policy." : "";
    form.querySelector("[data-sugg]").innerHTML = suggested.length ? `<b>Coverages found</b> <span class="muted small">(saved as Unconfirmed; untick any that are wrong)</span>
      <table class="cf-sugg"><tbody>${suggested.map((c, i) => `<tr><td><label class="check"><input type="checkbox" data-keep="${i}" checked> ${esc(c.name)}</label></td>
        <td>Limit ${esc(c.limit) || "—"}</td><td>Deductible ${esc(c.deductible) || "—"}</td><td class="small muted">${esc(c.notes)}</td></tr>`).join("")}</tbody></table>` : "";
  });
}

function cfCoverageDialog(p, c) {
  const v = c || {};
  cfDialog(c ? `${c.name}` : "Add a coverage line", `
    ${cfIn("name", "Coverage", v.name, 'required maxlength="120" placeholder="e.g. Equipment breakdown"')}
    <span></span>${cfIn("limit", "Limit", v.limit, 'maxlength="120"')}${cfIn("deductible", "Deductible", v.deductible, 'maxlength="120"')}
    <label class="span2">Conditions, exclusions, what is covered<textarea name="notes" rows="2" maxlength="2000">${esc(v.notes)}</textarea></label>
    <label class="span2">Who to call<textarea name="who_to_call" rows="2" maxlength="2000">${esc(v.who_to_call)}</textarea></label>
    <label class="span2">Claim steps<textarea name="claim_steps" rows="3" maxlength="4000">${esc(v.claim_steps)}</textarea></label>
    ${v.source_text ? `<p class="span2 muted small">Read from the policy: “${esc(v.source_text)}”</p>` : ""}
    <label class="check span2"><input type="checkbox" name="confirmed" ${v.confirmed || !c ? "checked" : ""}> I checked these figures against the policy (Confirmed)</label>
    ${c ? `<div class="span2 row-actions left"><button class="btn small ghost" type="button" data-attach>Attach a document to this line</button>
      <button class="btn small danger-ghost" type="button" data-drop>Take this line off</button></div>` : ""}`,
  async (f) => {
    const body = { name: cfVal(f, "name"), limit: cfVal(f, "limit"), deductible: cfVal(f, "deductible"), notes: cfVal(f, "notes"),
      who_to_call: cfVal(f, "who_to_call"), claim_steps: cfVal(f, "claim_steps"), confirmed: f.querySelector("[name=confirmed]").checked };
    if (c) await api(`/api/compliance/coverages/${c.id}`, { method: "PUT", body });
    else await api(`/api/compliance/policies/${p.id}/coverages`, { method: "POST", body });
    return "Coverage saved";
  }, { wide: true });
  const d = document.querySelector("dialog[open]");
  d.querySelector("[data-attach]")?.addEventListener("click", () => { d.close(); cfAddDoc(p, { coverage: c.id,
    types: ["wording", "endorsement", "deductible_schedule", "other"] }); });
  d.querySelector("[data-drop]")?.addEventListener("click", async () => {
    if (!confirm(`Take ${c.name} off this policy? It stays in the history.`)) return;
    try { await api(`/api/compliance/coverages/${c.id}/remove`, { method: "POST" }); d.close(); cfRedraw(); } catch (ex) { cfFail(ex); }
  });
}

/* ---------- Tax filings ---------- */
async function cfTax(body) {
  const d = await api(`/api/compliance/tax?location_id=${CF.loc}`);
  const has = (t) => d.setups.some((s) => s.tax === t && s.active);
  const e = d.entity;
  body.innerHTML = `
    ${e ? `<p class="muted">Company: <b>${esc(e.legal_name)}</b>${e.business_number ? ` · BN ${esc(e.business_number)}` : ""}${e.accountant_name
      ? ` · Accountant: ${esc(e.accountant_name)} ${esc(e.accountant_contact)}` : ""}</p>`
      : `<p class="note warn">This location is not linked to its company yet. ${cfLoc().role === "owner" ? "Add or choose the company under <a href=\"#compliance/registry\">Corporate registry</a>." : "The owner links it under Corporate registry."}</p>`}
    <h2>GST and PST</h2>
    <p class="muted small">Due dates are suggested from the rule in the set-up. Change any of them to the date on the CRA or
      Saskatchewan schedule, as confirmed by the accountant. A filing is Filed only once its confirmation is uploaded with the
      filed date and confirmation number.</p>
    ${d.can_setup && e ? `<div class="toolbar">${!has("gst") ? '<button class="btn primary" type="button" data-setup="gst">Set up GST</button>' : ""}
      ${!has("pst") ? `<button class="btn ${d.location.needs_pst ? "primary" : "ghost"}" type="button" data-setup="pst">Set up PST${d.location.needs_pst ? "" : " (Saskatchewan)"}</button>` : ""}</div>` : ""}
    ${d.setups.length ? d.setups.map((s) => cfSetupCard(s, d)).join("") : `<div class="table-wrap"><div class="empty">GST${d.location.needs_pst ? " and PST" : ""} not set up yet.</div></div>`}
    ${d.setups.length ? `<label class="check"><input type="checkbox" id="cf-allp" ${CF.showAllPeriods ? "checked" : ""}> Show every period</label>` : ""}
    <h2>Year-end (T2 and related)</h2>
    ${e ? (e.fiscal_year_end ? d.year_ends.map((y) => cfYearCard(y, d)).join("") + (d.can_setup && d.year_ends.length
      ? '<button class="btn ghost" type="button" id="cf-prevyear">+ Also track the year before</button>' : "") : `<p class="note warn">The fiscal year-end is not set for ${esc(e.legal_name)}. ${d.can_setup ? "Set it under Corporate registry." : ""}</p>`) : ""}`;
  cfWireDocs(body);
  $("#cf-allp", body)?.addEventListener("change", (ev) => { CF.showAllPeriods = ev.target.checked; cfRedraw(); });
  body.querySelectorAll("[data-setup]").forEach((b) => b.addEventListener("click", () => cfSetupDialog(b.dataset.setup, null)));
  body.querySelectorAll("[data-chsetup]").forEach((b) => b.addEventListener("click", () =>
    cfSetupDialog(null, d.setups.find((s) => s.id === b.dataset.chsetup))));
  const all = [...d.setups.flatMap((s) => s.periods), ...d.year_ends.flatMap((y) => y.filings)];
  const find = (id) => all.find((x) => x.id === id);
  body.querySelectorAll("[data-filed]").forEach((b) => b.addEventListener("click", () => cfFiledDialog(find(b.dataset.filed))));
  body.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => cfEditItem(find(b.dataset.edit))));
  body.querySelectorAll("[data-adddoc]").forEach((b) => b.addEventListener("click", () => cfAddDoc(find(b.dataset.adddoc))));
  body.querySelectorAll("[data-item]").forEach((b) => b.addEventListener("click", () => cfItem(b.dataset.item)));
  body.querySelectorAll("[data-addfiling]").forEach((b) => b.addEventListener("click", () => cfDialog("Another year-end filing", `
    ${cfIn("name", "Filing", "", 'required maxlength="150" placeholder="e.g. T5 slips"')}${cfDateIn("due_date", "Due date", "", "required")}`,
  async (f) => { await api(`/api/compliance/year-ends/${b.dataset.addfiling}/filings`, { method: "POST", body: { name: cfVal(f, "name"), due_date: cfVal(f, "due_date") } }); return "Filing added"; })));
  $("#cf-prevyear", body)?.addEventListener("click", () => {
    const last = d.year_ends[d.year_ends.length - 1];
    const prev = new Date(last.due_date + "T12:00"); prev.setFullYear(prev.getFullYear() - 1);
    const iso = prev.toLocaleDateString("en-CA");
    if (!confirm(`Also track the year ended ${cfDate(iso)}?`)) return;
    api(`/api/compliance/companies/${e.id}/year-ends`, { method: "POST", body: { year_end: iso } }).then(cfRedraw, cfFail);
  });
}

function cfFilingActions(it, d) {
  const filing = ["gst", "pst", "t2", "payroll_slips", "year_end_other"].includes(it.kind);
  return `${d.can_file && filing && it.status !== "filed" ? `<button class="btn small primary" type="button" data-filed="${esc(it.id)}">Mark filed</button>` : ""}
    ${d.can_file ? `<button class="btn small ghost" type="button" data-adddoc="${esc(it.id)}">+ Document</button>` : ""}
    ${d.can_setup ? `<button class="btn small ghost" type="button" data-edit="${esc(it.id)}">${it.kind === "fin_statements" ? "Dates" : "Change dates"}</button>` : ""}
    <button class="btn small ghost" type="button" data-item="${esc(it.id)}">Details</button>`;
}

function cfSetupCard(s, d) {
  const open = s.periods.filter((p) => p.status === "open").sort((a, b) => a.due_date.localeCompare(b.due_date));
  const filed = s.periods.filter((p) => p.status === "filed");
  const shown = CF.showAllPeriods ? [...open, ...filed] : [...open.filter((p) => p.st.bucket !== "ok"),
    ...open.filter((p) => p.st.bucket === "ok").slice(0, 2), ...filed.slice(0, 3)];
  const rule = s.due_day ? `the ${s.due_day}${["th", "st", "nd", "rd"][s.due_day % 10 > 3 || [11, 12, 13].includes(s.due_day) ? 0 : s.due_day % 10]} of the month`
    : "the last day of the month";
  return `<div class="card panel"><div class="vt-top"><h3>${esc(s.tax_name)}</h3><span class="muted small">${esc(s.frequency)} · due ${s.due_months} month${s.due_months === 1 ? "" : "s"}
      after the period, on ${rule}${s.account_number ? ` · Account ${esc(s.account_number)}` : ""}</span><span class="grow"></span>
      ${d.can_setup ? `<button class="btn small ghost" type="button" data-chsetup="${esc(s.id)}">Change set-up</button>` : ""}</div>
    <div class="table-wrap"><table class="cards"><thead><tr><th>Period</th><th>Due</th><th>Status</th><th>Filed</th><th>Documents</th><th></th></tr></thead><tbody>
    ${shown.map((p) => `<tr><td data-label="Period">${cfDate(p.fields.period_start)} to ${cfDate(p.fields.period_end)}</td>
      <td data-label="Due">${cfDate(p.due_date)}${p.fields.payment_due && p.fields.payment_due !== p.due_date ? `<span class="cf-line">Payment ${cfDate(p.fields.payment_due)}</span>` : ""}</td>
      <td data-label="Status">${cfBadge(p.st)}</td>
      <td data-label="Filed">${p.done_date ? `${cfDate(p.done_date)}<span class="cf-line">No. ${esc(p.number)}</span>` : "—"}</td>
      <td data-label="Documents">${cfDocList(p.docs, { empty: "—", compact: true })}</td>
      <td class="row-actions">${cfFilingActions(p, d)}</td></tr>`).join("")}</tbody></table></div></div>`;
}

function cfYearCard(y, d) {
  return `<div class="card panel"><div class="vt-top"><h3>${esc(y.name)}</h3>
      ${y.st.days != null && y.st.days >= 0 ? `<span class="muted small">Year-end ${cfDays(y.st)}</span>` : ""}<span class="grow"></span>
      ${d.can_setup ? `<button class="btn small ghost" type="button" data-addfiling="${esc(y.id)}">+ Other filing</button>
` : ""}</div>
    <div class="table-wrap"><table class="cards"><thead><tr><th>Filing</th><th>Due</th><th>Status</th><th>Filed or done</th><th>Documents</th><th></th></tr></thead><tbody>
    ${y.filings.map((k) => `<tr><td data-label="Filing"><b>${esc(k.name)}</b></td>
      <td data-label="Due">${k.kind === "fin_statements" ? (k.due_date ? cfDate(k.due_date) : "—")
        : cfDate(k.due_date)}${k.fields.balance_due ? `<span class="cf-line">Balance due ${cfDate(k.fields.balance_due)}${k.fields.balance_paid_date ? " (paid)" : ""}</span>` : ""}</td>
      <td data-label="Status">${cfBadge(k.st)}</td>
      <td data-label="Filed">${k.kind === "fin_statements" ? `Prepared ${cfDate(k.fields.prepared_date)}<span class="cf-line">Approved ${cfDate(k.fields.approved_date)}</span>`
        : k.done_date ? cfDate(k.done_date) : "—"}</td>
      <td data-label="Documents">${cfDocList(k.docs, { empty: "—", compact: true })}</td>
      <td class="row-actions">${cfFilingActions(k, d)}</td></tr>`).join("")}</tbody></table></div>
    <p class="muted small">When filed, upload the filed return, the filing confirmation and, when it comes, the Notice of Assessment.</p></div>`;
}

function cfSetupDialog(tax, s) {
  const t = s ? s.tax : tax;
  const defMonths = s ? s.due_months : 1, defDay = s ? s.due_day : (t === "pst" ? 20 : 0);
  cfDialog(s ? `Change ${s.tax_name}` : `Set up ${CF.ov.taxes[t]}`, `
    <label>How often it is filed<select name="frequency">${CF.ov.frequencies.map((x) => `<option ${s?.frequency === x ? "selected" : ""}>${x}</option>`).join("")}</select></label>
    ${cfDateIn("period_end", s ? "End of the first period under the new set-up" : "End of the current (or last) period", "", "required")}
    <label>Due, months after the period ends<input name="due_months" type="number" min="0" max="12" value="${defMonths}"></label>
    <label>On day <span class="opt">(0 = the last day of that month)</span><input name="due_day" type="number" min="0" max="31" value="${defDay}"></label>
    ${cfIn("account_number", 'Account number <span class="opt">(optional)</span>', s?.account_number || "", 'class="span2" maxlength="60"')}
    <p class="muted small span2">${t === "pst" ? "Saskatchewan PST is usually due on the 20th of the month after the period."
      : "GST is usually due one month after the period ends (3 months for annual filers)."} Check with your accountant.
      ${s ? " Future periods nobody has worked on are rebuilt. Past and filed periods are kept." : ""}</p>`,
  async (f) => {
    const body = { location_id: CF.loc, tax: t, frequency: cfVal(f, "frequency"), period_end: cfVal(f, "period_end"),
      due_months: +cfVal(f, "due_months"), due_day: +cfVal(f, "due_day"), account_number: cfVal(f, "account_number") };
    if (s) await api(`/api/compliance/tax-setups/${s.id}`, { method: "PUT", body });
    else await api("/api/compliance/tax-setups", { method: "POST", body });
    return "Saved. The filing periods and their reminders are ready.";
  });
  const f = document.querySelector("dialog[open] form");
  f.querySelector("[name=frequency]").addEventListener("change", (e) => {
    if (t === "gst") f.querySelector("[name=due_months]").value = e.target.value === "annual" ? 3 : 1;
  });
}

function cfFiledDialog(it) {
  const sales = ["gst", "pst"].includes(it.kind), reg = it.kind === "registry_annual";
  cfDialog(`Mark filed: ${it.name}`, `
    ${cfDateIn("filed_date", "Filed on", today(), `required max="${today()}"`)}
    ${reg ? "<span></span>" : cfIn("confirmation_number", sales ? "Confirmation number" : 'Confirmation number <span class="opt">(optional)</span>', "", 'maxlength="120"')}
    ${reg ? "" : `<label>Document<select name="doc_type"><option value="confirmation">Filing confirmation</option><option value="return">Filed return</option></select></label>`}
    ${sales ? cfDateIn("paid_date", 'Paid on <span class="opt">(optional)</span>') : ""}
    ${cfFileField(reg ? "The annual filing" : "The filing confirmation or filed return")}
    <label class="span2">Notes <span class="opt">(optional)</span><input name="notes" maxlength="2000"></label>
    ${reg ? '<p class="muted small span2">The next annual filing is then due a year after this one.</p>' : ""}`,
  async (f) => {
    await api(`/api/compliance/items/${it.id}/filed`, { method: "POST", body: { filed_date: cfVal(f, "filed_date"),
      confirmation_number: cfVal(f, "confirmation_number"), doc_type: cfVal(f, "doc_type") || "confirmation",
      paid_date: cfVal(f, "paid_date") || null, file_id: cfVal(f, "file_id"), notes: cfVal(f, "notes") } });
    return "Filing recorded";
  });
  cfWireFile(document.querySelector("dialog[open] form"));
}

/* ---------- Corporate registry ---------- */
async function cfRegistry(body) {
  const d = await api("/api/compliance/companies");
  body.innerHTML = `<div class="toolbar"><p class="muted grow">One entry per corporation. Tax filings, the year-end and the
      registry belong to the company; link each location to the company that holds it.</p>
      ${d.can_add ? '<button class="btn primary" type="button" id="cf-addco">+ Add company</button>' : ""}</div>
    ${d.companies.length ? d.companies.map((e) => cfCompanyCard(e)).join("")
      : `<div class="table-wrap"><div class="empty">No company yet.${d.can_add ? " Add the corporation that holds this location." : ""}</div></div>`}`;
  cfWireDocs(body);
  $("#cf-addco", body)?.addEventListener("click", () => cfCompanyDialog(null, d.my_locations));
  const co = (id) => d.companies.find((e) => e.id === id);
  body.querySelectorAll("[data-editco]").forEach((b) => b.addEventListener("click", () => cfCompanyDialog(co(b.dataset.editco), d.my_locations)));
  body.querySelectorAll("[data-regfiled]").forEach((b) => b.addEventListener("click", () => cfFiledDialog(co(b.dataset.regfiled).registry)));
  body.querySelectorAll("[data-regdoc]").forEach((b) => b.addEventListener("click", () => cfAddDoc(co(b.dataset.regdoc).registry)));
  body.querySelectorAll("[data-item]").forEach((b) => b.addEventListener("click", () => cfItem(b.dataset.item)));
}

function cfCompanyCard(e) {
  const r = e.registry;
  const ye = e.fiscal_year_end ? new Date(`2024-${e.fiscal_year_end}T12:00`).toLocaleDateString(undefined, { month: "long", day: "numeric" }) : "—";
  return `<div class="card panel"><div class="vt-top"><h3>${esc(e.legal_name)}</h3>${r ? cfBadge(r.st) : ""}
      <span class="muted small">${e.operating_name ? "Operating as " + esc(e.operating_name) : ""}</span></div>
    <div class="vt-grid"><div><span>Corporation number</span>${esc(e.corporation_number) || "—"}</div>
      <div><span>Business number (CRA)</span>${esc(e.business_number) || "—"}</div><div><span>Registry</span>${esc(e.registered_with) || "—"}</div>
      <div><span>Annual filing due</span>${r ? cfDate(r.due_date) : "—"}</div><div><span>Fiscal year-end</span>${ye}</div>
      <div><span>Accountant</span>${esc(e.accountant_name) || "—"} ${esc(e.accountant_contact)}</div>
      <div><span>Registered office</span>${esc(e.registered_office) || "—"}</div><div><span>Directors</span>${esc(e.directors) || "—"}</div>
      <div><span>Officers</span>${esc(e.officers) || "—"}</div><div><span>Locations</span>${e.locations.map((l) => esc(l.name)).join(", ") || "—"}</div></div>
    ${e.can_view_registry ? `<h4>Corporate records</h4>${cfDocList(r?.docs, { remove: e.can_edit, empty: "No documents yet (certificate of incorporation, articles, bylaws, annual filings, minute book)." })}` : ""}
    <div class="row-actions left">${e.can_edit ? `<button class="btn small ghost" type="button" data-editco="${esc(e.id)}">Edit details</button>
      <button class="btn small primary" type="button" data-regfiled="${esc(e.id)}">Record annual filing</button>
      <button class="btn small ghost" type="button" data-regdoc="${esc(e.id)}">+ Document</button>` : ""}
      ${r ? `<button class="btn small ghost" type="button" data-item="${esc(r.id)}">History</button>` : ""}</div></div>`;
}

function cfCompanyDialog(e, mine) {
  const v = e || {};
  const [mm, dd] = (v.fiscal_year_end || "-").split("-");
  const months = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const leadRows = Object.entries(CF.ov.lead).filter(([, x]) => x.scope !== "location");
  cfDialog(e ? `Edit ${e.legal_name}` : "Add a company", `
    ${cfIn("legal_name", "Legal name", v.legal_name, 'required maxlength="200"')}${cfIn("operating_name", 'Operating name <span class="opt">(optional)</span>', v.operating_name, 'maxlength="200"')}
    ${cfIn("corporation_number", "Corporation number", v.corporation_number, 'maxlength="60"')}${cfIn("business_number", "Business number (CRA)", v.business_number, 'maxlength="40"')}
    ${cfIn("registered_with", "Registry", v.registered_with, 'maxlength="80" placeholder="e.g. Alberta, Saskatchewan or Federal"')}
    ${cfDateIn("annual_filing_due", "Next annual filing due", e?.registry?.due_date || "")}
    <label class="span2">Registered office<textarea name="registered_office" rows="2" maxlength="2000">${esc(v.registered_office)}</textarea></label>
    <label>Directors<textarea name="directors" rows="2" maxlength="2000">${esc(v.directors)}</textarea></label>
    <label>Officers<textarea name="officers" rows="2" maxlength="2000">${esc(v.officers)}</textarea></label>
    <label>Fiscal year-end: month<select name="ye_month"><option value="">—</option>${months.map((m, i) =>
      `<option value="${String(i + 1).padStart(2, "0")}" ${mm === String(i + 1).padStart(2, "0") ? "selected" : ""}>${m}</option>`).join("")}</select></label>
    <label>Day<input name="ye_day" type="number" min="1" max="31" value="${dd ? +dd : ""}"></label>
    ${cfIn("accountant_name", "Accountant", v.accountant_name, 'maxlength="200"')}${cfIn("accountant_contact", "Accountant phone or email", v.accountant_contact, 'maxlength="300"')}
    ${mine.length ? `<fieldset class="span2"><legend>Locations this company holds</legend>${mine.map((l) => `<label class="check"><input type="checkbox" name="loc" value="${esc(l.id)}"
      ${(e ? e.locations.some((x) => x.id === l.id) : l.id === CF.loc) ? "checked" : ""}> ${esc(l.name)}${l.entity_id && l.entity_id !== e?.id ? ' <span class="muted small">(now with another company)</span>' : ""}</label>`).join("")}</fieldset>` : ""}
    <details class="span2"><summary>Reminder lead times for this company</summary><div class="grid">${leadRows.map(([k, x]) =>
      `<label>${esc(x.label)} <span class="opt">(days; default ${x.days})</span><input type="number" min="0" max="730" name="lead_${k}" value="${esc((v.lead_days || {})[k] ?? x.days)}"></label>`).join("")}</div></details>
    <label class="span2">Notes <span class="opt">(optional)</span><textarea name="notes" rows="2" maxlength="2000">${esc(v.notes)}</textarea></label>
    ${e ? '<p class="muted small span2">Update the directors, officers and addresses whenever they change at the registry. Every change is kept in the history.</p>' : ""}`,
  async (f) => {
    const m = cfVal(f, "ye_month"), day = cfVal(f, "ye_day");
    const lead = {};
    leadRows.forEach(([k]) => { lead[k] = cfVal(f, "lead_" + k); });
    const body = { fiscal_year_end: m && day ? `${m}-${String(day).padStart(2, "0")}` : "",
      annual_filing_due: cfVal(f, "annual_filing_due") || null, lead_days: lead,
      location_ids: [...f.querySelectorAll("[name=loc]")].filter((c) => c.checked).map((c) => c.value) };
    ["legal_name", "operating_name", "corporation_number", "business_number", "registered_with", "registered_office",
      "directors", "officers", "accountant_name", "accountant_contact", "notes"].forEach((k) => { body[k] = cfVal(f, k); });
    if (e) await api(`/api/compliance/companies/${e.id}`, { method: "PUT", body });
    else await api("/api/compliance/companies", { method: "POST", body });
    return "Company saved";
  }, { wide: true });
}

/* ---------- Reminders ---------- */
async function cfReminders(body) {
  const rows = await api("/api/compliance/reminders");
  body.innerHTML = `<div class="toolbar"><p class="muted grow">Reminders come at each item's lead time, then again closer to the
      date, on the day, and every day once it is late, until it is renewed or done.</p>
      ${rows.some((r) => !r.read) ? '<button class="btn ghost" type="button" id="cf-readall">Mark all read</button>' : ""}</div>
    ${rows.length ? `<ul class="log cf-rem">${rows.map((r) => {
      const s = r.service, p = s?.provider || {};
      return `<li class="${r.read ? "" : "unread"}"><span class="muted small">${when(r.at)}</span><span>
        ${r.read ? "" : '<span class="badge cf-soon">New</span> '}${r.fixed ? '<span class="badge cf-ok">Done since</span> ' : ""}${esc(r.message)}
        <span class="cf-line">${esc(CF.ov.folders[r.folder])}</span>
        ${s ? `<span class="cf-line">Due ${cfDate(s.due_date)} · last done ${cfDate(s.last_done)} · Provider: ${p.company ? `${esc(p.company)}${p.contact ? ", " + esc(p.contact) : ""}
          ${p.phone ? `· <a href="tel:${esc(p.phone.replace(/[^0-9+]/g, ""))}">${esc(p.phone)}</a>` : ""} ${p.email ? `· <a href="mailto:${esc(p.email)}">${esc(p.email)}</a>` : ""}` : "not entered"}
          ${s.last_doc_id ? ` · <a href="#" data-lastrep="${esc(s.last_doc_id)}">last report</a>` : ""}</span>
          ${s.ec_primary?.company ? `<span class="cf-line">To book: ${esc(s.ec_primary.company)}${s.ec_primary.phone ? ` · <a href="tel:${esc(s.ec_primary.phone.replace(/[^0-9+]/g, ""))}">${esc(s.ec_primary.phone)}</a>` : ""}
            (Primary in Emergency Contacts)</span>` : ""}` : ""}</span></li>`;
    }).join("")}</ul>` : '<div class="table-wrap"><div class="empty">No reminders.</div></div>'}`;
  body.querySelectorAll("[data-lastrep]").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); cfOpenDoc(a.dataset.lastrep); }));
  $("#cf-readall", body)?.addEventListener("click", async () => {
    try { await api("/api/compliance/reminders/read", { method: "POST", body: { all: true } }); cfRedraw(); } catch (ex) { cfFail(ex); }
  });
  const unread = rows.filter((r) => !r.read).map((r) => r.id);
  if (unread.length) api("/api/compliance/reminders/read", { method: "POST", body: { ids: unread } }).catch(() => {});
}

/* ---------- Records ---------- */
async function cfRecords(body) {
  const r = CF.rec;
  const q = new URLSearchParams({ location_id: r.location_id || "", entity_id: r.entity_id || "", folder: r.folder || "",
    since: r.since || "", until: r.until || "", archived: r.archived ? "true" : "false" }).toString();
  const rows = await api(`/api/compliance/records?${q}`);
  body.innerHTML = `
    <div class="toolbar cf-filters">
      <select data-f="location_id"><option value="">All locations</option>${CF.ov.locations.map((l) => `<option value="${esc(l.id)}" ${r.location_id === l.id ? "selected" : ""}>${esc(l.name)}</option>`).join("")}</select>
      <select data-f="entity_id"><option value="">All companies</option>${CF.ov.entities.map((e) => `<option value="${esc(e.id)}" ${r.entity_id === e.id ? "selected" : ""}>${esc(e.legal_name)}</option>`).join("")}</select>
      <select data-f="folder"><option value="">All folders</option>${Object.entries(CF.ov.folders).map(([k, v]) => `<option value="${k}" ${r.folder === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>
      <label class="small">From <input type="date" data-f="since" value="${esc(r.since || "")}"></label>
      <label class="small">To <input type="date" data-f="until" value="${esc(r.until || "")}"></label>
      <label class="check"><input type="checkbox" data-f="archived" ${r.archived ? "checked" : ""}> Include archived versions</label>
      <span class="grow"></span><button class="btn ghost" type="button" id="cf-csv">Download (CSV)</button></div>
    <div class="table-wrap"><table class="cards"><thead><tr><th>Uploaded</th><th>Folder</th><th>Item</th><th>Document</th><th>Dates</th><th>State</th><th></th></tr></thead><tbody>
    ${rows.map((d) => `<tr class="${d.current ? "" : "off"}"><td data-label="Uploaded">${when(d.uploaded_at)}<span class="cf-line">${esc(d.uploaded_by_name)}</span></td>
      <td data-label="Folder">${esc(d.folder_name)}</td><td data-label="Item"><b>${esc(d.item_name)}</b><span class="cf-line">${esc(d.who)}</span></td>
      <td data-label="Document">${esc(d.title)}<span class="cf-line">${esc(d.type_name)}${d.number ? " · No. " + esc(d.number) : ""}</span></td>
      <td data-label="Dates">${d.issue_date ? cfDate(d.issue_date) : ""}${d.expiry_date ? " → " + cfDate(d.expiry_date) : ""}</td>
      <td data-label="State">${d.current ? '<span class="badge cf-ok">Current</span>' : `<span class="badge off">Archived</span><span class="cf-line">${esc(d.archived_reason || "")}</span>`}</td>
      <td class="row-actions">${d.has_file ? `<button class="btn small ghost" type="button" data-open="${esc(d.id)}" data-type="${esc(d.file_type)}">Open</button>` : ""}</td></tr>`).join("")
      || '<tr><td colspan="7" class="empty">No documents match.</td></tr>'}</tbody></table></div>
    <p class="muted small">Every version of every document is kept. Opening a document is recorded in its history.</p>`;
  cfWireDocs(body);
  body.querySelectorAll("[data-f]").forEach((i) => i.addEventListener("change", () => {
    r[i.dataset.f] = i.type === "checkbox" ? i.checked : i.value;
    cfRecords(body);
  }));
  $("#cf-csv", body).addEventListener("click", () => cfDownload(`/api/compliance/records.csv?${q}`));
}

/* ---------- Settings (owner) ---------- */
async function cfSettings(body) {
  const s = await api(`/api/compliance/settings/${CF.loc}`);
  const rows = Object.entries(CF.ov.lead).filter(([, x]) => x.scope !== "entity");
  const mgrs = s.people.filter((p) => p.role === "manager"), accts = s.people.filter((p) => p.role === "accountant");
  const tick = (name, p, list, disabled = false) => `<label class="check"><input type="checkbox" name="${name}" value="${esc(p.id)}"
    ${list.includes(p.id) ? "checked" : ""} ${disabled ? "disabled" : ""}> ${esc(p.name)} <span class="muted small">(${esc(p.role)})</span></label>`;
  body.innerHTML = `<form class="card panel grid" id="cf-set">
    <h3 class="span2">Who sees the restricted folders at ${esc(cfLoc().name)}</h3>
    <p class="span2 muted small">Insurance, Tax filings and the Corporate registry are for the owner and Corporate only, unless you give access here.</p>
    <label class="check span2"><input type="checkbox" name="managers_see_insurance" ${s.managers_see_insurance ? "checked" : ""}>
      Managers can view the insurance (coverage, deductibles, who to call)</label>
    <fieldset><legend>Tax filings (view)</legend>${mgrs.map((p) => tick("tax", p, s.tax_people)).join("") || '<span class="muted small">No managers here.</span>'}
      ${accts.map((p) => tick("tax", p, s.tax_people, !s.full_package)).join("")}
      ${accts.length ? `<p class="muted small">An accountant can view and upload in Tax filings only${s.full_package ? "." : " with the full package, which is not on for this brand."}</p>` : ""}</fieldset>
    <fieldset><legend>Corporate registry (view)</legend>${mgrs.map((p) => tick("registry", p, s.registry_people)).join("") || '<span class="muted small">No managers here.</span>'}</fieldset>
    <h3 class="span2">Required staff certificates</h3>
    <div class="span2">${Object.entries(CF.ov.certs).map(([k, n]) => `<label class="check"><input type="checkbox" name="req" value="${k}"
      ${s.required_certs.includes(k) ? "checked" : ""}> ${esc(n)}</label>`).join("")}</div>
    <h3 class="span2">Reminder lead times (days before the date)</h3>
    <p class="span2 muted small">The first reminder. After it, reminders come again closer to the date, on the day, and every day once it is late.
      The company's lead times (year-end and registry) are under Corporate registry → Edit details.</p>
    ${rows.map(([k, x]) => `<label>${esc(x.label)} <span class="opt">(default ${x.days})</span>
      <input type="number" min="0" max="730" name="lead_${k}" value="${esc(s.lead_days[k] ?? x.days)}"></label>`).join("")}
    <p class="error span2" hidden></p>
    <div class="actions span2"><span class="muted small">${s.updated_by_name ? `Last changed by ${esc(s.updated_by_name)}, ${when(s.updated_at)}` : ""}</span>
      <span class="grow"></span><button class="btn primary" type="submit">Save settings</button></div></form>`;
  const f = $("#cf-set", body);
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const list = (n) => [...f.querySelectorAll(`[name=${n}]`)].filter((c) => c.checked).map((c) => c.value);
    const lead = {};
    rows.forEach(([k]) => { lead[k] = f.querySelector(`[name=lead_${k}]`).value; });
    try {
      await api(`/api/compliance/settings/${CF.loc}`, { method: "PUT", body: { lead_days: lead,
        managers_see_insurance: f.managers_see_insurance.checked, tax_people: list("tax"),
        registry_people: list("registry"), required_certs: list("req") } });
      toast("Settings saved");
      cfRedraw();
    } catch (ex) { const err = f.querySelector(".error"); err.textContent = ex.message; err.hidden = false; }
  });
}
