/* Temperature Log (Phase 1 Task Management). Uses the helpers in app.js, ckForm from checklist.js,
   clCompany from cleaning.js and the picture helpers of branding-orders.js (boImages, boOpenFile,
   boBlob, boWhen, boQ, boLocName, boKeepTabInView).
   Readings are typed in by hand: no Bluetooth probes, sensors or label printers.
   Staff: My Duties, readings with Safe / Warning / Danger, re-checks, comments and photos.
   Managers: units, sanitizer stations, reading times and duties, the day's board, corrections,
   records, the Repair List and the Food Inspector Report. Owners and Corporate: ranges, safe
   levels and every location's dashboard. */
"use strict";

const TL = { st: null, loc: null, home: null, rec: { start: "", end: "", item_id: "", colour: "" }, repShow: "open" };
const TL_ICON = { unit_red: "🔴", unit_yellow: "🟡", station_red: "🔴", missed: "⌛", recheck: "⏰",
  repair: "🛠", repair_late: "🛠", assigned: "📌" };
const TL_STATE = { green: ["✓", "Safe"], yellow: ["!", "Warning"], red: ["✕", "Danger"], late: ["⏱", "Late"],
  missed: ["✕", "Missed"], due: ["○", "Due now"], upcoming: ["○", "Later"], done: ["✓", "Done"] };

views["temperature-log"] = viewTemperature;
viewTemperature.module = true;

const tlFail = (ex) => toast(ex.message, true);
const tlApi = (path, o = {}, opts) => api(`/api/temperature/${path}${path.includes("?") ? "&" : "?"}${boQ({ location_id: TL.loc, ...o })}`, opts);
const tlPost = (path, body) => api(`/api/temperature/${path}`, { method: "POST", body: { location_id: TL.loc, ...(body || {}) } });
const tlPut = (path, body) => api(`/api/temperature/${path}`, { method: "PUT", body: { location_id: TL.loc, ...(body || {}) } });
const tlHref = (...p) => "#temperature-log/" + [TL.loc].concat(p).filter((x) => x !== undefined && x !== "").map(encodeURIComponent).join("/");
const tlN = (v) => (v ? ` <span class="count">${v}</span>` : "");
const tlChip = (state, word) => `<span class="badge tl-c tl-c-${esc(state)}">${TL_STATE[state]?.[0] || ""} ${esc(word || TL_STATE[state]?.[1] || state)}</span>`;
const tlReload = () => route();
const tlDay = (iso) => {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
};
const tlIso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** The colour as the number is typed (the server decides when it is saved). */
function tlColour(value, lim) {
  if (value === "" || value == null || Number.isNaN(Number(value)) || !lim) return "";
  const v = Number(value);
  if (lim.kind === "ppm") return v >= lim.safe ? "green" : v >= lim.warn ? "yellow" : "red";
  if (lim.kind === "hot") return v >= lim.green_min ? "green" : v >= (lim.yellow_min ?? lim.green_min) ? "yellow" : "red";
  if (v > lim.yellow_max) return "red";
  if (v > lim.green_max) return "yellow";
  if (lim.green_min != null && v < lim.green_min) return "yellow";
  return "green";
}
const TL_DO = {
  unit: { yellow: "Check that the lid, door or drawer is fully closed and write a comment. Take the reading again in 30 minutes.",
    red: "Danger: write the action you took (adjusted the setting, moved the product, called for repair). The manager is told right away." },
  hot: { yellow: "Stir the food, check the lid and the heat, and write a comment. Take the reading again in 30 minutes.",
    red: "Danger: the food is below the safe hot holding temperature. Write what you did (reheated it or threw it out, as your food safety plan says; turned up the heat; called for repair). The manager is told right away." },
  station: { yellow: "Remix or adjust the sanitizer, test again, and write what you did.",
    red: "Danger: remix or adjust the sanitizer, test again, and write what you did. The manager is told." },
};

async function tlUpload(file, kind) {
  let blob = file;
  try { blob = boBlob(await shrinkImage(file, 1600, "image/jpeg", 2_000_000)); } catch (_) { /* as it is */ }
  if (blob.size > 4_000_000) throw new Error("The photo is larger than 4 MB");
  const res = await fetch(`/api/temperature/files?${boQ({ location_id: TL.loc, kind })}`, {
    method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": blob.type || "image/jpeg" }, body: blob,
  }).catch(() => { throw new Error("Photos need the internet"); });
  const j = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(j.detail || "The photo could not be sent");
  return j;
}
/** A photo button that fills `list` with the uploaded file ids and shows them in `shows`. */
function tlPhotos(root, kind, list) {
  const input = $("input[type=file]", root), shows = $(".tl-photos", root);
  input.addEventListener("change", async (e) => {
    for (const file of e.target.files) {
      try {
        const up = await tlUpload(file, kind);
        list.push(up.id);
        shows.insertAdjacentHTML("beforeend", `<img class="cl-thumb" alt="Photo" data-bo-src="${esc(up.url)}">`);
        boImages(shows);
      } catch (ex) { tlFail(ex); }
    }
    input.value = "";
  });
}
const tlPick = (label) => `<div class="tl-photos cl-photos"></div><label class="btn small ghost">${label}<input type="file" accept="image/*" capture="environment" hidden></label>`;
const tlThumbs = (photos) => photos?.length ? `<div class="cl-photos">${photos.map((p) =>
  `<img class="cl-thumb" alt="Photo" data-bo-src="${esc(p.url)}" data-open="${esc(p.url)}">`).join("")}</div>` : "";
function tlOpenPhotos(root) {
  boImages(root);
  root.querySelectorAll("img[data-open]").forEach((i) => i.addEventListener("click", () => boOpenFile(i.dataset.open, "photo.jpg")));
}

/* ---------- The page ---------- */
async function viewTemperature(box, loc = "", page = "", id = "") {
  const st = TL.st = await api("/api/temperature/status");
  if (!st.locations.length) {
    box.innerHTML = `<div class="crumbs"><a href="#task-management">Task Management</a> › Temperature Log</div>
      <div class="page-head"><h1>Temperature Log</h1></div><div class="table-wrap"><div class="empty">The Temperature Log is not
      turned on at any of your locations. ${state.me.is_admin ? "Turn it on in Task Management." : "Ask an admin to turn it on."}</div></div>`;
    return;
  }
  if (loc && st.locations.some((l) => l.id === loc)) TL.loc = loc;
  else if (!st.locations.some((l) => l.id === TL.loc)) TL.loc = st.locations[0].id;
  TL.home = await tlApi("home");
  const h = TL.home;
  const pages = { "": tlHome, home: tlHome, round: tlRound, reading: tlReading, alerts: tlAlerts };
  const tabs = [["home", "Today"]];
  if (h.manages) {
    Object.assign(pages, { setup: tlSetup, records: tlRecords, repairs: tlRepairs, report: tlReport });
    tabs.push(["setup", "Set-up"], ["records", "Records"], ["repairs", "Repair List" + tlN(h.repairs)], ["report", "Inspector report"]);
  }
  if (h.oversees) { pages.overview = tlOverview; tabs.push(["overview", "All locations"]); }
  tabs.push(["alerts", "Alerts" + tlN(h.unread)]);
  const key = page in pages ? page : "";
  const active = { "": "home", round: "home", reading: "home" }[key] ?? key;
  const picker = st.locations.length > 1 ? `<select id="tl-pick" aria-label="Location">${st.locations.map((l) =>
    `<option value="${esc(l.id)}" ${l.id === TL.loc ? "selected" : ""}>${esc(boLocName(l))}</option>`).join("")}</select>` : `<span class="muted">${esc(boLocName(h.location))}</span>`;
  box.innerHTML = `<div class="crumbs"><a href="#task-management">Task Management</a> › Temperature Log</div>
    <div class="page-head"><h1>Temperature Log</h1>${picker}<span class="badge role-${esc(h.role)}">${esc(h.role_name)}</span></div>
    <div class="tabs" role="tablist">${tabs.map(([k, v]) => `<a role="tab" href="${tlHref(k)}" class="${k === active ? "active" : ""}">${v}</a>`).join("")}</div>
    <div id="tl-body"></div>`;
  boKeepTabInView(box);
  $("#tl-pick", box)?.addEventListener("change", (e) => { location.hash = "#temperature-log/" + e.target.value; });
  await pages[key]($("#tl-body", box), id);
}

/* ---------- Today ---------- */
function tlRoundCard(r, showWho = true) {
  const st = r.state === "done" ? "done" : r.state;
  return `<a class="card tl-round" href="${tlHref("round", r.id)}">
    <div class="tl-round-h"><b>${esc(r.name)}</b> <span class="muted">${esc(r.time)} · window to ${esc(r.closes)}</span>
      <span class="grow"></span>${tlChip(st)}</div>
    <div class="small muted">${r.done} of ${r.total} done${showWho ? ` · ${r.user_name ? esc(r.user_name) : "not given to anyone"}` : ""}${r.reassigned_by_name ? " · moved today" : ""}</div>
    <div class="tl-items">${r.items.map((i) => `<span class="tl-item">${esc(i.name)} ${i.reading
      ? tlChip(i.state, i.state === "late" ? `Late · ${i.reading.value_text}` : i.reading.value_text) : tlChip(i.state)}</span>`).join("")}</div></a>`;
}
function tlRechecks(list) {
  return list.length ? `<h2>Re-checks</h2><div class="card"><ul class="tl-list">${list.map((x) => `<li>
    <a href="${tlHref("reading", x.id)}"><b>${esc(x.item_name)}</b> was ${esc(x.value_text)} ${tlChip(x.colour, x.colour_word)}</a>
    <div class="small ${x.recheck_now ? "bad-text" : "muted"}">${x.recheck_now ? "Take it again now" : `Take it again at ${esc(x.recheck_due)}`} · ${esc(x.by_name)}</div></li>`).join("")}</ul></div>` : "";
}

async function tlHome(body) {
  const h = TL.home;
  if (!h.set_up) {
    body.innerHTML = `<div class="table-wrap"><div class="empty">${h.manages ? `Nothing to check yet. Add the coolers, freezers, hot holding and sanitizer
      stations in <a href="${tlHref("setup")}">Set-up</a>, then set the reading times and who does them.` : "The manager has not set up the coolers and freezers yet."}</div></div>`;
    return;
  }
  let html = `<p class="small muted">${esc(tlDay(h.day))} · ${esc(h.now)}. Enter every temperature in °C with one decimal, and the sanitizer in ppm.</p>
    <h2>My duties</h2>${h.mine.length ? h.mine.map((r) => tlRoundCard(r, false)).join("") : `<div class="table-wrap"><div class="empty">No readings given to you today.</div></div>`}
    ${tlRechecks(h.rechecks)}`;
  if (!h.manages && h.unassigned.length) {
    html += `<h2>Not given to anyone</h2><p class="small muted">Anyone at the location can do these.</p>${h.unassigned.map((r) => tlRoundCard(r, false)).join("")}`;
  }
  if (h.board) {
    const c = h.counts;
    html += `<h2>Today at ${esc(h.location.name)}</h2>
      <div class="stats">${[["red", "Danger"], ["yellow", "Warning"], ["missed", "Missed"], ["late", "Late"]].map(([k, w]) =>
        `<div class="stat static tl-stat-${k}"><b>${c[k] || 0}</b><span>${TL_STATE[k][0]} ${w}</span></div>`).join("")}
        <a class="stat" href="${tlHref("repairs")}"><b>${h.repairs}</b><span>🛠 Open repairs</span></a></div>
      ${h.board.map((r) => tlRoundCard(r)).join("") || '<div class="table-wrap"><div class="empty">No reading times today.</div></div>'}
      <h2>To follow up</h2><p class="small muted">Danger, Warning and Late readings of the last 2 days. Check each one has a comment and an action.</p>
      ${h.follow_up.length ? `<div class="card"><ul class="tl-list">${h.follow_up.map((x) => `<li><a href="${tlHref("reading", x.id)}"><b>${esc(x.item_name)}</b>
        ${esc(x.value_text)} ${tlChip(x.colour, x.colour_word)}${x.late ? " " + tlChip("late") : ""}</a>
        <div class="small muted">${esc(x.when)} · ${esc(x.by_name)}${x.comment ? " · " + esc(x.comment) : ""}${x.notes.length ? ` · ✓ followed up` : ""}</div></li>`).join("")}</ul></div>`
        : `<div class="table-wrap"><div class="empty">Nothing to follow up.</div></div>`}`;
  }
  body.innerHTML = html;
}

/* ---------- A reading time ---------- */
async function tlRound(body, id) {
  const r = await tlApi(`rounds/${encodeURIComponent(id)}`);
  const h = TL.home;
  body.innerHTML = `<p><a href="${tlHref("home")}">‹ Today</a></p>
    <div class="card tl-head"><h2>${esc(r.name)} · ${esc(r.time)}</h2>
      <p class="small muted">${esc(tlDay(r.day))} · window to ${esc(r.closes)} · ${r.user_name ? esc(r.user_name) : "not given to anyone"}${r.reassigned_by_name ? ` (moved by ${esc(r.reassigned_by_name)})` : ""}</p>
      ${r.late_now && r.state !== "done" ? '<p class="note warn small">The window has closed. Readings entered now are saved as <b>Late</b> and need a comment. The time cannot be changed.</p>' : ""}
      ${!r.may_enter && r.state !== "done" && !r.late_now ? `<p class="small muted">${r.user_id && r.user_id !== state.me.id && !h.manages
        ? "This reading time is given to someone else." : `Opens at ${esc(r.opens)}.`}</p>` : ""}
      ${r.people ? `<div class="actions"><label class="small">Someone away? Give it today to
        <select id="tl-reassign"><option value="">Choose…</option>${r.people.map((p) => `<option value="${esc(p.id)}" ${p.id === r.user_id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></label></div>` : ""}
    </div>
    ${r.items.map((i) => tlItem(r, i)).join("")}
    ${tlRechecks(r.rechecks)}
    ${h.manages && r.state === "missed" ? `<div class="card"><b>Manager's follow-up on the missed readings</b>
      ${r.notes.map((n) => `<p class="small">${esc(n.text)} <span class="muted">· ${esc(n.by)} · ${esc(boWhen(n.at))}</span></p>`).join("")}
      <button class="btn small" id="tl-rnote" type="button">Add a comment</button></div>` : ""}`;
  tlOpenPhotos(body);
  $("#tl-reassign", body)?.addEventListener("change", async (e) => {
    if (!e.target.value) return;
    try { await tlPost(`rounds/${r.id}/reassign`, { user_id: e.target.value }); toast("Given to them for today"); tlRound(body, id); }
    catch (ex) { tlFail(ex); }
  });
  $("#tl-rnote", body)?.addEventListener("click", () => ckForm("Comment and action", `<label class="span2">What happened and what was done
    <textarea name="text" rows="3" maxlength="1000" required></textarea></label>`, "Save", async (f) => {
    await tlPost(`rounds/${r.id}/note`, { text: f.text.value.trim() });
    tlRound(body, id);
  }));
  body.querySelectorAll("form[data-item]").forEach((f) => tlEntry(f, r, body, id));
}

function tlItem(r, i) {
  const unit = i.item === "unit";
  if (i.reading) {
    const x = i.reading;
    return `<div class="card tl-entry tl-e-${esc(x.colour)}"><div class="tl-round-h"><b>${esc(i.name)}</b><span class="grow"></span>
      <span class="tl-value">${esc(x.value_text)}</span> ${tlChip(x.colour, x.colour_word)}${x.late ? " " + tlChip("late") : ""}</div>
      <div class="small muted">${esc(x.at)} · ${esc(x.by_name)}${x.tag_name ? ` · ${esc(x.tag_name)}` : ""}${x.corrections.length ? " · corrected" : ""}</div>
      ${x.comment ? `<p class="small">${esc(x.comment)}</p>` : ""}${tlThumbs(x.photos)}
      <a class="small" href="${tlHref("reading", x.id)}">Open</a></div>`;
  }
  if (!r.may_enter || !i.active) {
    return `<div class="card tl-entry"><div class="tl-round-h"><b>${esc(i.name)}</b><span class="grow"></span>${tlChip(i.state)}</div>
      <div class="small muted">${esc(i.limits_text)}</div></div>`;
  }
  return `<form class="card tl-entry" data-item="${esc(i.id)}" novalidate>
    <div class="tl-round-h"><b>${esc(i.name)}</b><span class="grow"></span>${tlChip(i.state)}</div>
    <div class="small muted">${esc(i.limits_text)}</div>
    <div class="tl-input"><input name="value" ${unit ? 'inputmode="decimal" placeholder="°C, e.g. 3.5"' : 'inputmode="numeric" placeholder="ppm, e.g. 200"'}
      aria-label="${unit ? "Temperature in °C" : "Sanitizer in ppm"}" autocomplete="off"><span class="tl-unit">${unit ? "°C" : "ppm"}</span>
      <span class="tl-preview"></span></div>
    <p class="tl-do small" hidden></p>
    <details class="tl-more"><summary class="small">Comment, tag or photo</summary>
      <label>Comment<textarea name="comment" rows="2" maxlength="2000"></textarea></label>
      <label>Tag<select name="tag"><option value="">None</option>${Object.entries(TL.home.meta.tags).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></label>
      ${tlPick(unit ? "📷 Add a photo" : "📷 Photo of the strip")}</details>
    <p class="error small" hidden></p>
    <div class="actions"><span class="grow"></span><button class="btn primary" type="submit">Save</button></div></form>`;
}

/** The entry form of one unit or station: the colour as it is typed, the rules for yellow and red. */
function tlEntry(f, r, body, id) {
  const item = r.items.find((i) => i.id === f.dataset.item), photos = [];
  const unit = item.item === "unit";
  const preview = $(".tl-preview", f), todo = $(".tl-do", f), more = $(".tl-more", f), err = $(".error", f);
  tlPhotos(more, "reading", photos);
  const show = () => {
    const v = $("[name=value]", f).value.trim().replace(",", ".");
    const c = /^-?\d+(\.\d)?$/.test(v) ? tlColour(v, item.limits) : "";
    preview.innerHTML = c ? tlChip(c, TL.home.meta.colours[c]) : "";
    const need = c && c !== "green" ? TL_DO[item.limits?.kind === "hot" ? "hot" : item.item][c] : r.late_now ? "This reading is late: write a comment on why." : "";
    todo.textContent = need;
    todo.hidden = !need;
    if (need) more.open = true;
  };
  $("[name=value]", f).addEventListener("input", show);
  show();
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = $("[type=submit]", f);
    btn.disabled = true;
    err.hidden = true;
    try {
      const x = await tlPost("readings", { round_id: r.id, item_id: item.id, value: $("[name=value]", f).value.trim(),
        comment: f.comment.value.trim(), tag: f.tag.value, photos });
      toast(`${item.name}: ${x.value_text} · ${x.colour_word}`);
      tlRound(body, id);
    } catch (ex) {
      err.textContent = ex.message;
      err.hidden = false;
      more.open = true;
    } finally { btn.disabled = false; }
  });
  if (!unit) $("[name=value]", f).setAttribute("maxlength", "4");
}

/* ---------- One reading ---------- */
async function tlReading(body, id) {
  const x = await tlApi(`readings/${encodeURIComponent(id)}`);
  const line = (y) => `<div class="tl-round-h"><span class="tl-value">${esc(y.value_text)}</span> ${tlChip(y.colour, y.colour_word)}${y.late ? " " + tlChip("late") : ""}
    <span class="small muted">${esc(y.when)} · ${esc(y.by_name)}</span></div>
    ${y.comment ? `<p class="small">${y.tag_name ? `<b>${esc(y.tag_name)}:</b> ` : ""}${esc(y.comment)}</p>` : ""}${tlThumbs(y.photos)}`;
  body.innerHTML = `<p><a href="${x.round_id ? tlHref("round", x.round_id) : tlHref("home")}">‹ Back</a></p>
    <div class="card"><h2>${esc(x.item_name)}</h2><p class="small muted">${esc(x.limits)}</p>${line(x)}
      ${x.corrections.map((c) => `<p class="small note">Corrected from <b>${esc(c.from)}</b> to <b>${esc(c.to)}</b> by ${esc(c.by)} (${esc(c.when)}): ${esc(c.reason)}</p>`).join("")}
      ${x.repair ? `<p class="small">🛠 On the Repair List: ${x.repair.status === "open" ? "Open" : "Resolved"}</p>` : ""}
      ${x.notes.map((n) => `<p class="small">Manager: ${esc(n.text)} <span class="muted">· ${esc(n.by)} · ${esc(boWhen(n.at))}</span></p>`).join("")}
      ${x.manages ? `<div class="actions"><button class="btn small" id="tl-note" type="button">Add a follow-up</button>
        <button class="btn small ghost" id="tl-fix" type="button">Correct the value…</button></div>` : ""}</div>
    ${x.rechecks.length ? `<h2>Re-checks</h2>${x.rechecks.map((y) => `<div class="card">${line(y)}</div>`).join("")}` : ""}
    ${x.may_recheck ? `<form class="card" id="tl-again" novalidate><h2>Take it again</h2>
      <p class="small muted">${x.recheck_now ? "" : `Due at ${esc(x.recheck_due)}. `}${esc(TL_DO[x.hot ? "hot" : x.item][x.colour] || "")}</p>
      <div class="tl-input"><input name="value" inputmode="decimal" aria-label="New reading" autocomplete="off"><span class="tl-unit">${x.item === "unit" ? "°C" : "ppm"}</span></div>
      <label>Comment<textarea name="comment" rows="2" maxlength="2000"></textarea></label>
      <p class="error small" hidden></p><div class="actions"><span class="grow"></span><button class="btn primary" type="submit">Save</button></div></form>` : ""}`;
  tlOpenPhotos(body);
  $("#tl-again", body)?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target, err = $(".error", f);
    try {
      const y = await tlPost("readings", { recheck_of: x.id, value: $("[name=value]", f).value.trim(), comment: f.comment.value.trim() });
      toast(`${x.item_name}: ${y.value_text} · ${y.colour_word}`);
      tlReading(body, id);
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
  $("#tl-note", body)?.addEventListener("click", () => ckForm("Follow-up", `<label class="span2">Comment and action
    <textarea name="text" rows="3" maxlength="1000" required></textarea></label>`, "Save", async (f) => {
    await tlPost(`readings/${x.id}/note`, { text: f.text.value.trim() });
    tlReading(body, id);
  }));
  $("#tl-fix", body)?.addEventListener("click", () => ckForm("Correct the value", `
    <p class="span2 small muted">Only for a mistake when it was entered. The original value stays on the record next to the correction.</p>
    <label>Right value (${x.item === "unit" ? "°C" : "ppm"})<input name="value" inputmode="decimal" required></label>
    <label class="span2">Reason<textarea name="reason" rows="2" maxlength="1000" required></textarea></label>`, "Correct", async (f, form) => {
    await tlPost(`readings/${x.id}/correct`, { value: $("[name=value]", form).value.trim(), reason: f.reason.value.trim() });
    tlReading(body, id);
  }));
}

/* ---------- Set-up ---------- */
async function tlSetup(body) {
  const [units, stations, ranges, sets, duties] = await Promise.all([tlApi("units"), tlApi("stations"), tlApi("ranges"),
    tlApi("settings"), tlApi("duties")]);
  const m = TL.home.meta;
  const unitRow = (u) => `<tr class="${u.active ? "" : "muted"}"><td><b>${esc(u.name)}</b><div class="small muted">${esc(u.type_name)} · ${esc(u.cold_name)}</div></td>
    <td class="small in-wide">${esc(u.limits_text)}</td>
    <td class="mk-nowrap"><button class="btn small ghost" data-unit="${esc(u.id)}">Edit</button>
      <button class="btn small ghost" data-uact="${esc(u.id)}">${u.active ? "Deactivate" : "Turn back on"}</button></td></tr>`;
  const stRow = (s) => `<tr class="${s.active ? "" : "muted"}"><td><b>${esc(s.name)}</b><div class="small muted">${esc(s.kind_name)}${s.sanitizer ? " · " + esc(s.sanitizer) : ""}</div></td>
    <td class="small in-wide">${esc(s.limits_text)}</td>
    <td class="mk-nowrap"><button class="btn small ghost" data-station="${esc(s.id)}">Edit</button>
      <button class="btn small ghost" data-sact="${esc(s.id)}">${s.active ? "Deactivate" : "Turn back on"}</button></td></tr>`;
  const used = new Set(units.filter((u) => u.active).map((u) => `${u.type}:${u.cold}`));
  const shownRanges = ranges.ranges.filter((x) => used.has(`${x.type}:${x.cold}`) || x.custom);
  body.innerHTML = `
    <h2>Coolers, freezers and hot holding</h2>
    <div class="actions"><button class="btn primary small" id="tl-add-unit">+ Add a unit</button><button class="btn small ghost" id="tl-up-units">Upload a list (Excel, CSV or PDF)</button><button class="btn small ghost" id="tl-add-type">+ Custom type</button></div>
    ${units.length ? `<div class="card bo-scroll"><table class="mk-list"><tbody>${units.map(unitRow).join("")}</tbody></table></div>`
      : '<div class="table-wrap"><div class="empty">No units yet. Add each cooler, freezer and hot holding unit with a name staff know, like Line Cooler 1 or Steam Table.</div></div>'}
    <p class="small muted">A unit removed or replaced is deactivated, not deleted, so its history stays on the record.</p>

    <h2>Temperature ranges</h2>
    <p class="small muted">The colours come from these ranges, by type of unit. ${ranges.may_change ? "As the owner, you can change them." : "The owner can change them."}</p>
    ${shownRanges.length ? `<div class="card bo-scroll"><table class="mk-list"><tbody>${shownRanges.map((x) => `<tr>
      <td><b>${esc(x.type_name)}</b> <span class="muted small">(${esc(x.cold_name.toLowerCase())})</span>${x.custom ? ' <span class="badge">changed</span>' : ""}</td>
      <td class="small">${esc(x.text)}</td>
      <td>${ranges.may_change ? `<button class="btn small ghost" data-range="${esc(x.type)}:${esc(x.cold)}">Change</button>` : ""}</td></tr>`).join("")}</tbody></table></div>`
      : '<p class="small muted">Add a unit to see its range.</p>'}

    <h2>Sanitizer stations</h2>
    <div class="actions"><button class="btn primary small" id="tl-add-station">+ Add a station</button></div>
    ${stations.length ? `<div class="card bo-scroll"><table class="mk-list"><tbody>${stations.map(stRow).join("")}</tbody></table></div>`
      : '<div class="table-wrap"><div class="empty">No sanitizer stations yet (three-compartment sink, sanitizer bucket, spray bottle).</div></div>'}

    <h2>Reading times</h2>
    <form class="card grid" id="tl-times" novalidate>
      ${[0, 1, 2].map((i) => `<label>Name<input name="name${i}" maxlength="60" value="${esc(sets.names[i])}"></label>
        <label>Time<input name="time${i}" type="time" value="${esc(sets.times[i])}" required></label>`).join("")}
      <label>Window to complete (minutes)<input name="window" type="number" min="10" max="180" value="${sets.window}"></label>
      <label>Repair alert after (days)<input name="repair_days" type="number" min="1" max="30" value="${sets.repair_days}"></label>
      <label class="check span2"><input type="checkbox" name="owner_red" ${sets.owner_red ? "checked" : ""}> Also tell the owner of every red temperature</label>
      <p class="span2 small muted">A yellow reading is taken again after ${sets.recheck} minutes. A reading not entered by the end of its window shows as Missed and you are told.</p>
      <p class="error span2" hidden></p>
      <div class="actions span2"><span class="grow"></span><button class="btn primary" type="submit">Save the times</button></div></form>

    <h2>Duties</h2>
    <p class="small muted">Who takes each reading, on which days, and which units and stations they check. A reading time with nobody given to it includes every unit and station, and anyone at the location can do it.</p>
    ${duties.slots.map((s) => `<div class="card tl-duty"><b>${esc(s.name)}</b> <span class="muted">${esc(s.time)}</span>
      <div class="tl-days">${s.days.map((d) => `<button type="button" class="tl-day ${d.user_id ? "on" : ""}" data-slot="${s.slot}" data-wd="${d.weekday}">
        <b>${esc(m.days[d.weekday])}</b><span class="small">${d.user_name ? esc(d.user_name) : "—"}</span></button>`).join("")}</div></div>`).join("")}`;

  const reload = () => tlSetup(body);
  const unitForm = (u) => ckForm(u ? `Edit ${u.name}` : "Add a unit", `
    <label class="span2">Name staff will recognise<input name="name" maxlength="160" required value="${esc(u?.name)}" placeholder="e.g. Line Cooler 1"></label>
    <label>Type<select name="type">${Object.entries(m.types).map(([k, v]) => `<option value="${esc(k)}" ${u?.type === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
    <label>Cooler, freezer or hot holding<select name="cold">${Object.entries(m.cold).map(([k, v]) => `<option value="${k}" ${u?.cold === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
    <p class="span2 small muted">This sets the temperature range used for the colours. Hot holding is food kept hot for service
      (steam table, hot holding cabinet, heat lamp, soup warmer): safe at 60 °C or hotter. Cooking temperatures are not logged here.</p>`, u ? "Save" : "Add", async (f) => {
    const b = { name: f.name.value.trim(), type: f.type.value, cold: f.cold.value };
    if (u) await tlPut(`units/${u.id}`, b); else await tlPost("units", b);
    reload();
  });
  $("#tl-add-unit", body).addEventListener("click", async () => {
    // the coolers and freezers already in the Cleaning Schedule, so both use the same names
    let cl = [];
    try { cl = await api(`/api/cleaning/cold-units?${boQ({ location_id: TL.loc })}`); } catch { cl = []; }
    const used = new Set(units.filter((x) => x.active).map((x) => x.name.toLowerCase()));
    const names = cl.map((x) => x.name).filter((n) => !used.has(n.toLowerCase()));
    const d = unitForm(null);
    if (names.length) {
      const input = $("[name=name]", d);
      input.setAttribute("list", "tl-cl-names");
      input.insertAdjacentHTML("afterend", `<datalist id="tl-cl-names">${names.map((n) => `<option value="${esc(n)}">`).join("")}</datalist>
        <span class="small muted">From the Cleaning Schedule: ${names.map(esc).join(", ")}</span>`);
    }
    const types = { single_door: "cooler", double_door: "cooler", line_cooler: "cooler", chef_base: "cooler",
      walk_in_cooler: "cooler", chest_freezer: "freezer", walk_in_freezer: "freezer",
      steam_table: "hot", hot_cabinet: "hot", heat_lamp: "hot", soup_warmer: "hot" };
    $("[name=type]", d).addEventListener("change", (e) => { if (types[e.target.value]) $("[name=cold]", d).value = types[e.target.value]; });
  });
  $("#tl-up-units", body).addEventListener("click", () => tlUnitUpload(reload));
  $("#tl-add-type", body).addEventListener("click", () => ckForm("Custom type", `<label class="span2">Type of unit<input name="name" maxlength="80" required placeholder="e.g. Bar fridge"></label>`,
    "Add", async (f) => { await tlPost("types", { name: f.name.value.trim() }); TL.home = await tlApi("home"); reload(); }));
  body.querySelectorAll("[data-unit]").forEach((b) => b.addEventListener("click", () => unitForm(units.find((u) => u.id === b.dataset.unit))));
  body.querySelectorAll("[data-uact]").forEach((b) => b.addEventListener("click", async () => {
    const u = units.find((x) => x.id === b.dataset.uact);
    if (u.active && !confirm(`Deactivate ${u.name}? It comes off the reading times. Its history stays.`)) return;
    try { await tlPost(`units/${u.id}/active`, { active: !u.active }); reload(); } catch (ex) { tlFail(ex); }
  }));
  body.querySelectorAll("[data-range]").forEach((b) => b.addEventListener("click", () => {
    const [type, cold] = b.dataset.range.split(":");
    const x = ranges.ranges.find((y) => y.type === type && y.cold === cold);
    const f1 = (v) => (v == null ? "" : Number(v).toFixed(1));
    if (cold === "hot") return ckForm(`Range: ${x.type_name} (hot holding)`, `
      <label>Lowest safe °C<input name="green_min" inputmode="decimal" required value="${f1(x.green_min)}"></label>
      <label>Warning down to °C <span class="opt">(same: no warning band)</span><input name="yellow_min" inputmode="decimal" value="${f1(x.yellow_min)}"></label>
      <p class="span2 small muted">Green at the lowest safe temperature or hotter. Yellow from the warning limit up to it. Red below the warning limit.
        The default: safe 60.0 °C or hotter, red below 60.0 °C.</p>
      ${x.custom ? '<label class="check span2"><input type="checkbox" name="reset"> Go back to the default</label>' : ""}`, "Save", async (f) => {
      await tlPut("ranges", { type, cold, green_min: f.green_min.value.trim(), yellow_min: f.yellow_min.value.trim(), reset: !!f.reset?.checked });
      reload();
    });
    const d = ckForm(`Range: ${x.type_name} (${x.cold_name.toLowerCase()})`, `
      <label>Lowest safe °C <span class="opt">(empty: no lower limit)</span><input name="green_min" inputmode="decimal" value="${x.green_min == null ? "" : Number(x.green_min).toFixed(1)}"></label>
      <label>Highest safe °C<input name="green_max" inputmode="decimal" required value="${x.green_max == null ? "" : Number(x.green_max).toFixed(1)}"></label>
      <label>Warning up to °C<input name="yellow_max" inputmode="decimal" required value="${x.yellow_max == null ? "" : Number(x.yellow_max).toFixed(1)}"></label>
      <p class="span2 small muted">Green from the lowest to the highest safe temperature. Yellow above that up to the warning limit, and below the lowest safe temperature. Red above the warning limit.
        The SOP's cooler range: safe 0.0 to 3.9, warning at 4.0, red above 4.0. Freezer: safe -18.0 or colder, warning to -15.0.</p>
      ${x.custom ? '<label class="check span2"><input type="checkbox" name="reset"> Go back to the default</label>' : ""}`, "Save", async (f) => {
      await tlPut("ranges", { type, cold, green_min: f.green_min.value.trim(), green_max: f.green_max.value.trim(),
        yellow_max: f.yellow_max.value.trim(), reset: !!f.reset?.checked });
      reload();
    });
    return d;
  }));
  const stationForm = (s) => ckForm(s ? `Edit ${s.name}` : "Add a sanitizer station", `
    <label class="span2">Name<input name="name" maxlength="160" required value="${esc(s?.name)}" placeholder="e.g. Dish sink"></label>
    <label>Kind<select name="kind">${Object.entries(m.station_kinds).map(([k, v]) => `<option value="${k}" ${s?.kind === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
    <label>Sanitizer used<input name="sanitizer" maxlength="160" value="${esc(s?.sanitizer)}" placeholder="e.g. Quat"></label>
    <label>Safe level (ppm)<input name="safe_ppm" type="number" min="1" max="2000" value="${s?.safe_ppm ?? m.safe_ppm}" ${TL.home.oversees ? "" : "readonly"}></label>
    <label>Warning from (ppm)<input name="warn_ppm" type="number" min="1" max="2000" value="${s?.warn_ppm ?? m.warn_ppm}" ${TL.home.oversees ? "" : "readonly"}></label>
    <p class="span2 small muted">The safe level is ${m.safe_ppm} ppm. ${TL.home.oversees ? "If this station uses a different sanitizer with a different safe level, set it here." : "The owner sets a different level for a different sanitizer."}
      Also check the product label for the maximum strength.</p>`, s ? "Save" : "Add", async (f) => {
    const b = { name: f.name.value.trim(), kind: f.kind.value, sanitizer: f.sanitizer.value.trim(),
      safe_ppm: Number(f.safe_ppm.value), warn_ppm: Number(f.warn_ppm.value) };
    if (s) await tlPut(`stations/${s.id}`, b); else await tlPost("stations", b);
    reload();
  });
  $("#tl-add-station", body).addEventListener("click", () => stationForm(null));
  body.querySelectorAll("[data-station]").forEach((b) => b.addEventListener("click", () => stationForm(stations.find((s) => s.id === b.dataset.station))));
  body.querySelectorAll("[data-sact]").forEach((b) => b.addEventListener("click", async () => {
    const s = stations.find((x) => x.id === b.dataset.sact);
    if (s.active && !confirm(`Deactivate ${s.name}? Its history stays.`)) return;
    try { await tlPost(`stations/${s.id}/active`, { active: !s.active }); reload(); } catch (ex) { tlFail(ex); }
  }));
  $("#tl-times", body).addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target, err = $(".error", f);
    try {
      await tlPut("settings", { times: [0, 1, 2].map((i) => f[`time${i}`].value), names: [0, 1, 2].map((i) => f[`name${i}`].value),
        window: Number(f.window.value), repair_days: Number(f.repair_days.value), owner_red: f.owner_red.checked });
      toast("Saved");
      reload();
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
  body.querySelectorAll(".tl-day").forEach((b) => b.addEventListener("click", () => tlDutyForm(duties, Number(b.dataset.slot), Number(b.dataset.wd), reload)));
}

function tlDutyForm(duties, slot, wd, done) {
  const s = duties.slots[slot], d = s.days[wd], days = TL.home.meta.days;
  const box = (name, list, on) => list.map((x) => `<label class="check"><input type="checkbox" name="${name}" value="${esc(x.id)}" ${on.includes(x.id) ? "checked" : ""}> ${esc(x.name)}</label>`).join("")
    || '<p class="small muted">None yet.</p>';
  ckForm(`${s.name} (${s.time})`, `
    <label class="span2">Who takes the readings<select name="user"><option value="">Nobody (anyone at the location)</option>
      ${duties.people.map((p) => `<option value="${esc(p.id)}" ${p.id === d.user_id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></label>
    <fieldset class="span2"><legend>Units they check</legend>${box("unit", duties.units, d.user_id ? d.unit_ids : duties.units.map((u) => u.id))}</fieldset>
    <fieldset class="span2"><legend>Sanitizer stations they test</legend>${box("station", duties.stations, d.user_id ? d.station_ids : duties.stations.map((x) => x.id))}</fieldset>
    <fieldset class="span2"><legend>Days</legend><div class="ck-days">${days.map((n, i) => `<label class="check"><input type="checkbox" name="wd" value="${i}" ${i === wd ? "checked" : ""}> ${esc(n)}</label>`).join("")}</div>
      <p class="small muted">Tick more days to set them the same.</p></fieldset>`, "Save", async (f, form) => {
    await tlPut("duties", { slot, weekdays: ckChecked(form, "wd").map(Number), user_id: f.user.value || null,
      unit_ids: ckChecked(form, "unit"), station_ids: ckChecked(form, "station") });
    done();
  }, { sticky: true });
}

/* ---------- Records ---------- */
async function tlRecords(body) {
  const q = TL.rec;
  const d = await tlApi("records", q);
  const colours = { "": "Every colour", green: "Safe", yellow: "Warning", red: "Danger", late: "Late", missed: "Missed" };
  body.innerHTML = `<p class="small muted">The last 90 days, read-only. Older records are removed automatically each day.</p>
    <form class="card toolbar tl-filters" id="tl-f">
      <label>From<input type="date" name="start" value="${esc(d.start)}" min="${esc(d.oldest)}"></label>
      <label>To<input type="date" name="end" value="${esc(d.end)}"></label>
      <label>Unit or station<select name="item_id"><option value="">All</option>${d.items.map((i) => `<option value="${esc(i.id)}" ${q.item_id === i.id ? "selected" : ""}>${esc(i.name)}${i.active ? "" : " (deactivated)"}</option>`).join("")}</select></label>
      <label>Colour<select name="colour">${Object.entries(colours).map(([k, v]) => `<option value="${k}" ${q.colour === k ? "selected" : ""}>${v}</option>`).join("")}</select></label></form>
    ${d.entries.length ? `<div class="card bo-scroll"><table class="mk-list"><thead><tr><th>When</th><th>Unit or station</th><th>Value</th><th class="in-wide">Who</th><th class="in-wide">Comment</th></tr></thead><tbody>
      ${d.entries.map((e) => e.kind === "missed" ? `<tr class="tl-row-missed"><td class="mk-nowrap">${esc(tlDay(e.day))}<div class="small muted">${esc(e.at)}</div></td>
        <td><b>${esc(e.item_name)}</b><div class="small muted">${esc(e.round_name)}</div></td><td>${tlChip("missed")}</td>
        <td class="in-wide">${esc(e.user_name || "not given")}</td><td class="in-wide small">${e.notes.map((n) => esc(n.text)).join("<br>")}</td></tr>`
        : `<tr data-r="${esc(e.id)}" class="tl-row"><td class="mk-nowrap">${esc(tlDay(e.day))}<div class="small muted">${esc(e.at)}</div></td>
        <td><b>${esc(e.item_name)}</b>${e.recheck_of ? '<div class="small muted">re-check</div>' : ""}</td>
        <td class="mk-nowrap">${esc(e.value_text)} ${tlChip(e.colour, e.colour_word)}${e.late ? " " + tlChip("late") : ""}${e.corrections.length ? '<div class="small muted">corrected</div>' : ""}</td>
        <td class="in-wide">${esc(e.by_name)}</td><td class="in-wide small">${e.tag_name ? `<b>${esc(e.tag_name)}</b> ` : ""}${esc(e.comment)}${e.photos.length ? ` 📷${e.photos.length}` : ""}</td></tr>`).join("")}
      </tbody></table></div>${d.more ? '<p class="small muted">Showing the newest 1,500. Choose fewer days to see the rest.</p>' : ""}`
      : `<div class="table-wrap"><div class="empty">Nothing for these filters.</div></div>`}`;
  $("#tl-f", body).addEventListener("change", (e) => {
    const f = e.currentTarget;
    Object.assign(TL.rec, { start: f.start.value, end: f.end.value, item_id: f.item_id.value, colour: f.colour.value });
    tlRecords(body);
  });
  body.querySelectorAll("[data-r]").forEach((r) => r.addEventListener("click", () => { location.hash = tlHref("reading", r.dataset.r); }));
}

/* ---------- Repair List ---------- */
async function tlRepairs(body) {
  const show = TL.repShow;
  const data = await tlApi("repairs", { status: show });
  body.innerHTML = `<div class="actions"><select id="tl-rshow"><option value="open" ${show === "open" ? "selected" : ""}>Open</option><option value="fixed" ${show === "fixed" ? "selected" : ""}>Resolved</option></select>
    <span class="small muted">Readings tagged Repair needed. The same Repair List as the Checklist's and the Cleaning Schedule's.</span></div>
    ${data.repairs.length ? data.repairs.map((r) => `<div class="card cl-rep">
      <div class="cl-job-h"><b>${esc(r.what)}</b><span class="badge ${r.status === "open" ? "cl-p-repair" : "cl-p-fixed"}">${r.status === "open" ? `Open · ${r.days_open} day${r.days_open === 1 ? "" : "s"}` : "Resolved"}</span></div>
      <p class="small muted">${esc(r.created)} · ${esc(r.created_by_name)} · ${esc(r.note)}${r.reading ? ` · <a href="${tlHref("reading", r.reading.id)}">the reading</a>` : ""}</p>
      ${r.photos.length ? `<div class="cl-photos">${r.photos.map((ph) => `<img class="cl-thumb" alt="Photo" data-bo-src="/api/temperature/repairs/${esc(r.id)}/photos/${esc(ph)}?location_id=${esc(TL.loc)}">`).join("")}</div>` : ""}
      ${r.calls.length ? `<div class="small"><b>Calls:</b>${r.calls.map((c) => `<div>📞 ${esc(c.when)} · ${esc(c.company)} (${esc(c.by)})${c.note ? ": " + esc(c.note) : ""}</div>`).join("")}</div>` : ""}
      ${r.status === "open" ? clCompany(r.company) + `<div class="actions"><button class="btn small" data-call="${esc(r.id)}">Record a call…</button><button class="btn primary small" data-fix="${esc(r.id)}">Resolved…</button></div>`
        : `<p class="small">✓ ${esc(r.fixed)} · ${esc(r.fixed_by_name)}: ${esc(r.fixed_note)}</p>${tlThumbs(r.fixed_photos)}`}
    </div>`).join("") : `<div class="table-wrap"><div class="empty">Nothing on the Repair List from the Temperature Log.</div></div>`}`;
  tlOpenPhotos(body);
  $("#tl-rshow", body).addEventListener("change", (e) => { TL.repShow = e.target.value; tlRepairs(body); });
  const byId = Object.fromEntries(data.repairs.map((r) => [r.id, r]));
  body.querySelectorAll("[data-call]").forEach((b) => b.addEventListener("click", () => {
    const r = byId[b.dataset.call];
    ckForm("Record a call", `<label class="span2">Company called<input name="company" maxlength="200" value="${esc(r.company.companies[0]?.company || r.company.backup[0]?.company || "")}" required></label>
      <label class="span2">Note <span class="opt">(e.g. coming tomorrow at 9)</span><input name="note" maxlength="1000"></label>
      <p class="span2 small muted">The time is taken from the system.</p>`, "Save", async (f) => {
      await tlPost(`repairs/${r.id}/call`, { company: f.company.value.trim(), note: f.note.value.trim() });
      tlRepairs(body);
    });
  }));
  body.querySelectorAll("[data-fix]").forEach((b) => b.addEventListener("click", () => {
    const r = byId[b.dataset.fix], files = [];
    const d = ckForm("Resolved", `<label class="span2">What was done<textarea name="note" rows="3" maxlength="1000" required></textarea></label>
      <div class="span2">${tlPick("📷 Photo of the service report or invoice")}</div>`, "Mark resolved", async (f) => {
      await tlPost(`repairs/${r.id}/resolve`, { note: f.note.value.trim(), files });
      tlRepairs(body);
    });
    tlPhotos(d, "report", files);
  }));
}

/* ---------- Food Inspector Report ---------- */
async function tlReport(body) {
  const [units, stations, log] = await Promise.all([tlApi("units"), tlApi("stations"), tlApi("reports")]);
  const today = new Date(TL.home.day + "T12:00:00");
  const from = new Date(today);
  from.setDate(from.getDate() - 89);
  const items = units.map((u) => ({ ...u, what: `${u.type_name}, ${u.cold_name.toLowerCase()}` }))
    .concat(stations.map((s) => ({ ...s, what: s.kind_name })));
  body.innerHTML = `<form class="card grid" id="tl-rep" novalidate>
      <p class="span2">A PDF for the food inspector: every reading with its colour, who recorded it, the date and time, Late and Missed entries,
        comments, corrections, photos and repair items. Print it, show it on screen, or email it to the inspector.</p>
      <label>From<input type="date" name="start" value="${tlIso(from)}" min="${tlIso(from)}" max="${esc(TL.home.day)}" required></label>
      <label>To<input type="date" name="end" value="${esc(TL.home.day)}" max="${esc(TL.home.day)}" required></label>
      <fieldset class="span2"><legend>Units and stations</legend>
        <label class="check"><input type="checkbox" data-all checked> <b>All</b></label>
        ${items.map((i) => `<label class="check"><input type="checkbox" name="item" value="${esc(i.id)}" checked> ${esc(i.name)} <span class="muted small">· ${esc(i.what)}${i.active ? "" : " · deactivated"}</span></label>`).join("")}</fieldset>
      <p class="error span2" hidden></p>
      <div class="actions span2"><span class="grow"></span><button class="btn primary" type="submit">Create the PDF</button></div></form>
    <h2>Reports made</h2>
    ${log.length ? `<div class="card"><ul class="tl-list">${log.map((r) => `<li>${esc(r.when)} · <b>${esc(r.by_name)}</b>
      <div class="small muted">${esc(tlDay(r.start))} to ${esc(tlDay(r.end))} · ${r.items} units and stations · ${r.readings} readings</div></li>`).join("")}</ul></div>`
      : '<div class="table-wrap"><div class="empty">No reports made yet.</div></div>'}`;
  const f = $("#tl-rep", body);
  $("[data-all]", f).addEventListener("change", (e) => f.querySelectorAll("[name=item]").forEach((c) => { c.checked = e.target.checked; }));
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = $(".error", f), btn = $("[type=submit]", f);
    err.hidden = true;
    btn.disabled = true;
    try {
      const res = await api("/api/temperature/report", { method: "POST", body: { location_id: TL.loc, start: f.start.value, end: f.end.value,
        item_ids: ckChecked(f, "item") } });
      const name = (res.headers.get("content-disposition") || "").match(/filename="([^"]+)"/)?.[1] || "temperature-log.pdf";
      const blob = await res.blob();
      const file = new File([blob], name, { type: "application/pdf" });
      if (navigator.canShare?.({ files: [file] })) {
        try { await navigator.share({ files: [file], title: "Temperature Log" }); } catch (_) { /* closed */ }
      } else {
        const href = URL.createObjectURL(blob);
        const a = Object.assign(document.createElement("a"), { href, download: name });
        document.body.append(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(href), 60000);
      }
      tlReport(body);
    } catch (ex) { err.textContent = ex.message; err.hidden = false; } finally { btn.disabled = false; }
  });
}

/* ---------- All locations ---------- */
async function tlOverview(body) {
  const d = await api("/api/temperature/overview");
  body.innerHTML = `<p class="small muted">Danger, Warning and Missed readings at each location, today and over the last 7 days.</p>
    <div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Location</th><th>Today</th><th>7 days</th><th>Repairs</th><th class="in-wide">Keeps showing yellow or red</th></tr></thead><tbody>
    ${d.locations.map((l) => {
      const c = (x) => `<span class="${x.red ? "bad-text" : ""}">🔴 ${x.red}</span> · 🟡 ${x.yellow} · ⌛ ${x.missed}`;
      return `<tr><td><a href="#temperature-log/${esc(l.id)}"><b>${esc(l.name)}</b></a></td><td class="mk-nowrap">${c(l.today)}</td>
        <td class="mk-nowrap">${c(l.week)}</td><td>${l.repairs}</td>
        <td class="in-wide small">${l.watch.map(([n, k]) => `${esc(n)} (${k})`).join(", ") || "—"}</td></tr>`;
    }).join("")}</tbody></table></div>
    <p class="small muted">🔴 Danger · 🟡 Warning · ⌛ Missed.</p>`;
}

/* ---------- Alerts ---------- */
async function tlAlerts(body) {
  const rows = await tlApi("alerts");
  body.innerHTML = `${rows.some((n) => !n.read) ? '<div class="actions"><span class="grow"></span><button class="btn small ghost" id="tl-readall">Mark all read</button></div>' : ""}
    ${rows.length ? `<div class="card"><ul class="sl-alerts">${rows.map((n) => `<li class="${n.read ? "" : "unread"}">
      <span class="sl-alert-ic">${TL_ICON[n.kind] || "🔔"}</span>
      <div><a href="${n.link ? "#" + esc(n.link) : "#"}" data-read="${n.id}">${esc(n.message)}</a>
        <div class="small muted">${esc(boWhen(n.created_at))}${n.email === "sent" ? " · emailed" : ""}${n.text === "sent" ? " · texted" : ""}</div></div></li>`).join("")}</ul></div>`
    : `<div class="table-wrap"><div class="empty">No alerts.</div></div>`}`;
  $("#tl-readall", body)?.addEventListener("click", async () => {
    try { await tlPost("alerts/read", {}); tlReload(); } catch (ex) { tlFail(ex); }
  });
  body.querySelectorAll("[data-read]").forEach((a) => a.addEventListener("click", () => {
    tlPost("alerts/read", { ids: [Number(a.dataset.read)] }).catch(() => {});
  }));
}


/* ---------- Units from a file ---------- */
async function tlDownload(path, o = {}) {
  try {
    const res = await fetch(`/api/temperature/${path}?${boQ({ location_id: TL.loc, ...o })}`, { headers: { Authorization: "Bearer " + token } });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || "The file could not be made");
    const name = (res.headers.get("content-disposition") || "").match(/filename="([^"]+)"/)?.[1] || "temperature-units";
    const href = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href, download: name });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(href), 1000);
  } catch (ex) { tlFail(ex); }
}

function tlUnitUpload(reload) {
  const m = TL.home.meta || {};
  const d = modal("Upload a list of units", `<div class="grid"><p class="span2 small">One unit per row: its name, its type and whether it is a cooler, a freezer or hot holding.
      Start from the example and replace the made-up units with your own. Nothing is saved until you check the rows.</p>
    <div class="actions ex-files span2"><span class="small muted">Example file:</span>${[["xlsx", "Excel"], ["csv", "CSV"], ["pdf", "PDF"]].map(([f, l]) => `<button class="btn small ghost" type="button" data-tlex="${f}">${l}</button>`).join("")}</div>
    <label class="span2">File<input type="file" id="tl-up-f" accept=".xlsx,.csv,.pdf"></label><div class="span2" id="tl-up-out"></div></div>`, { wide: true });
  d.querySelectorAll("[data-tlex]").forEach((b) => b.addEventListener("click", () => tlDownload("units/template", { format: b.dataset.tlex })));
  $("#tl-up-f", d).addEventListener("change", async (e) => {
    const f = e.target.files[0];
    const out = $("#tl-up-out", d);
    if (!f) return;
    try {
      const res = await fetch(`/api/temperature/units/import/preview?${boQ({ location_id: TL.loc, filename: f.name })}`, {
        method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": "application/octet-stream" }, body: f });
      const p = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(p.detail || "The file could not be read");
      const types = Object.entries(m.types || {});
      const colds = Object.entries(m.cold || { cooler: "Cooler", freezer: "Freezer", hot: "Hot holding" });
      const draw = () => {
        const bad = p.rows.filter((r) => !r.exists && (!r.name || !r.cold)).length;
        out.innerHTML = `${(p.warnings || []).map((w) => `<p class="small note warn">${esc(w)}</p>`).join("")}
          <table class="mk-list"><thead><tr><th>Unit</th><th>Type</th><th>Holds</th></tr></thead><tbody>${p.rows.map((r, i) => `<tr data-i="${i}">
            <td><b>${esc(r.name || "—")}</b> ${r.exists ? '<span class="badge">already here</span>' : '<span class="badge on">new</span>'}${!r.exists && r.problem && !r.cold ? `<div class="small bad-text">${esc(r.problem)}</div>` : ""}</td>
            <td>${types.length ? `<select data-f="type" ${r.exists ? "disabled" : ""}>${types.map(([k, v]) => `<option value="${esc(k)}" ${k === r.type ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>` : esc(r.type_name)}</td>
            <td><select data-f="cold" ${r.exists ? "disabled" : ""}><option value="">Choose</option>${colds.map(([k, v]) => `<option value="${esc(k)}" ${k === r.cold ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></td></tr>`).join("")}</tbody></table>
          <div class="actions"><span class="small ${bad ? "bad-text" : "muted"}">${bad ? `${bad} still need${bad === 1 ? "s" : ""} cooler, freezer or hot holding` : "Units already here are left as they are."}</span><span class="grow"></span>
            <button class="btn primary" id="tl-up-go" ${bad ? "disabled" : ""}>Add ${p.rows.filter((r) => !r.exists).length} units</button></div>`;
        out.querySelectorAll("select[data-f]").forEach((sel) => sel.addEventListener("change", () => {
          const r = p.rows[Number(sel.closest("tr").dataset.i)];
          r[sel.dataset.f] = sel.value;
          if (sel.dataset.f === "type") { r.type_name = ""; }
          draw();
        }));
        $("#tl-up-go", out)?.addEventListener("click", async () => {
          try {
            const r = await tlPost("units/import", { rows: p.rows.filter((x) => !x.exists).map((x) => ({ name: x.name, type: x.type, cold: x.cold })) });
            toast(`${r.added} units added`); d.close(); reload();
          } catch (ex) { tlFail(ex); }
        });
      };
      draw();
    } catch (ex) { out.innerHTML = `<p class="error">${esc(ex.message)}</p>`; }
    e.target.value = "";
  });
}
