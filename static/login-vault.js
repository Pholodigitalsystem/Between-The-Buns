/* Login Vault (Phase 1 Task Management, module 10). Uses the helpers in app.js and
   shrinkPhoto() in cash-out.js. Passwords are only fetched when someone presses Reveal or Copy. */
"use strict";

const VT = { st: null, loc: null, tab: "logins", ov: null, q: "", showOff: false, box: null };
const VT_TABS = { logins: "Logins", access: "Access control", contacts: "Service contacts",
  devices: "Devices", leavers: "Someone left", alerts: "Alerts", activity: "Activity" };
const VT_LEVEL_HELP = {
  staff: "Assigned staff: managers, the owner and the staff you name",
  manager: "Manager: managers and the owner",
  owner: "Owner only: the owner only (a code is asked each time)",
};
const VT_RANK = { staff: 0, manager: 1, owner: 2 };

views["login-vault"] = viewVault;
viewVault.module = true;

function vtTabs(role) {
  const s = VT.ov?.settings || {};
  return {
    owner: ["logins", "access", "contacts", "devices", "leavers", "alerts", "activity"],
    manager: ["logins", "contacts", "devices", "leavers", "alerts"],
    corporate: ["logins", "contacts"],
    staff: s.staff_see_contacts ? ["logins", "contacts"] : ["logins"],
  }[role] || ["logins"];
}

/** Re-check the lock a little after the vault would close by itself. */
function vtTouch() {
  clearTimeout(vtTouch.t);
  const mins = VT.st?.unlock_minutes || 10;
  vtTouch.t = setTimeout(() => { if (location.hash.startsWith("#login-vault") && VT.box) viewVault(VT.box); },
    (mins * 60 + 3) * 1000);
}

async function vapi(path, opts) {
  try {
    const r = await api(path, opts);
    vtTouch();
    return r;
  } catch (ex) {
    if (ex.status === 423 && VT.box) { viewVault(VT.box); throw Object.assign(new Error("The vault locked itself"), { quiet: true }); }
    throw ex;
  }
}

const vtFail = (ex) => { if (!ex.quiet) toast(ex.message, true); };

async function viewVault(box, tab) {
  VT.box = box;
  if (tab && VT_TABS[tab]) VT.tab = tab;
  const st = VT.st = await api("/api/vault/status");
  const head = `<div class="crumbs"><a href="#task-management">Task Management</a> › Login Vault</div>`;
  if (!st.locations.length) {
    box.innerHTML = head + `<div class="table-wrap"><div class="empty">The Login Vault is not turned on at any of your
      locations. ${st.is_admin ? "Turn it on in Task Management." : "Ask an admin to turn it on."}</div></div>`;
    return;
  }
  if (!st.key_ready) return vtKeyScreen(box, head, st);
  if (!st.two_step_on) return vtTwoStepScreen(box, head);
  if (!st.open) return vtUnlockScreen(box, head, st);
  if (!st.locations.some((l) => l.id === VT.loc)) VT.loc = st.locations[0].id;
  VT.ov = await vapi(`/api/vault/overview?location_id=${VT.loc}`);
  const tabs = vtTabs(VT.ov.role);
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
      <span class="badge role-${VT.ov.role === "corporate" ? "admin" : esc(VT.ov.role)}">${esc(VT.ov.role === "corporate" ? "Corporate" : VT.ov.role[0].toUpperCase() + VT.ov.role.slice(1))}</span>
      <span class="grow"></span>
      <button id="vt-lock" class="btn ghost" type="button">Lock</button></div>
    <div class="tabs" role="tablist">${tabs.map((k) =>
      `<a role="tab" href="#login-vault/${k}" class="${k === VT.tab ? "active" : ""}">${esc(VT_TABS[k])}${badge(k)}</a>`).join("")}</div>
    <div id="vt-body"></div>`;
  $("#vt-loc", box)?.addEventListener("change", (e) => { VT.loc = e.target.value; viewVault(box); });
  $("#vt-lock", box).addEventListener("click", async () => {
    try { await api("/api/vault/lock", { method: "POST" }); } catch (_) {}
    viewVault(box);
  });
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

function vtTwoStepScreen(box, head) {
  box.innerHTML = head + `<div class="page-head"><h1>Login Vault</h1></div>
    <div class="card panel vt-setup"><h2>Set up two-step sign-in</h2>
      <p>The vault asks for a code from an authenticator app on your phone, as well as your password.
        Use any authenticator app, for example <b>Google Authenticator</b>, <b>Microsoft Authenticator</b>
        or the <b>Passwords</b> app on iPhone.</p>
      <button class="btn primary" type="button" id="vt-start">Start</button>
      <div id="vt-qr" hidden></div></div>`;
  $("#vt-start", box).addEventListener("click", async (ev) => {
    ev.target.disabled = true;
    try {
      const r = await api("/api/vault/two-step/start", { method: "POST" });
      ev.target.hidden = true;
      const q = $("#vt-qr", box);
      q.hidden = false;
      q.innerHTML = `<ol class="steps">
        <li>In the app, add an account and scan this code:<div class="qr">${r.qr}</div>
          <p class="muted">On this phone? <a href="${esc(r.uri)}">Open it in the authenticator app</a>.
          Or type this key: <code class="key">${esc(r.key)}</code></p></li>
        <li>Type the 6-digit code the app shows:</li></ol>
        <form class="code-form"><input name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="7"
          placeholder="123456" required><button class="btn primary" type="submit">Turn on</button></form>
        <p class="error" hidden></p>`;
      vtCodeForm(q, async (code) => {
        await api("/api/vault/two-step/confirm", { method: "POST", body: { code } });
        toast("Two-step sign-in is on");
        viewVault(box);
      });
    } catch (ex) { ev.target.disabled = false; toast(ex.message, true); }
  });
}

function vtUnlockScreen(box, head, st) {
  box.innerHTML = head + `<div class="page-head"><h1>Login Vault</h1></div>
    <div class="card panel vt-setup vt-unlock"><h2>🔒 The vault is locked</h2>
      ${st.locked_minutes ? `<p class="note warn">Too many wrong codes. Try again in ${st.locked_minutes} minute(s).</p>` : ""}
      <p>Type the 6-digit code from your authenticator app.</p>
      <form class="code-form"><input name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="7"
        placeholder="123456" required><button class="btn primary" type="submit">Open</button></form>
      <p class="error" hidden></p>
      <p class="muted small">It locks again after ${st.unlock_minutes} minutes without use. Lost your phone? Ask an admin to
        reset your two-step sign-in.</p></div>`;
  vtCodeForm(box, async (code) => {
    await api("/api/vault/unlock", { method: "POST", body: { code } });
    viewVault(box);
  });
}

function vtCodeForm(el, send) {
  const f = el.querySelector(".code-form"), err = el.querySelector(".error");
  f.code.focus();
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    err.hidden = true;
    try { await send(f.code.value.replace(/\D/g, "")); }
    catch (ex) { err.textContent = ex.message; err.hidden = false; f.code.select(); }
  });
}

/** Ask for a fresh code (owner-only logins). Resolves to the code, or null. */
function vtAskCode(title, withReason = false) {
  return new Promise((resolve) => {
    const d = modal(title, `<form class="grid code-form">
      ${withReason ? `<p class="note warn span2">Emergency access: the owner is told straight away, with your reason.</p>
        <label class="span2">Why do you need it?<input name="reason" maxlength="300" required></label>` : ""}
      <label class="span2">Code from your authenticator app<input name="code" inputmode="numeric"
        autocomplete="one-time-code" maxlength="7" placeholder="123456" required></label>
      <div class="actions span2"><span class="grow"></span><button class="btn ghost" type="button" data-cancel>Cancel</button>
        <button class="btn primary" type="submit">Continue</button></div></form>`);
    let done = false;
    const f = d.querySelector("form");
    (f.reason || f.code).focus();
    f.querySelector("[data-cancel]").addEventListener("click", () => d.close());
    d.addEventListener("close", () => { if (!done) resolve(null); });
    f.addEventListener("submit", (e) => {
      e.preventDefault();
      if (withReason && f.reason.value.trim().length < 5) { toast("Please give a reason", true); return; }
      done = true;
      resolve({ code: f.code.value.replace(/\D/g, ""), reason: withReason ? f.reason.value.trim() : "" });
      d.close();
    });
  });
}

/* ---------- Reveal and copy ---------- */
async function vtSecret(e, body) {
  let extra = {};
  if (e.needs_code || e.emergency) {
    const a = await vtAskCode(e.emergency ? `Emergency access: ${e.name}` : `Code needed: ${e.name}`, e.emergency);
    if (!a) return null;
    extra = a;
  }
  return vapi(`/api/vault/entries/${e.id}/secret`, { method: "POST", body: { ...body, ...extra } });
}

async function vtReveal(e, body = {}) {
  try {
    const r = await vtSecret(e, { action: "reveal", field: "password", ...body });
    if (r) vtShowSecret(e, r, body.field === "otp" ? "Sign-in code" : body.history_id ? "Old password" : "Password");
  } catch (ex) { vtFail(ex); }
}

function vtShowSecret(e, r, label) {
  let left = r.seconds || r.clear_after || 30;
  const d = modal(`${label}: ${e.name}`, `<div class="secret-box big"><code>${esc(r.value)}</code>
      <button class="btn small ghost" type="button" data-copy>Copy</button></div>
    <p class="muted small" data-left></p>`);
  const tick = () => {
    d.querySelector("[data-left]").textContent = r.seconds
      ? `This code changes in ${left} seconds.` : `This closes by itself in ${left} seconds.`;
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

async function vtCopy(e, body = {}) {
  let r;
  try {
    r = await vtSecret(e, { action: "copy", field: "password", ...body });
    if (!r) return;
    await vtClip(r.value, r.clear_after);
  } catch (ex) {
    if (r) vtShowSecret(e, r, "Copy it from here"); // the browser did not allow copying straight away
    else vtFail(ex);
  }
}

/* ---------- Logins ---------- */
async function vtLogins(body) {
  const ov = VT.ov, role = ov.role, manage = role === "owner" || role === "manager";
  const words = VT.q.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = ov.entries.filter((e) => (VT.showOff || e.active) && words.every((w) =>
    [e.name, e.category, e.username, e.site, e.notes, e.account_email].join(" ").toLowerCase().includes(w)));
  const cats = [...new Set(rows.map((e) => e.category))];
  body.innerHTML = `
    <div class="toolbar">
      <input id="vt-q" type="search" placeholder="Search logins…" value="${esc(VT.q)}">
      ${manage ? `<label class="check"><input id="vt-off" type="checkbox" ${VT.showOff ? "checked" : ""}> Show turned off</label>` : ""}
      ${role !== "staff" ? `<button id="vt-export" class="btn ghost" type="button">Download list (no passwords)</button>` : ""}
      ${role !== "staff" ? `<button id="vt-starter" class="btn ghost" type="button">Add the starter list</button>` : ""}
      ${manage ? `<button id="vt-add" class="btn primary" type="button">+ Add login</button>` : ""}
    </div>
    ${ov.emergency ? `<p class="note warn">You are the <b>emergency person</b> for this location: if the owner cannot be
      reached, you can open <b>Owner only</b> logins. The owner is told each time, with your reason.</p>` : ""}
    ${role === "corporate" ? `<p class="muted">As Corporate you see only the logins an owner shares with Corporate.</p>` : ""}
    ${rows.length ? cats.map((c) => `<h3 class="vt-cat">${esc(c)}</h3><div class="vt-list">${
      rows.filter((e) => e.category === c).map(vtCard).join("")}</div>`).join("")
      : `<div class="table-wrap"><div class="empty">${ov.entries.length ? "No logins match." : role === "staff"
        ? "No logins have been given to you yet. Ask your manager." : "No logins yet."}</div></div>`}`;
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
    ({ reveal: () => vtReveal(e), copy: () => vtCopy(e), otp: () => vtReveal(e, { field: "otp" }),
      otpcopy: () => vtCopy(e, { field: "otp" }), user: () => vtClip(e.username, 30),
      edit: () => vtEntryDialog(e), history: () => vtHistory(e), photo: () => vtPhoto(e),
      staff: () => vtStaffDialog(e, false), on: () => vtSetActive(e, true) })[b.dataset.act]();
  }));
}

function vtCard(e) {
  const btn = (act, label, cls = "ghost") => `<button class="btn small ${cls}" type="button" data-act="${act}" data-id="${esc(e.id)}">${label}</button>`;
  if (e.emergency) {
    return `<div class="vt-entry card"><div class="vt-top"><span class="lvl lvl-owner">Owner only</span>
      <b class="vt-name">${esc(e.name)}</b><span class="grow"></span>
      ${e.has_password ? btn("reveal", "Emergency access", "danger-ghost") : '<span class="muted small">No password saved</span>'}</div></div>`;
  }
  const row = (label, v) => v ? `<div><span>${esc(label)}</span>${v}</div>` : "";
  const link = e.link ? `<a href="${esc(e.link)}" target="_blank" rel="noopener noreferrer">${esc(e.link.replace(/^https?:\/\//, ""))}</a>` : "";
  const due = e.reminder_due && e.reminder_due <= today();
  const renew = e.renews_on && e.renews_on <= daysAgo(-30);
  return `<div class="vt-entry card ${e.active ? "" : "off"}">
    <div class="vt-top">
      <span class="lvl lvl-${esc(e.level)}">${esc(e.level_name)}</span>
      <b class="vt-name">${esc(e.name)}</b>
      ${e.needs_code ? '<span class="muted small" title="A code is asked each time">🔒 code each time</span>' : ""}
      ${e.active ? "" : '<span class="badge off">Turned off</span>'}
      ${due ? '<span class="badge cash-yellow">Change password</span>' : ""}
      ${renew ? '<span class="badge cash-yellow">Renewal soon</span>' : ""}
      <span class="grow"></span><span class="vt-acts">
      ${e.active && e.has_password ? btn("reveal", "Reveal") + btn("copy", "Copy", "primary") : ""}
      ${e.active && e.has_otp ? btn("otp", "Code") : ""}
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
      ${row("Account holder", esc(e.account_holder))}${row("Authenticator", esc(e.otp_note) + (e.has_otp ? " <b>(key saved here)</b>" : ""))}
      ${row("Notes", esc(e.notes).replace(/\n/g, "<br>"))}
      ${e.staff ? row("Staff who can see it", e.level === "staff" ? (e.staff.map((s) => esc(s.name)).join(", ") || "Nobody yet") +
        (e.can_assign ? " " + btn("staff", "Change") : "") : '<span class="muted">Only for "Assigned staff" logins</span>') : ""}
      ${row("Password changed", e.password_changed_at ? esc(when(e.password_changed_at)) : "")}
      ${row("Change reminder", e.remind_months ? `every ${e.remind_months} months, next ${esc(e.reminder_due)}` : "")}
      ${row("Renews or expires", esc(e.renews_on || ""))}
      ${row("Added", `${esc(when(e.created_at))} by ${esc(e.created_by_name)}`)}
    </div><div class="row-actions left">
      ${e.has_photo ? btn("photo", "Photo") : ""}
      ${e.active && e.has_otp ? btn("otpcopy", "Copy code") : ""}
      ${VT.ov.role === "owner" || VT.ov.role === "manager" ? btn("history", "Old passwords") : ""}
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
      ${rows.map((h) => `<tr><td>${esc(when(h.replaced_at))}${h.field === "otp" ? " (authenticator key)" : ""}</td><td>${esc(h.replaced_by_name)}</td>
        <td><button class="btn small ghost" type="button" data-h="${h.id}">Reveal</button></td></tr>`).join("")}</tbody></table>`
      : `<p class="muted">No older passwords. They are kept here, hidden, each time the password is changed.</p>`);
    d.querySelectorAll("[data-h]").forEach((b) => b.addEventListener("click", () => vtReveal(e, { history_id: +b.dataset.h })));
  } catch (ex) { vtFail(ex); }
}

function vtStaffPicker(selected) {
  const staff = VT.ov.people.filter((p) => p.role === "staff");
  return staff.length ? staff.map((p) => `<label class="check"><input type="checkbox" name="staff" value="${esc(p.id)}"
    ${selected.includes(p.id) ? "checked" : ""}> ${esc(p.name)} <span class="muted small">${esc(p.role_name)}</span></label>`).join("")
    : '<p class="muted small">No staff work at this location yet.</p>';
}

function vtStaffDialog(e, viaAccess) {
  const d = modal(`Staff who can see ${e.name}`, `<form><fieldset><legend>Named staff</legend>
      ${vtStaffPicker(e.staff.map((s) => s.id))}</fieldset>
    <p class="muted small">This lasts until a manager or the owner takes it away.</p>
    <div class="actions"><span class="grow"></span><button class="btn ghost" type="button" data-cancel>Cancel</button>
      <button class="btn primary" type="submit">Save</button></div></form>`);
  const f = d.querySelector("form");
  f.querySelector("[data-cancel]").addEventListener("click", () => d.close());
  f.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const ids = [...f.querySelectorAll("[name=staff]:checked")].map((c) => c.value);
    try {
      await vapi(`/api/vault/entries/${e.id}/${viaAccess ? "access" : "staff"}`, { method: "PUT", body: { staff_ids: ids } });
      d.close(); toast("Saved"); viewVault(VT.box);
    } catch (ex) { vtFail(ex); }
  });
}

function vtMakePassword() {
  const chars = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!@#$%*-_";
  const r = crypto.getRandomValues(new Uint32Array(18));
  return [...r].map((n) => chars[n % chars.length]).join("");
}

function vtEntryDialog(e) {
  const ov = VT.ov, owner = ov.role === "owner", r = e || { level: "manager", category: ov.categories[0] };
  const levels = Object.keys(VT_LEVEL_HELP).filter((k) => owner || !e || VT_RANK[k] >= VT_RANK[e.level]);
  const v = (k) => esc(r[k] ?? "");
  const d = modal(e ? `Edit ${e.name}` : "Add a login", `<form class="grid" novalidate>
    <label>Category<select name="category">${ov.categories.map((c) => `<option ${c === r.category ? "selected" : ""}>${esc(c)}</option>`).join("")}
      <option value="__new">+ New category…</option></select></label>
    <label>Name<input name="name" required maxlength="200" value="${v("name")}" placeholder="e.g. Uber Eats tablet"></label>
    <label class="span2">Who can see it<select name="level">${levels.map((k) =>
      `<option value="${k}" ${r.level === k ? "selected" : ""}>${esc(VT_LEVEL_HELP[k])}</option>`).join("")}</select></label>
    <fieldset class="span2 vt-staff"><legend>Staff who can see it</legend>${vtStaffPicker((r.staff || []).map((s) => s.id))}</fieldset>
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
    <h3 class="span2">Authenticator codes</h3>
    <label class="span2">Where the codes go <span class="opt">(optional)</span><input name="otp_note" maxlength="2000" value="${v("otp_note")}" placeholder="e.g. Google Authenticator on the owner's phone"></label>
    ${owner ? `<label class="span2">Store the authenticator key here <span class="opt">(owner only, optional${r.has_otp ? "; empty keeps the saved key" : ""})</span>
      <input name="otp_secret" maxlength="500" autocomplete="off" placeholder="The set-up key or otpauth:// link"></label>
      ${r.has_otp ? '<label class="check span2"><input type="checkbox" name="remove_otp"> Remove the saved authenticator key</label>' : ""}
      <label class="check span2"><input type="checkbox" name="confirm_each_time" ${r.confirm_each_time ? "checked" : ""}> Ask for a code every time, even for managers and staff</label>` : ""}
    <h3 class="span2">Notes and reminders</h3>
    <label class="span2">Notes <span class="opt">(e.g. which device it is used on)</span><textarea name="notes" rows="2" maxlength="5000">${v("notes")}</textarea></label>
    <label>Password change reminder<select name="remind_months"><option value="">No reminder</option>
      ${[3, 6, 12].map((m) => `<option value="${m}" ${r.remind_months === m ? "selected" : ""}>Every ${m} months</option>`).join("")}</select></label>
    <label>Renews or expires on <span class="opt">(optional)</span><input name="renews_on" type="date" value="${v("renews_on")}"></label>
    <div class="span2 photo-row">Photo <span class="opt">(e.g. the label on a tablet)</span>
      <span data-photo-state>${r.has_photo ? "Saved" : "None"}</span>
      <label class="btn small ghost file">Add photo<input type="file" accept="image/*" capture="environment" hidden></label></div>
    <p class="error span2" hidden></p>
    <div class="actions span2 sticky">
      ${e ? '<button class="btn danger-ghost" type="button" data-off>Turn off</button>' : ""}
      ${e && owner ? '<button class="btn danger-ghost" type="button" data-delete>Delete for good</button>' : ""}
      <span class="grow"></span><button class="btn ghost" type="button" data-cancel>Cancel</button>
      <button class="btn primary" type="submit">Save</button></div></form>`, { wide: true });
  const f = d.querySelector("form"), err = f.querySelector(".error");
  const fail = (m) => { err.textContent = m; err.hidden = false; err.scrollIntoView({ block: "nearest" }); };
  let photoId = null, keepPhoto = !!r.has_photo;
  const sync = () => {
    const canAssign = owner || !e || e.can_assign;
    f.querySelector(".vt-staff").hidden = f.level.value !== "staff" || !canAssign;
  };
  f.level.addEventListener("change", sync);
  sync();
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
    if (!confirm(`Turn off ${e.name}? It is hidden from staff and kept, and can be turned on again.`)) return;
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
    for (const k of ["name", "level", "username", "site", "link", "account_email", "account_phone",
      "verification_contact", "verification_holder", "support_contact", "account_number", "account_holder",
      "otp_note", "notes"]) body[k] = val(k);
    body.password = f.password.value;
    body.remind_months = val("remind_months") ? +val("remind_months") : null;
    body.renews_on = val("renews_on") || null;
    body.photo_id = photoId || (keepPhoto && e ? e.photo_id : null);
    if (owner) {
      body.otp_secret = val("otp_secret");
      body.remove_otp = !!f.remove_otp?.checked;
      body.confirm_each_time = f.confirm_each_time.checked;
    }
    if (body.level === "staff" && !f.querySelector(".vt-staff").hidden) {
      body.staff_ids = [...f.querySelectorAll("[name=staff]:checked")].map((c) => c.value);
    }
    if (!owner && body.level === "owner" && !confirm("Owner only: you will no longer see this login after saving. Continue?")) return;
    try {
      if (e) await vapi(`/api/vault/entries/${e.id}`, { method: "PUT", body });
      else await vapi("/api/vault/entries", { method: "POST", body });
      d.close();
      toast(e ? "Saved" : "Login added");
      viewVault(VT.box);
    } catch (ex) { if (!ex.quiet) fail(ex.message); }
  });
}

/* ---------- Access control (owner) ---------- */
async function vtAccess(body) {
  const ov = VT.ov, s = ov.settings;
  const managers = ov.people.filter((p) => p.role === "manager");
  const candidates = ov.people.filter((p) => (p.role === "manager" || p.role === "owner") && p.id !== state.me.id);
  const cats = [...new Set(ov.entries.map((e) => e.category))];
  const nm = (ids) => ids.map((i) => esc(ov.people.find((p) => p.id === i)?.name || "(gone)")).join(", ");
  const sw = (e, k, label) => `<label class="switch" title="${esc(label)}"><input type="checkbox" data-sw="${k}" data-id="${esc(e.id)}"
    ${e[k] ? "checked" : ""}><span>${esc(label)}</span></label>`;
  body.innerHTML = `
    <form id="vt-settings" class="card panel"><h2>Settings for this location</h2><div class="form-row">
      <label>Emergency person <span class="opt">(opens Owner only logins if you cannot be reached)</span>
        <select name="emergency_user_id"><option value="">Nobody</option>${candidates.map((p) =>
          `<option value="${esc(p.id)}" ${s.emergency_user_id === p.id ? "selected" : ""}>${esc(p.name)} (${esc(p.role_name)})</option>`).join("")}</select></label>
      <label>Leaving checklist due within (hours)<input name="leaver_hours" type="number" min="1" max="168" value="${s.leaver_hours}"></label>
      <label class="check"><input type="checkbox" name="staff_see_contacts" ${s.staff_see_contacts ? "checked" : ""}> Staff can see the service contacts</label>
      <button class="btn primary" type="submit">Save settings</button></div></form>
    <p class="muted">Click to choose who sees each login. Changes apply at once. People without access do not see that a login exists.</p>
    ${cats.length ? cats.map((c) => `<div class="card vt-acc">
      <div class="vt-acc-head"><h3>${esc(c)}</h3><span class="grow"></span>
        <span class="muted small">Whole category:</span>
        <button class="btn small ghost" type="button" data-cat="${esc(c)}" data-k="managers_on" data-v="1">Managers on</button>
        <button class="btn small ghost" type="button" data-cat="${esc(c)}" data-k="managers_on" data-v="0">Managers off</button>
        <button class="btn small ghost" type="button" data-cat="${esc(c)}" data-k="shared_with_corporate" data-v="1">Share with Corporate</button>
        <button class="btn small ghost" type="button" data-cat="${esc(c)}" data-k="shared_with_corporate" data-v="0">Stop sharing</button></div>
      <table class="cards"><thead><tr><th>Login</th><th>Level</th><th>Managers</th><th>Assigned staff</th><th>Other</th></tr></thead><tbody>
      ${ov.entries.filter((e) => e.category === c).map((e) => `<tr class="${e.active ? "" : "off"}">
        <td data-label="Login"><b>${esc(e.name)}</b>${e.active ? "" : ' <span class="badge off">Turned off</span>'}</td>
        <td data-label="Level"><select data-level="${esc(e.id)}">${Object.keys(VT_LEVEL_HELP).map((k) =>
          `<option value="${k}" ${e.level === k ? "selected" : ""}>${esc(ov.levels[k])}</option>`).join("")}</select></td>
        <td data-label="Managers">${e.level === "owner" ? '<span class="muted">No (Owner only)</span>' : `${sw(e, "managers_on", "On")}
          <div class="sub">${e.manager_ids.length ? "Only " + nm(e.manager_ids) : "All managers"}
          ${managers.length ? `<button class="btn small ghost" type="button" data-mgrs="${esc(e.id)}">Choose</button>` : ""}</div>`}</td>
        <td data-label="Assigned staff">${e.level === "staff" ? `${e.staff.map((x) => esc(x.name)).join(", ") || '<span class="muted">Nobody</span>'}
          <button class="btn small ghost" type="button" data-staff="${esc(e.id)}">Choose</button>
          <div class="sub">${sw(e, "managers_can_assign", "Managers may assign")}</div>` : '<span class="muted">—</span>'}</td>
        <td data-label="Other">${sw(e, "shared_with_corporate", "Shared with Corporate")}<br>${e.level === "owner" ? '<span class="muted small">Code every time</span>' : sw(e, "confirm_each_time", "Code every time")}</td>
      </tr>`).join("")}</tbody></table></div>`).join("") : `<div class="table-wrap"><div class="empty">No logins yet.</div></div>`}`;
  const put = async (id, data) => {
    try { await vapi(`/api/vault/entries/${id}/access`, { method: "PUT", body: data }); toast("Saved"); viewVault(VT.box); }
    catch (ex) { vtFail(ex); viewVault(VT.box); }
  };
  body.querySelectorAll("[data-sw]").forEach((c) => c.addEventListener("change", () => put(c.dataset.id, { [c.dataset.sw]: c.checked })));
  body.querySelectorAll("[data-level]").forEach((sel) => sel.addEventListener("change", () => put(sel.dataset.level, { level: sel.value })));
  body.querySelectorAll("[data-staff]").forEach((b) => b.addEventListener("click", () =>
    vtStaffDialog(ov.entries.find((e) => e.id === b.dataset.staff), true)));
  body.querySelectorAll("[data-mgrs]").forEach((b) => b.addEventListener("click", () => {
    const e = ov.entries.find((x) => x.id === b.dataset.mgrs);
    const d = modal(`Managers who can see ${e.name}`, `<form><fieldset><legend>Leave all unticked for every manager</legend>
      ${managers.map((p) => `<label class="check"><input type="checkbox" name="m" value="${esc(p.id)}" ${e.manager_ids.includes(p.id) ? "checked" : ""}> ${esc(p.name)}</label>`).join("")}
      </fieldset><div class="actions"><span class="grow"></span><button class="btn primary" type="submit">Save</button></div></form>`);
    d.querySelector("form").addEventListener("submit", (ev) => {
      ev.preventDefault();
      const ids = [...d.querySelectorAll("[name=m]:checked")].map((c) => c.value);
      d.close();
      put(e.id, { manager_ids: ids });
    });
  }));
  body.querySelectorAll("[data-cat]").forEach((b) => b.addEventListener("click", async () => {
    try {
      const r = await vapi("/api/vault/access/category", { method: "POST",
        body: { location_id: VT.loc, category: b.dataset.cat, [b.dataset.k]: b.dataset.v === "1" } });
      toast(`${r.changed} login(s) changed`); viewVault(VT.box);
    } catch (ex) { vtFail(ex); }
  }));
  $("#vt-settings", body).addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = ev.target;
    try {
      await vapi(`/api/vault/settings/${VT.loc}`, { method: "PUT", body: { emergency_user_id: f.emergency_user_id.value || null,
        leaver_hours: +f.leaver_hours.value || 24, staff_see_contacts: f.staff_see_contacts.checked } });
      toast("Settings saved"); viewVault(VT.box);
    } catch (ex) { vtFail(ex); }
  });
}

/* ---------- Service contacts ---------- */
async function vtContacts(body) {
  const r = await vapi(`/api/vault/contacts?location_id=${VT.loc}`);
  const role = r.role, canLoc = role === "owner", canBrand = role === "corporate";
  const probs = [...new Set(r.contacts.map((c) => c.problem))];
  body.innerHTML = `<div class="toolbar"><p class="muted grow">Who to call when something stops working.
      ${canBrand ? "As Corporate you set the company for every location of the brand; an owner can choose a different one for their location." : ""}
      ${canLoc ? "Corporate may set companies for every location; you can set a different one for this location." : ""}</p>
    ${canLoc || canBrand ? `<button class="btn primary" type="button" data-add>+ Add company</button>` : ""}</div>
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
    const scope = c ? c.scope : canBrand ? "brand" : "location";
    const d = modal(c ? `Edit ${c.company}` : scope === "brand" ? "Add a company for every location" : "Add a company for this location",
      `<form class="grid"><label>Type of problem<input name="problem" list="vt-probs" required maxlength="60" value="${esc(c?.problem || "")}">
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

/* ---------- Devices ---------- */
async function vtDevices(body) {
  const r = await vapi(`/api/vault/devices?location_id=${VT.loc}`);
  const logins = VT.ov.entries.filter((e) => !e.emergency && e.active);
  body.innerHTML = `<div class="toolbar"><p class="muted grow">Tablets, terminals, routers and other devices, with the logins that go with them.
      Useful for repairs and insurance.</p><button class="btn primary" type="button" data-add>+ Add device</button></div>
    <div class="table-wrap">${r.devices.length ? `<table class="cards"><thead><tr><th>Device</th><th>Model</th><th>Serial number</th>
      <th>Where</th><th>Logins</th><th></th></tr></thead><tbody>${r.devices.map((d) => `<tr>
      <td data-label="Device"><b>${esc(d.name)}</b><div class="sub">${esc(d.kind)}</div></td>
      <td data-label="Model">${esc(d.model)}</td><td data-label="Serial number">${esc(d.serial)}</td>
      <td data-label="Where">${esc(d.place)}</td><td data-label="Logins">${d.entries.map((x) => esc(x.name)).join(", ")}</td>
      <td><div class="row-actions"><button class="btn small ghost" type="button" data-edit="${esc(d.id)}">Edit</button></div></td></tr>`).join("")}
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
  body.querySelector("[data-add]").addEventListener("click", () => open(null));
  body.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => open(r.devices.find((x) => x.id === b.dataset.edit))));
}

/* ---------- Someone left (SOP section 11) ---------- */
async function vtLeavers(body) {
  const rows = await vapi(`/api/vault/leavers?location_id=${VT.loc}`);
  const who = VT.ov.people.filter((p) => p.id !== state.me.id && (VT.ov.role === "owner" || p.role !== "owner"));
  body.innerHTML = `<form id="vt-leave" class="card panel"><h2>Someone left or changed role</h2>
      <p class="muted small">Their logins are taken away at once, and every login they could see is listed below so its
        password is changed. This also starts by itself when an admin turns off an account or takes away a location.</p>
      <div class="form-row"><label>Person<select name="person_id" required><option value="">Choose…</option>
        ${who.map((p) => `<option value="${esc(p.id)}">${esc(p.name)} (${esc(p.role_name)})</option>`).join("")}</select></label>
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
    if (!confirm(`Take away every login ${name} has at this location, and start the checklist?`)) return;
    try {
      const r = await vapi("/api/vault/leavers", { method: "POST", body: { location_id: VT.loc, person_id: f.person_id.value, reason: f.reason.value } });
      toast(r.made ? "Checklist started" : "They could not see any logins here. Their assignments were removed.");
      viewVault(VT.box);
    } catch (ex) { vtFail(ex); }
  });
  body.querySelectorAll("[data-change]").forEach((b) => b.addEventListener("click", () => {
    const e = VT.ov.entries.find((x) => x.id === b.dataset.change);
    if (e && e.can_edit) vtEntryDialog(e); else toast("Only the owner can change this login", true);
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
  body.innerHTML = `<p class="muted">Every reveal, copy, change, assignment and deletion in this location's vault. Nobody can change
    or delete this log. Passwords are never in it.</p>
    <div class="table-wrap">${rows.length ? `<ul class="log">${rows.map((r) => `<li><div class="when">${esc(when(r.at))}</div>
      <div><b>${esc(r.who || "System")}</b> · ${esc(r.summary)}</div></li>`).join("")}</ul>` : `<div class="empty">Nothing yet.</div>`}</div>`;
}
