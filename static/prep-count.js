/* Prep Count Sheet (Phase 1 Task Management, module 3). Uses the helpers in app.js, ckForm and
   ckChecked from checklist.js and boQ, boWhen, boLocName, boKeepTabInView from branding-orders.js.
   Cooks: today's sheet on the phone (On hand, Make or Pull, prepped, sign-off, waste, recipes).
   Kitchen managers: the dashboard, items, pars by day, duties, counting authority, settings,
   history, reports and the item import from CSV, Excel or PDF. Owners and Corporate see it all. */
"use strict";

const PC = { st: null, loc: null, home: null, day: "", preview: null, hist: { start: "", end: "" } };
const PC_STATE = { done: ["✓", "Done"], nothing: ["–", "Nothing to do"], in_progress: ["…", "In progress"],
  not_started: ["○", "Not started"] };
const PC_ICON = { status: "📋", urgent_late: "⚡", overdue: "⏰", escalation: "⚠️", not_signed: "✍️",
  expiry_soon: "⏳", expiry_expired: "🗑", duty: "📌" };

views["prep-count"] = viewPrepCount;
viewPrepCount.module = true;

const pcFail = (ex) => toast(ex.message, true);
const pcApi = (path, o = {}) => api(`/api/prep-count/${path}${path.includes("?") ? "&" : "?"}${boQ({ location_id: PC.loc, ...o })}`);
const pcSend = (method, path, body) => api(`/api/prep-count/${path}`, { method, body: { location_id: PC.loc, ...(body || {}) } });
const pcPost = (path, body) => pcSend("POST", path, body);
const pcPut = (path, body) => pcSend("PUT", path, body);
const pcHref = (...p) => "#prep-count/" + [PC.loc].concat(p).filter((x) => x !== undefined && x !== "").map(encodeURIComponent).join("/");
const pcN = (v) => (v ? ` <span class="count">${v}</span>` : "");
const pcChip = (s) => `<span class="badge pc-c pc-c-${esc(s)}">${PC_STATE[s]?.[0] || ""} ${esc(PC_STATE[s]?.[1] || s)}</span>`;
const pcNum = (v) => (v == null ? "" : String(Math.round(Number(v) * 100) / 100));
const pcDay = (iso) => {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
};
async function pcDownload(path, o = {}) {
  try {
    const res = await pcApi(path, o);
    const name = (res.headers.get("content-disposition") || "").match(/filename="([^"]+)"/)?.[1] || "prep-count";
    const href = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href, download: name });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(href), 60000);
  } catch (ex) { pcFail(ex); }
}

/* ---------- The page ---------- */
async function viewPrepCount(box, loc = "", page = "", id = "") {
  const st = PC.st = await api("/api/prep-count/status");
  if (!st.locations.length) {
    box.innerHTML = `<div class="crumbs"><a href="#task-management">Task Management</a> › Prep Count Sheet</div>
      <div class="page-head"><h1>Prep Count Sheet</h1></div><div class="table-wrap"><div class="empty">The Prep Count Sheet is not
      turned on at any of your locations. ${state.me.is_admin ? "Turn it on in Task Management." : "Ask an admin to turn it on."}</div></div>`;
    return;
  }
  if (loc && st.locations.some((l) => l.id === loc)) PC.loc = loc;
  else if (!st.locations.some((l) => l.id === PC.loc)) PC.loc = st.locations[0].id;
  PC.day = page === "day" && /^\d{4}-\d\d-\d\d$/.test(id) ? id : "";
  PC.home = await pcApi("home", { day: PC.day });
  const h = PC.home;
  const pages = { "": pcToday, home: pcToday, day: pcToday, recipe: pcRecipe, alerts: pcAlerts };
  const tabs = [["home", "Today"]];
  if (h.sees_all) {
    Object.assign(pages, { items: pcItems, duties: pcDuties, history: pcHistory, reports: pcReports, settings: pcSettings });
    tabs.push(["items", "Items and pars"], ["duties", "Duties"], ["history", "History"], ["reports", "Reports"], ["settings", "Settings"]);
  }
  if (h.manages) pages.import = pcImport;
  tabs.push(["alerts", "Alerts" + pcN(h.unread)]);
  const key = page in pages ? page : "";
  const active = { "": "home", day: PC.day ? "history" : "home", recipe: "home", import: "items" }[key] ?? key;
  const picker = st.locations.length > 1 ? `<select id="pc-pick" aria-label="Location">${st.locations.map((l) =>
    `<option value="${esc(l.id)}" ${l.id === PC.loc ? "selected" : ""}>${esc(boLocName(l))}</option>`).join("")}</select>` : `<span class="muted">${esc(boLocName(h.location))}</span>`;
  box.innerHTML = `<div class="crumbs"><a href="#task-management">Task Management</a> › Prep Count Sheet</div>
    <div class="page-head"><h1>Prep Count Sheet</h1>${picker}<span class="badge role-${esc(h.role)}">${esc(h.role_name)}</span></div>
    <div class="tabs" role="tablist">${tabs.map(([k, v]) => `<a role="tab" href="${pcHref(k)}" class="${k === active ? "active" : ""}">${v}</a>`).join("")}</div>
    <div id="pc-body"></div>`;
  boKeepTabInView(box);
  $("#pc-pick", box)?.addEventListener("change", (e) => { location.hash = "#prep-count/" + e.target.value; });
  await pages[key]($("#pc-body", box), id);
}

/* ---------- Today's sheet ---------- */
async function pcRefresh(body) {
  PC.home = await pcApi("home", { day: PC.day });
  pcToday(body);
}

function pcExpiring(list) {
  if (!list.length) return "";
  return `<h2>Use first or throw out</h2><div class="card pc-box"><ul class="tl-list">${list.map((x) => `<li class="pc-exp-${esc(x.state)}">
    <b>${x.state === "expired" ? "🗑 Expired" : "⏳ Expires soon"}: ${esc(x.name)}</b> <span class="small muted">${esc(x.prepped)} ${esc(x.unit)}
    · made ${esc(x.prepared_when)} · expires ${esc(x.expires_when)}</span>
    <div class="actions"><button class="btn small ghost" data-waste="${esc(x.id)}" data-name="${esc(x.name)}" data-unit="${esc(x.unit)}">Record waste</button>
    ${x.state !== "expired" ? `<button class="btn small ghost" data-used="${esc(x.id)}">Used up</button>` : ""}</div></li>`).join("")}</ul></div>`;
}

function pcLine(ln, h) {
  const counting = ln.may_count;
  const par = ln.par != null ? `<span>Par <b>${esc(pcNum(ln.par))}</b></span>` : "";
  const prev = ln.previous != null ? `<span class="muted">Yesterday ${esc(pcNum(ln.previous))}</span>` : "";
  const verb = ln.kind === "pull" ? "Pull" : "Make";
  const todo = ln.todo == null ? "—" : ln.todo_text || "0";
  const notCounted = ln.not_counted ? `<p class="small note warn">Not counted: ${esc(ln.not_counted)}</p>` : "";
  return `<div class="card pc-line pc-s-${esc(ln.state)}${ln.urgent ? " pc-urgent" : ""}" data-line="${esc(ln.id)}">
    <div class="pc-line-h"><b>${ln.urgent ? "⚡ " : ""}${esc(ln.name)}</b><span class="grow"></span>${pcChip(ln.state)}</div>
    <div class="small muted">${esc(ln.kind_name)} · ${esc(ln.unit)}${ln.station ? " · " + esc(ln.station) : ""}${ln.batch ? ` · batches of ${esc(pcNum(ln.batch))}` : ""}${ln.shelf ? ` · keeps ${esc(ln.shelf)}` : ""}
      ${h.sees_all ? ` · ${ln.assigned_name ? esc(ln.assigned_name) : "not given to anyone"}` : ""}</div>
    <div class="pc-nums">${par}${prev}</div>
    ${notCounted}
    <div class="pc-grid">
      <label>On hand (${esc(ln.unit)})<input name="on_hand" inputmode="decimal" value="${esc(pcNum(ln.on_hand))}" ${counting ? "" : "disabled"}
        aria-label="On hand ${esc(ln.name)}"></label>
      ${ln.alt_unit && counting ? `<label>or in ${esc(ln.alt_unit)}<input name="on_hand_alt" inputmode="decimal" placeholder="1 ${esc(ln.alt_unit)} = ${esc(pcNum(ln.alt_factor))}"></label>` : ""}
      <div class="pc-make"><span class="small muted">${verb}</span><b class="pc-todo">${esc(todo)}</b><span class="small">${esc(ln.unit)}</span>
        ${ln.final_qty != null ? `<div class="small muted">changed from ${esc(ln.need_text || "0")}: ${esc(ln.final_reason)}</div>` : ""}</div>
      <label>${ln.kind === "pull" ? "Pulled" : "Prepped"}<input name="prepped_qty" inputmode="decimal" value="${esc(pcNum(ln.prepped_qty))}" ${ln.may_edit ? "" : "disabled"}></label>
    </div>
    ${ln.on_hand_by ? `<div class="small muted">Counted by ${esc(ln.on_hand_by)} · ${esc(ln.on_hand_when)}</div>` : ""}
    ${ln.warn ? `<p class="small note warn">${esc(ln.warn)}</p>` : ""}
    ${ln.signed_by_name ? `<div class="small">✓ Signed off by ${esc(ln.signed_by_name)} · ${esc(ln.signed_when)}${ln.expires_when ? ` · expires ${esc(ln.expires_when)}` : ""}</div>` : ""}
    ${ln.notes.map((n) => `<p class="small">💬 ${esc(n.text)} <span class="muted">· ${esc(n.by)} · ${esc(boWhen(n.at))}</span></p>`).join("")}
    ${ln.waste.map((w) => `<p class="small">🗑 ${esc(w.qty_text)} ${esc(ln.unit)} ${esc(w.reason_name)}${w.note ? ": " + esc(w.note) : ""} <span class="muted">· ${esc(w.by)} · ${esc(w.when)}</span></p>`).join("")}
    <div class="actions">
      ${ln.may_sign ? `<button class="btn small primary" data-do="sign">Sign off</button>` : ""}
      ${ln.may_edit ? `<button class="btn small ghost" data-do="final">Change quantity</button>` : ""}
      ${ln.may_waste ? `<button class="btn small ghost" data-do="waste">Waste</button>` : ""}
      ${ln.has_recipe ? `<a class="btn small ghost" href="${pcHref("recipe", ln.item_id)}">Recipe</a>` : ""}
      ${h.sees_all || ln.mine ? `<button class="btn small ghost" data-do="note">Note</button>` : ""}
      ${h.manages && !ln.signed_by_name && h.sheet.status === "open" ? `<button class="btn small ghost" data-do="manage">Manage</button>` : ""}
      ${h.manages && ln.on_hand == null && !ln.not_counted && h.sheet.status === "open" ? `<button class="btn small ghost" data-do="notcounted">Not counted</button>` : ""}
      ${ln.may_reopen ? `<button class="btn small ghost" data-do="reopen">Reopen</button>` : ""}
    </div></div>`;
}

async function pcToday(body) {
  const h = PC.home;
  const today = h.day === h.today;
  let html = `<p class="small muted">${esc(pcDay(h.day))}${today ? ` · ${esc(h.now)}` : ""}${!today ? ` · <a href="${pcHref("home")}">Back to today</a>` : ""}</p>`;
  if (today) html += pcExpiring(h.expiring);
  if (h.skipped) {
    body.innerHTML = html + `<div class="table-wrap"><div class="empty">No prep sheet today: ${esc(h.skip_reason || "the location is closed")}.
      ${h.manages ? '<button class="btn small ghost" id="pc-unskip">Make a sheet after all</button>' : ""}</div></div>`;
    $("#pc-unskip", body)?.addEventListener("click", async () => {
      try { await pcPost("skip", { day: h.day, skip: false }); pcRefresh(body); } catch (ex) { pcFail(ex); }
    });
    pcBindExpiring(body);
    return;
  }
  if (!h.sheet) {
    body.innerHTML = html + `<div class="table-wrap"><div class="empty">${!h.has_items
      ? (h.manages ? `No prep items yet. Add them in <a href="${pcHref("items")}">Items and pars</a>, or <a href="${pcHref("import")}">upload your list</a> from CSV, Excel or PDF.`
        : "The kitchen manager has not set up the prep items yet.")
      : "No sheet for this day."}</div></div>`;
    pcBindExpiring(body);
    return;
  }
  const s = h.sheet;
  if (h.sees_all) {
    const c = s.counts;
    html += `<div class="stats">${[["done", "✓ Done"], ["pending", "Pending"], ["urgent_pending", "⚡ Urgent pending"],
      ["not_started", "○ Not started"], ["overdue", "⏰ Overdue"], ["below_par", "Below par"]].map(([k, w]) =>
      `<div class="stat static${k === "overdue" && c[k] ? " pc-bad" : ""}"><b>${c[k] || 0}</b><span>${w}</span></div>`).join("")}</div>`;
    if (c.people?.length) {
      html += `<div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Who</th><th>Done</th><th>Pending</th><th>Urgent</th><th>Overdue</th></tr></thead><tbody>
        ${c.people.map((p) => `<tr><td>${esc(p.name)}</td><td>${p.done}</td><td>${p.pending}</td><td>${p.urgent_pending}</td><td class="${p.overdue ? "bad-text" : ""}">${p.overdue}</td></tr>`).join("")}
        </tbody></table></div>`;
    }
  }
  html += `<div class="card pc-head"><b>${s.status === "signed" ? "✓ Signed off" : "Open"}</b>
    ${s.signed_by_name ? `<span class="small muted"> · by ${esc(s.signed_by_name)} · ${esc(s.signed_when)}</span>` : ""}
    <div class="actions">
      ${s.may_sign ? '<button class="btn small primary" id="pc-sign">Sign off the sheet</button>' : ""}
      ${s.may_reopen ? '<button class="btn small ghost" id="pc-reopen">Reopen the sheet</button>' : ""}
      <button class="btn small ghost" id="pc-print">Print</button>
      ${h.manages && today ? '<button class="btn small ghost" id="pc-skip-tomorrow">Closed tomorrow?</button>' : ""}
    </div>
    ${h.manages && s.status === "open" && !s.may_sign && s.blocking.length ? `<p class="small muted">To sign off, every item needs an On hand count (or "Not counted") and every task done: ${esc(s.blocking.slice(0, 6).join(", "))}${s.blocking.length > 6 ? "…" : ""}</p>` : ""}
    ${s.reopened.map((r) => `<p class="small muted">Reopened by ${esc(r.by)}: ${esc(r.reason)}</p>`).join("")}
  </div>`;
  if (!s.lines.length) {
    html += `<div class="table-wrap"><div class="empty">${h.sees_all ? "No items on this sheet." : "No prep items are given to you today."}</div></div>`;
  }
  const groups = {};
  s.lines.forEach((ln) => (groups[ln.category || "Other"] ||= []).push(ln));
  const cats = Object.fromEntries(s.categories.map((c) => [c.category, c]));
  for (const [cat, lines] of Object.entries(groups)) {
    const c = cats[cat];
    html += `<h2 class="pc-cat">${esc(cat)} <span class="small muted">${c ? `${c.done} of ${c.total} done${c.assigned_name ? " · " + esc(c.assigned_name) : ""}` : ""}</span></h2>
      ${lines.map((ln) => pcLine(ln, h)).join("")}`;
  }
  html += `<h2>Notes</h2><div class="card pc-box">${s.notes.map((n) => `<p class="small">${esc(n.text)} <span class="muted">· ${esc(n.by)} (${esc(n.role)}) · ${esc(boWhen(n.at))}</span></p>`).join("") || '<p class="small muted">No notes.</p>'}
    ${h.role !== "owner" ? '<button class="btn small ghost" id="pc-snote">Add a note</button>' : ""}</div>`;
  body.innerHTML = html;
  pcBindExpiring(body);
  body.querySelectorAll("[data-line]").forEach((card) => pcBindLine(card, s.lines.find((x) => x.id === card.dataset.line), body));
  $("#pc-print", body).addEventListener("click", () => pcDownload(`sheets/${s.id}/pdf`));
  $("#pc-sign", body)?.addEventListener("click", async () => {
    try { await pcPost(`sheets/${s.id}/sign`); toast("Sheet signed off"); pcRefresh(body); } catch (ex) { pcFail(ex); }
  });
  $("#pc-reopen", body)?.addEventListener("click", () => ckForm("Reopen the sheet", `<label class="span2">Why?
    <input name="reason" maxlength="300" required></label>`, "Reopen", async (f) => {
    await pcPost(`sheets/${s.id}/reopen`, { reason: f.reason.value.trim() });
    pcRefresh(body);
  }));
  $("#pc-snote", body)?.addEventListener("click", () => ckForm("Note on the sheet", `<label class="span2">Note
    <textarea name="text" rows="3" maxlength="1000" required></textarea></label>`, "Save", async (f) => {
    await pcPost(`sheets/${s.id}/note`, { text: f.text.value.trim() });
    pcRefresh(body);
  }));
  $("#pc-skip-tomorrow", body)?.addEventListener("click", () => {
    const [y, m, d] = h.today.split("-").map(Number);
    const t = new Date(y, m - 1, d + 1);
    const iso = `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-${String(t.getDate()).padStart(2, "0")}`;
    ckForm("A day with no prep sheet", `<label>Day<input type="date" name="day" value="${iso}" required></label>
      <label>Reason<input name="reason" maxlength="200" placeholder="Holiday, closed for renovation…"></label>`, "Save", async (f) => {
      await pcPost("skip", { day: f.day.value, reason: f.reason.value.trim() });
      toast("No sheet will be made that day");
    });
  });
}

function pcBindExpiring(body) {
  body.querySelectorAll("[data-waste]").forEach((b) => b.addEventListener("click", () =>
    pcWaste(b.dataset.waste, b.dataset.name, b.dataset.unit, body)));
  body.querySelectorAll("[data-used]").forEach((b) => b.addEventListener("click", async () => {
    try { await pcPost(`lines/${b.dataset.used}/used`); toast("Marked as used up"); pcRefresh(body); } catch (ex) { pcFail(ex); }
  }));
}

function pcWaste(id, name, unit, body) {
  const reasons = PC.home.meta.waste_reasons;
  ckForm(`Waste: ${name}`, `<label>Quantity (${esc(unit)})<input name="qty" inputmode="decimal" required></label>
    <label>Reason<select name="reason">${Object.entries(reasons).map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join("")}</select></label>
    <label class="span2">Note (needed for "Other")<input name="note" maxlength="300"></label>`, "Save", async (f) => {
    await pcPost(`lines/${id}/waste`, { qty: f.qty.value, reason: f.reason.value, note: f.note.value.trim() });
    toast("Waste recorded");
    pcRefresh(body);
  });
}

function pcBindLine(card, ln, body) {
  if (!ln) return;
  const save = async (fields, extra = {}) => {
    const vals = {};
    fields.forEach((k) => { vals[k] = $(`[name=${k}]`, card)?.value.trim() ?? null; });
    try {
      const out = await pcPut(`lines/${ln.id}`, { fields: fields.filter((k) => k !== "on_hand_alt"), ...vals, ...extra });
      Object.assign(ln, out);
      const fresh = document.createElement("div");
      fresh.innerHTML = pcLine(ln, PC.home);
      const node = fresh.firstElementChild;
      card.replaceWith(node);
      pcBindLine(node, ln, body);
      toast(ln.todo != null ? `${ln.kind === "pull" ? "Pull" : "Make"} ${ln.todo_text || "0"} ${ln.unit}` : "Saved");
    } catch (ex) { pcFail(ex); }
  };
  const onHand = $("[name=on_hand]", card), alt = $("[name=on_hand_alt]", card), prepped = $("[name=prepped_qty]", card);
  const todoBox = $(".pc-todo", card);
  // the Make or Pull number as it is typed (only where the par shows; the server decides when saved)
  if (ln.par != null && ln.final_qty == null) {
    const live = () => {
      let v = alt?.value.trim() ? Number(alt.value) * (ln.alt_factor || 1) : onHand.value.trim() === "" ? null : Number(onHand.value);
      if (v == null || Number.isNaN(v)) { todoBox.textContent = "—"; return; }
      let need = Math.max(0, ln.par - v);
      if (ln.batch && need > 0) need = Math.ceil(need / ln.batch - 1e-9) * ln.batch;
      todoBox.textContent = pcNum(need);
    };
    onHand.addEventListener("input", live);
    alt?.addEventListener("input", live);
  }
  onHand.addEventListener("change", () => { if (!alt?.value.trim()) save(["on_hand"]); });
  alt?.addEventListener("change", () => { if (alt.value.trim()) save(["on_hand", "on_hand_alt"]); });
  prepped.addEventListener("change", () => save(["prepped_qty"]));
  card.querySelectorAll("[data-do]").forEach((b) => b.addEventListener("click", () => {
    const what = b.dataset.do;
    if (what === "sign") {
      pcPost(`lines/${ln.id}/sign`).then(() => { toast("Signed off"); pcRefresh(body); }, pcFail);
    } else if (what === "final") {
      ckForm(`Quantity to ${ln.kind === "pull" ? "pull" : "make"}: ${ln.name}`, `<p class="small muted span2">The sheet says ${esc(ln.need_text || "0")} ${esc(ln.unit)}.
        Leave blank to go back to it.</p>
        <label>Quantity (${esc(ln.unit)})<input name="final_qty" inputmode="decimal" value="${esc(pcNum(ln.final_qty))}"></label>
        <label>Reason<input name="final_reason" maxlength="300" value="${esc(ln.final_reason || "")}" placeholder="Large event, catering…"></label>`, "Save", async (f) => {
        const out = await pcPut(`lines/${ln.id}`, { fields: ["final_qty"], final_qty: f.final_qty.value.trim() || null, final_reason: f.final_reason.value.trim() });
        Object.assign(ln, out);
        pcRefresh(body);
      });
    } else if (what === "waste") {
      pcWaste(ln.id, ln.name, ln.unit, body);
    } else if (what === "note") {
      ckForm(`Note: ${ln.name}`, `<label class="span2">Note<textarea name="text" rows="3" maxlength="1000" required></textarea></label>`, "Save", async (f) => {
        await pcPost(`lines/${ln.id}/note`, { text: f.text.value.trim() });
        pcRefresh(body);
      });
    } else if (what === "notcounted") {
      ckForm(`Not counted: ${ln.name}`, `<label class="span2">Why?<input name="reason" maxlength="300" required placeholder="Out of stock, not used today…"></label>`, "Save", async (f) => {
        await pcPost(`lines/${ln.id}/not-counted`, { reason: f.reason.value.trim() });
        pcRefresh(body);
      });
    } else if (what === "reopen") {
      ckForm(`Reopen: ${ln.name}`, `<label class="span2">Why?<input name="reason" maxlength="300" required></label>`, "Reopen", async (f) => {
        await pcPost(`lines/${ln.id}/reopen`, { reason: f.reason.value.trim() });
        pcRefresh(body);
      });
    } else if (what === "manage") {
      pcManage(ln, body);
    }
  }));
}

async function pcManage(ln, body) {
  const d = await pcApi("duties", { day: PC.home.day });
  ckForm(`Today only: ${ln.name}`, `<p class="small muted span2">These change today's sheet only. To change the par for every week, edit the item.</p>
    <label>Par for today (${esc(ln.unit)})<input name="par" inputmode="decimal" value="${esc(pcNum(ln.par))}" required></label>
    <label class="check"><input type="checkbox" name="urgent" ${ln.urgent ? "checked" : ""}> Urgent</label>
    <label class="span2">Given to<select name="who"><option value="">Nobody</option>${d.people.map((p) =>
      `<option value="${esc(p.id)}" ${p.id === ln.assigned_to ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></label>`, "Save", async (f) => {
    await pcPut(`lines/${ln.id}/manage`, { par: f.par.value.trim(), urgent: f.urgent.checked,
      assigned_to: f.who.value || null, set_assigned: (f.who.value || null) !== (ln.assigned_to || null) });
    pcRefresh(body);
  });
}

/* ---------- Recipe chart ---------- */
async function pcRecipe(body, id) {
  const r = await pcApi(`items/${encodeURIComponent(id)}/recipe`);
  const x = r.recipe || {};
  body.innerHTML = `<p><a href="${pcHref("home")}">‹ Today</a></p>
    <div class="card pc-recipe"><h2>${esc(r.name)}</h2>
      <p class="small muted">${x.yield ? `Makes ${esc(x.yield)} · ` : ""}${r.shelf ? `keeps ${esc(r.shelf)}` : ""}</p>
      ${(x.ingredients || []).length ? `<h3>Ingredients</h3><table class="mk-list"><tbody>${x.ingredients.map((i) =>
        `<tr><td>${esc(i.name)}</td><td class="mk-nowrap">${esc(i.qty || "")}</td></tr>`).join("")}</tbody></table>` : ""}
      ${x.method ? `<h3>Method</h3><p class="pc-pre">${esc(x.method)}</p>` : ""}
      ${x.notes ? `<h3>Notes</h3><p class="pc-pre">${esc(x.notes)}</p>` : ""}
      ${!(x.ingredients || []).length && !x.method ? '<p class="muted">No recipe yet.</p>' : ""}</div>`;
}

/* ---------- Items and pars ---------- */
async function pcItems(body) {
  const items = await pcApi("items");
  const h = PC.home;
  const days = h.meta.day_names;
  body.innerHTML = `${h.manages ? `<div class="actions"><button class="btn primary small" id="pc-add">Add an item</button>
      <a class="btn small ghost" href="${pcHref("import")}">Upload a list (CSV, Excel or PDF)</a>
      <button class="btn small ghost" id="pc-tpl">Download the list (Excel)</button><span class="grow"></span>
      ${items.length > 1 ? '<button class="btn small ghost" id="pc-order">Change the order</button>' : ""}</div>` : '<p class="small muted">Only the kitchen manager changes items and pars.</p>'}
    ${items.length ? `<div class="card bo-scroll"><table class="mk-list pc-items"><thead><tr><th>Item</th><th>Category</th><th class="in-wide">Unit</th>
      ${days.map((d) => `<th class="in-wide">${esc(d)}</th>`).join("")}<th class="in-wide">Shelf life</th><th></th></tr></thead><tbody>
      ${items.map((it) => `<tr class="${it.active ? "" : "muted"}"><td><b>${it.urgent ? "⚡ " : ""}${esc(it.name)}</b>
        <div class="small muted">${esc(it.kind_name)}${it.station ? " · " + esc(it.station) : ""}${it.active ? "" : " · inactive"}</div></td>
        <td>${esc(it.category)}</td><td class="in-wide">${esc(it.unit)}</td>
        ${(it.pars || []).map((p) => `<td class="in-wide">${esc(pcNum(p))}</td>`).join("")}
        <td class="in-wide">${esc(it.shelf || "—")}</td>
        <td class="mk-nowrap">${h.manages ? `<button class="btn small ghost" data-edit="${esc(it.id)}">Edit</button>
          <button class="btn small ghost" data-active="${esc(it.id)}">${it.active ? "Make inactive" : "Make active"}</button>` : ""}</td></tr>`).join("")}
      </tbody></table></div>` : `<div class="table-wrap"><div class="empty">No prep items yet.</div></div>`}`;
  $("#pc-add", body)?.addEventListener("click", () => pcItemForm(null, items, body));
  $("#pc-tpl", body)?.addEventListener("click", () => pcDownload("template", { format: "xlsx" }));
  body.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => pcItemForm(items.find((x) => x.id === b.dataset.edit), items, body)));
  body.querySelectorAll("[data-active]").forEach((b) => b.addEventListener("click", async () => {
    const it = items.find((x) => x.id === b.dataset.active);
    try { await pcPost(`items/${it.id}/active`, { active: !it.active }); pcItems(body); } catch (ex) { pcFail(ex); }
  }));
  $("#pc-order", body)?.addEventListener("click", () => {
    const list = items.filter((x) => x.active);
    const d = ckForm("The order on the sheet", `<p class="small muted span2">The order items are checked in their storage place. Use the arrows.</p>
      <ol class="span2 pc-order">${list.map((it) => `<li data-id="${esc(it.id)}"><span>${esc(it.name)}</span>
        <button type="button" class="btn small ghost" data-up>↑</button><button type="button" class="btn small ghost" data-down>↓</button></li>`).join("")}</ol>`,
    "Save", async (f, form) => {
      await pcPost("items/order", { ids: [...form.querySelectorAll("[data-id]")].map((li) => li.dataset.id) });
      pcItems(body);
    });
    d.querySelectorAll("[data-up],[data-down]").forEach((b) => b.addEventListener("click", () => {
      const li = b.closest("li");
      if (b.hasAttribute("data-up") && li.previousElementSibling) li.previousElementSibling.before(li);
      if (b.hasAttribute("data-down") && li.nextElementSibling) li.nextElementSibling.after(li);
    }));
  });
}

function pcItemForm(it, items, body) {
  const days = PC.home.meta.day_names;
  const cats = [...new Set(items.map((x) => x.category).filter(Boolean))];
  const r = it?.recipe || {};
  const ingr = (r.ingredients || []).map((i) => `${i.name}${i.qty ? " | " + i.qty : ""}`).join("\n");
  ckForm(it ? `Edit ${it.name}` : "Add a prep item", `
    <label>Name<input name="name" maxlength="160" required value="${esc(it?.name || "")}"></label>
    <label>Type<select name="kind">${Object.entries(PC.home.meta.kinds).map(([k, v]) => `<option value="${k}" ${it?.kind === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
    <label>Category<input name="category" maxlength="80" list="pc-cats" value="${esc(it?.category || "")}" placeholder="Sauces, Vegetables…"></label>
    <datalist id="pc-cats">${cats.map((c) => `<option value="${esc(c)}">`).join("")}</datalist>
    <label>Station or storage<input name="station" maxlength="80" value="${esc(it?.station || "")}"></label>
    <label>Unit<input name="unit" maxlength="40" required list="pc-units-f" value="${esc(it?.unit || "")}" placeholder="1/9 deep pan, portion, litres"><datalist id="pc-units-f">${(PC.home.meta.units || []).map((u) => `<option value="${esc(u)}">`).join("")}</datalist></label>
    <label>Shelf life<input name="shelf" maxlength="30" value="${esc(it?.shelf || "")}" placeholder="3 days or 48 hours (prep items)"></label>
    <label>Batch size (rounds up to it)<input name="batch" inputmode="decimal" value="${esc(pcNum(it?.batch))}"></label>
    <label class="check"><input type="checkbox" name="urgent" ${it?.urgent ? "checked" : ""}> Urgent every day</label>
    <label>Also count in (optional)<input name="alt_unit" maxlength="40" value="${esc(it?.alt_unit || "")}" placeholder="pans"></label>
    <label>One of those holds (in the unit)<input name="alt_factor" inputmode="decimal" value="${esc(pcNum(it?.alt_factor))}"></label>
    <fieldset class="span2"><legend>Par for each day</legend><div class="pc-pars">${days.map((d, i) =>
      `<label>${esc(d)}<input name="par${i}" inputmode="decimal" value="${esc(pcNum(it?.pars?.[i]))}"></label>`).join("")}</div>
      <button type="button" class="btn small ghost" id="pc-same">Same every day</button></fieldset>
    <fieldset class="span2"><legend>Recipe chart (optional)</legend>
      <label>Makes<input name="yield" maxlength="80" value="${esc(r.yield || "")}"></label>
      <label>Ingredients, one per line (name | quantity)<textarea name="ingredients" rows="4">${esc(ingr)}</textarea></label>
      <label>Method<textarea name="method" rows="4">${esc(r.method || "")}</textarea></label></fieldset>`,
  it ? "Save" : "Add", async (f) => {
    const recipe = { yield: f.yield.value.trim(), method: f.method.value.trim(),
      ingredients: f.ingredients.value.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => {
        const [name, qty] = l.split("|").map((x) => x.trim());
        return { name, qty: qty || "" };
      }) };
    const data = { name: f.name.value.trim(), kind: f.kind.value, category: f.category.value.trim(), station: f.station.value.trim(),
      unit: f.unit.value.trim(), shelf: f.shelf.value.trim(), batch: f.batch.value.trim() || null, urgent: f.urgent.checked,
      alt_unit: f.alt_unit.value.trim(), alt_factor: f.alt_factor.value.trim() || null,
      pars: days.map((_, i) => f[`par${i}`].value.trim() || null), recipe };
    if (it) await pcPut(`items/${it.id}`, data);
    else await pcPost("items", data);
    toast(it ? "Saved. Today's sheet keeps its par; the change applies from the next sheet." : "Added");
    pcItems(body);
  }, { wide: true });
  $("#pc-same")?.addEventListener("click", () => {
    const v = $("[name=par0]").value;
    days.forEach((_, i) => { $(`[name=par${i}]`).value = v; });
  });
}

/* ---------- Import from CSV, Excel or PDF ---------- */
async function pcImport(body) {
  body.innerHTML = `<p><a href="${pcHref("items")}">‹ Items and pars</a></p>
    <div class="card pc-box"><h2>Upload your prep list</h2>
      <p class="small">A CSV file, an Excel file (.xlsx) or a PDF with text in it. The first row should hold titles like
        <b>Item, Category, Type, Station, Unit, Shelf life, Batch size, Urgent, Mon … Sun</b> (or one <b>Par</b> column for every day).
        Nothing is saved until you check the rows and press Save.</p>
      <p class="small muted">A photo or a scanned PDF cannot be read: type those items in instead.</p>
      <div class="actions ex-files"><span class="small muted">Example file:</span><button class="btn small ghost" type="button" data-pcex="xlsx">Excel</button><button class="btn small ghost" type="button" data-pcex="csv">CSV</button><button class="btn small ghost" type="button" data-pcex="pdf">PDF</button></div>
      <label class="btn primary">Choose a file<input type="file" id="pc-file" accept=".csv,.xlsx,.pdf,text/csv,application/pdf,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" hidden></label>
    </div><div id="pc-prev"></div>`;
  body.querySelectorAll("[data-pcex]").forEach((b) => b.addEventListener("click", () => pcDownload("template", { format: b.dataset.pcex })));
  $("#pc-file", body).addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    if (file.size > 5_000_000) { pcFail(new Error("The file is larger than 5 MB")); return; }
    try {
      const res = await fetch(`/api/prep-count/import/preview?${boQ({ location_id: PC.loc, filename: file.name })}`, {
        method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": "application/octet-stream" }, body: file,
      }).catch(() => { throw new Error("Uploading needs the internet"); });
      const j = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(j.detail || "The file could not be read");
      PC.preview = j;
      pcPreview($("#pc-prev", body), body);
    } catch (ex) { pcFail(ex); }
    e.target.value = "";
  });
}

function pcPreview(box, body) {
  const p = PC.preview;
  const meta = PC.home.meta;
  const days = meta.day_names;
  const units = meta.units || [];
  // what still stops a row: the server's own problem (a bad batch size...) or a missing unit / shelf life
  p.rows.forEach((r) => { r.other = r.problem && !(r.missing || []).length ? r.problem : ""; r.use = !r.problem; });
  const issue = (r) => {
    if (!String(r.name || "").trim()) return "The item name is missing";
    if (r.other) return r.other;
    const need = [];
    if (!String(r.unit || "").trim()) need.push("a unit");
    if (r.kind === "prep" && !String(r.shelf || "").trim()) need.push("a shelf life");
    return need.length ? `Needs ${need.join(" and ")}` : "";
  };
  const same = (r) => r.pars.every((x) => x === r.pars[0]);
  const groups = [];
  p.rows.forEach((r, i) => {
    let g = groups.find((x) => x.name === r.category);
    if (!g) groups.push(g = { name: r.category, rows: [] });
    g.rows.push(i);
  });
  const rowHtml = (r, i) => `<tr data-i="${i}">
      <td><input type="checkbox" class="pc-use" ${r.use ? "checked" : ""} ${issue(r) ? "disabled" : ""} aria-label="Use ${esc(r.name)}"></td>
      <td><input class="pc-in" data-f="name" value="${esc(r.name)}" maxlength="160" aria-label="Item name">
        ${r.exists ? '<span class="badge">update</span>' : '<span class="badge on">new</span>'}
        <div class="small bad-text pc-why">${esc(issue(r))}</div></td>
      <td><select class="pc-in" data-f="kind" aria-label="Type">${Object.entries(meta.kinds).map(([k, v]) => `<option value="${k}" ${k === r.kind ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></td>
      <td><input class="pc-in" data-f="unit" list="pc-units" value="${esc(r.unit)}" maxlength="40" placeholder="Pick or type" aria-label="Unit"></td>
      <td><input class="pc-in" data-f="shelf" value="${esc(r.shelf)}" maxlength="30" placeholder="${r.kind === "pull" ? "Not needed" : "3 days"}" ${r.kind === "pull" ? "disabled" : ""} aria-label="Shelf life"></td>
      <td>${same(r) ? `<input class="pc-in pc-par" data-f="par" inputmode="decimal" value="${esc(r.pars[0])}" placeholder="0" aria-label="Par every day">`
        : `<span class="small">${r.pars.map((x, d) => `${esc(days[d])} ${esc(x || "0")}`).join(" · ")}</span>`}</td></tr>`;
  const bad = p.rows.filter((r) => issue(r)).length;
  box.innerHTML = `<div class="card pc-box"><h2>Check the rows</h2>
    <p class="small">Read from ${esc({ csv: "a CSV file", excel: "an Excel file", pdf: "a PDF" }[p.source] || p.source)}: ${p.rows.length} items in ${groups.length} ${groups.length === 1 ? "category" : "categories"}<span id="pc-bad">${bad ? `, <b class="bad-text">${bad} need something</b> before they can be saved` : ""}</span>.
      Items already on the list are updated. To make or pull each day = par − on hand.</p>
    ${p.warnings.map((w) => `<p class="small note warn">${esc(w)}</p>`).join("")}
    <datalist id="pc-units">${units.map((u) => `<option value="${esc(u)}">`).join("")}</datalist>
    <div class="bo-scroll"><table class="mk-list pc-imp"><thead><tr><th>Use</th><th>Item</th><th>Type</th><th>Unit</th><th>Shelf life</th><th>Par (every day)</th></tr></thead>
      ${groups.map((g, gi) => `<tbody data-g="${gi}"><tr class="pc-grp"><td><input type="checkbox" class="pc-guse" checked aria-label="Use every item in ${esc(g.name)}"></td>
        <td colspan="5"><div class="pc-grp-in"><label>Category <input class="pc-cat" value="${esc(g.name)}" maxlength="80" aria-label="Category name"></label>
          <span class="badge">${g.rows.length} ${g.rows.length === 1 ? "item" : "items"}</span><span class="grow"></span>
          <span class="small muted">Fill the empty ones:</span>
          <input class="pc-gf" data-f="unit" list="pc-units" placeholder="Unit" aria-label="Unit for empty rows in ${esc(g.name)}">
          <input class="pc-gf" data-f="shelf" placeholder="Shelf life" aria-label="Shelf life for empty prep rows in ${esc(g.name)}">
          <input class="pc-gf pc-par" data-f="par" inputmode="decimal" placeholder="Par" aria-label="Par for empty rows in ${esc(g.name)}"></div></td></tr>
        ${g.rows.map((i) => rowHtml(p.rows[i], i)).join("")}</tbody>`).join("")}</table></div>
    <label class="check"><input type="checkbox" id="pc-upd" checked> Update items that are already on the list</label>
    <div class="actions"><span class="grow"></span><button class="btn primary" id="pc-save">Save the ticked rows</button></div></div>`;
  const groupTick = (tb) => {
    const live = [...tb.querySelectorAll(".pc-use:not(:disabled)")];
    $(".pc-guse", tb).checked = live.length > 0 && live.every((c) => c.checked);
  };
  const refresh = (tr) => {
    const r = p.rows[Number(tr.dataset.i)];
    const why = issue(r);
    const use = $(".pc-use", tr);
    if (why) { use.checked = false; r.use = false; } else if (use.disabled) { use.checked = true; r.use = true; }
    use.disabled = !!why;
    $(".pc-why", tr).textContent = why;
    const sh = $('[data-f="shelf"]', tr);
    sh.disabled = r.kind === "pull";
    sh.placeholder = r.kind === "pull" ? "Not needed" : "3 days";
    const n = p.rows.filter((x) => issue(x)).length;
    $("#pc-bad", box).innerHTML = n ? `, <b class="bad-text">${n} need something</b> before they can be saved` : "";
    groupTick(tr.closest("tbody"));
  };
  box.querySelectorAll("tbody[data-g]").forEach(groupTick);
  const set = (r, f, v) => {
    if (f === "par") r.pars = r.pars.map(() => v);
    else r[f] = v;
  };
  box.addEventListener("input", (e) => {
    const t = e.target;
    if (t.classList.contains("pc-cat")) {   // rename the whole category
      const g = groups[Number(t.closest("tbody").dataset.g)];
      g.rows.forEach((i) => { p.rows[i].category = t.value.trim(); });
      return;
    }
    if (t.classList.contains("pc-in")) {
      const tr = t.closest("tr");
      set(p.rows[Number(tr.dataset.i)], t.dataset.f, t.value);
      refresh(tr);
    }
  });
  box.addEventListener("change", (e) => {
    const t = e.target;
    if (t.classList.contains("pc-in") && t.tagName === "SELECT") { refresh(t.closest("tr")); return; }
    if (t.classList.contains("pc-use")) { p.rows[Number(t.closest("tr").dataset.i)].use = t.checked; groupTick(t.closest("tbody")); return; }
    if (t.classList.contains("pc-guse")) {
      t.closest("tbody").querySelectorAll(".pc-use:not(:disabled)").forEach((c) => { c.checked = t.checked; p.rows[Number(c.closest("tr").dataset.i)].use = t.checked; });
      return;
    }
    if (t.classList.contains("pc-gf") && t.value.trim()) {   // fill the empty ones in this category
      const f = t.dataset.f, v = t.value.trim();
      t.closest("tbody").querySelectorAll("tr[data-i]").forEach((tr) => {
        const r = p.rows[Number(tr.dataset.i)];
        const empty = f === "par" ? r.pars.every((x) => x === "") : !String(r[f] || "").trim();
        if (!empty || (f === "shelf" && r.kind === "pull")) return;
        set(r, f, v);
        const inp = $(`[data-f="${f}"]`, tr);
        if (inp) inp.value = v;
        refresh(tr);
      });
      t.value = "";
    }
  });
  $("#pc-save", box).addEventListener("click", async () => {
    const rows = p.rows.filter((r) => r.use && !issue(r)).map((r) => ({
      name: r.name, category: r.category, kind: r.kind, station: r.station, unit: r.unit, shelf: r.shelf,
      batch: r.batch, urgent: r.urgent, pars: r.pars }));
    if (!rows.length) { pcFail(new Error("Tick at least one row")); return; }
    try {
      const r = await pcPost("import", { rows, update_existing: $("#pc-upd", box).checked });
      toast(`${r.added} added, ${r.updated} updated`);
      location.hash = pcHref("items");
    } catch (ex) { pcFail(ex); }
  });
}

/* ---------- Duties and counting authority ---------- */
async function pcDuties(body) {
  const d = await pcApi("duties");
  const h = PC.home;
  const avatar = (n) => `<span class="pc-av" aria-hidden="true">${esc(String(n || "?").split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase())}</span>`;
  const byPerson = d.people.map((p) => ({ ...p, cats: d.categories.filter((c) => c.people.some((x) => x.id === p.id)) }));
  const free = d.categories.filter((c) => !c.people.length);
  body.innerHTML = `<p class="small muted">Give each prep category to one person or to several (they share its items and any of them can sign them off). One person can have several categories. Tomorrow starts with the same people. A change shows on the sheet at once and the cooks are told.</p>
    ${d.categories.length ? `<div class="pc-duty-grid"><div class="card"><h2>By category</h2><table class="mk-list pc-duties"><tbody>${d.categories.map((c) => `<tr data-cat="${esc(c.category)}">
      <td><b>${esc(c.category)}</b><div class="small muted">${c.items} ${c.items === 1 ? "item" : "items"}</div></td>
      <td><div class="pc-chips">${c.people.map((x) => `<span class="pc-chip">${avatar(x.name)}${esc(x.name)}${h.manages ? `<button type="button" class="pc-x" data-drop="${esc(x.id)}" aria-label="Take ${esc(c.category)} off ${esc(x.name)}">×</button>` : ""}</span>`).join("")
        || '<span class="small bad-text">Nobody yet</span>'}
        ${h.manages && d.people.some((p) => !c.people.some((x) => x.id === p.id)) ? `<select class="pc-add" aria-label="Add a person to ${esc(c.category)}"><option value="">+ Add a person</option>${d.people.filter((p) => !c.people.some((x) => x.id === p.id)).map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("")}</select>` : ""}</div></td></tr>`).join("")}</tbody></table></div>
      <div class="card"><h2>By person</h2><table class="mk-list"><tbody>${byPerson.map((p) => `<tr><td><span class="pc-who">${avatar(p.name)}<span><b>${esc(p.name)}</b><div class="small muted">${esc(p.role)}</div></span></span></td>
        <td><div class="pc-chips">${p.cats.map((c) => `<span class="pc-chip pc-chip-cat">${esc(c.category)}${c.people.length > 1 ? ` <span class="small muted">with ${esc(c.people.filter((x) => x.id !== p.id).map((x) => x.name).join(", "))}</span>` : ""}</span>`).join("") || '<span class="small muted">No category today</span>'}</div></td></tr>`).join("")
        || '<tr><td class="muted">Nobody works here yet.</td></tr>'}</tbody></table>
        ${free.length ? `<p class="small note warn">Nobody has ${free.map((c) => `<b>${esc(c.category)}</b>`).join(", ")} yet: only managers see those items.</p>` : ""}</div></div>`
      : '<div class="table-wrap"><div class="empty">Add prep items first: their categories show here.</div></div>'}
    ${h.manages ? `<div class="actions"><button class="btn small ghost" id="pc-move">Someone away or leaving? Move their work</button></div>` : ""}
    <h2>Who may change On hand counts</h2><p class="small muted">Kitchen managers always may. Others need your OK, and each change is recorded.</p>
    <div class="card"><table class="mk-list"><tbody>${d.people.map((p) => `<tr><td>${esc(p.name)} <span class="small muted">${esc(p.role)}</span></td>
      <td>${p.role === "manager" ? '<span class="small muted">Always</span>' : h.manages
        ? `<label class="check"><input type="checkbox" data-auth="${esc(p.id)}" ${p.counts ? "checked" : ""}> May count${p.allowed_by ? ` <span class="small muted">(by ${esc(p.allowed_by)})</span>` : ""}</label>`
        : (p.counts ? "May count" : "—")}</td></tr>`).join("") || '<tr><td class="muted">Nobody works here yet.</td></tr>'}</tbody></table></div>
    ${d.authority_log.length ? `<details><summary class="small">Changes to who may count</summary><ul class="small">${d.authority_log.map((a) =>
      `<li>${esc(a.name)}: allowed by ${esc(a.by)} · ${esc(a.when)}${a.active ? "" : ` · removed by ${esc(a.removed_by)} · ${esc(a.removed_when)}`}</li>`).join("")}</ul></details>` : ""}`;
  const save = async (cat, ids, msg) => {
    try { await pcPut("duties", { category: cat, user_ids: ids }); toast(msg); pcDuties(body); } catch (ex) { pcFail(ex); }
  };
  const ppl = (tr) => d.categories.find((c) => c.category === tr.dataset.cat).people.map((x) => x.id);
  body.querySelectorAll(".pc-add").forEach((s) => s.addEventListener("change", () => {
    const tr = s.closest("tr");
    if (s.value) save(tr.dataset.cat, [...ppl(tr), s.value], `${tr.dataset.cat}: ${s.selectedOptions[0].textContent} added`);
  }));
  body.querySelectorAll("[data-drop]").forEach((b) => b.addEventListener("click", () => {
    const tr = b.closest("tr");
    save(tr.dataset.cat, ppl(tr).filter((x) => x !== b.dataset.drop), `${tr.dataset.cat}: taken off`);
  }));
  body.querySelectorAll("[data-auth]").forEach((c) => c.addEventListener("change", async () => {
    try { await pcPut("authority", { user_id: c.dataset.auth, active: c.checked }); pcDuties(body); } catch (ex) { pcFail(ex); }
  }));
  $("#pc-move", body)?.addEventListener("click", () => ckForm("Move today's work", `
    <label>From<select name="from" required>${d.people.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("")}</select></label>
    <label>To<select name="to" required>${d.people.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("")}</select></label>`,
  "Move", async (f) => {
    if (f.from.value === f.to.value) throw new Error("Choose two different people");
    const r = await pcPost("duties/move", { from_user: f.from.value, to_user: f.to.value });
    toast(`${r.moved} moved`);
    pcDuties(body);
  }));
}

/* ---------- Settings ---------- */
async function pcSettings(body) {
  const s = await pcApi("settings");
  const m = PC.home.meta;
  const ro = PC.home.manages ? "" : "disabled";
  const hours = s.hours || m.day_names.map(() => ["08:00", "22:00"]);
  body.innerHTML = `<form class="card grid pc-settings pc-box" novalidate>
    <h2 class="span2">Status updates</h2>
    <label>How often<select name="frequency" ${ro}>${Object.entries(m.frequencies).map(([k, v]) => `<option value="${k}" ${s.frequency === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
    <label>What they hold<select name="content" ${ro}>${Object.entries(m.contents).map(([k, v]) => `<option value="${k}" ${s.content === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
    <fieldset class="span2"><legend>Send by</legend>${Object.entries(m.channels).map(([k, v]) =>
      `<label class="check"><input type="checkbox" name="channels" value="${k}" ${s.channels.includes(k) ? "checked" : ""} ${ro}> ${esc(v)}</label>`).join("")}</fieldset>
    <fieldset class="span2"><legend>Send to (none ticked = every kitchen manager)</legend>${s.managers.map((u) =>
      `<label class="check"><input type="checkbox" name="recipients" value="${esc(u.id)}" ${s.recipients.includes(u.id) ? "checked" : ""} ${ro}> ${esc(u.name)}</label>`).join("") || '<p class="small muted">No managers yet.</p>'}</fieldset>
    <fieldset class="span2"><legend>Prep hours (updates are sent only between these times)</legend><div class="pc-hours">${m.day_names.map((d, i) =>
      `<div><b>${esc(d)}</b> <label class="check"><input type="checkbox" name="open${i}" ${hours[i] ? "checked" : ""} ${ro}> open</label>
        <input type="time" name="from${i}" value="${esc(hours[i]?.[0] || "08:00")}" ${ro} aria-label="${esc(d)} from">
        <input type="time" name="to${i}" value="${esc(hours[i]?.[1] || "22:00")}" ${ro} aria-label="${esc(d)} to"></div>`).join("")}</div></fieldset>
    <h2 class="span2">Alerts</h2>
    <label class="check span2"><input type="checkbox" name="event_alerts" ${s.event_alerts ? "checked" : ""} ${ro}> Tell me when urgent items are not started, tasks are overdue or the sheet is not signed off at closing</label>
    <label>Overdue after (minutes from the start)<input type="number" name="event_minutes" min="5" max="1440" value="${s.event_minutes}" ${ro}></label>
    <label class="check"><input type="checkbox" name="expiry_alerts" ${s.expiry_alerts ? "checked" : ""} ${ro}> Expiry alerts</label>
    <label class="check"><input type="checkbox" name="escalate" ${s.escalate ? "checked" : ""} ${ro}> Escalate if still not done</label>
    <label>Escalate after (minutes)<input type="number" name="escalate_minutes" min="5" max="1440" value="${s.escalate_minutes}" ${ro}></label>
    <label>Escalate to<select name="escalate_to" ${ro}><option value="owners">The owners</option>${s.managers.map((u) =>
      `<option value="${esc(u.id)}" ${s.escalate_to === u.id ? "selected" : ""}>${esc(u.name)}</option>`).join("")}</select></label>
    <label>Warn when On hand is more than … times the par<input type="number" step="0.1" min="1.1" max="20" name="warn_multiple" value="${s.warn_multiple}" ${ro}></label>
    <p class="error span2" hidden></p>
    ${PC.home.manages ? `<div class="actions span2"><span class="small muted">${s.updated_by_name ? "Last changed by " + esc(s.updated_by_name) : ""}</span><span class="grow"></span>
      <button class="btn primary" type="submit">Save</button></div>` : ""}</form>
    ${s.skip_days.length ? `<h2>Days with no sheet</h2><div class="card"><ul class="small">${s.skip_days.map((x) =>
      `<li>${esc(pcDay(x.day))}: ${esc(x.reason || "closed")} <span class="muted">· ${esc(x.by || "")}</span></li>`).join("")}</ul></div>` : ""}
    <h2>Updates sent</h2><div id="pc-log" class="small muted">…</div>`;
  const form = $("form", body);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = form.elements, err = $(".error", form);
    err.hidden = true;
    try {
      await pcPut("settings", { frequency: f.frequency.value, content: f.content.value, channels: ckChecked(form, "channels"),
        recipients: ckChecked(form, "recipients"),
        hours: m.day_names.map((_, i) => (f[`open${i}`].checked ? [f[`from${i}`].value, f[`to${i}`].value] : null)),
        event_alerts: f.event_alerts.checked, event_minutes: Number(f.event_minutes.value), expiry_alerts: f.expiry_alerts.checked,
        escalate: f.escalate.checked, escalate_minutes: Number(f.escalate_minutes.value), escalate_to: f.escalate_to.value,
        warn_multiple: Number(f.warn_multiple.value) });
      toast("Saved. The change takes effect at once.");
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
  pcApi("status-log").then((rows) => {
    $("#pc-log", body).innerHTML = rows.length ? `<ul>${rows.map((r) => `<li>${esc(r.when)} · ${esc(r.channels.join(", "))} · ${r.counts.done || 0} done, ${r.counts.pending || 0} pending</li>`).join("")}</ul>` : "None yet.";
  }).catch(() => {});
}

/* ---------- History ---------- */
async function pcHistory(body) {
  const f = PC.hist;
  const d = await pcApi("history", { start: f.start, end: f.end });
  body.innerHTML = `<form class="actions pc-filter"><label>From<input type="date" name="start" value="${esc(d.start)}"></label>
      <label>To<input type="date" name="end" value="${esc(d.end)}"></label><button class="btn small">Show</button><span class="grow"></span>
      <button class="btn small ghost" type="button" id="pc-csv">Export (CSV)</button></form>
    <p class="small muted">Sheets are kept for ${PC.home.meta.keep_days} days.</p>
    ${d.sheets.length ? `<div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Day</th><th>Status</th><th>Done</th><th>Waste entries</th></tr></thead><tbody>
      ${d.sheets.map((s) => `<tr><td><a href="${pcHref("day", s.day)}"><b>${esc(s.day_name)}</b></a></td>
        <td>${s.status === "signed" ? `✓ ${esc(s.signed_by_name)} <span class="small muted">${esc(s.signed_when)}</span>` : "Not signed off"}${s.reopened ? ` <span class="small muted">· reopened ${s.reopened}×</span>` : ""}</td>
        <td>${s.done} of ${s.tasks}</td><td>${s.waste}</td></tr>`).join("")}</tbody></table></div>`
      : '<div class="table-wrap"><div class="empty">No sheets in these days.</div></div>'}`;
  $("form", body).addEventListener("submit", (e) => {
    e.preventDefault();
    PC.hist = { start: e.target.start.value, end: e.target.end.value };
    pcHistory(body).catch(pcFail);
  });
  $("#pc-csv", body).addEventListener("click", () => pcDownload("export", { what: "sheets", start: d.start, end: d.end }));
}

/* ---------- Reports ---------- */
async function pcReports(body) {
  const f = PC.hist;
  const r = await pcApi("reports", { start: f.start, end: f.end });
  const grp = (title, list) => `<div class="card"><h3>${esc(title)}</h3>${list.length ? `<table class="mk-list"><tbody>${list.map((x) =>
    `<tr><td>${esc(x.name)}</td><td>${esc(pcNum(x.qty))}</td></tr>`).join("")}</tbody></table>` : '<p class="small muted">No waste.</p>'}</div>`;
  const c = r.completion;
  body.innerHTML = `<form class="actions pc-filter"><label>From<input type="date" name="start" value="${esc(r.start)}"></label>
      <label>To<input type="date" name="end" value="${esc(r.end)}"></label><button class="btn small">Show</button><span class="grow"></span>
      <button class="btn small ghost" type="button" id="pc-wcsv">Export waste (CSV)</button></form>
    <div class="stats"><div class="stat static"><b>${c.sheets}</b><span>Sheets</span></div><div class="stat static"><b>${c.signed}</b><span>Signed off</span></div>
      <div class="stat static"><b>${c.pct == null ? "—" : c.pct + "%"}</b><span>Signed off on time</span></div></div>
    <h2>Prep by day</h2><div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Day</th><th>Planned</th><th>Prepped</th><th>Waste</th><th class="in-wide">Not done</th></tr></thead><tbody>
      ${r.daily.map((x) => `<tr><td>${esc(x.day_name)}</td><td>${esc(pcNum(x.planned))}</td><td>${esc(pcNum(x.prepped))}</td><td>${esc(pcNum(x.waste))}</td>
        <td class="in-wide small">${esc(x.not_done.join(", ") || "—")}</td></tr>`).join("") || '<tr><td colspan="5" class="muted">No sheets.</td></tr>'}</tbody></table></div>
    <h2>Pars to review</h2><p class="small muted">Items often at or above par before prep (the par may be too high), or often at zero (too low).</p>
    ${r.par_review.length ? `<div class="card"><table class="mk-list"><thead><tr><th>Item</th><th>Days counted</th><th>At or above par</th><th>At zero</th></tr></thead><tbody>
      ${r.par_review.map((p) => `<tr><td>${esc(p.name)} <span class="small muted">${esc(p.unit)}</span></td><td>${p.days}</td><td>${p.over}</td><td>${p.out}</td></tr>`).join("")}</tbody></table></div>`
      : '<div class="table-wrap"><div class="empty">Nothing to review.</div></div>'}
    <h2>Waste</h2><div class="pc-cols">${grp("By item", r.waste.by_item)}${grp("By reason", r.waste.by_reason)}${grp("By cook", r.waste.by_cook)}</div>`;
  $("form", body).addEventListener("submit", (e) => {
    e.preventDefault();
    PC.hist = { start: e.target.start.value, end: e.target.end.value };
    pcReports(body).catch(pcFail);
  });
  $("#pc-wcsv", body).addEventListener("click", () => pcDownload("export", { what: "waste", start: r.start, end: r.end }));
}

/* ---------- Alerts ---------- */
async function pcAlerts(body) {
  const rows = await pcApi("alerts");
  body.innerHTML = `${rows.some((n) => !n.read) ? '<div class="actions"><span class="grow"></span><button class="btn small ghost" id="pc-readall">Mark all read</button></div>' : ""}
    ${rows.length ? `<div class="card"><ul class="sl-alerts">${rows.map((n) => `<li class="${n.read ? "" : "unread"}">
      <span class="sl-alert-ic">${PC_ICON[n.kind] || "🔔"}</span>
      <div><a href="${n.link ? "#" + esc(n.link) : "#"}" data-read="${n.id}">${esc(n.message)}</a>
        <div class="small muted">${esc(boWhen(n.created_at))}${n.email === "sent" ? " · emailed" : ""}${n.text === "sent" ? " · texted" : ""}</div></div></li>`).join("")}</ul></div>`
    : `<div class="table-wrap"><div class="empty">No alerts.</div></div>`}`;
  $("#pc-readall", body)?.addEventListener("click", async () => {
    try { await pcPost("alerts/read", {}); route(); } catch (ex) { pcFail(ex); }
  });
  body.querySelectorAll("[data-read]").forEach((a) => a.addEventListener("click", () => {
    pcPost("alerts/read", { ids: [Number(a.dataset.read)] }).catch(() => {});
  }));
}
