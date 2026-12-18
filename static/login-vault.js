/* Login Vault (Phase 1 Task Management, module 10). Uses the helpers in app.js and
   shrinkPhoto() in cash-out.js. Passwords are only fetched when someone presses Reveal or Copy.
   Each location has its own vault. Its owners (and admins) manage it and choose who else may open
   it; those people can see and copy the logins but not change them. */
"use strict";

const VT = { st: null, loc: null, tab: "logins", ov: null, q: "", showOff: false, box: null };
const VT_TABS = { logins: "Logins", access: "Who has access", contacts: "Service contacts",
  devices: "Devices", leavers: "Someone left", alerts: "Alerts", activity: "Activity" };

views["login-vault"] = viewVault;
viewVault.module = true;

function vtTabs(ov) {
  return ov.can_manage ? ["logins", "access", "contacts", "devices", "leavers", "alerts", "activity"]
    : ["logins", "contacts", "devices"];
}

const vapi = (path, opts) => api(path, opts);
const vtFail = (ex) => toast(ex.message, true);
const vtLocName = (l) => `${l.name}${l.city && !l.name.includes(l.city) ? ` (${l.city})` : ""}`;

async function viewVault(box, tab) {
  VT.box = box;
  if (tab && VT_TABS[tab]) VT.tab = tab;
  const st = VT.st = await api("/api/vault/status");
  const head = `<div class="crumbs"><a href="#task-management">Task Management</a> › Login Vault</div>`;
  const waiting = st.waiting.length ? `<p class="note vt-waiting">🔒 You do not have access to the Login Vault of
    <b>${st.waiting.map((l) => esc(vtLocName(l))).join(", ")}</b>. The owner of the location decides who can open it: ask them.</p>` : "";
  if (!st.locations.length) {
    box.innerHTML = head + `<div class="page-head"><h1>Login Vault</h1></div>` + (waiting.replace('class="note vt-waiting"', 'class="card panel vt-waiting"') ||
      `<div class="table-wrap"><div class="empty">The Login Vault is not turned on at any of your
      locations. ${st.is_admin ? "Turn it on in Task Management." : "Ask an admin to turn it on."}</div></div>`);
    return;
  }
  if (!st.key_ready) return vtKeyScreen(box, head, st);
  if (!st.locations.some((l) => l.id === VT.loc)) VT.loc = st.locations[0].id;
  VT.ov = await vapi(`/api/vault/overview?location_id=${VT.loc}`);
  const tabs = vtTabs(VT.ov);
  if (!tabs.includes(VT.tab)) VT.tab = "logins";
  const loc = st.locations.find((l) => l.id === VT.loc);
  const badge = (k) => k === "alerts" && VT.ov.alerts_unread ? ` <span class="count">${VT.ov.alerts_unread}</span>`
    : k === "leavers" && VT.ov.open_leavers ? ` <span class="count">${VT.ov.open_leavers}</span>` : "";
  const brands = [...new Set(st.locations.map((l) => l.brand_name))];
  const opt = (l) => `<option value="${esc(l.id)}" ${l.id === VT.loc ? "selected" : ""}>${esc(l.name)}</option>`;
  box.innerHTML = head + `
    <div class="page-head"><h1>Login Vault</h1>
      ${st.locations.length > 1 ? `<select id="vt-loc" aria-label="Location">${brands.length > 1
        ? brands.map((b) => `<optgroup label="${esc(b)}">${st.locations.filter((l) => l.brand_name === b).map(opt).join("")}</optgroup>`).join("")
        : st.locations.map(opt).join("")}</select>` : `<span class="muted">${esc(loc.name)}</span>`}
      <span class="badge role-${esc(VT.ov.role)}">${esc(VT.ov.role_name)}</span></div>
    ${waiting}
    <div class="tabs" role="tablist">${tabs.map((k) =>
      `<a role="tab" href="#login-vault/${k}" class="${k === VT.tab ? "active" : ""}">${esc(VT_TABS[k])}${badge(k)}</a>`).join("")}</div>
    <div id="vt-body"></div>`;
  $("#vt-loc", box)?.addEventListener("change", (e) => { VT.loc = e.target.value; viewVault(box); });
  const body = $("#vt-body", box);
  const render = { logins: vtLogins, access: vtAccess, contacts: vtContacts, devices: vtDevices,
    leavers: vtLeavers, alerts: vtAlerts, activity: vtActivity }[VT.tab];
  await render(body);
}

/* ---------- Set-up screens ---------- */
function vtKeyScreen(box, head, st) {
  const changed = /not the key/.test(st.problem);
  let html = head + `<div class="page-head"><h1>Login Vault</h1></div><div class="card panel vt-setup">`;
  if (!st.is_admin || changed) {
    html += `<h2>The vault cannot be opened right now</h2><p class="note warn">${esc(st.problem)}</p>
      ${st.is_admin ? "" : "<p>Ask your administrator.</p>"}`;
  } else {
    const bytes = crypto.getRandomValues(new Uint8Array(32));
    const key = btoa(String.fromCharCode(...bytes));
    html += `<h2>Set up the vault (one time)</h2>
      <p>The vault encrypts every password with a secret key that only your Vercel project knows.
        Here is a new key. It was made on this device and has not been sent anywhere.</p>
      <div class="secret-box"><code id="vt-newkey">${esc(key)}</code>
        <button class="btn small ghost" type="button" id="vt-copykey">Copy</button></div>
      <ol class="steps">
        <li>Copy the key and keep a copy somewhere safe, for example a password manager.</li>
        <li>In Vercel, open the project, then <b>Settings → Environment Variables</b>. Add
          <b>VAULT_KEY</b> with this key as the value, and click <b>Save</b>.</li>
        <li>Go to <b>Deployments</b> and <b>Redeploy</b>. Then come back here.</li>
      </ol>
      <p class="note warn"><b>Never change or delete VAULT_KEY</b> once passwords are saved: they could not be
        opened any more. Do not send it in a chat or an email.</p>`;
  }
  box.innerHTML = html + "</div>";
  $("#vt-copykey", box)?.addEventListener("click", () =>
    navigator.clipboard.writeText($("#vt-newkey", box).textContent).then(() => toast("Key copied")));
}

/* ---------- Reveal and copy ---------- */
const vtSecret = (e, body) => vapi(`/api/vault/entries/${e.id}/secret`, { method: "POST", body });

async function vtReveal(e, body = {}) {
  try {
    const r = await vtSecret(e, { action: "reveal", ...body });
    vtShowSecret(e, r, body.history_id ? "Old password" : "Password");
  } catch (ex) { vtFail(ex); }
}

function vtShowSecret(e, r, label) {
  let left = r.clear_after || 30;
  const d = modal(`${label}: ${e.name}`, `<div class="secret-box big"><code>${esc(r.value)}</code>
      <button class="btn small ghost" type="button" data-copy>Copy</button></div>
    <p class="muted small" data-left></p>`);
  const tick = () => {
    d.querySelector("[data-left]").textContent = `This closes by itself in ${left} seconds.`;
    if (left-- <= 0) d.close();
  };
  tick();
  const t = setInterval(tick, 1000);
  d.addEventListener("close", () => clearInterval(t));
  d.querySelector("[data-copy]").addEventListener("click", () => vtClip(r.value, r.clear_after));
}

async function vtClip(value, secs = 30) {
  await navigator.clipboard.writeText(value);
  toast(`Copied. It is cleared from the clipboard in ${secs} seconds.`);
  clearTimeout(vtClip.t);
  vtClip.t = setTimeout(() => navigator.clipboard.writeText("").catch(() => {}), secs * 1000);
}

async function vtCopy(e) {
  let r;
  try {
    r = await vtSecret(e, { action: "copy" });
    await vtClip(r.value, r.clear_after);
  } catch (ex) {
    if (r) vtShowSecret(e, r, "Copy it from here"); // the browser did not allow copying straight away
    else vtFail(ex);
  }
}

/* ---------- Logins ---------- */
async function vtLogins(body) {
  const ov = VT.ov, manage = ov.can_manage;
  const words = VT.q.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = ov.entries.filter((e) => (VT.showOff || e.active) && words.every((w) =>
    [e.name, e.category, e.username, e.site, e.notes, e.account_email].join(" ").toLowerCase().includes(w)));
  const cats = [...new Set(rows.map((e) => e.category))];
  body.innerHTML = `
    <div class="toolbar">
      <input id="vt-q" type="search" placeholder="Search logins…" value="${esc(VT.q)}">
      ${manage ? `<label class="check"><input id="vt-off" type="checkbox" ${VT.showOff ? "checked" : ""}> Show turned off</label>
        <button id="vt-export" class="btn ghost" type="button">Download list (no passwords)</button>
        <button id="vt-starter" class="btn ghost" type="button">Add the starter list</button>
        <button id="vt-add" class="btn primary" type="button">+ Add login</button>` : ""}
    </div>
    ${manage ? `<p class="muted small">${ov.access_count
      ? `Besides the owners${ov.role === "admin" ? " and admins" : ""}, <b>${ov.access_count}</b> ${ov.access_count === 1 ? "person has" : "people have"} access to this vault (view and copy only).`
      : "Only the owners and admins can open this vault. Choose who else may open it in <b>Who has access</b>."}</p>`
      : `<p class="muted small">You can see and copy these logins. Only the owner can add or change them.</p>`}
    ${rows.length ? cats.map((c) => `<h3 class="vt-cat">${esc(c)}</h3><div class="vt-list">${
      rows.filter((e) => e.category === c).map(vtCard).join("")}</div>`).join("")
      : `<div class="table-wrap"><div class="empty">${ov.entries.length ? "No logins match." : "No logins yet."}</div></div>`}`;
  const redraw = () => vtLogins(body);
  $("#vt-q", body).addEventListener("input", (e) => {
    VT.q = e.target.value;
    clearTimeout(vtLogins.t);
    vtLogins.t = setTimeout(() => { redraw(); const s = $("#vt-q", body); s.focus(); s.setSelectionRange(s.value.length, s.value.length); }, 200);
  });
  $("#vt-off", body)?.addEventListener("change", (e) => { VT.showOff = e.target.checked; redraw(); });
  $("#vt-add", body)?.addEventListener("click", () => vtEntryDialog(null));
  $("#vt-export", body)?.addEventListener("click", vtExport);
  $("#vt-starter", body)?.addEventListener("click", async () => {
    if (!confirm("Add the standard list of logins (delivery tablets and portals, MYR, debit machine, internet, security, banking, GFS, email, gift card code), without passwords? Logins that already exist are skipped.")) return;
    try {
      const r = await vapi("/api/vault/starter", { method: "POST", body: { location_id: VT.loc } });
      toast(r.added ? `${r.added} blank logins added. Fill in their details.` : "They are all there already");
      viewVault(VT.box);
    } catch (ex) { vtFail(ex); }
  });
  body.querySelectorAll("[data-act]").forEach((b) => b.addEventListener("click", () => {
    const e = ov.entries.find((x) => x.id === b.dataset.id);
    ({ reveal: () => vtReveal(e), copy: () => vtCopy(e), user: () => vtClip(e.username, 30),
      edit: () => vtEntryDialog(e), history: () => vtHistory(e), photo: () => vtPhoto(e),
      on: () => vtSetActive(e, true) })[b.dataset.act]();
  }));
}

function vtCard(e) {
  const btn = (act, label, cls = "ghost") => `<button class="btn small ${cls}" type="button" data-act="${act}" data-id="${esc(e.id)}">${label}</button>`;
  const row = (label, v) => v ? `<div><span>${esc(label)}</span>${v}</div>` : "";
  const link = e.link ? `<a href="${esc(e.link)}" target="_blank" rel="noopener noreferrer">${esc(e.link.replace(/^https?:\/\//, ""))}</a>` : "";
  const due = e.reminder_due && e.reminder_due <= today();
  const renew = e.renews_on && e.renews_on <= daysAgo(-30);
  return `<div class="vt-entry card ${e.active ? "" : "off"}">
    <div class="vt-top">
      <b class="vt-name">${esc(e.name)}</b>
      ${e.active ? "" : '<span class="badge off">Turned off</span>'}
      ${due ? '<span class="badge cash-yellow">Change password</span>' : ""}
      ${renew ? '<span class="badge cash-yellow">Renewal soon</span>' : ""}
      <span class="grow"></span><span class="vt-acts">
      ${e.active && e.has_password ? btn("reveal", "Reveal") + btn("copy", "Copy", "primary") : ""}
      ${e.active && !e.has_password ? '<span class="muted small">No password saved</span>' : ""}
      ${e.can_edit && e.active ? btn("edit", "Edit") : ""}</span>
      ${!e.active && e.can_edit ? btn("on", "Turn on") : ""}
    </div>
    <div class="vt-user">${e.username ? `<span>${esc(e.username)}</span> ${btn("user", "Copy user")}` : ""}
      ${e.site ? `<span class="muted">${esc(e.site)}</span>` : ""} ${link}</div>
    <details class="vt-more"><summary>Details</summary><div class="vt-grid">
      ${row("Account email", esc(e.account_email))}${row("Account phone", esc(e.account_phone))}
      ${row("Sign-in codes go to", esc(e.verification_contact) + (e.verification_holder ? ` <span class="muted">(${esc(e.verification_holder)})</span>` : ""))}
      ${row("Support", esc(e.support_contact))}${row("Account or customer number", esc(e.account_number))}
      ${row("Account holder", esc(e.account_holder))}
      ${row("Notes", esc(e.notes).replace(/\n/g, "<br>"))}
      ${row("Password changed", e.password_changed_at ? esc(when(e.password_changed_at)) : "")}
      ${row("Change reminder", e.remind_months ? `every ${e.remind_months} months, next ${esc(e.reminder_due)}` : "")}
      ${row("Renews or expires", esc(e.renews_on || ""))}
      ${row("Added", `${esc(when(e.created_at))} by ${esc(e.created_by_name)}`)}
    </div><div class="row-actions left">
      ${e.has_photo ? btn("photo", "Photo") : ""}
      ${e.can_edit ? btn("history", "Old passwords") : ""}
    </div></details></div>`;
}

async function vtSetActive(e, on) {
  try {
    await vapi(`/api/vault/entries/${e.id}/${on ? "activate" : "deactivate"}`, { method: "POST" });
    toast(on ? "Turned on" : "Turned off");
    viewVault(VT.box);
  } catch (ex) { vtFail(ex); }
}

async function vtExport() {
  try {
    const res = await vapi(`/api/vault/export.csv?location_id=${VT.loc}`);
    const name = (res.headers.get("content-disposition") || "").match(/filename="([^"]+)"/)?.[1] || "vault.csv";
    const url = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href: url, download: name });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (ex) { vtFail(ex); }
}

async function vtPhoto(e) {
  try {
    const res = await vapi(`/api/vault/entries/${e.id}/photo`);
    const url = URL.createObjectURL(await res.blob());
    const d = modal(`Photo: ${e.name}`, `<img class="photo" src="${url}" alt="Photo">`, { wide: true });
    d.addEventListener("close", () => URL.revokeObjectURL(url));
  } catch (ex) { vtFail(ex); }
}

async function vtHistory(e) {
  try {
    const rows = await vapi(`/api/vault/entries/${e.id}/history`);
    const d = modal(`Old passwords: ${e.name}`, rows.length ? `<table><thead><tr><th>Replaced</th><th>By</th><th></th></tr></thead><tbody>
      ${rows.map((h) => `<tr><td>${esc(when(h.replaced_at))}</td><td>${esc(h.replaced_by_name)}</td>
        <td><button class="btn small ghost" type="button" data-h="${h.id}">Reveal</button></td></tr>`).join("")}</tbody></table>`
      : `<p class="muted">No older passwords. They are kept here, hidden, each time the password is changed.</p>`);
    d.querySelectorAll("[data-h]").forEach((b) => b.addEventListener("click", () => vtReveal(e, { history_id: +b.dataset.h })));
  } catch (ex) { vtFail(ex); }
}

function vtMakePassword() {
  const chars = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!@#$%*-_";
  const r = crypto.getRandomValues(new Uint32Array(18));
  return [...r].map((n) => chars[n % chars.length]).join("");
}

function vtEntryDialog(e) {
  const ov = VT.ov, r = e || { category: ov.categories[0] };
  const v = (k) => esc(r[k] ?? "");
  const d = modal(e ? `Edit ${e.name}` : "Add a login", `<form class="grid" novalidate>
    <label>Category<select name="category">${ov.categories.map((c) => `<option ${c === r.category ? "selected" : ""}>${esc(c)}</option>`).join("")}
      <option value="__new">+ New category…</option></select></label>
    <label>Name<input name="name" required maxlength="200" value="${v("name")}" placeholder="e.g. Uber Eats tablet"></label>
    <label>Username<input name="username" maxlength="300" value="${v("username")}" autocomplete="off"></label>
    <label>${e ? 'New password or code <span class="opt">(empty: keep the saved one)</span>' : "Password or code"}
      <span class="pw-row"><input name="password" type="password" maxlength="500" autocomplete="new-password">
        <button class="btn small ghost" type="button" data-show>Show</button>
        <button class="btn small ghost" type="button" data-make>Make one</button></span></label>
    <label>Website or app name<input name="site" maxlength="200" value="${v("site")}" placeholder="e.g. Uber Eats Orders"></label>
    <label>Link <span class="opt">(optional)</span><input name="link" maxlength="500" value="${v("link")}" placeholder="https://…"></label>
    <h3 class="span2">Contact details of the account</h3>
    <label>Account email<input name="account_email" maxlength="200" value="${v("account_email")}"></label>
    <label>Account phone<input name="account_phone" maxlength="40" value="${v("account_phone")}"></label>
    <label>Sign-in codes go to <span class="opt">(phone or email)</span><input name="verification_contact" maxlength="200" value="${v("verification_contact")}"></label>
    <label>Who has that phone or inbox<input name="verification_holder" maxlength="200" value="${v("verification_holder")}" placeholder="e.g. Store phone, or a name"></label>
    <label>Provider support (phone or email)<input name="support_contact" maxlength="300" value="${v("support_contact")}"></label>
    <label>Account or customer number<input name="account_number" maxlength="100" value="${v("account_number")}"></label>
    <label class="span2">Account holder <span class="opt">(the location, a company or a person)</span><input name="account_holder" maxlength="200" value="${v("account_holder")}"></label>
    <h3 class="span2">Notes and reminders</h3>
    <label class="span2">Notes <span class="opt">(e.g. which device it is used on)</span><textarea name="notes" rows="2" maxlength="5000">${v("notes")}</textarea></label>
    <label>Password change reminder<select name="remind_months"><option value="">No reminder</option>
      ${[3, 6, 12].map((m) => `<option value="${m}" ${r.remind_months === m ? "selected" : ""}>Every ${m} months</option>`).join("")}</select></label>
    <label>Renews or expires on <span class="opt">(optional)</span><input name="renews_on" type="date" value="${v("renews_on")}"></label>
    <div class="span2 photo-row">Photo <span class="opt">(e.g. the label on a tablet)</span>
      <span data-photo-state>${r.has_photo ? "Saved" : "None"}</span>
      <label class="btn small ghost file">Add photo<input type="file" accept="image/*" capture="environment" hidden></label></div>
    <p class="muted small span2">Everyone who has access to this location's vault will see this login.</p>
    <p class="error span2" hidden></p>
    <div class="actions span2 sticky">
      ${e ? '<button class="btn danger-ghost" type="button" data-off>Turn off</button>' : ""}
      ${e ? '<button class="btn danger-ghost" type="button" data-delete>Delete for good</button>' : ""}
      <span class="grow"></span><button class="btn ghost" type="button" data-cancel>Cancel</button>
      <button class="btn primary" type="submit">Save</button></div></form>`, { wide: true });
  const f = d.querySelector("form"), err = f.querySelector(".error");
  const fail = (m) => { err.textContent = m; err.hidden = false; err.scrollIntoView({ block: "nearest" }); };
  let photoId = null;
  const keepPhoto = !!r.has_photo;
  f.category.addEventListener("change", () => {
    if (f.category.value !== "__new") return;
    const c = (prompt("Name of the new category") || "").trim();
    if (c) f.category.insertAdjacentHTML("afterbegin", `<option selected>${esc(c)}</option>`);
    else f.category.value = r.category || ov.categories[0];
  });
  f.querySelector("[data-show]").addEventListener("click", () => { f.password.type = f.password.type === "password" ? "text" : "password"; });
  f.querySelector("[data-make]").addEventListener("click", () => { f.password.value = vtMakePassword(); f.password.type = "text"; });
  f.querySelector("[data-cancel]").addEventListener("click", () => d.close());
  f.querySelector("input[type=file]").addEventListener("change", async (ev) => {
    const file = ev.target.files[0];
    if (!file) return;
    const st = f.querySelector("[data-photo-state]");
    st.textContent = "Adding…";
    try {
      const data_url = await shrinkPhoto(file);
      photoId = (await vapi("/api/vault/photos", { method: "POST", body: { location_id: VT.loc, data_url } })).id;
      st.textContent = "New photo ready";
    } catch (ex) { st.textContent = "No photo"; fail(ex.message); }
  });
  f.querySelector("[data-off]")?.addEventListener("click", async () => {
    if (!confirm(`Turn off ${e.name}? It is hidden from the people you gave access to, and kept. You can turn it on again.`)) return;
    d.close(); vtSetActive(e, false);
  });
  f.querySelector("[data-delete]")?.addEventListener("click", async () => {
    const typed = prompt(`Delete ${e.name} for good, with its password history? This cannot be undone. The activity log keeps a record.\n\nType the name to confirm: ${e.name}`);
    if (typed === null) return;
    try {
      await vapi(`/api/vault/entries/${e.id}?confirm=${encodeURIComponent(typed)}`, { method: "DELETE" });
      d.close(); toast("Deleted"); viewVault(VT.box);
    } catch (ex) { fail(ex.message); }
  });
  f.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    err.hidden = true;
    const val = (n) => f.querySelector(`[name="${n}"]`)?.value.trim() ?? "";
    if (!val("name")) return fail("Give the login a name");
    const body = { location_id: VT.loc, category: f.category.value === "__new" ? "Other" : f.category.value };
    for (const k of ["name", "username", "site", "link", "account_email", "account_phone",
      "verification_contact", "verification_holder", "support_contact", "account_number", "account_holder",
      "notes"]) body[k] = val(k);
    body.password = f.password.value;
    body.remind_months = val("remind_months") ? +val("remind_months") : null;
    body.renews_on = val("renews_on") || null;
    body.photo_id = photoId || (keepPhoto && e ? e.photo_id : null);
    try {
      if (e) await vapi(`/api/vault/entries/${e.id}`, { method: "PUT", body });
      else await vapi("/api/vault/entries", { method: "POST", body });
      d.close();
      toast(e ? "Saved" : "Login added");
      viewVault(VT.box);
    } catch (ex) { fail(ex.message); }
  });
}

/* ---------- Who has access (owner and admin) ---------- */
async function vtAccess(body) {
  const r = await vapi(`/api/vault/access?location_id=${VT.loc}`);
  const loc = VT.st.locations.find((l) => l.id === VT.loc);
  const others = r.people.filter((p) => !p.always);
  body.innerHTML = `
    <form id="vt-acc" class="card panel vt-access"><h2>Who can open the Login Vault of ${esc(loc.name)}</h2>
      <p class="muted">The owners of this location can always open it and are the only ones (with the admins) who can add,
        change or delete logins. Tick anyone else who may <b>see and copy</b> the logins. Nobody else can see this
        vault, and nobody from another location can. Changes apply at once.</p>
      ${r.people.length ? `<table class="cards"><thead><tr><th>Person</th><th>Role</th><th>Access</th><th>Given</th></tr></thead><tbody>
      ${r.people.map((p) => `<tr>
        <td data-label="Person"><b>${esc(p.name)}</b><div class="sub">${esc(p.email)}</div></td>
        <td data-label="Role"><span class="badge role-${esc(p.role)}">${esc(ROLE_NAMES[p.role] || p.role)}</span></td>
        <td data-label="Access">${p.always ? '<span class="always">Always (owner)</span>'
          : `<label class="check"><input type="checkbox" name="u" value="${esc(p.id)}" ${p.has_access ? "checked" : ""}> Can open the vault</label>`}</td>
        <td data-label="Given">${p.granted_at ? `${esc(when(p.granted_at))}<div class="sub">by ${esc(p.granted_by_name)}</div>` : '<span class="muted">—</span>'}</td>
      </tr>`).join("")}</tbody></table>` : '<div class="empty">Nobody works at this location yet. An admin adds people in People.</div>'}
      ${others.length ? `<div class="actions"><span class="grow"></span><button class="btn primary" type="submit">Save access</button></div>` : ""}
      <p class="muted small">Accountants never see the Login Vault. Admins can open every location's vault.</p></form>
    <form id="vt-settings" class="card panel"><h2>Settings for this location</h2><div class="vt-set">
      <label>Leaving checklist due within (hours)<input name="leaver_hours" type="number" min="1" max="168" value="${r.settings.leaver_hours}"></label>
      <button class="btn ghost" type="submit">Save settings</button></div></form>`;
  $("#vt-acc", body).addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const ids = [...ev.target.querySelectorAll("[name=u]:checked")].map((c) => c.value);
    const removed = others.filter((p) => p.has_access && !ids.includes(p.id));
    const send = async (checklist) => {
      try {
        await vapi(`/api/vault/access/${VT.loc}`, { method: "PUT", body: { user_ids: ids, checklist } });
        toast(removed.length && checklist ? "Access saved. The password-change checklist is in Someone left." : "Access saved");
        viewVault(VT.box);
      } catch (ex) { vtFail(ex); }
    };
    if (!removed.length) return send(false);
    const names = removed.map((p) => esc(p.name)).join(", ");
    const d = modal("Take access away", `<p>${names} will no longer be able to open this vault.</p>
      <p>They may remember passwords they saw. Start the checklist to change the passwords of this location's logins?</p>
      <div class="actions"><button class="btn ghost" type="button" data-cancel>Cancel</button><span class="grow"></span>
        <button class="btn ghost" type="button" data-only>Take away only</button>
        <button class="btn primary" type="button" data-list>Take away and start the checklist</button></div>`);
    d.querySelector("[data-cancel]").addEventListener("click", () => d.close());
    d.querySelector("[data-only]").addEventListener("click", () => { d.close(); send(false); });
    d.querySelector("[data-list]").addEventListener("click", () => { d.close(); send(true); });
  });
  $("#vt-settings", body).addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      await vapi(`/api/vault/settings/${VT.loc}`, { method: "PUT", body: { leaver_hours: +ev.target.leaver_hours.value || 24 } });
      toast("Settings saved");
    } catch (ex) { vtFail(ex); }
  });
}

/* ---------- Service contacts ---------- */
async function vtContacts(body) {
  const r = await vapi(`/api/vault/contacts?location_id=${VT.loc}`);
  if (r.emergency_on) return vtEmergencyContacts(body, r);
  const role = r.role, canLoc = role === "owner" || role === "admin", canBrand = role === "admin";
  const probs = [...new Set(r.contacts.map((c) => c.problem))];
  body.innerHTML = `<div class="toolbar"><p class="muted grow">Who to call when something stops working.
      ${canBrand ? "As an admin you can add a company for this location only, or for every location of the brand." : ""}
      ${role === "owner" ? "An admin may set companies for every location; you can set a different one for this location." : ""}</p>
    ${canLoc ? `<button class="btn primary" type="button" data-add>+ Add company</button>` : ""}</div>
    ${probs.length ? `<div class="vt-list">${r.contacts.map((c) => `<div class="card vt-contact ${c.overridden ? "off" : ""}">
      <div class="vt-top"><span class="badge">${esc(c.problem)}</span><b>${esc(c.company)}</b>
        <span class="muted small">${c.scope === "brand" ? "Every location" : "This location"}${c.overridden ? " · replaced here" : ""}</span>
        <span class="grow"></span>
        ${(c.scope === "brand" ? canBrand : canLoc) ? `<button class="btn small ghost" type="button" data-edit="${esc(c.id)}">Edit</button>` : ""}</div>
      <div class="vt-grid">${c.contact_name ? `<div><span>Contact</span>${esc(c.contact_name)}</div>` : ""}
        ${c.phone ? `<div><span>Phone</span><a href="tel:${esc(c.phone.replace(/[^\d+]/g, ""))}">${esc(c.phone)}</a></div>` : ""}
        ${c.email ? `<div><span>Email</span><a href="mailto:${esc(c.email)}">${esc(c.email)}</a></div>` : ""}
        ${c.account_number ? `<div><span>Account number</span>${esc(c.account_number)}</div>` : ""}
        ${c.notes ? `<div><span>Notes</span>${esc(c.notes)}</div>` : ""}</div></div>`).join("")}</div>`
      : `<div class="table-wrap"><div class="empty">No service contacts yet.</div></div>`}`;
  const open = (c) => {
    const d = modal(c ? `Edit ${c.company}` : "Add a company",
      `<form class="grid">${!c && canBrand ? `<label class="span2">For<select name="scope">
        <option value="location">This location only</option><option value="brand">Every location of the brand</option></select></label>` : ""}
      <label>Type of problem<input name="problem" list="vt-probs" required maxlength="60" value="${esc(c?.problem || "")}">
        <datalist id="vt-probs">${r.problems.map((p) => `<option>${esc(p)}</option>`).join("")}</datalist></label>
      <label>Company<input name="company" required maxlength="200" value="${esc(c?.company || "")}"></label>
      <label>Contact name<input name="contact_name" maxlength="200" value="${esc(c?.contact_name || "")}"></label>
      <label>Phone<input name="phone" type="tel" maxlength="40" value="${esc(c?.phone || "")}"></label>
      <label>Email<input name="email" type="email" maxlength="200" value="${esc(c?.email || "")}"></label>
      <label>Account number<input name="account_number" maxlength="100" value="${esc(c?.account_number || "")}"></label>
      <label class="span2">Notes<textarea name="notes" rows="2" maxlength="2000">${esc(c?.notes || "")}</textarea></label>
      <p class="error span2" hidden></p>
      <div class="actions span2">${c ? '<button class="btn danger-ghost" type="button" data-remove>Remove</button>' : ""}<span class="grow"></span>
        <button class="btn primary" type="submit">Save</button></div></form>`);
    const f = d.querySelector("form");
    f.querySelector("[data-remove]")?.addEventListener("click", async () => {
      if (!confirm(`Remove ${c.company}?`)) return;
      try { await vapi(`/api/vault/contacts/${c.id}/remove`, { method: "POST", body: { location_id: VT.loc } }); d.close(); vtContacts(body); }
      catch (ex) { vtFail(ex); }
    });
    f.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const data = Object.fromEntries(new FormData(f).entries());
      const scope = c ? c.scope : data.scope || "location";
      try {
        await vapi(c ? `/api/vault/contacts/${c.id}` : "/api/vault/contacts", { method: c ? "PUT" : "POST",
          body: { ...data, location_id: VT.loc, scope } });
        d.close(); toast("Saved"); vtContacts(body);
      } catch (ex) { const er = f.querySelector(".error"); er.textContent = ex.message; er.hidden = false; }
    });
  };
  body.querySelector("[data-add]")?.addEventListener("click", () => open(null));
  body.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => open(r.contacts.find((c) => c.id === b.dataset.edit))));
}

/** Emergency Contacts is on at this location: its list is the one list of companies (its SOP,
    6.5), shown here read-only. Companies saved in the vault before stay listed below. */
function vtEmergencyContacts(body, r) {
  const tel = (p) => String(p || "").replace(/[^\d+]/g, "");
  const list = r.emergency;
  body.innerHTML = `<div class="toolbar"><p class="muted grow">The service companies come from <b>Emergency Contacts</b>,
      so each company is entered once.</p><a class="btn primary" href="#emergency-contacts/contacts">Open Emergency Contacts</a></div>
    ${list === null ? '<div class="table-wrap"><div class="empty">The contact list is for managers and supervisors. Ask your manager.</div></div>'
      : list.length ? `<div class="vt-list">${list.map((c) => `<div class="card vt-contact"><div class="vt-top"><span class="badge">${esc(c.name)}</span></div>
        ${c.contacts.map((x) => `<div class="vt-grid"><div><span>${esc(x.rank || "Contact")}</span><b>${esc(x.company)}</b>${x.contact_name ? `, ${esc(x.contact_name)}` : ""}</div>
          ${x.phone ? `<div><span>Phone</span><a href="tel:${esc(tel(x.phone))}">${esc(x.phone)}</a></div>` : ""}
          ${x.after_hours_phone ? `<div><span>${esc(x.after_hours_label || "After hours")}</span><a href="tel:${esc(tel(x.after_hours_phone))}">${esc(x.after_hours_phone)}</a></div>` : ""}
          ${x.email ? `<div><span>Email</span><a href="mailto:${esc(x.email)}">${esc(x.email)}</a></div>` : ""}
          ${x.account_number ? `<div><span>Account number</span>${esc(x.account_number)}</div>` : ""}</div>`).join("")}</div>`).join("")}</div>`
      : '<div class="table-wrap"><div class="empty">No contacts in Emergency Contacts yet.</div></div>'}
    ${r.contacts.length ? `<h3 class="vt-cat">Saved in the Login Vault before</h3><div class="vt-list">${r.contacts.map((c) => `<div class="card vt-contact">
      <div class="vt-top"><span class="badge">${esc(c.problem)}</span><b>${esc(c.company)}</b>
        ${c.phone ? `<a href="tel:${esc(tel(c.phone))}">${esc(c.phone)}</a>` : ""}</div></div>`).join("")}</div>
      <p class="muted small">Add these in Emergency Contacts if they are still used.</p>` : ""}`;
}

/* ---------- Devices ---------- */
async function vtDevices(body) {
  const r = await vapi(`/api/vault/devices?location_id=${VT.loc}`);
  const logins = VT.ov.entries.filter((e) => e.active), edit = r.can_edit;
  body.innerHTML = `<div class="toolbar"><p class="muted grow">Tablets, terminals, routers and other devices, with the logins that go with them.
      Useful for repairs and insurance.</p>${edit ? '<button class="btn primary" type="button" data-add>+ Add device</button>' : ""}</div>
    <div class="table-wrap">${r.devices.length ? `<table class="cards"><thead><tr><th>Device</th><th>Model</th><th>Serial number</th>
      <th>Where</th><th>Logins</th><th></th></tr></thead><tbody>${r.devices.map((d) => `<tr>
      <td data-label="Device"><b>${esc(d.name)}</b><div class="sub">${esc(d.kind)}</div></td>
      <td data-label="Model">${esc(d.model)}</td><td data-label="Serial number">${esc(d.serial)}</td>
      <td data-label="Where">${esc(d.place)}</td><td data-label="Logins">${d.entries.map((x) => esc(x.name)).join(", ")}</td>
      <td>${edit ? `<div class="row-actions"><button class="btn small ghost" type="button" data-edit="${esc(d.id)}">Edit</button></div>` : ""}</td></tr>`).join("")}
      </tbody></table>` : `<div class="empty">No devices yet.</div>`}</div>`;
  const open = (dv) => {
    const d = modal(dv ? `Edit ${dv.name}` : "Add a device", `<form class="grid">
      <label>Type<input name="kind" list="vt-kinds" required maxlength="40" value="${esc(dv?.kind || "")}">
        <datalist id="vt-kinds">${r.kinds.map((k) => `<option>${esc(k)}</option>`).join("")}</datalist></label>
      <label>Name<input name="name" required maxlength="200" value="${esc(dv?.name || "")}" placeholder="e.g. Front counter tablet"></label>
      <label>Model<input name="model" maxlength="200" value="${esc(dv?.model || "")}"></label>
      <label>Serial number<input name="serial" maxlength="200" value="${esc(dv?.serial || "")}"></label>
      <label class="span2">Where it is<input name="place" maxlength="200" value="${esc(dv?.place || "")}"></label>
      <fieldset class="span2"><legend>Logins used on it</legend>${logins.map((e) => `<label class="check"><input type="checkbox" name="e" value="${esc(e.id)}"
        ${dv?.entries.some((x) => x.id === e.id) ? "checked" : ""}> ${esc(e.name)}</label>`).join("") || '<p class="muted small">No logins yet.</p>'}</fieldset>
      <label class="span2">Notes<textarea name="notes" rows="2" maxlength="2000">${esc(dv?.notes || "")}</textarea></label>
      <p class="error span2" hidden></p>
      <div class="actions span2">${dv ? '<button class="btn danger-ghost" type="button" data-remove>Remove</button>' : ""}<span class="grow"></span>
        <button class="btn primary" type="submit">Save</button></div></form>`);
    const f = d.querySelector("form");
    f.querySelector("[data-remove]")?.addEventListener("click", async () => {
      if (!confirm(`Remove ${dv.name} from the list?`)) return;
      try { await vapi(`/api/vault/devices/${dv.id}/remove`, { method: "POST" }); d.close(); vtDevices(body); } catch (ex) { vtFail(ex); }
    });
    f.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const data = { location_id: VT.loc, entry_ids: [...f.querySelectorAll("[name=e]:checked")].map((c) => c.value) };
      for (const k of ["kind", "name", "model", "serial", "place", "notes"]) data[k] = f[k].value;
      try {
        await vapi(dv ? `/api/vault/devices/${dv.id}` : "/api/vault/devices", { method: dv ? "PUT" : "POST", body: data });
        d.close(); toast("Saved"); vtDevices(body);
      } catch (ex) { const er = f.querySelector(".error"); er.textContent = ex.message; er.hidden = false; }
    });
  };
  body.querySelector("[data-add]")?.addEventListener("click", () => open(null));
  body.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => open(r.devices.find((x) => x.id === b.dataset.edit))));
}

/* ---------- Someone left (SOP section 11) ---------- */
async function vtLeavers(body) {
  const [rows, acc] = await Promise.all([vapi(`/api/vault/leavers?location_id=${VT.loc}`),
    vapi(`/api/vault/access?location_id=${VT.loc}`)]);
  const who = acc.people.filter((p) => p.id !== state.me.id);
  body.innerHTML = `<form id="vt-leave" class="card panel"><h2>Someone left or changed role</h2>
      <p class="muted small">Their access to this vault ends at once, and every login they could see is listed below so its
        password is changed. This also starts by itself when an admin turns off an account, takes away a location
        or lowers a role, and when you take someone's access away in Who has access.</p>
      <div class="form-row"><label>Person<select name="person_id" required><option value="">Choose…</option>
        ${who.map((p) => `<option value="${esc(p.id)}">${esc(p.name)} (${esc(ROLE_NAMES[p.role] || p.role)})${p.has_access ? "" : " · no access"}</option>`).join("")}</select></label>
      <label>Reason<input name="reason" maxlength="300" value="Left the company"></label>
      <button class="btn primary" type="submit">Start the checklist</button></div></form>
    ${rows.length ? rows.map((lv) => `<div class="card panel vt-leaver ${lv.done_at ? "done" : ""}">
      <div class="vt-top"><h3>${esc(lv.person_name)}</h3><span class="muted small">${esc(lv.reason)} · started ${esc(when(lv.started_at))} by ${esc(lv.started_by_name)}</span>
        <span class="grow"></span>${lv.done_at ? `<span class="badge on">Finished</span>` : lv.late ? `<span class="badge cash-red">Late: was due ${esc(when(lv.due_at))}</span>`
        : `<span class="badge cash-yellow">Due ${esc(when(lv.due_at))}</span>`}</div>
      <table class="cards"><tbody>${lv.items.map((it) => `<tr>
        <td data-label="Login"><b>${esc(it.entry_name)}</b>${it.check_verification ? '<div class="sub warn-text">Sign-in codes go to this person: change it to a company phone or email</div>' : ""}</td>
        <td data-label="Status">${it.status === "open" ? '<span class="badge cash-yellow">Change the password</span>'
          : `<span class="badge on">${it.status === "done" ? "Done" : "Not needed"}</span><div class="sub">${esc(it.note)} · ${esc(it.done_by_name)}</div>`}</td>
        <td><div class="row-actions">${it.status === "open" ? `${it.entry_exists ? `<button class="btn small primary" type="button" data-change="${esc(it.entry_id)}">Change password</button>` : ""}
          <button class="btn small ghost" type="button" data-item="${it.id}" data-status="done">Done</button>
          <button class="btn small ghost" type="button" data-item="${it.id}" data-status="not_needed">Not needed</button>` : ""}</div></td>
      </tr>`).join("")}</tbody></table></div>`).join("") : ""}`;
  $("#vt-leave", body).addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = ev.target;
    if (!f.person_id.value) return;
    const name = f.person_id.selectedOptions[0].textContent;
    if (!confirm(`End ${name}'s access to this vault, and start the checklist?`)) return;
    try {
      const r = await vapi("/api/vault/leavers", { method: "POST", body: { location_id: VT.loc, person_id: f.person_id.value, reason: f.reason.value } });
      toast(r.made ? "Checklist started" : "They could not see any logins here, so there is nothing to change.");
      viewVault(VT.box);
    } catch (ex) { vtFail(ex); }
  });
  body.querySelectorAll("[data-change]").forEach((b) => b.addEventListener("click", () => {
    const e = VT.ov.entries.find((x) => x.id === b.dataset.change);
    if (e && e.can_edit) vtEntryDialog(e); else toast("This login is no longer here", true);
  }));
  body.querySelectorAll("[data-item]").forEach((b) => b.addEventListener("click", async () => {
    let note = "";
    if (b.dataset.status === "not_needed") {
      note = prompt("Why does this password not need to change?");
      if (note === null) return;
    }
    try { await vapi(`/api/vault/leaver-items/${b.dataset.item}`, { method: "PUT", body: { status: b.dataset.status, note } }); viewVault(VT.box); }
    catch (ex) { vtFail(ex); }
  }));
}

/* ---------- Alerts and activity ---------- */
async function vtAlerts(body) {
  const rows = await vapi(`/api/vault/alerts?location_id=${VT.loc}`);
  body.innerHTML = `<div class="table-wrap">${rows.length ? `<ul class="log">${rows.map((a) => `<li class="${a.read ? "" : "unread"}">
    <div class="when">${esc(when(a.created_at))}</div><div>${a.read ? "" : "<b>New</b> · "}${esc(a.message)}</div></li>`).join("")}</ul>`
    : `<div class="empty">No alerts.</div>`}</div>`;
  if (rows.some((a) => !a.read)) {
    try { await vapi("/api/vault/alerts/read", { method: "POST", body: { location_id: VT.loc } }); } catch (_) {}
    VT.ov.alerts_unread = 0;
    document.querySelector('.tabs a[href="#login-vault/alerts"] .count')?.remove();
  }
}

async function vtActivity(body) {
  const rows = await vapi(`/api/vault/activity?location_id=${VT.loc}`);
  body.innerHTML = `<p class="muted">Every reveal, copy, change, access change and deletion in this location's vault. Nobody can change
    or delete this log. Passwords are never in it.</p>
    <div class="table-wrap">${rows.length ? `<ul class="log">${rows.map((r) => `<li><div class="when">${esc(when(r.at))}</div>
      <div><b>${esc(r.who || "System")}</b> · ${esc(r.summary)}</div></li>`).join("")}</ul>` : `<div class="empty">Nothing yet.</div>`}</div>`;
}
