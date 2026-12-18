/* Emergency Contact List (Phase 1 Task Management, module 9). Uses the helpers in app.js and
   shrinkPhoto() in cash-out.js. Staff see the safety steps; managers and (assigned) supervisors
   also see the contact list. A copy of what the person may see is kept on the device, so the
   list and the steps still work when the internet is down. Signing out removes it. */
"use strict";

const EC = { st: null, loc: null, tab: null, ov: null, q: "", cat: "", sit: "", session: {},
  box: null, callFilter: null, tableBrand: "", hideLocs: new Set(), offLoc: null, offTab: null };
const EC_TABS = { contacts: "Contacts", emergency: "🚨 Emergency steps", calls: "Service calls",
  table: "Locations", settings: "Settings", alerts: "Alerts" };
const EC_KEY = "rds_ec_offline";
const EC_METHODS = { call: "Call", text: "Text", email: "Email" };
const EC_OUTCOMES = { reached: "Reached", booked: "Booked", no_answer: "No answer", not_available: "Not available" };
const EC_STATUS = { open: ["Open", "cash-yellow"], resolved: ["Resolved, waiting for the manager", "st-submitted"],
  closed: ["Closed", "cash-green"] };
const EC_FIELD_IDEAS = ["Landlord", "Building address", "Gas shut-off location", "Power panel location",
  "Water shut-off location", "Alarm code reference", "Meeting point"];

views["emergency-contacts"] = viewEmergency;
viewEmergency.module = true;

/* SOP section 15, word for word. cats: the matching contacts; c911: a Call 911 button;
   team: the after-hours "who to call first" list; field: a location column to show. */
const EC_SITUATIONS = [
  { key: "fire", name: "Fire", icon: "🔥", steps: [
    { t: "Get everyone out. Do not stop for belongings." },
    { t: "Call 911 from outside the building.", c911: true },
    { t: "Use an extinguisher or the hood suppression system only if the fire is small, you are trained, and you have a clear way out." },
    { t: "Meet at the set meeting point and count the staff.", field: "meeting point" },
    { t: "Do not go back in until the fire department says it is safe." },
    { t: "Call the Manager and the Owner, then the landlord, Fire Safety Services and the insurance claims line.",
      team: true, cats: ["landlord", "fire_safety", "insurance"] },
    { t: "After the all-clear, take photos, fill in an incident report and log the call." }] },
  { key: "gas", name: "Gas leak", icon: "💨", steps: [
    { t: "If you smell gas, do not use switches, lighters, phones or equipment inside." },
    { t: "Get everyone out and leave the doors open if you can do it safely." },
    { t: "From outside, call 911 and the gas utility emergency line.", c911: true, cats: ["gas_utility"] },
    { t: "Keep people away from the building until it is cleared." },
    { t: "Call the Manager, the Owner and the landlord.", team: true, cats: ["landlord"] },
    { t: "Do not restart gas equipment until a licensed tradesperson has checked it." },
    { t: "Log the call and record what was done." }] },
  { key: "power", name: "No power", icon: "🔌", steps: [
    { t: "Check with the building or neighbours to see whether it is a wider outage. Check the breakers only if it is safe.", field: "power panel" },
    { t: "Call the power utility outage line and note the time the power went out.", cats: ["power_utility"] },
    { t: "Keep cooler and freezer doors closed." },
    { t: "Do not cook if the hood exhaust or lights are not working." },
    { t: "Check food temperatures by thermometer and record them. The Manager decides what to discard, and records it on the wastage sheet." },
    { t: "If it is a building problem and not an outage, call the Electrician (and the landlord if it is their equipment).", cats: ["electrician", "landlord"] },
    { t: "Tell the Owner, and pause delivery platforms if the location cannot operate.", team: true, cats: ["delivery"] }] },
  { key: "internet", name: "No internet", icon: "📶", steps: [
    { t: "Restart the router and wait a few minutes. Check that the cables are plugged in." },
    { t: "If still down, call the internet provider (Primary, then Backup) and give the account number from the entry.", cats: ["internet"] },
    { t: "If allowed, use a phone hotspot to keep the debit machine and POS running." },
    { t: "Use the offline copy of this list and the Login Vault entries." },
    { t: "Pause delivery platforms if orders cannot be received.", cats: ["delivery"] },
    { t: "Tell the Manager. Log the outage time and when it ended.", team: true }] },
  { key: "debit", name: "Debit machine not working", icon: "💳", steps: [
    { t: "Check the power, the cable and the internet connection, then restart the machine." },
    { t: "If it still fails, call the debit machine provider support line.", cats: ["debit"] },
    { t: "Put up the sign: cash only until the machine works." },
    { t: "Use a backup terminal if there is one." },
    { t: "Record every sale made while the machine is down." },
    { t: "Tell the Manager. Log the problem and when it was fixed.", team: true }] },
  { key: "phone", name: "Phone line not working", icon: "☎️", steps: [
    { t: "Use a mobile phone to call the phone provider.", cats: ["phone"] },
    { t: "Ask the provider to forward the main number to the Manager's mobile." },
    { t: "Update the phone number on the delivery platforms if it will be down for long.", cats: ["delivery"] },
    { t: "Tell the Manager and the Owner. Log the outage.", team: true }] },
  { key: "pos", name: "POS not working", icon: "🧾", steps: [
    { t: "Check the power and the internet, then restart the POS." },
    { t: "If it still fails, call POS support and give the account number from the entry.", cats: ["pos"] },
    { t: "Switch to paper order tickets, and keep the kitchen running." },
    { t: "Take card payments on the debit machine, and record every sale on paper." },
    { t: "Enter the paper sales into the POS or the app when it is back." },
    { t: "Tell the Manager. Log the problem and when it was fixed.", team: true }] },
];

const ecTel = (p) => String(p || "").replace(/[^\d+]/g, "");
const ecFail = (ex) => toast(ex.message, true);
const ecLocName = (l) => `${l.name}${l.city && !l.name.includes(l.city) ? ` (${l.city})` : ""}`;
const ecDay = (iso) => iso ? new Date(iso.endsWith("Z") ? iso : iso + "Z").toLocaleDateString(undefined,
  { month: "short", day: "numeric", year: "numeric" }) : "never";
const EC_911 = `<div class="ec-911" role="alert"><div><b>Fire, injury, gas smell or any danger to people: call 911 first.</b>
  <span>Get everyone safe, then follow the steps on the Emergency steps tab.</span></div>
  <a class="btn ec-911-btn" href="tel:911">📞 Call 911</a></div>`;

/* ---------- Offline copy ---------- */
function ecSnap() {
  try { return JSON.parse(localStorage.getItem(EC_KEY) || "null"); } catch (_) { return null; }
}

async function ecSaveSnap(force = false) {
  if (!force && Date.now() - (ecSaveSnap.at || 0) < 60000) return;
  ecSaveSnap.at = Date.now();
  try {
    const s = await api("/api/emergency/offline");
    const b = state.me?.brand;
    s.brand = b ? { name: b.name, colour: b.colour } : null; // the brand's look on the offline screen
    if (token) localStorage.setItem(EC_KEY, JSON.stringify(s));
  } catch (_) {}
}

/** The app was opened with no internet: show the offline copy (app.js calls this). */
function offlineStart() {
  const b = ecSnap()?.brand;
  if (b) {
    applyTheme(b.colour);
    $("#identity").innerHTML = `${brandMark(b, "logo")}<span>${esc(b.name)}</span>`;
  }
  $("#login-view").hidden = true;
  $("#app-view").hidden = false;
  $("#nav").innerHTML = `<a class="active" href="#emergency-contacts">Emergency Contacts</a>`;
  ecOffline($("#content"));
}

function ecOffline(box) {
  const snap = ecSnap(), locs = snap?.locations || [];
  if (!locs.some((l) => l.id === EC.offLoc)) EC.offLoc = locs[0]?.id;
  const l = locs.find((x) => x.id === EC.offLoc);
  const tabs = l?.sees_contacts ? ["contacts", "emergency"] : ["emergency"];
  if (!tabs.includes(EC.offTab)) EC.offTab = tabs[0];
  box.innerHTML = `<div class="page-head"><h1>Emergency Contacts</h1>
      ${locs.length > 1 ? `<select id="ec-offloc" aria-label="Location">${locs.map((x) =>
        `<option value="${esc(x.id)}" ${x.id === EC.offLoc ? "selected" : ""}>${esc(ecLocName(x))}</option>`).join("")}</select>`
        : l ? `<span class="muted">${esc(ecLocName(l))}</span>` : ""}</div>
    <div class="note ec-offline"><b>No internet: this is the copy saved on this device${snap ? ` on ${esc(when(snap.saved_at))}` : ""}.</b>
      Call buttons still work. Logging a call needs the internet.
      <button class="btn small ghost" type="button" id="ec-retry">Try again</button></div>
    ${EC_911}
    ${tabs.length > 1 ? `<div class="tabs" role="tablist">${tabs.map((k) =>
      `<a role="tab" href="#" data-offtab="${k}" class="${k === EC.offTab ? "active" : ""}">${esc(EC_TABS[k])}</a>`).join("")}</div>` : ""}
    <div id="ec-body"></div>`;
  $("#ec-offloc", box)?.addEventListener("change", (e) => { EC.offLoc = e.target.value; ecOffline(box); });
  $("#ec-retry", box).addEventListener("click", () => (state.me ? route() : start().catch((ex) => ex.offline ? ecOffline(box) : signedOut())));
  box.querySelectorAll("[data-offtab]").forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault(); EC.offTab = a.dataset.offtab; ecOffline(box);
  }));
  const body = $("#ec-body", box);
  const data = l || { sees_contacts: false, categories: [], after_hours: [], fields: [] };
  if (EC.offTab === "contacts") {
    body.innerHTML = `<div class="ec-cats">${data.categories.map((c) => ecCatCard(c, { offline: true, responsibilities: data.responsibilities })).join("")
      || '<div class="table-wrap"><div class="empty">No contacts were saved.</div></div>'}</div>`;
  } else {
    ecSteps(body, data, { offline: true });
  }
}

/* The safety steps on the sign-in screen (no saved data: anyone at the device may see them). */
function ecLoginSteps() {
  const d = modal("Emergency steps", `${EC_911}<div id="ec-login-steps"></div>`, { wide: true });
  ecSteps(d.querySelector("#ec-login-steps"), { sees_contacts: false, categories: [], after_hours: [], fields: [] },
    { offline: true });
}
document.getElementById("login-emergency")?.addEventListener("click", ecLoginSteps);

/* ---------- The module ---------- */
function ecTabs(ov) {
  const t = [];
  if (ov.sees_contacts) t.push("contacts");
  t.push("emergency");
  if (ov.sees_contacts) t.push("calls", "table");
  if (ov.can_edit) t.push("settings", "alerts");
  return t;
}

async function viewEmergency(box, tab, arg) {
  EC.box = box;
  if (tab && EC_TABS[tab]) EC.tab = tab;
  if (tab === "contacts" && arg) { EC.cat = arg; EC.q = ""; }
  if (tab === "emergency" && arg) EC.sit = arg;
  const head = `<div class="crumbs"><a href="#task-management">Task Management</a> › Emergency Contacts</div>`;
  let st;
  try {
    st = EC.st = await api("/api/emergency/status");
    if (st.locations.length && !st.locations.some((l) => l.id === EC.loc)) EC.loc = st.locations[0].id;
    if (st.locations.length) EC.ov = await api(`/api/emergency/overview?location_id=${EC.loc}`);
  } catch (ex) {
    if (ex.offline) return ecOffline(box);
    throw ex;
  }
  if (!st.locations.length) {
    localStorage.removeItem(EC_KEY);
    box.innerHTML = head + `<div class="page-head"><h1>Emergency Contacts</h1></div>${EC_911}
      <div class="table-wrap"><div class="empty">Emergency Contacts is not turned on at any of your locations.
      ${st.is_admin ? "Turn it on in Task Management." : "Ask an admin to turn it on."}</div></div>`;
    return;
  }
  const ov = EC.ov, tabs = ecTabs(ov);
  if (!tabs.includes(EC.tab)) EC.tab = tabs[0];
  const brands = [...new Set(st.locations.map((l) => l.brand_name))];
  const opt = (l) => `<option value="${esc(l.id)}" ${l.id === EC.loc ? "selected" : ""}>${esc(ecLocName(l))}</option>`;
  const badge = (k) => k === "alerts" && ov.alerts_unread ? ` <span class="count">${ov.alerts_unread}</span>`
    : k === "calls" && ov.open_calls ? ` <span class="count">${ov.open_calls}</span>` : "";
  box.innerHTML = head + `
    <div class="page-head"><h1>Emergency Contacts</h1>
      ${st.locations.length > 1 ? `<select id="ec-loc" aria-label="Location">${brands.length > 1
        ? brands.map((b) => `<optgroup label="${esc(b)}">${st.locations.filter((l) => l.brand_name === b).map(opt).join("")}</optgroup>`).join("")
        : st.locations.map(opt).join("")}</select>` : `<span class="muted">${esc(ecLocName(ov.location))}</span>`}
      <span class="badge role-${esc(ov.role === "assigned" ? "supervisor" : ov.role)}">${esc(ov.role_name)}</span></div>
    ${EC_911}
    <div class="tabs" role="tablist">${tabs.map((k) =>
      `<a role="tab" href="#emergency-contacts/${k}" class="${k === EC.tab ? "active" : ""}">${esc(EC_TABS[k])}${badge(k)}</a>`).join("")}</div>
    <div id="ec-body"></div>`;
  $("#ec-loc", box)?.addEventListener("change", (e) => { EC.loc = e.target.value; EC.session = {}; viewEmergency(box); });
  const body = $("#ec-body", box);
  const render = { contacts: ecContacts, emergency: (b) => ecSteps(b, ov), calls: ecCalls, table: ecTable,
    settings: ecSettings, alerts: ecAlerts }[EC.tab];
  await render(body);
  ecSaveSnap();
}

/** Draw the page again after a change (and refresh the offline copy). */
async function ecRedraw() {
  ecSaveSnap.at = 0;
  if (EC.box && location.hash.startsWith("#emergency-contacts")) await viewEmergency(EC.box).catch(ecFail);
}

/* ---------- Contacts ---------- */
function ecContacts(body) {
  const ov = EC.ov;
  const groups = [...new Set(ov.categories.map((c) => c.group))];
  body.innerHTML = `<div class="toolbar">
      <input type="search" id="ec-q" placeholder="Search a company, a category or a problem" value="${esc(EC.q)}">
      <select id="ec-cat" aria-label="Category"><option value="">All categories</option>${groups.map((g) =>
        `<optgroup label="${esc(g)}">${ov.categories.filter((c) => c.group === g).map((c) =>
          `<option value="${esc(c.key)}" ${c.key === EC.cat ? "selected" : ""}>${esc(c.name)}${c.contacts.length ? ` (${c.contacts.length})` : ""}</option>`).join("")}</optgroup>`).join("")}</select>
      ${ov.can_edit ? `<button class="btn primary" type="button" id="ec-add">+ Add contact</button>
        <button class="btn ghost" type="button" id="ec-inactive">Inactive</button>
        <button class="btn ghost" type="button" id="ec-export">Export</button>` : ""}</div>
    <div id="ec-list"></div>`;
  const list = $("#ec-list", body);
  ecContactList(list);
  $("#ec-q", body).addEventListener("input", (e) => { EC.q = e.target.value; ecContactList(list); });
  $("#ec-cat", body).addEventListener("change", (e) => { EC.cat = e.target.value; ecContactList(list); });
  $("#ec-add", body)?.addEventListener("click", () => ecContactDialog(null, EC.cat || ""));
  $("#ec-inactive", body)?.addEventListener("click", ecInactiveList);
  $("#ec-export", body)?.addEventListener("click", () => ecDownload(`/api/emergency/export/contacts.csv?location_id=${EC.loc}`));
}

function ecContactList(list) {
  const ov = EC.ov, edit = ov.can_edit;
  const words = EC.q.toLowerCase().split(/\s+/).filter(Boolean);
  const hit = (c, x) => words.every((w) => [c.name, c.use, c.group, x?.company, x?.contact_name, x?.notes,
    x?.phone, x?.after_hours_phone, x?.email, x?.account_number].join(" ").toLowerCase().includes(w));
  let cats = ov.categories.filter((c) => !EC.cat || c.key === EC.cat);
  if (words.length) {
    cats = cats.map((c) => hit(c) ? c : { ...c, contacts: c.contacts.filter((x) => hit(c, x)) })
      .filter((c) => c.contacts.length || hit(c));
  }
  const full = cats.filter((c) => c.contacts.length || EC.cat || words.length);
  const empty = EC.cat || words.length ? [] : cats.filter((c) => !c.contacts.length);
  list.innerHTML = `${full.length ? `<div class="ec-cats">${full.map((c) => ecCatCard(c, { responsibilities: ov.responsibilities })).join("")}</div>`
      : `<div class="table-wrap"><div class="empty">${words.length ? "Nothing matches your search." : "No contacts yet."}</div></div>`}
    ${empty.length ? `<div class="card panel ec-empty"><h2>No contacts yet</h2>
      <p class="muted small">${edit ? "Tap a category to add its Primary contact. Each category should have 2 to 3."
        : "Ask your manager to add contacts for these."}</p>
      <div class="ec-chips">${empty.map((c) => edit ? `<button class="btn small ghost" type="button" data-addcat="${esc(c.key)}">+ ${esc(c.name)}</button>`
        : `<span class="badge off">${esc(c.name)}</span>`).join("")}</div></div>` : ""}`;
  ecWire(list);
}

/** One category with its ranked contacts. */
function ecCatCard(c, { offline = false, responsibilities = "" } = {}) {
  const ov = EC.ov, edit = !offline && ov?.can_edit, max = ov?.max_contacts || 3;
  const ses = !offline && EC.session[c.key];
  return `<section class="card ec-cat" id="ec-cat-${esc(c.key)}">
    <div class="ec-cat-head"><h3>${esc(c.name)}</h3><span class="muted small grow">${esc(c.use || "")}</span>
      ${c.ranked !== false ? `<span class="muted small">${c.contacts.length} of ${max}</span>` : ""}
      ${edit && c.contacts.length < max ? `<button class="btn small ghost" type="button" data-addcat="${esc(c.key)}">+ Add</button>` : ""}</div>
    ${ses ? `<div class="note ec-open">Calling about: <b>${esc(ses.problem || "a problem")}</b>. Each call is added to the same
      log entry. <button class="btn small ghost" type="button" data-newproblem="${esc(c.key)}">New problem</button></div>` : ""}
    ${c.key === "landlord" ? `<div class="note ec-land"><b>What the landlord looks after:</b>
      ${responsibilities ? esc(responsibilities) : `<span class="muted">Not written yet${ov?.can_own ? " (Settings tab)" : ""}.</span>`}<br>
      <span class="small">Call the landlord first for roof leaks, structural damage, parking lot and common area problems, and anything
      the lease puts on the landlord. If the lease puts the repair on the tenant, call the matching service company and tell the landlord.
      Log every call to the landlord.</span></div>` : ""}
    ${c.key === "insurance" && ov?.insurance_link && !offline ? `<p class="small"><a href="#compliance/insurance">See the policy in the Compliance Folder</a></p>` : ""}
    ${c.contacts.map((x, i) => ecContactCard(c, x, i, offline)).join("")}
    ${edit && c.contacts.length === 1 && c.ranked !== false ? '<p class="muted small">Add a backup: each category should have 2 to 3 contacts.</p>' : ""}
    ${edit && c.hidden_defaults?.length ? `<p class="muted small">Hidden here: ${c.hidden_defaults.map((x) =>
      `${esc(x.company)} (franchise-wide) <button class="btn small ghost" type="button" data-unhide="${esc(x.id)}">Show again</button>`).join(" ")}</p>` : ""}
  </section>`;
}

function ecContactCard(c, x, i, offline) {
  const ov = EC.ov, edit = !offline && ov?.can_edit;
  const change = edit && (x.scope === "location" || ov.is_admin);
  const tryAttr = (m) => offline ? "" : ` data-try="${esc(x.id)}" data-cat="${esc(c.key)}" data-method="${m}"`;
  const acct = c.key === "insurance" ? "Policy number" : "Account number";
  const info = [["Hours", x.hours], ["How fast they come", x.response], [acct, x.account_number],
    ["Service area", x.service_area], ["Building address and unit", x.building_address],
    ["Lease reference", x.lease_reference], ["Notes", x.notes]].filter(([, v]) => v);
  return `<div class="ec-contact ${x.flagged ? "flag" : ""}">
    <div class="vt-top">${x.rank ? `<span class="badge ec-rank r${Math.min(i, 3)}">${esc(x.rank)}</span>` : ""}
      <b class="vt-name">${esc(x.company)}</b>${x.contact_name ? `<span class="muted">${esc(x.contact_name)}</span>` : ""}
      ${x.scope === "brand" ? '<span class="badge ec-corp">Franchise-wide</span>' : ""}
      ${x.flagged ? '<span class="badge cash-red">Flagged for review</span>' : ""}
      ${edit && x.verify_state && x.verify_state !== "ok" ? `<span class="badge cash-yellow">${x.verify_state === "overdue" ? "Verification overdue" : "Verification due"}</span>` : ""}</div>
    <div class="ec-acts">
      ${x.phone ? `<a class="btn primary small" href="tel:${esc(ecTel(x.phone))}"${tryAttr("call")}>📞 Call${x.phone_label ? " " + esc(x.phone_label) : ""} ${esc(x.phone)}</a>` : ""}
      ${x.after_hours_phone ? `<a class="btn small ${x.phone ? "ghost" : "primary"}" href="tel:${esc(ecTel(x.after_hours_phone))}"${tryAttr("call")}>🌙 ${esc(x.after_hours_label || "After hours")} ${esc(x.after_hours_phone)}</a>` : ""}
      ${x.phone || x.after_hours_phone ? `<a class="btn small ghost" href="sms:${esc(ecTel(x.phone || x.after_hours_phone))}"${tryAttr("text")}>💬 Text</a>` : ""}
      ${x.email ? `<a class="btn small ghost" href="mailto:${esc(x.email)}"${tryAttr("email")}>✉️ Email</a>` : ""}
      ${offline ? "" : `<button class="btn small ghost" type="button" data-log="${esc(x.id)}" data-cat="${esc(c.key)}">Log a call</button>`}</div>
    ${info.length ? `<div class="vt-grid">${info.map(([k, v]) => `<div><span>${esc(k)}</span>${esc(v)}</div>`).join("")}</div>` : ""}
    ${offline ? "" : `<div class="muted small">Last used ${esc(ecDay(x.last_used_at))} · Last verified ${esc(ecDay(x.last_verified_at))}${x.verified_by_name ? " by " + esc(x.verified_by_name) : ""}</div>`}
    ${edit ? `<div class="row-actions left ec-edit">
      ${c.contacts.length > 1 ? `<button class="btn small ghost" type="button" data-move="up" data-id="${esc(x.id)}" data-cat="${esc(c.key)}" ${i === 0 ? "disabled" : ""} aria-label="Move up">↑</button>
        <button class="btn small ghost" type="button" data-move="down" data-id="${esc(x.id)}" data-cat="${esc(c.key)}" ${i === c.contacts.length - 1 ? "disabled" : ""} aria-label="Move down">↓</button>` : ""}
      <button class="btn small ghost" type="button" data-verify="${esc(x.id)}">${x.flagged ? "Reviewed: numbers work" : "Confirm numbers work"}</button>
      ${change ? `<button class="btn small ghost" type="button" data-edit="${esc(x.id)}" data-cat="${esc(c.key)}">Edit</button>
        <button class="btn small danger-ghost" type="button" data-off="${esc(x.id)}" data-cat="${esc(c.key)}">No longer works</button>` : ""}
      ${x.scope === "brand" ? `<button class="btn small ghost" type="button" data-hide="${esc(x.id)}">Hide here</button>` : ""}</div>` : ""}
  </div>`;
}

const ecCat = (key) => EC.ov.categories.find((c) => c.key === key) || { key, name: key, contacts: [], ranked: true };
const ecFind = (key, id) => ecCat(key).contacts.find((x) => x.id === id);

function ecWire(el) {
  const post = (path, body) => api(path, { method: "POST", body: { location_id: EC.loc, ...body } });
  el.querySelectorAll("[data-try]").forEach((a) => a.addEventListener("click", () => {
    const c = ecCat(a.dataset.cat), x = c.contacts.find((y) => y.id === a.dataset.try);
    setTimeout(() => ecOutcome(c, x, a.dataset.method), 600); // ask how it went when they come back
  }));
  el.querySelectorAll("[data-log]").forEach((b) => b.addEventListener("click", () =>
    ecOutcome(ecCat(b.dataset.cat), ecFind(b.dataset.cat, b.dataset.log), "call")));
  el.querySelectorAll("[data-addcat]").forEach((b) => b.addEventListener("click", () => ecContactDialog(null, b.dataset.addcat)));
  el.querySelectorAll("[data-newproblem]").forEach((b) => b.addEventListener("click", () => {
    delete EC.session[b.dataset.newproblem]; ecContactList($("#ec-list") || el);
  }));
  el.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () =>
    ecContactDialog(ecFind(b.dataset.cat, b.dataset.edit), b.dataset.cat)));
  el.querySelectorAll("[data-move]").forEach((b) => b.addEventListener("click", async () => {
    const ids = ecCat(b.dataset.cat).contacts.map((x) => x.id), i = ids.indexOf(b.dataset.id);
    const j = b.dataset.move === "up" ? i - 1 : i + 1;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    try { await post("/api/emergency/order", { category: b.dataset.cat, ids }); ecRedraw(); } catch (ex) { ecFail(ex); }
  }));
  el.querySelectorAll("[data-verify]").forEach((b) => b.addEventListener("click", async () => {
    try { await post(`/api/emergency/contacts/${b.dataset.verify}/verify`, {}); toast("Confirmed. The next check is in 6 months."); ecRedraw(); }
    catch (ex) { ecFail(ex); }
  }));
  el.querySelectorAll("[data-off]").forEach((b) => b.addEventListener("click", () => {
    const x = ecFind(b.dataset.cat, b.dataset.off);
    const d = modal(`${x.company} no longer works`, `<form class="grid">
      <p class="span2">It is kept with its history, not deleted, and the owner is told. Add a replacement afterwards.</p>
      <label class="span2">Why?<input name="reason" required maxlength="300" placeholder="e.g. Closed the business, number disconnected"></label>
      <p class="error span2" hidden></p>
      <div class="actions span2"><span class="grow"></span><button class="btn danger-ghost" type="submit">Mark inactive</button></div></form>`);
    ecSubmit(d, async (f) => { await post(`/api/emergency/contacts/${x.id}/inactive`, { reason: f.reason.value }); return "Marked inactive"; });
  }));
  el.querySelectorAll("[data-hide]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("Hide this franchise-wide contact at this location? Add your own in its place. You can show it again later.")) return;
    try { await post(`/api/emergency/contacts/${b.dataset.hide}/hide`, { hidden: true }); ecRedraw(); } catch (ex) { ecFail(ex); }
  }));
  el.querySelectorAll("[data-unhide]").forEach((b) => b.addEventListener("click", async () => {
    try { await post(`/api/emergency/contacts/${b.dataset.unhide}/hide`, { hidden: false }); ecRedraw(); } catch (ex) { ecFail(ex); }
  }));
}

/** A dialog's form: run save() on submit, show its error in the form, then close and redraw. */
function ecSubmit(d, save, after = ecRedraw) {
  const f = d.querySelector("form");
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const btns = f.querySelectorAll("button");
    btns.forEach((b) => (b.disabled = true));
    try {
      const msg = await save(f, e.submitter);
      d.close();
      if (msg) toast(msg);
      await after();
    } catch (ex) {
      const er = f.querySelector(".error");
      er.textContent = ex.message;
      er.hidden = false;
    } finally { btns.forEach((b) => (b.disabled = false)); }
  });
  return f;
}

function ecContactDialog(x, catKey) {
  const ov = EC.ov, cats = ov.categories, groups = [...new Set(cats.map((c) => c.group))];
  const v = (k) => esc(x?.[k] || "");
  const inp = (k, label, extra = "") => `<label>${label}<input name="${k}" value="${v(k)}" ${extra}></label>`;
  const d = modal(x ? `Edit ${x.company}` : "Add a contact", `<form class="grid">
    ${!x && ov.is_admin ? `<label class="span2">For<select name="scope"><option value="location">This location only</option>
      <option value="brand">Every location of the brand (franchise-wide default)</option></select></label>` : ""}
    <label class="span2">Category<select name="category" required><option value="">Choose…</option>${groups.map((g) =>
      `<optgroup label="${esc(g)}">${cats.filter((c) => c.group === g).map((c) =>
        `<option value="${esc(c.key)}" ${c.key === (x?.category || catKey) ? "selected" : ""}>${esc(c.name)}</option>`).join("")}</optgroup>`).join("")}</select></label>
    ${inp("company", "Company", 'required maxlength="200"')}
    ${inp("contact_name", 'Contact person <span class="opt">(optional)</span>', 'maxlength="200"')}
    ${inp("phone", "Main phone", 'type="tel" maxlength="40"')}
    ${inp("phone_label", 'Label <span class="opt">(e.g. Office, Dispatch)</span>', 'maxlength="60"')}
    ${inp("after_hours_phone", "After-hours or emergency phone", 'type="tel" maxlength="40"')}
    ${inp("after_hours_label", 'Label <span class="opt">(e.g. 24/7 line)</span>', 'maxlength="60"')}
    ${inp("email", "Email", 'type="email" maxlength="200"')}
    ${inp("account_number", '<span data-acct>Account number</span> <span class="opt">(optional)</span>', 'maxlength="100"')}
    ${inp("hours", 'When they answer <span class="opt">(e.g. Mon–Fri 7–5, 24/7)</span>', 'maxlength="200"')}
    ${inp("response", 'How fast they usually come <span class="opt">(e.g. within 2 hours)</span>', 'maxlength="200"')}
    ${inp("service_area", 'Service area <span class="opt">(which locations they cover)</span>', 'class="span2" maxlength="200"')}
    <div class="span2 grid" data-landlord hidden>
      ${inp("building_address", "Building address and unit", 'maxlength="300"')}
      ${inp("lease_reference", "Lease reference", 'maxlength="200"')}</div>
    <label class="span2">Notes <span class="opt">(e.g. call before 4 pm for same day, ask for the owner)</span>
      <textarea name="notes" rows="2" maxlength="2000">${v("notes")}</textarea></label>
    <p class="muted small span2">At least one phone number or an email.</p>
    <p class="error span2" hidden></p>
    <div class="actions span2"><span class="grow"></span><button class="btn primary" type="submit">Save</button></div></form>`, { wide: true });
  const f = d.querySelector("form");
  const sync = () => {
    f.querySelector("[data-landlord]").hidden = f.category.value !== "landlord";
    f.querySelector("[data-acct]").textContent = f.category.value === "insurance" ? "Policy number" : "Account number";
  };
  f.category.addEventListener("change", sync);
  sync();
  ecSubmit(d, async (form) => {
    const body = Object.fromEntries(new FormData(form).entries());
    body.location_id = EC.loc;
    body.scope = x ? x.scope : body.scope || "location";
    await api(x ? `/api/emergency/contacts/${x.id}` : "/api/emergency/contacts", { method: x ? "PUT" : "POST", body });
    return "Saved";
  });
}

async function ecInactiveList() {
  let rows;
  try { rows = await api(`/api/emergency/inactive?location_id=${EC.loc}`); } catch (ex) { return ecFail(ex); }
  const d = modal("Contacts that no longer work", rows.length ? `<div class="table-wrap"><table>
      <tr><th>Category</th><th>Company</th><th>Why</th><th>Since</th><th></th></tr>
      ${rows.map((x) => `<tr><td>${esc(x.category_name)}</td><td>${esc(x.company)}${x.scope === "brand" ? ' <span class="badge ec-corp">Franchise-wide</span>' : ""}</td>
        <td>${esc(x.inactive_reason)}</td><td>${esc(ecDay(x.inactive_at))}</td>
        <td>${x.scope === "location" || EC.ov.is_admin ? `<button class="btn small ghost" type="button" data-back="${esc(x.id)}">Use again</button>` : ""}</td></tr>`).join("")}
    </table></div>` : '<div class="empty">None. Contacts marked as no longer working are kept here with their history.</div>', { wide: true });
  d.querySelectorAll("[data-back]").forEach((b) => b.addEventListener("click", async () => {
    try {
      await api(`/api/emergency/contacts/${b.dataset.back}/active`, { method: "POST", body: { location_id: EC.loc } });
      d.close(); toast("It is back on the list"); ecRedraw();
    } catch (ex) { ecFail(ex); }
  }));
}

/* ---------- Logging a call (SOP 7.4) ---------- */
function ecOutcome(c, x, method = "call", { call = null } = {}) {
  if (document.querySelector("dialog[open]")) return; // already asking
  const ses = call ? { call_id: call.id, problem: call.problem } : EC.session[c.key] || {};
  const pick = !x;
  const d = modal(x ? `How did it go? ${x.company}` : `Log a call: ${c.name}`, `<form class="grid">
    ${pick ? `<label class="span2">Who did you contact?<select name="contact_id">${c.contacts.map((y) =>
        `<option value="${esc(y.id)}">${esc(y.rank ? y.rank + ": " : "")}${esc(y.company)}</option>`).join("")}
        <option value="">Another company…</option></select></label>
      <label class="span2" data-other ${c.contacts.length ? "hidden" : ""}>Company<input name="company" maxlength="200"></label>
      <label class="span2">How<select name="method">${Object.entries(EC_METHODS).map(([k, v]) =>
        `<option value="${k}" ${k === method ? "selected" : ""}>${v}</option>`).join("")}</select></label>`
      : `<p class="span2 muted">${esc(EC_METHODS[method])} · ${esc(c.name)}</p>`}
    <label class="span2">What is the problem?<textarea name="problem" rows="2" maxlength="2000" ${ses.call_id ? "readonly" : "required"}
      placeholder="e.g. Walk-in cooler at 9°C">${esc(ses.problem || "")}</textarea></label>
    <label class="span2">Note <span class="opt">(optional, e.g. coming at 3 pm)</span><input name="note" maxlength="500"></label>
    <div class="span2 ec-outcomes">${Object.entries(EC_OUTCOMES).map(([k, v]) =>
      `<button class="btn ${k === "reached" || k === "booked" ? "primary" : "ghost"}" type="submit" value="${k}">${v}</button>`).join("")}</div>
    <p class="error span2" hidden></p>
    <div class="actions span2"><button class="btn ghost small" type="button" data-skip>Not now</button></div></form>`);
  const f = d.querySelector("form");
  const other = f.querySelector("[data-other]");
  f.contact_id?.addEventListener("change", () => { other.hidden = !!f.contact_id.value; });
  f.querySelector("[data-skip]").addEventListener("click", () => d.close());
  ecSubmit(d, async (form, btn) => {
    const r = await api("/api/emergency/attempts", { method: "POST", body: {
      location_id: EC.loc, category: c.key, call_id: ses.call_id || "",
      contact_id: x ? x.id : form.contact_id?.value || "", company: form.company?.value || "",
      method: x ? method : form.method.value, outcome: btn.value, problem: form.problem.value, note: form.note.value } });
    if (!call) EC.session[c.key] = { call_id: r.id, problem: r.problem };
    if (btn.value === "reached" || btn.value === "booked") return `${EC_OUTCOMES[btn.value]}: logged`;
    if (r.all_failed) return `Nobody in ${c.name} was reached. The manager and the owner have been told.`;
    const contactId = x ? x.id : form.contact_id?.value;
    const i = c.contacts.findIndex((y) => y.id === contactId), next = c.contacts[i + 1];
    return next ? `Logged. Now try ${next.rank || "the next one"}: ${next.company}.` : "Logged.";
  });
}

/* ---------- Service call log (SOP section 8) ---------- */
async function ecCalls(body) {
  const ov = EC.ov, f = EC.callFilter || (EC.callFilter = { status: "open", category: "" });
  const r = await api(`/api/emergency/calls?location_id=${EC.loc}&status=${f.status}&category=${encodeURIComponent(f.category)}`);
  const cats = ov.categories;
  body.innerHTML = `<div class="toolbar">
      <select id="ec-cstatus" aria-label="Show"><option value="open">Open</option><option value="closed">Closed</option><option value="all">All</option></select>
      <select id="ec-ccat" aria-label="Category"><option value="">All categories</option>${cats.map((c) =>
        `<option value="${esc(c.key)}" ${c.key === f.category ? "selected" : ""}>${esc(c.name)}</option>`).join("")}</select>
      <span class="grow"></span>
      <button class="btn primary" type="button" id="ec-logcall">+ Log a call</button>
      ${ov.can_edit ? '<button class="btn ghost" type="button" id="ec-cexport">Export</button>' : ""}</div>
    <p class="muted small">Every call or booking. An entry stays open until the problem is resolved and the manager or the owner has closed it.
      ${r.sees_costs ? "" : "Costs are seen by the manager and the owner."}</p>
    ${r.calls.length ? `<div class="vt-list">${r.calls.map((c) => ecCallCard(c, r.sees_costs)).join("")}</div>`
      : `<div class="table-wrap"><div class="empty">${f.status === "open" ? "No open service calls." : "No service calls yet."}</div></div>`}`;
  $("#ec-cstatus", body).value = f.status;
  $("#ec-cstatus", body).addEventListener("change", (e) => { f.status = e.target.value; ecCalls(body); });
  $("#ec-ccat", body).addEventListener("change", (e) => { f.category = e.target.value; ecCalls(body); });
  $("#ec-cexport", body)?.addEventListener("click", () =>
    ecDownload(`/api/emergency/export/calls.csv?location_id=${EC.loc}&category=${encodeURIComponent(f.category)}`));
  $("#ec-logcall", body).addEventListener("click", () => {
    const d = modal("Log a call", `<form class="grid"><label class="span2">Category<select name="cat">${cats.map((c) =>
      `<option value="${esc(c.key)}" ${c.key === f.category ? "selected" : ""}>${esc(c.name)}</option>`).join("")}</select></label>
      <div class="actions span2"><span class="grow"></span><button class="btn primary" type="submit">Next</button></div></form>`);
    d.querySelector("form").addEventListener("submit", (e) => {
      e.preventDefault();
      const c = ecCat(e.target.cat.value);
      d.close();
      ecOutcome(c, null, "call");
    });
  });
  const find = (id) => r.calls.find((c) => c.id === id);
  const post = async (path, b = {}, msg = "Saved") => {
    try { await api(path, { method: "POST", body: b }); toast(msg); await ecRedraw(); } catch (ex) { ecFail(ex); }
  };
  body.querySelectorAll("[data-more]").forEach((b) => b.addEventListener("click", () => {
    const c = find(b.dataset.more);
    ecOutcome(ecCat(c.category), null, "call", { call: c });
  }));
  body.querySelectorAll("[data-resolve]").forEach((b) => b.addEventListener("click", () => {
    const c = find(b.dataset.resolve);
    const d = modal(ov.can_edit ? "Resolved: close the entry" : "Mark it resolved", `<form class="grid">
      <label class="span2">What was done? <span class="opt">(optional)</span><textarea name="resolution" rows="2" maxlength="2000">${esc(c.resolution || "")}</textarea></label>
      <p class="muted small span2">${ov.can_edit ? "This closes the entry." : "The manager and the owner are told, and they close it."}</p>
      <p class="error span2" hidden></p>
      <div class="actions span2"><span class="grow"></span><button class="btn primary" type="submit">${ov.can_edit ? "Close it" : "Mark resolved"}</button></div></form>`);
    ecSubmit(d, async (form) => {
      await api(`/api/emergency/calls/${c.id}/resolve`, { method: "POST", body: { resolution: form.resolution.value } });
      delete EC.session[c.category];
      return ov.can_edit ? "Closed" : "Marked resolved. The manager and the owner have been told.";
    });
  }));
  body.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", () =>
    post(`/api/emergency/calls/${b.dataset.close}/resolve`, {}, "Closed")));
  body.querySelectorAll("[data-reopen]").forEach((b) => b.addEventListener("click", () =>
    post(`/api/emergency/calls/${b.dataset.reopen}/reopen`, {}, "Open again")));
  body.querySelectorAll("[data-job]").forEach((b) => b.addEventListener("click", () => ecJobDialog(find(b.dataset.job))));
  body.querySelectorAll("[data-invoice]").forEach((b) => b.addEventListener("click", () =>
    ecShowPhoto(`/api/emergency/calls/${b.dataset.invoice}/photo`, "Invoice or work photo")));
}

function ecCallCard(c, costs) {
  const [label, cls] = EC_STATUS[c.status] || [c.status, ""];
  const edit = EC.ov.can_edit;
  return `<div class="card ec-call">
    <div class="vt-top"><span class="badge">${esc(c.category_name)}</span><b>${esc(c.problem || "No problem written")}</b>
      <span class="badge ${cls}">${esc(label)}</span><span class="grow"></span>
      <span class="muted small">Opened ${esc(when(c.created_at))} by ${esc(c.created_by_name)}</span></div>
    ${c.all_failed ? '<p class="note warn">Nobody in this category was reached. The manager and the owner were told.</p>' : ""}
    <ul class="ec-tries">${c.attempts.map((t) => `<li><span class="muted small">${esc(when(t.at))}</span>
      ${esc(EC_METHODS[t.method] || t.method)} <b>${esc(t.company)}</b>: <span class="badge out-${esc(t.outcome)}">${esc(t.outcome_name)}</span>
      <span class="muted small">by ${esc(t.by_name)}${t.note ? " · " + esc(t.note) : ""}</span></li>`).join("")}</ul>
    ${c.resolved_at ? `<p class="small">Resolved by ${esc(c.resolved_by_name)}, ${esc(when(c.resolved_at))}${c.resolution ? ": " + esc(c.resolution) : ""}</p>` : ""}
    ${c.closed_at ? `<p class="small muted">Closed by ${esc(c.closed_by_name)}, ${esc(when(c.closed_at))}</p>` : ""}
    ${costs && (c.job_date || c.cost != null || c.has_photo || c.work_note) ? `<div class="vt-grid">
      ${c.job_date ? `<div><span>Job date</span>${esc(niceDate(c.job_date))}</div>` : ""}
      ${c.cost != null ? `<div><span>Cost</span>${esc(money(c.cost))}</div>` : ""}
      ${c.work_note ? `<div><span>Work note</span>${esc(c.work_note)}</div>` : ""}
      ${c.has_photo ? `<div><span>Invoice</span><button class="btn small ghost" type="button" data-invoice="${esc(c.id)}">View photo</button></div>` : ""}</div>` : ""}
    <div class="row-actions left">
      ${c.status !== "closed" ? `<button class="btn small ghost" type="button" data-more="${esc(c.id)}">Add a call</button>` : ""}
      ${c.status === "open" ? `<button class="btn small primary" type="button" data-resolve="${esc(c.id)}">${edit ? "Resolved: close it" : "Mark resolved"}</button>` : ""}
      ${c.status === "resolved" && edit ? `<button class="btn small primary" type="button" data-close="${esc(c.id)}">Checked: close it</button>` : ""}
      ${edit ? `<button class="btn small ghost" type="button" data-job="${esc(c.id)}">Job date, cost and invoice</button>` : ""}
      ${c.status === "closed" && edit ? `<button class="btn small ghost" type="button" data-reopen="${esc(c.id)}">Open again</button>` : ""}</div>
  </div>`;
}

function ecJobDialog(c) {
  const d = modal("Job date, cost and invoice", `<form class="grid">
    <label class="span2">Problem<textarea name="problem" rows="2" maxlength="2000">${esc(c.problem)}</textarea></label>
    <label>Job date<input name="job_date" type="date" value="${esc(c.job_date || "")}"></label>
    <label>Cost (CAD)<input name="cost" type="number" min="0" step="0.01" inputmode="decimal" value="${c.cost ?? ""}"></label>
    <label class="span2">Work note <span class="opt">(optional)</span><textarea name="work_note" rows="2" maxlength="2000">${esc(c.work_note || "")}</textarea></label>
    <label class="span2">Photo of the invoice or the work ${c.has_photo ? '<span class="opt">(one is saved; choose a new one to replace it)</span>' : ""}
      <input name="photo" type="file" accept="image/*"></label>
    <p class="error span2" hidden></p>
    <div class="actions span2"><span class="grow"></span><button class="btn primary" type="submit">Save</button></div></form>`);
  ecSubmit(d, async (f) => {
    const file = f.photo.files[0];
    const body = { job_date: f.job_date.value, cost: f.cost.value === "" ? null : Number(f.cost.value),
      work_note: f.work_note.value, problem: f.problem.value };
    if (file) { // otherwise the saved photo is kept
      body.photo_id = (await api("/api/emergency/photos", { method: "POST",
        body: { location_id: EC.loc, data_url: await shrinkPhoto(file) } })).id;
    }
    await api(`/api/emergency/calls/${c.id}`, { method: "PUT", body });
    return "Saved";
  });
}

async function ecShowPhoto(path, title) {
  try {
    const res = await api(path);
    const url = URL.createObjectURL(await res.blob());
    const d = modal(title, `<img class="photo" src="${url}" alt="${esc(title)}">`, { wide: true });
    d.addEventListener("close", () => URL.revokeObjectURL(url));
  } catch (ex) { ecFail(ex); }
}

async function ecDownload(path) {
  try {
    const res = await api(path);
    const name = (res.headers.get("content-disposition") || "").match(/filename="([^"]+)"/)?.[1] || "export.csv";
    const url = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href: url, download: name });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  } catch (ex) { ecFail(ex); }
}

/* ---------- Emergency steps (SOP section 15) ---------- */
function ecSteps(body, d, { offline = false } = {}) {
  const sit = EC_SITUATIONS.find((s) => s.key === EC.sit);
  const cats = Object.fromEntries((d.categories || []).map((c) => [c.key, c]));
  const fields = d.fields || [];
  const team = (d.after_hours || []).length ? `<div class="ec-help-team">${d.after_hours.map((r) =>
      `${r.phone ? `<a class="btn small ghost" href="tel:${esc(ecTel(r.phone))}">📞 ${esc(r.who || r.phone)}${r.when ? ` <span class="muted">(${esc(r.when)})</span>` : ""}</a>`
        : `<span class="badge off">${esc(r.who)}${r.when ? ` (${esc(r.when)})` : ""}</span>`}`).join("")}</div>` : "";
  const help = (st) => {
    const out = [];
    if (st.c911) out.push(`<a class="btn small ec-911-btn" href="tel:911">📞 Call 911</a>`);
    if (st.field) {
      fields.filter((f) => f.name.toLowerCase().includes(st.field) && f.value)
        .forEach((f) => out.push(`<span class="ec-field">📍 ${esc(f.name)}: <b>${esc(f.value)}</b></span>`));
    }
    if (st.team && team) out.push(team);
    for (const k of st.cats || []) {
      if (!d.sees_contacts) continue;
      const c = cats[k];
      if (!c || !c.contacts.length) {
        out.push(`<span class="muted small">No ${esc(c?.name || EC.ov?.categories?.find((x) => x.key === k)?.name || k.replace(/_/g, " "))} contact yet.</span>`);
        continue;
      }
      out.push(c.contacts.map((x) => {
        const p = x.phone || x.after_hours_phone;
        return p ? `<a class="btn small primary" href="tel:${esc(ecTel(p))}" ${offline ? "" : `data-try="${esc(x.id)}" data-cat="${esc(c.key)}" data-method="call"`}>📞
          ${esc(c.name)}${x.rank ? ` (${esc(x.rank)})` : ""}: ${esc(x.company)} ${esc(p)}</a>` : "";
      }).join(""));
    }
    return out.length ? `<div class="ec-help">${out.join("")}</div>` : "";
  };
  const here = fields.filter((f) => f.value && f.kind !== "photo");
  body.innerHTML = `<p class="muted">Tap what is happening. ${d.sees_contacts ? "The matching contacts show beside each step."
      : "Your manager or a supervisor calls the service companies."} These steps also work without internet.</p>
    <div class="ec-sits">${EC_SITUATIONS.map((s) => `<button class="btn ec-sit ${s.key === EC.sit ? "active" : ""}" type="button" data-sit="${s.key}">
      <span aria-hidden="true">${s.icon}</span> ${esc(s.name)}</button>`).join("")}</div>
    ${sit ? `<div class="card panel ec-sit-steps"><h2>${sit.icon} ${esc(sit.name)}</h2><ol class="ec-steps">${sit.steps.map((st) =>
      `<li><span>${esc(st.t)}</span>${help(st)}</li>`).join("")}</ol></div>` : ""}
    ${(d.after_hours || []).length ? `<div class="card panel"><h2>After hours: who to call first</h2>
      <table class="ec-ah">${d.after_hours.map((r) => `<tr><td>${esc(r.when)}</td><td><b>${esc(r.who)}</b></td>
        <td>${r.phone ? `<a href="tel:${esc(ecTel(r.phone))}">${esc(r.phone)}</a>` : ""}</td></tr>`).join("")}</table></div>` : ""}
    ${here.length ? `<div class="card panel"><h2>This location</h2><div class="vt-grid">${here.map((f) =>
      `<div><span>${esc(f.name)}</span>${f.kind === "phone" ? `<a href="tel:${esc(ecTel(f.value))}">${esc(f.value)}</a>`
        : f.kind === "date" ? esc(niceDate(f.value)) : esc(f.value)}</div>`).join("")}</div></div>` : ""}`;
  body.querySelectorAll("[data-sit]").forEach((b) => b.addEventListener("click", () => {
    EC.sit = EC.sit === b.dataset.sit ? "" : b.dataset.sit;
    ecSteps(body, d, { offline });
    body.querySelector(".ec-sit-steps")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }));
  if (!offline) ecWire(body);
}

/* ---------- Locations table (SOP section 16) ---------- */
async function ecTable(body) {
  const t = await api(`/api/emergency/table?brand_id=${encodeURIComponent(EC.tableBrand || "")}`);
  EC.tableBrand = t.brand_id;
  const locs = t.locations.filter((l) => !EC.hideLocs.has(l.id));
  const cats = t.categories.filter((c) => locs.some((l) => t.primary[l.id]?.[c.key]));
  const fields = t.fields.filter((f) => f.shown || f.can_change);
  const cell = (f, l) => {
    const v = t.values[f.id]?.[l.id];
    let show = "";
    if (f.kind === "photo") show = v?.has_photo ? `<button class="btn small ghost" type="button" data-fphoto="${esc(f.id)}" data-loc="${esc(l.id)}">View photo</button>` : "";
    else if (v?.value) show = f.kind === "phone" ? `<a href="tel:${esc(ecTel(v.value))}">${esc(v.value)}</a>`
      : f.kind === "email" ? `<a href="mailto:${esc(v.value)}">${esc(v.value)}</a>`
        : f.kind === "date" ? esc(niceDate(v.value)) : esc(v.value);
    const here = f.brand_wide || (f.location_ids || []).includes(l.id);
    if (!here) return `<td class="muted small">—</td>`;
    return `<td>${show || '<span class="muted small">Not set</span>'}${l.can_edit ? ` <button class="btn small ghost" type="button"
      data-fval="${esc(f.id)}" data-loc="${esc(l.id)}" aria-label="Edit ${esc(f.name)} for ${esc(l.name)}">✎</button>` : ""}</td>`;
  };
  body.innerHTML = `<div class="toolbar">
      ${t.brands.length > 1 ? `<select id="ec-tbrand" aria-label="Brand">${t.brands.map((b) =>
        `<option value="${esc(b.id)}" ${b.id === t.brand_id ? "selected" : ""}>${esc(b.name)}</option>`).join("")}</select>` : ""}
      <p class="muted grow">A column for each location, to compare them side by side.</p>
      ${t.can_add ? '<button class="btn primary" type="button" id="ec-addfield">+ Add column</button>' : ""}</div>
    ${t.locations.length > 1 ? `<div class="ec-chips">Show: ${t.locations.map((l) => `<label class="check">
      <input type="checkbox" data-showloc="${esc(l.id)}" ${EC.hideLocs.has(l.id) ? "" : "checked"}> ${esc(l.name)}</label>`).join("")}</div>` : ""}
    <div class="table-wrap ec-table"><table>
      <thead><tr><th></th>${locs.map((l) => `<th>${esc(ecLocName(l))}</th>`).join("")}</tr></thead>
      <tbody>
        <tr class="ec-sec"><td colspan="${locs.length + 1}">Primary contact for each category</td></tr>
        ${cats.length ? cats.map((c) => `<tr><th scope="row">${esc(c.name)}</th>${locs.map((l) => {
          const p = t.primary[l.id]?.[c.key];
          return p ? `<td><b>${esc(p.company)}</b>${p.scope === "brand" ? ' <span class="badge ec-corp">Franchise-wide</span>' : ""}<br>
            ${p.phone ? `<a href="tel:${esc(ecTel(p.phone))}">${esc(p.phone)}</a>` : ""}
            ${p.count > 1 ? `<span class="muted small">+${p.count - 1} backup${p.count > 2 ? "s" : ""}</span>` : ""}</td>`
            : '<td class="muted small">None yet</td>';
        }).join("")}</tr>`).join("") : `<tr><td colspan="${locs.length + 1}" class="muted">No contacts yet.</td></tr>`}
        <tr class="ec-sec"><td colspan="${locs.length + 1}">Location details</td></tr>
        ${fields.length ? fields.map((f, i) => `<tr class="${f.shown ? "" : "off"}"><th scope="row">${esc(f.name)}
            <div class="muted small">${esc(t.field_kinds[f.kind])}${f.staff_see ? " · all staff see it" : ""}${f.shown ? "" : " · hidden"}${f.brand_wide ? " · every location" : ""}</div>
            ${f.can_change ? `<div class="row-actions left"><button class="btn small ghost" type="button" data-fmove="up" data-id="${esc(f.id)}" ${i === 0 ? "disabled" : ""} aria-label="Move up">↑</button>
              <button class="btn small ghost" type="button" data-fmove="down" data-id="${esc(f.id)}" ${i === fields.length - 1 ? "disabled" : ""} aria-label="Move down">↓</button>
              <button class="btn small ghost" type="button" data-fedit="${esc(f.id)}">Edit</button></div>` : ""}</th>
          ${locs.map((l) => cell(f, l)).join("")}</tr>`).join("")
          : `<tr><td colspan="${locs.length + 1}" class="muted">No columns yet.${t.can_add ? " Add one, for example the gas shut-off location or the meeting point." : ""}</td></tr>`}
      </tbody></table></div>`;
  $("#ec-tbrand", body)?.addEventListener("change", (e) => { EC.tableBrand = e.target.value; ecTable(body); });
  body.querySelectorAll("[data-showloc]").forEach((c) => c.addEventListener("change", () => {
    if (c.checked) EC.hideLocs.delete(c.dataset.showloc); else EC.hideLocs.add(c.dataset.showloc);
    ecTable(body);
  }));
  const again = () => ecTable(body);
  $("#ec-addfield", body)?.addEventListener("click", () => ecFieldDialog(t, null, again));
  body.querySelectorAll("[data-fedit]").forEach((b) => b.addEventListener("click", () =>
    ecFieldDialog(t, t.fields.find((f) => f.id === b.dataset.fedit), again)));
  body.querySelectorAll("[data-fmove]").forEach((b) => b.addEventListener("click", async () => {
    try { await api(`/api/emergency/fields/${b.dataset.id}/move`, { method: "POST", body: { up: b.dataset.fmove === "up" } }); again(); }
    catch (ex) { ecFail(ex); }
  }));
  body.querySelectorAll("[data-fphoto]").forEach((b) => b.addEventListener("click", () =>
    ecShowPhoto(`/api/emergency/fields/${b.dataset.fphoto}/photo?location_id=${b.dataset.loc}`, "Photo")));
  body.querySelectorAll("[data-fval]").forEach((b) => b.addEventListener("click", () => {
    const f = t.fields.find((x) => x.id === b.dataset.fval), l = t.locations.find((x) => x.id === b.dataset.loc);
    const v = t.values[f.id]?.[l.id] || {};
    const type = { phone: "tel", email: "email", date: "date" }[f.kind] || "text";
    const d = modal(`${f.name}: ${l.name}`, `<form class="grid">
      ${f.kind === "photo" ? `<label class="span2">Photo<input name="photo" type="file" accept="image/*"></label>
        <label class="span2">Note <span class="opt">(optional)</span><input name="value" maxlength="1000" value="${esc(v.value || "")}"></label>`
        : `<label class="span2">${esc(f.name)}<input name="value" type="${type}" maxlength="1000" value="${esc(v.value || "")}"></label>`}
      <p class="error span2" hidden></p>
      <div class="actions span2"><span class="grow"></span><button class="btn primary" type="submit">Save</button></div></form>`);
    ecSubmit(d, async (form) => {
      const body = { field_id: f.id, location_id: l.id, value: form.value.value };
      if (f.kind === "photo") {
        const file = form.photo.files[0];
        if (!file && !v.has_photo) throw new Error("Choose a photo");
        if (file) body.photo_id = (await api("/api/emergency/photos", { method: "POST",
          body: { location_id: l.id, data_url: await shrinkPhoto(file) } })).id;
      }
      await api("/api/emergency/field-values", { method: "PUT", body });
      return "Saved";
    }, again);
  }));
}

function ecFieldDialog(t, f, done) {
  const mine = t.locations.filter((l) => l.role === "owner" || l.role === "admin");
  const d = modal(f ? `Column: ${f.name}` : "Add a column", `<form class="grid">
    <label class="span2">Name<input name="name" required maxlength="80" list="ec-ideas" value="${esc(f?.name || "")}">
      <datalist id="ec-ideas">${EC_FIELD_IDEAS.map((n) => `<option>${esc(n)}</option>`).join("")}</datalist></label>
    ${f ? "" : `<label class="span2">Kind<select name="kind">${Object.entries(t.field_kinds).map(([k, v]) =>
      `<option value="${k}">${esc(v)}</option>`).join("")}</select></label>
      <fieldset class="span2"><legend>For</legend>
        ${t.can_add_brand ? `<label class="check"><input type="radio" name="for" value="all" checked> Every location of the brand</label>
          <label class="check"><input type="radio" name="for" value="some"> Only these locations:</label>` : ""}
        ${mine.map((l) => `<label class="check"><input type="checkbox" name="loc" value="${esc(l.id)}" ${t.can_add_brand ? "" : "checked"}> ${esc(l.name)}</label>`).join("")}
      </fieldset>`}
    <label class="check span2"><input type="checkbox" name="staff_see" ${f?.staff_see ? "checked" : ""}> All staff see it (for example the meeting point)</label>
    ${f ? `<label class="check span2"><input type="checkbox" name="shown" ${f.shown ? "checked" : ""}> Shown</label>` : ""}
    <p class="error span2" hidden></p>
    <div class="actions span2">${f ? '<button class="btn danger-ghost" type="button" data-remove>Remove column</button>' : ""}<span class="grow"></span>
      <button class="btn primary" type="submit">Save</button></div></form>`);
  d.querySelector("[data-remove]")?.addEventListener("click", async () => {
    if (!confirm(`Remove the column ${f.name}? Its values are kept in the history.`)) return;
    try { await api(`/api/emergency/fields/${f.id}/remove`, { method: "POST" }); d.close(); done(); } catch (ex) { ecFail(ex); }
  });
  ecSubmit(d, async (form) => {
    if (f) {
      await api(`/api/emergency/fields/${f.id}`, { method: "PUT", body: { name: form.name.value,
        staff_see: form.staff_see.checked, shown: form.shown.checked } });
      return "Saved";
    }
    const all = t.can_add_brand && form.querySelector("[name=for]:checked")?.value === "all";
    const ids = [...form.querySelectorAll("[name=loc]:checked")].map((c) => c.value);
    await api("/api/emergency/fields", { method: "POST", body: { brand_id: t.brand_id, name: form.name.value,
      kind: form.kind.value, staff_see: form.staff_see.checked, location_ids: all ? null : ids } });
    return "Column added";
  }, done);
}

/* ---------- Settings ---------- */
async function ecSettings(body) {
  const ov = EC.ov, own = ov.can_own;
  const people = await api(`/api/emergency/viewers?location_id=${EC.loc}`);
  const staff = people.filter((p) => p.role === "staff");
  const custom = ov.categories.filter((c) => c.custom);
  const rows = ov.after_hours.length ? ov.after_hours : [{ when: "", who: "", phone: "" }];
  const row = (r = {}) => `<tr><td><input name="when" maxlength="120" value="${esc(r.when || "")}" placeholder="e.g. Weeknights after 10 pm"></td>
    <td><input name="who" maxlength="120" value="${esc(r.who || "")}" placeholder="e.g. Manager on call: Sam"></td>
    <td><input name="phone" type="tel" maxlength="40" value="${esc(r.phone || "")}"></td>
    <td><button class="btn small ghost" type="button" data-delrow aria-label="Remove row">×</button></td></tr>`;
  body.innerHTML = `
    <form id="ec-viewers" class="card panel"><h2>Assigned supervisors</h2>
      <p class="muted small">Staff you tick here see the contact list, can call, text or email a contact and log the call.
        Other staff see only the safety steps. Owners, managers and supervisors always see the list.</p>
      ${staff.length ? staff.map((p) => `<label class="check"><input type="checkbox" name="u" value="${esc(p.id)}" ${p.assigned ? "checked" : ""}> ${esc(p.name)}</label>`).join("")
        : '<p class="muted">No staff at this location yet.</p>'}
      ${staff.length ? '<div class="actions"><button class="btn primary" type="submit">Save</button></div>' : ""}</form>
    <form id="ec-owner" class="card panel"><h2>After hours: who to call first</h2>
      <p class="muted small">Who is called first, by role and time of day. All staff see this list, also offline.${own ? "" : " Only the owner changes it."}</p>
      <div class="table-wrap"><table class="ec-ahedit"><tr><th>When</th><th>Who</th><th>Phone</th><th></th></tr>
        <tbody id="ec-ahrows">${rows.map(row).join("")}</tbody></table></div>
      ${own ? '<button class="btn small ghost" type="button" id="ec-addrow">+ Add a row</button>' : ""}
      <h2 class="ec-gap">What the landlord looks after</h2>
      <p class="muted small">What the lease puts on the landlord, for example roof, building structure, parking lot, shared walls,
        common areas, building fire alarm and the main gas, water and power shut-offs.</p>
      <textarea name="responsibilities" rows="4" maxlength="4000">${esc(ov.responsibilities)}</textarea>
      ${own ? '<div class="actions"><button class="btn primary" type="submit">Save</button></div>' : ""}</form>
    <div class="card panel"><h2>Categories</h2>
      <p class="muted small">The SOP's categories are built in. ${own ? "Add one this location needs." : "The owner or Corporate can add more."}</p>
      ${custom.length ? `<ul class="ec-custom">${custom.map((c) => `<li><b>${esc(c.name)}</b> <span class="muted small">${c.scope === "brand" ? "every location" : "this location"}${c.use ? " · " + esc(c.use) : ""}</span>
        ${own && (c.scope === "location" || ov.is_admin) ? `<button class="btn small ghost" type="button" data-delcat="${esc(c.id)}">Remove</button>` : ""}</li>`).join("")}</ul>` : ""}
      ${own ? `<form id="ec-addcat" class="form-row">
        <label>New category<input name="name" required maxlength="80" placeholder="e.g. Ice machine repair"></label>
        <label>Typical use <span class="opt">(optional)</span><input name="use" maxlength="200"></label>
        ${ov.is_admin ? `<label>For<select name="scope"><option value="location">This location</option><option value="brand">Every location of the brand</option></select></label>` : ""}
        <button class="btn primary" type="submit">Add category</button></form>` : ""}</div>`;
  if (!own) body.querySelectorAll("#ec-owner input, #ec-owner textarea").forEach((i) => (i.disabled = true));
  if (!own) body.querySelectorAll("#ec-owner [data-delrow]").forEach((b) => b.remove());
  const tbody = $("#ec-ahrows", body);
  const wireRows = () => tbody.querySelectorAll("[data-delrow]").forEach((b) => (b.onclick = () => b.closest("tr").remove()));
  wireRows();
  $("#ec-addrow", body)?.addEventListener("click", () => { tbody.insertAdjacentHTML("beforeend", row()); wireRows(); });
  $("#ec-viewers", body).addEventListener("submit", async (e) => {
    e.preventDefault();
    const ids = [...e.target.querySelectorAll("[name=u]:checked")].map((c) => c.value);
    try { await api(`/api/emergency/viewers/${EC.loc}`, { method: "PUT", body: { user_ids: ids } }); toast("Saved"); }
    catch (ex) { ecFail(ex); }
  });
  $("#ec-owner", body).addEventListener("submit", async (e) => {
    e.preventDefault();
    const after_hours = [...tbody.querySelectorAll("tr")].map((tr) => ({ when: tr.querySelector("[name=when]").value,
      who: tr.querySelector("[name=who]").value, phone: tr.querySelector("[name=phone]").value }));
    try {
      await api(`/api/emergency/settings/${EC.loc}`, { method: "PUT", body: { after_hours,
        responsibilities: e.target.responsibilities.value } });
      toast("Saved"); ecRedraw();
    } catch (ex) { ecFail(ex); }
  });
  $("#ec-addcat", body)?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      await api("/api/emergency/categories", { method: "POST", body: { location_id: EC.loc, name: f.name.value,
        use: f.use.value, scope: f.scope?.value || "location" } });
      toast("Category added"); ecRedraw();
    } catch (ex) { ecFail(ex); }
  });
  body.querySelectorAll("[data-delcat]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("Remove this category? Its contacts must be marked inactive first.")) return;
    try { await api(`/api/emergency/categories/${b.dataset.delcat}/remove`, { method: "POST", body: { location_id: EC.loc } }); ecRedraw(); }
    catch (ex) { ecFail(ex); }
  }));
}

/* ---------- Alerts ---------- */
async function ecAlerts(body) {
  const rows = await api(`/api/emergency/alerts?location_id=${EC.loc}`);
  body.innerHTML = `<div class="toolbar"><p class="muted grow">Verification reminders, contacts flagged for review,
      calls where nobody was reached, and changes to franchise-wide contacts.</p>
      ${rows.some((r) => !r.read) ? '<button class="btn ghost" type="button" id="ec-readall">Mark all read</button>' : ""}</div>
    ${rows.length ? `<ul class="log">${rows.map((r) => `<li class="${r.read ? "" : "unread"}"><div class="when">${esc(when(r.created_at))}</div>
      <div>${r.read ? "" : '<span class="badge cash-yellow">New</span> '}${r.corporate ? '<span class="badge ec-corp">Corporate</span> ' : ""}${esc(r.message)}</div></li>`).join("")}</ul>`
      : '<div class="table-wrap"><div class="empty">No alerts.</div></div>'}`;
  $("#ec-readall", body)?.addEventListener("click", async () => {
    try { await api("/api/emergency/alerts/read", { method: "POST", body: { location_id: EC.loc } }); ecRedraw(); } catch (ex) { ecFail(ex); }
  });
}
