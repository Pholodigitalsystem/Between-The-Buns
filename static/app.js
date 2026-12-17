/* Between the Buns: admin portal and Phase 1 Task Management. Plain JavaScript, no build step.
   Module screens are in their own files (cash-out.js). */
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
  t.style.whiteSpace = "pre-line";
  t.className = "show" + (bad ? " bad" : "");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.className = ""), bad ? 5000 : 2500);
}

function when(iso) {
  if (!iso) return "—";
  const d = new Date(iso.endsWith("Z") ? iso : iso + "Z"); // server stores UTC
  return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

const money = (v, sign = false) => v == null || v === "" ? "—" :
  (sign && v > 0.004 ? "+" : "") + Number(v).toLocaleString("en-CA", { style: "currency", currency: "CAD" });
const today = () => new Date().toLocaleDateString("en-CA"); // YYYY-MM-DD, this device's time zone
const daysAgo = (n) => { const d = new Date(); d.setDate(d.getDate() - n); return d.toLocaleDateString("en-CA"); };
const niceDate = (iso) => iso ? new Date(iso + "T12:00").toLocaleDateString(undefined,
  { weekday: "short", month: "short", day: "numeric", year: "numeric" }) : "—";

/** A pop-up window. Returns the <dialog>; it removes itself when closed. */
function modal(title, html, { wide = false } = {}) {
  const d = document.createElement("dialog");
  if (wide) d.classList.add("wide");
  d.innerHTML = `<div class="dlg"><div class="dlg-head"><h2>${esc(title)}</h2>
    <button class="x" type="button" aria-label="Close">×</button></div>${html}</div>`;
  document.body.append(d);
  d.querySelector(".x").addEventListener("click", () => d.close());
  d.addEventListener("close", () => d.remove());
  d.showModal();
  return d;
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
const views = { locations: viewLocations, people: viewPeople, "task-management": viewTaskManagement,
  activity: viewActivity, account: viewAccount };
const NAV = [
  { view: "locations", label: "Locations", admin: true },
  { view: "people", label: "People", admin: true },
  { view: "task-management", label: "Task Management" },
  { view: "activity", label: "Activity", admin: true },
  { view: "account", label: "My account" },
];

function homeView() { return state.me.is_admin ? "locations" : "task-management"; }

async function route() {
  if (!state.me) return;
  const [name, ...rest] = (location.hash || "#" + homeView()).slice(1).split("/");
  let view = views[name];
  const navItem = NAV.find((n) => n.view === name);
  if (!view || (navItem && navItem.admin && !state.me.is_admin)) {
    location.replace("#" + homeView());
    return;
  }
  const navName = views[name].module ? "task-management" : name;
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.view === navName));
  const box = $("#content");
  try {
    await view(box, ...rest);
  } catch (ex) {
    box.innerHTML = `<p class="error">${esc(ex.message)}</p>`;
  }
}
window.addEventListener("hashchange", route);

async function start() {
  state.me = await api("/api/auth/me");
  if (!state.options) state.options = await api("/api/locations/options");
  fillSelect($("#loc-form [name=province]"), state.options.provinces, (k, v) => `${v} (${k})`);
  fillSelect($("#loc-form [name=status]"), state.options.statuses);
  $("#nav").innerHTML = NAV.filter((n) => !n.admin || state.me.is_admin)
    .map((n) => `<a href="#${n.view}" data-view="${n.view}">${esc(n.label)}</a>`).join("");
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

/* ---------- People ---------- */
const ROLE_HELP = {
  admin: "Sees every location, sets up locations, people and modules.",
  manager: "Works at the chosen locations; approves cash outs and fixes entries.",
  staff: "Works at the chosen locations; enters cash outs, purchases, wastage and meals.",
};

async function viewPeople(box) {
  const [people, locs] = await Promise.all([api("/api/people"), api("/api/locations")]);
  const locName = Object.fromEntries(locs.map((l) => [l.id, l.name]));
  box.innerHTML = `
    <div class="page-head"><h1>People</h1><span class="grow"></span>
      <button id="add-person" class="btn primary" type="button">+ Add person</button></div>
    <p class="muted">Admins see everything. Managers and staff only see the locations you give them,
      and only the modules turned on there in Task Management.</p>
    <div class="table-wrap"><table class="cards"><thead><tr>
      <th>Name</th><th>Role</th><th>Locations</th><th>Status</th><th>Last sign-in</th><th></th></tr></thead><tbody>
      ${people.map((a) => `<tr>
        <td data-label="Name"><b>${esc(a.name)}</b>${a.id === state.me.id ? ' <span class="muted small">(you)</span>' : ""}
          <div class="sub"><a href="mailto:${esc(a.email)}">${esc(a.email)}</a></div></td>
        <td data-label="Role"><span class="badge role-${esc(a.role)}">${esc(a.role_name)}</span></td>
        <td data-label="Locations">${a.role === "admin" ? '<span class="muted">All locations</span>'
          : a.location_ids.map((id) => esc(locName[id] || "(archived)")).join(", ")}</td>
        <td data-label="Status"><span class="badge ${a.active ? "on" : "off"}">${a.active ? "Active" : "Turned off"}</span></td>
        <td data-label="Last sign-in">${esc(when(a.last_login_at))}</td>
        <td><div class="row-actions"><button class="btn small ghost" data-edit="${esc(a.id)}" type="button">Edit</button></div></td>
      </tr>`).join("")}
    </tbody></table></div>`;
  $("#add-person", box).addEventListener("click", () => personDialog(null, locs, box));
  box.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () =>
    personDialog(people.find((p) => p.id === b.dataset.edit), locs, box)));
}

function personDialog(p, locs, box) {
  const self = p && p.id === state.me.id;
  const d = modal(p ? `Edit ${p.name}` : "Add a person", `
    <form class="grid" novalidate>
      <label>Name<input name="name" required maxlength="200" value="${esc(p?.name)}"></label>
      <label>Email<input name="email" type="email" required maxlength="200" value="${esc(p?.email)}"
        ${p ? "disabled" : ""}></label>
      <label class="span2">Role<select name="role" ${self ? "disabled" : ""}>
        ${["staff", "manager", "admin"].map((r) => `<option value="${r}" ${(p?.role || "staff") === r ? "selected" : ""}>
          ${r[0].toUpperCase() + r.slice(1)}</option>`).join("")}</select>
        <span class="muted small role-help"></span></label>
      <fieldset class="span2 locs"><legend>Locations they work at</legend>
        ${locs.length ? locs.map((l) => `<label class="check"><input type="checkbox" name="loc" value="${esc(l.id)}"
          ${p?.location_ids.includes(l.id) ? "checked" : ""}> ${esc(l.name)} <span class="muted">· ${esc(l.city)}</span></label>`).join("")
          : '<p class="muted">Add a location first.</p>'}
      </fieldset>
      <label class="span2">${p ? 'New password <span class="opt">(only to reset it)</span>' : "Temporary password"}
        <input name="password" type="text" autocomplete="new-password" placeholder="At least 10 characters"></label>
      ${p && !self ? `<label class="check span2"><input type="checkbox" name="active" ${p.active ? "checked" : ""}>
        Account turned on (turning it off signs them out straight away)</label>` : ""}
      <p class="error span2" hidden></p>
      <div class="actions span2"><span class="grow"></span>
        <button class="btn ghost" type="button" data-cancel>Cancel</button>
        <button class="btn primary" type="submit">${p ? "Save" : "Add person"}</button></div>
    </form>
    ${p ? "" : '<p class="muted small">Give them the password in person or by phone. They can change it under My account.</p>'}`);
  const f = d.querySelector("form"), err = f.querySelector(".error");
  const sync = () => {
    f.querySelector(".locs").hidden = f.role.value === "admin";
    f.querySelector(".role-help").textContent = ROLE_HELP[f.role.value];
  };
  f.role.addEventListener("change", sync);
  sync();
  f.querySelector("[data-cancel]").addEventListener("click", () => d.close());
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = { name: f.querySelector("[name=name]").value, role: f.role.value,
      location_ids: [...f.querySelectorAll("[name=loc]:checked")].map((c) => c.value) };
    if (f.password.value) body.password = f.password.value;
    try {
      if (p) {
        if (self) delete body.role;
        if (f.active) body.active = f.active.checked;
        if (body.role === "admin" || self && p.role === "admin") delete body.location_ids;
        await api(`/api/people/${p.id}`, { method: "PATCH", body });
      } else {
        body.email = f.email.value;
        if (!body.password) throw new Error("Give them a temporary password (at least 10 characters)");
        await api("/api/people", { method: "POST", body });
      }
      d.close();
      toast(p ? "Saved" : "Person added");
      viewPeople(box);
    } catch (ex) {
      err.textContent = ex.message;
      err.hidden = false;
    }
  });
}

/* ---------- Task Management (Phase 1) ---------- */
async function viewTaskManagement(box) {
  const tm = await api("/api/task-management");
  const locs = tm.locations;
  const card = (m) => {
    const on = m.location_ids;
    const openable = m.ready && on.length && views[m.key.replace(/_/g, "-")];
    let body;
    if (!m.ready) {
      body = `<p class="muted small">Waiting for the Between the Buns SOP. It can be turned on once it is built.</p>`;
    } else if (tm.can_set_up) {
      body = `<p class="small">${esc(m.about || "")}</p>
        <div class="small muted">Turned on at ${on.length} of ${locs.length} location${locs.length === 1 ? "" : "s"}:</div>
        <div class="switches">${locs.length ? locs.map((l) => `<label class="check">
          <input type="checkbox" data-module="${esc(m.key)}" data-loc="${esc(l.id)}" data-name="${esc(l.name)}"
            ${on.includes(l.id) ? "checked" : ""}> ${esc(l.name)}</label>`).join("")
          : '<span class="muted small">Add a location first.</span>'}</div>`;
    } else {
      body = `<p class="small">${esc(m.about || "")}</p>`;
    }
    return `<div class="module card ${m.ready ? "" : "waiting"}">
      <div class="module-head"><span class="num">${m.number}</span><h3>${esc(m.name)}</h3>
        <span class="badge ${m.ready ? "on" : "off"}">${m.ready ? "Ready" : "Waiting for SOP"}</span></div>
      ${body}
      ${openable ? `<a class="btn primary small open" href="#${m.key.replace(/_/g, "-")}">Open ${esc(m.name)}</a>` : ""}
    </div>`;
  };
  box.innerHTML = `
    <div class="page-head"><h1>Task Management</h1>
      <span class="muted">Phase ${tm.phase.number} · ${tm.can_set_up ? "14 modules" : "your modules"}</span></div>
    ${tm.can_set_up ? `<p class="muted">Choose which module is used at which location. Only admins can change this.
      Each module is added when its Between the Buns SOP is ready.</p>` : ""}
    ${tm.modules.length ? `<div class="modules">${tm.modules.map(card).join("")}</div>`
      : `<div class="table-wrap"><div class="empty">No modules are turned on at your location yet.
         Ask an admin to turn them on in Task Management.</div></div>`}`;
  box.querySelectorAll("[data-module]").forEach((c) => c.addEventListener("change", async () => {
    const name = c.dataset.name, mod = tm.modules.find((m) => m.key === c.dataset.module).name;
    if (!c.checked && !confirm(`Turn ${mod} off at ${name}? Its team will no longer see it. Nothing is deleted.`)) {
      c.checked = true;
      return;
    }
    try {
      await api(`/api/task-management/${c.dataset.module}/${c.dataset.loc}`, { method: "PUT",
        body: { enabled: c.checked } });
      toast(`${mod} turned ${c.checked ? "on" : "off"} at ${name}`);
      state.me = await api("/api/auth/me");
      viewTaskManagement(box);
    } catch (ex) {
      c.checked = !c.checked;
      toast(ex.message, true);
    }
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
window.addEventListener("DOMContentLoaded", () => {
  if (token) start().catch(() => signedOut());
  else showLogin();
});
