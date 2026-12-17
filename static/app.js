/* Between the Buns admin portal. Plain JavaScript, no build step. */
"use strict";

const $ = (sel, el = document) => el.querySelector(sel);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const state = { me: null, options: null, filter: { q: "", status: "", archived: false } };
let token = localStorage.getItem("btb_token") || "";

/* ---------- API ---------- */
async function api(path, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (token) headers.Authorization = "Bearer " + token;
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(path, { ...opts, headers,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined });
  if (res.status === 401 && path !== "/api/auth/login") {
    signedOut();
    throw new Error("Please sign in again");
  }
  if (!res.ok) {
    let msg = res.statusText;
    try { const j = await res.json(); msg = typeof j.detail === "string" ? j.detail : msg; } catch (_) {}
    throw new Error(msg || "Something went wrong");
  }
  const type = res.headers.get("content-type") || "";
  return type.includes("application/json") ? res.json() : res;
}

function toast(msg, bad = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "show" + (bad ? " bad" : "");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.className = ""), bad ? 5000 : 2500);
}

function when(iso) {
  if (!iso) return "—";
  const d = new Date(iso.endsWith("Z") ? iso : iso + "Z"); // server stores UTC
  return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

/* ---------- Sign in / out ---------- */
async function showLogin() {
  $("#app-view").hidden = true;
  $("#login-view").hidden = false;
  const note = $("#setup-note");
  note.innerHTML = note.dataset.text || (note.dataset.text = note.innerHTML);
  try {
    const h = await fetch("/api/health").then((r) => r.json());
    if (h.problem) note.textContent = "The portal cannot start yet. " + h.problem;
    else if (h.setup_problem) note.append(Object.assign(document.createElement("p"), { textContent: h.setup_problem }));
    note.hidden = !!h.admin_ready && !h.problem;
  } catch (_) {}
  $("#login-form [name=email]").focus();
}

function signedOut() {
  token = "";
  localStorage.removeItem("btb_token");
  state.me = null;
  showLogin();
}

$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target, err = $("#login-error"), btn = f.querySelector("button");
  err.hidden = true;
  btn.disabled = true;
  try {
    const r = await api("/api/auth/login", { method: "POST",
      body: { email: f.email.value, password: f.password.value } });
    token = r.token;
    localStorage.setItem("btb_token", token);
    state.me = r.admin;
    f.reset();
    await start();
  } catch (ex) {
    err.textContent = ex.message;
    err.hidden = false;
  } finally {
    btn.disabled = false;
  }
});

$("#logout").addEventListener("click", async () => {
  try { await api("/api/auth/logout", { method: "POST" }); } catch (_) {}
  signedOut();
});

/* ---------- Routing ---------- */
const views = { locations: viewLocations, admins: viewAdmins, activity: viewActivity, account: viewAccount };

async function route() {
  if (!state.me) return;
  const name = (location.hash || "#locations").slice(1);
  const view = views[name] || viewLocations;
  document.querySelectorAll("#nav a").forEach((a) =>
    a.classList.toggle("active", a.dataset.view === (views[name] ? name : "locations")));
  const box = $("#content");
  try {
    await view(box);
  } catch (ex) {
    box.innerHTML = `<p class="error">${esc(ex.message)}</p>`;
  }
}
window.addEventListener("hashchange", route);

async function start() {
  if (!state.me) state.me = await api("/api/auth/me");
  if (!state.options) state.options = await api("/api/locations/options");
  fillSelect($("#loc-form [name=province]"), state.options.provinces, (k, v) => `${v} (${k})`);
  fillSelect($("#loc-form [name=status]"), state.options.statuses);
  $("#login-view").hidden = true;
  $("#app-view").hidden = false;
  route();
}

function fillSelect(sel, obj, label = (k, v) => v) {
  sel.innerHTML = Object.entries(obj).map(([k, v]) =>
    `<option value="${esc(k)}">${esc(label(k, v))}</option>`).join("");
}

/* ---------- Locations ---------- */
async function viewLocations(box) {
  const f = state.filter;
  const all = await api("/api/locations?archived=" + f.archived);
  const counts = { all: all.length };
  for (const s of Object.keys(state.options.statuses)) counts[s] = all.filter((l) => l.status === s).length;
  const words = f.q.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = all.filter((l) => (!f.status || l.status === f.status) &&
    words.every((w) => [l.name, l.city, l.province, l.address, l.postal_code, l.phone,
      l.contact_name, l.contact_email, l.notes].join(" ").toLowerCase().includes(w)));

  const statChip = (key, label) =>
    `<button class="stat ${f.status === key ? "on" : ""}" data-status="${key}" type="button">
       <b>${counts[key || "all"]}</b><span>${esc(label)}</span></button>`;

  box.innerHTML = `
    <div class="page-head">
      <h1>${f.archived ? "Archived locations" : "Restaurant locations"}</h1>
      <span class="grow"></span>
      <button id="export" class="btn ghost" type="button">Export CSV</button>
      ${f.archived ? "" : `<button id="add-loc" class="btn primary" type="button">+ Add location</button>`}
    </div>
    <div class="stats">
      ${statChip("", f.archived ? "Archived" : "All locations")}
      ${Object.entries(state.options.statuses).map(([k, v]) => statChip(k, v)).join("")}
    </div>
    <div class="toolbar">
      <input id="search" type="search" placeholder="Search name, city, address, contact…" value="${esc(f.q)}">
      <label class="check"><input id="show-archived" type="checkbox" ${f.archived ? "checked" : ""}> Show archived</label>
    </div>
    <div class="table-wrap">${rows.length ? locTable(rows) : `<div class="empty">${emptyText(all.length)}</div>`}</div>`;

  $("#search", box).addEventListener("input", (e) => {
    f.q = e.target.value;
    clearTimeout(viewLocations.t);
    viewLocations.t = setTimeout(async () => {
      await viewLocations(box);
      const s = $("#search", box);
      s.focus();
      s.setSelectionRange(s.value.length, s.value.length);
    }, 200);
  });
  $("#show-archived", box).addEventListener("change", (e) => {
    f.archived = e.target.checked;
    f.status = "";
    viewLocations(box);
  });
  box.querySelectorAll(".stat").forEach((b) => b.addEventListener("click", () => {
    f.status = b.dataset.status;
    viewLocations(box);
  }));
  $("#add-loc", box)?.addEventListener("click", () => openLocation(null));
  $("#export", box).addEventListener("click", exportCsv);
  box.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () =>
    openLocation(all.find((l) => l.id === b.dataset.edit))));
  box.querySelectorAll("[data-restore]").forEach((b) => b.addEventListener("click", async () => {
    try {
      await api(`/api/locations/${b.dataset.restore}/restore`, { method: "POST" });
      toast("Location restored");
      viewLocations(box);
    } catch (ex) { toast(ex.message, true); }
  }));
}

function emptyText(total) {
  if (state.filter.archived) return "No archived locations.";
  if (!total) return "No locations yet. Click <b>+ Add location</b> to add your first restaurant.";
  return "No locations match your search.";
}

function locTable(rows) {
  const st = state.options.statuses;
  const tel = (p) => p.replace(/ ext\. .*/, "").replace(/[^\d+]/g, "");
  return `<table class="cards"><thead><tr>
      <th>Location</th><th>City or town</th><th>Address</th><th>Phone</th><th>Contact</th><th>Status</th><th></th>
    </tr></thead><tbody>
    ${rows.map((l) => `<tr>
      <td data-label="Location"><b>${esc(l.name)}</b>${l.notes ? `<div class="sub">${esc(l.notes.slice(0, 80))}${l.notes.length > 80 ? "…" : ""}</div>` : ""}</td>
      <td data-label="City or town">${esc(l.city)}, ${esc(l.province)}</td>
      <td data-label="Address">${esc(l.address)}${l.postal_code ? `<div class="sub">${esc(l.postal_code)}</div>` : ""}</td>
      <td data-label="Phone"><a href="tel:${esc(tel(l.phone))}">${esc(l.phone)}</a></td>
      <td data-label="Contact">${esc(l.contact_name)}<div class="sub"><a href="mailto:${esc(l.contact_email)}">${esc(l.contact_email)}</a></div></td>
      <td data-label="Status"><span class="badge ${esc(l.status)}">${esc(st[l.status] || l.status)}</span></td>
      <td><div class="row-actions">${l.archived
        ? `<button class="btn small ghost" data-restore="${esc(l.id)}" type="button">Restore</button>`
        : `<button class="btn small ghost" data-edit="${esc(l.id)}" type="button">Edit</button>`}</div></td>
    </tr>`).join("")}</tbody></table>`;
}

const dlg = $("#loc-dialog"), form = $("#loc-form");
let editing = null;

function openLocation(loc) {
  editing = loc;
  form.reset();
  $("#loc-error").hidden = true;
  $("#loc-title").textContent = loc ? "Edit location" : "Add location";
  $("#loc-archive").hidden = !loc;
  const data = loc || { province: "AB", status: "open" };
  for (const el of form.elements) if (el.name && data[el.name] !== undefined) el.value = data[el.name];
  dlg.showModal();
  form.querySelector("[name=name]").focus();
}

dlg.querySelector("[data-close]").addEventListener("click", () => dlg.close());

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = Object.fromEntries(new FormData(form).entries());
  const err = $("#loc-error"), btn = form.querySelector("[type=submit]");
  const missing = [...form.querySelectorAll("[required]")].filter((el) => !el.value.trim());
  if (missing.length) {
    err.textContent = "Please fill in: " + missing.map((el) => el.parentElement.firstChild.textContent.trim()).join(", ");
    err.hidden = false;
    missing[0].focus();
    return;
  }
  btn.disabled = true;
  try {
    if (editing) await api(`/api/locations/${editing.id}`, { method: "PUT", body });
    else await api("/api/locations", { method: "POST", body });
    dlg.close();
    toast(editing ? "Location saved" : "Location added");
    route();
  } catch (ex) {
    err.textContent = ex.message;
    err.hidden = false;
  } finally {
    btn.disabled = false;
  }
});

$("#loc-archive").addEventListener("click", async () => {
  if (!editing || !confirm(`Archive ${editing.name}? It will be hidden from the list. You can restore it later.`)) return;
  try {
    await api(`/api/locations/${editing.id}/archive`, { method: "POST" });
    dlg.close();
    toast("Location archived");
    route();
  } catch (ex) { toast(ex.message, true); }
});

async function exportCsv() {
  try {
    const res = await api("/api/locations/export.csv");
    const url = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"),
      { href: url, download: "between-the-buns-locations.csv" });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (ex) { toast(ex.message, true); }
}

/* ---------- Admins ---------- */
async function viewAdmins(box) {
  const admins = await api("/api/admins");
  box.innerHTML = `
    <div class="page-head"><h1>Admins</h1></div>
    <p class="muted">These people can sign in to this portal and change any location.</p>
    <form id="add-admin" class="card panel">
      <h2>Add an admin</h2>
      <div class="form-row">
        <label>Name<input name="name" required maxlength="200"></label>
        <label>Email<input name="email" type="email" required maxlength="200"></label>
        <label>Temporary password<input name="password" type="text" required minlength="10"
          autocomplete="new-password" placeholder="At least 10 characters"></label>
        <button class="btn primary" type="submit">Add admin</button>
      </div>
      <p class="muted small">Give them the password in person or by phone. They can change it under My account.</p>
    </form>
    <div class="table-wrap"><table class="cards"><thead><tr>
      <th>Name</th><th>Email</th><th>Status</th><th>Last sign-in</th><th></th></tr></thead><tbody>
      ${admins.map((a) => `<tr>
        <td data-label="Name"><b>${esc(a.name)}</b>${a.id === state.me.id ? ' <span class="muted small">(you)</span>' : ""}</td>
        <td data-label="Email"><a href="mailto:${esc(a.email)}">${esc(a.email)}</a></td>
        <td data-label="Status"><span class="badge ${a.active ? "on" : "off"}">${a.active ? "Active" : "Turned off"}</span></td>
        <td data-label="Last sign-in">${esc(when(a.last_login_at))}</td>
        <td><div class="row-actions">
          <button class="btn small ghost" data-reset="${esc(a.id)}" data-name="${esc(a.name)}" type="button">Reset password</button>
          ${a.id === state.me.id ? "" : `<button class="btn small ${a.active ? "danger-ghost" : "ghost"}"
            data-toggle="${esc(a.id)}" data-active="${a.active}" data-name="${esc(a.name)}" type="button">
            ${a.active ? "Turn off" : "Turn on"}</button>`}
        </div></td></tr>`).join("")}
    </tbody></table></div>`;

  $("#add-admin", box).addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      await api("/api/admins", { method: "POST", body: Object.fromEntries(new FormData(f).entries()) });
      toast("Admin added");
      viewAdmins(box);
    } catch (ex) { toast(ex.message, true); }
  });
  box.querySelectorAll("[data-toggle]").forEach((b) => b.addEventListener("click", async () => {
    const on = b.dataset.active === "true";
    if (on && !confirm(`Turn off ${b.dataset.name}? They will be signed out and cannot sign in.`)) return;
    try {
      await api(`/api/admins/${b.dataset.toggle}`, { method: "PATCH", body: { active: !on } });
      toast(on ? "Admin turned off" : "Admin turned on");
      viewAdmins(box);
    } catch (ex) { toast(ex.message, true); }
  }));
  box.querySelectorAll("[data-reset]").forEach((b) => b.addEventListener("click", async () => {
    const pw = prompt(`New password for ${b.dataset.name} (at least 10 characters):`);
    if (!pw) return;
    try {
      await api(`/api/admins/${b.dataset.reset}`, { method: "PATCH", body: { password: pw } });
      toast("Password changed");
    } catch (ex) { toast(ex.message, true); }
  }));
}

/* ---------- Activity log ---------- */
async function viewActivity(box) {
  const rows = await api("/api/audit?limit=300");
  const label = (k) => k.replace(/_/g, " ");
  const diff = (r) => {
    const keys = Object.keys({ ...(r.old || {}), ...(r.new || {}) });
    if (!keys.length || !r.old) return "";
    return `<details><summary>What changed</summary><table>
      <tr><th>Field</th><th>Before</th><th>After</th></tr>
      ${keys.map((k) => `<tr><td>${esc(label(k))}</td><td>${esc(r.old?.[k])}</td><td>${esc(r.new?.[k])}</td></tr>`).join("")}
      </table></details>`;
  };
  box.innerHTML = `
    <div class="page-head"><h1>Activity</h1></div>
    <p class="muted">Every sign-in and every change, newest first.</p>
    <div class="table-wrap">${rows.length ? `<ul class="log">${rows.map((r) => `<li>
      <div class="when">${esc(when(r.at))}</div>
      <div><b>${esc(r.admin_name || "System")}</b> · ${esc(r.summary)}${diff(r)}</div></li>`).join("")}</ul>`
      : `<div class="empty">Nothing yet.</div>`}</div>`;
}

/* ---------- My account ---------- */
async function viewAccount(box) {
  box.innerHTML = `
    <div class="page-head"><h1>My account</h1></div>
    <div class="card panel">
      <p><b>${esc(state.me.name)}</b><br><span class="muted">${esc(state.me.email)}</span></p>
    </div>
    <form id="pw-form" class="card panel">
      <h2>Change my password</h2>
      <div class="form-row">
        <label>Current password<input name="current_password" type="password" required autocomplete="current-password"></label>
        <label>New password<input name="new_password" type="password" required minlength="10" autocomplete="new-password"></label>
        <label>New password again<input name="again" type="password" required autocomplete="new-password"></label>
        <button class="btn primary" type="submit">Change password</button>
      </div>
    </form>`;
  $("#pw-form", box).addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    if (f.new_password.value !== f.again.value) return toast("The two new passwords are not the same", true);
    try {
      await api("/api/auth/password", { method: "POST",
        body: { current_password: f.current_password.value, new_password: f.new_password.value } });
      f.reset();
      toast("Password changed");
    } catch (ex) { toast(ex.message, true); }
  });
}

/* ---------- Start ---------- */
if (token) start().catch(() => signedOut());
else showLogin();
