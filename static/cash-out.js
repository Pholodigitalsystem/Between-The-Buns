/* Cash Out (Phase 1 Task Management, module 5). Uses the helpers in app.js. */
"use strict";

const CO = { cfg: null, loc: null, tab: "cash_out", from: null, to: null, removed: false };
const CO_TABS = { cash_out: "Cash outs", purchase: "Local purchases", wastage: "Wastage",
  staff_meal: "Staff meals" };
const CO_NEW = { cash_out: "+ New cash out", purchase: "+ Add purchase", wastage: "+ Add wastage",
  staff_meal: "+ Add staff meal" };
const cents = (v) => Math.round((parseFloat(v) || 0) * 100);
const fromCents = (c) => c / 100;

views["cash-out"] = viewCashOut;
viewCashOut.module = true;

/** Location choices; grouped by brand when an admin sees more than one brand. */
function locOptions(locs) {
  const opt = (l) => `<option value="${esc(l.id)}" ${l.id === CO.loc ? "selected" : ""}>${esc(l.name)}</option>`;
  const brands = [...new Set(locs.map((l) => l.brand_name || ""))];
  if (brands.length < 2) return locs.map(opt).join("");
  return brands.map((b) => `<optgroup label="${esc(b || "Other")}">${
    locs.filter((l) => (l.brand_name || "") === b).map(opt).join("")}</optgroup>`).join("");
}

async function viewCashOut(box, tab) {
  CO.cfg = await api("/api/cash-out/locations");
  const cfg = CO.cfg;
  if (tab && CO_TABS[tab]) CO.tab = tab;
  if (!cfg.locations.length) {
    box.innerHTML = `<div class="crumbs"><a href="#task-management">Task Management</a> › Cash Out</div>
      <div class="table-wrap"><div class="empty">Cash Out is not turned on at any of your locations.
      ${state.me.is_admin ? "Turn it on in Task Management." : "Ask an admin to turn it on."}</div></div>`;
    return;
  }
  if (!cfg.locations.some((l) => l.id === CO.loc)) CO.loc = cfg.locations[0].id;
  CO.from = CO.from || daysAgo(31);
  CO.to = CO.to || today();
  const loc = cfg.locations.find((l) => l.id === CO.loc);
  if (!cfg.is_manager) CO.removed = false;
  const rows = await api(`/api/cash-out/${CO.tab}?location_id=${CO.loc}&date_from=${CO.from}&date_to=${CO.to}` +
    (CO.removed ? "&removed=true" : ""));

  box.innerHTML = `
    <div class="crumbs"><a href="#task-management">Task Management</a> › Cash Out</div>
    <div class="page-head"><h1>Cash Out</h1>
      ${cfg.locations.length > 1 ? `<select id="co-loc" aria-label="Location">${locOptions(cfg.locations)}</select>`
        : `<span class="muted">${esc(loc.name)}</span>`}
      <span class="grow"></span>
      <button id="co-new" class="btn primary" type="button">${CO_NEW[CO.tab]}</button></div>
    <div class="tabs" role="tablist">${Object.entries(CO_TABS).map(([k, v]) =>
      `<a role="tab" href="#cash-out/${k}" class="${k === CO.tab ? "active" : ""}">${esc(v)}</a>`).join("")}</div>
    <div class="toolbar">
      <label class="inline">From <input id="co-from" type="date" value="${CO.from}" max="${today()}"></label>
      <label class="inline">To <input id="co-to" type="date" value="${CO.to}"></label>
      ${cfg.is_manager ? `<label class="check"><input id="co-removed" type="checkbox" ${CO.removed ? "checked" : ""}>
        Show removed</label>` : ""}
    </div>
    <p class="muted small keep-note">Everything in Cash Out is kept for at least ${cfg.keep_years} years, with its
      bill photos. Removing an entry only hides it; a manager can put it back.</p>
    <div class="stats">${coSummary(rows)}</div>
    <div class="table-wrap">${rows.length ? coTable(rows) : `<div class="empty">${CO.removed
      ? "Nothing was removed between these dates." : "Nothing between these dates yet."}</div>`}</div>`;

  $("#co-loc", box)?.addEventListener("change", (e) => { CO.loc = e.target.value; viewCashOut(box); });
  $("#co-from", box).addEventListener("change", (e) => { CO.from = e.target.value || daysAgo(31); viewCashOut(box); });
  $("#co-to", box).addEventListener("change", (e) => { CO.to = e.target.value || today(); viewCashOut(box); });
  $("#co-removed", box)?.addEventListener("change", (e) => { CO.removed = e.target.checked; viewCashOut(box); });
  const reload = () => viewCashOut(box);
  box.querySelectorAll("[data-restore]").forEach((b) => b.addEventListener("click", async () => {
    try {
      await api(`/api/cash-out/${CO.tab}/${b.dataset.restore}/restore`, { method: "POST" });
      toast("Put back");
      reload();
    } catch (ex) { toast(ex.message, true); }
  }));
  $("#co-new", box).addEventListener("click", () =>
    CO.tab === "cash_out" ? openCashOut(null, reload) : openEntry(CO.tab, null, reload));
  box.querySelectorAll("tbody tr[data-id]").forEach((tr) => tr.addEventListener("click", (e) => {
    if (e.target.closest("[data-photo]")) return;
    const rec = rows.find((r) => r.id === tr.dataset.id);
    CO.tab === "cash_out" ? openCashOut(rec, reload) : openEntry(CO.tab, rec, reload);
  }));
  box.querySelectorAll("[data-photo]").forEach((b) => b.addEventListener("click", () => showPhoto(b.dataset.photo)));
}

function late(r) {
  return r.status === "submitted" && r.submitted_at &&
    Date.now() - new Date(r.submitted_at + "Z").getTime() > 24 * 3600 * 1000;
}

function coSummary(rows) {
  const chip = (n, label, cls = "") => `<div class="stat static ${cls}"><b>${n}</b><span>${esc(label)}</span></div>`;
  const sum = (list, k) => fromCents(list.reduce((a, r) => a + cents(r[k]), 0));
  if (CO.removed) return chip(rows.length, "Removed (kept, not counted in totals)");
  if (CO.tab === "cash_out") {
    const waiting = rows.filter((r) => r.status === "submitted");
    return chip(rows.length, "Cash outs") +
      chip(waiting.length, "Waiting for a manager", waiting.some(late) ? "warn" : "") +
      chip(rows.filter((r) => r.colour === "red").length, `Over/short more than ${money(CO.cfg.variance_alert)}`,
        rows.some((r) => r.colour === "red") ? "bad" : "") +
      chip(rows.filter((r) => r.handover_status === "disagreed").length, "Handover questioned") +
      chip(money(sum(rows, "over_short"), true), "Total over/short");
  }
  if (CO.tab === "purchase") {
    return chip(money(sum(rows.filter((r) => r.payment === "cash"), "amount")), "Paid from the till") +
      chip(money(sum(rows.filter((r) => r.payment !== "cash"), "amount")), "Paid by business card") +
      chip(rows.filter((r) => r.no_receipt).length, "No bill", rows.some((r) => r.no_receipt) ? "warn" : "");
  }
  if (CO.tab === "wastage") return chip(rows.length, "Entries") + chip(money(sum(rows, "cost")), "Cost of wastage");
  return chip(rows.length, "Staff meals") + chip(money(sum(rows, "cost")), "Cost");
}

function coTable(rows) {
  const cfg = CO.cfg;
  const by = (r) => `<div class="sub">${esc(r.created_by_name)}</div>`;
  const cols = {
    cash_out: ["Date", "Till", "Counted cash", "Over / short", "Status", "Handover"],
    purchase: ["Date", "Vendor", "Till", "Amount", "Paid with", "Bill"],
    wastage: ["Date", "Item", "Quantity", "Reason", "Cost"],
    staff_meal: ["Date", "Employee", "Items", "Cost"],
  }[CO.tab];
  const cell = (label, html) => `<td data-label="${esc(label)}">${html}</td>`;
  const row = (r) => {
    let c;
    if (CO.tab === "cash_out") {
      c = [niceDate(r.date) + `<div class="sub">${esc(cfg.types[r.type])}</div>`,
        esc(r.till) + by(r), money(r.counted_cash),
        `<span class="badge cash-${esc(r.colour)}">${money(r.over_short, true)}</span>`,
        `<span class="badge st-${esc(r.status)}">${esc(cfg.statuses[r.status])}</span>` +
          (late(r) ? '<div class="sub warn-text">Waiting over 24 h</div>' : ""),
        r.handover_status === "accepted" ? `<span class="badge on">Accepted</span><div class="sub">${esc(r.handover_by)}</div>`
          : r.handover_status === "disagreed" ? `<span class="badge cash-red">Questioned</span><div class="sub">${esc(r.handover_by)}</div>`
          : r.status === "draft" || r.status === "sent_back" ? '<span class="muted">—</span>' : '<span class="muted">Waiting</span>'];
    } else if (CO.tab === "purchase") {
      c = [niceDate(r.date), `<b>${esc(r.vendor)}</b>${r.description ? `<div class="sub">${esc(r.description)}</div>` : ""}${by(r)}`,
        esc(r.till) || '<span class="muted">—</span>', money(r.amount), esc(cfg.payments[r.payment]),
        r.has_photo ? `<button class="btn small ghost" data-photo="${esc(r.photo_id)}" type="button">View bill</button>`
          : `<span class="badge cash-yellow">No bill</span><div class="sub">${esc(r.no_receipt_reason)}</div>`];
    } else if (CO.tab === "wastage") {
      c = [niceDate(r.date), `<b>${esc(r.item)}</b>${r.note ? `<div class="sub">${esc(r.note)}</div>` : ""}${by(r)}`,
        `${esc(r.qty)} ${esc(r.unit)}`, esc(cfg.waste_reasons[r.reason]), money(r.cost)];
    } else {
      c = [niceDate(r.date), `<b>${esc(r.employee)}</b>${by(r)}`, esc(r.items), money(r.cost)];
    }
    if (CO.removed) {
      c.push(`${esc(r.removed_by_name)}<div class="sub">${esc(when(r.removed_at))}</div>
        <div class="sub">${esc(r.removed_reason)}</div>
        <button class="btn small ghost" data-restore="${esc(r.id)}" type="button">Put back</button>`);
      return `<tr>${c.map((h, i) => cell(cols[i] || "Removed", h)).join("")}</tr>`;
    }
    return `<tr data-id="${esc(r.id)}" class="click">${c.map((h, i) => cell(cols[i], h)).join("")}</tr>`;
  };
  if (CO.removed) cols.push("Removed");
  return `<table class="cards"><thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
    <tbody>${rows.map(row).join("")}</tbody></table>`;
}

async function showPhoto(id) {
  try {
    const res = await api(`/api/photos/${id}`);
    const url = URL.createObjectURL(await res.blob());
    const d = modal("Bill photo", `<img class="photo" src="${url}" alt="Bill photo">`, { wide: true });
    d.addEventListener("close", () => URL.revokeObjectURL(url));
  } catch (ex) { toast(ex.message, true); }
}

/* ---------- One cash out ---------- */
function openCashOut(rec, done) {
  const cfg = CO.cfg, me = cfg.user_id;
  const r = rec || { date: today(), type: "end_of_day", till: "", opening_float: "", cash_sales: "",
    counts: {}, drivers: [], other_counts: [], status: "draft" };
  const editable = !rec || (["draft", "sent_back"].includes(r.status) && (r.created_by === me || cfg.is_manager));
  const canReview = rec && r.status === "submitted" && cfg.is_manager;
  const canHandover = rec && ["submitted", "approved"].includes(r.status) && r.created_by !== me &&
    !["accepted", "disagreed"].includes(r.handover_status);
  const canDelete = rec && cfg.is_manager && (r.status !== "approved" || state.me.is_admin);
  const v = (x) => x == null ? "" : esc(x);
  const den = cfg.denominations;

  const status = rec ? `<div class="status-box">
      <span class="badge st-${esc(r.status)}">${esc(cfg.statuses[r.status])}</span>
      <span class="small">Counted by <b>${esc(r.created_by_name)}</b></span>
      ${r.submitted_at ? `<span class="small muted">· submitted ${esc(when(r.submitted_at))}</span>` : ""}
      ${r.reviewed_by ? `<div class="small">${r.status === "approved" ? "Approved" : "Sent back"} by <b>${esc(r.reviewed_by)}</b>
        ${r.review_note ? `: “${esc(r.review_note)}”` : ""}</div>` : ""}
      ${r.handover_status === "accepted" ? `<div class="small">Handover accepted by <b>${esc(r.handover_by)}</b></div>` : ""}
      ${r.handover_status === "disagreed" ? `<div class="small bad-text">Handover questioned by <b>${esc(r.handover_by)}</b>: “${esc(r.handover_comment)}”</div>` : ""}
    </div>` : "";

  const d = modal(rec ? `Cash out · ${r.till}` : "New cash out", `
    ${status}
    <form class="cashout" novalidate>
      <section><h3>1. The basics</h3><div class="grid four">
        <label>Date<input name="date" type="date" required value="${v(r.date)}" max="${today()}"></label>
        <label>Type<select name="type">${Object.entries(cfg.types).map(([k, t]) =>
          `<option value="${k}" ${r.type === k ? "selected" : ""}>${esc(t)}</option>`).join("")}</select></label>
        <label>Till<input name="till" required maxlength="40" placeholder="e.g. Till 1" value="${v(r.till)}"></label>
        <label>Float ($)<input name="opening_float" inputmode="decimal" required placeholder="0.00" value="${v(r.opening_float)}"></label>
      </div></section>

      <section><h3>2. Count the till</h3>
        <p class="muted small">Type how many of each bill and coin. The totals add up by themselves.</p>
        <div class="denoms">${den.map((x) => `<label class="denom"><span>${x.value >= 1 ? "$" + x.value : Math.round(x.value * 100) + "¢"}</span>
          <input name="c_${x.key}" inputmode="numeric" pattern="[0-9]*" placeholder="0" value="${v(r.counts?.[x.key] || "")}">
          <em data-line="${x.key}">$0.00</em></label>`).join("")}</div>
        <div class="total-line">Counted cash <b data-out="counted">$0.00</b></div>
      </section>

      <section><h3>3. Sales and payouts</h3><div class="grid">
        <label>Cash sales from the POS report ($)<input name="cash_sales" inputmode="decimal" required placeholder="0.00" value="${v(r.cash_sales)}"></label>
        <div class="readout">Cash purchases from the till <b data-out="purchases">$0.00</b>
          <span class="muted small">From Local purchases, same date and till</span></div></div>
        <h4>Drivers (fees and tips paid in cash)</h4>
        <div class="rows" data-rows="drivers"></div>
        <button class="btn small ghost" type="button" data-add="drivers">+ Add driver</button>
      </section>

      <section class="result"><h3>4. Result</h3>
        <div class="results">
          <div>Expected in the till<b data-out="expected">$0.00</b></div>
          <div>Counted<b data-out="counted2">$0.00</b></div>
          <div class="big" data-out-box>Over / short<b data-out="over">$0.00</b></div>
          <div>Cash to the safe<b data-out="safe">$0.00</b></div>
        </div>
        <label>Why is it over or short? <span class="opt need-comment">(needed when it is more than ${money(cfg.variance_alert)})</span>
          <textarea name="over_short_comment" rows="2" maxlength="2000">${v(r.over_short_comment)}</textarea></label>
      </section>

      <section><h3>5. Safe and checks</h3><div class="grid">
        <label class="check"><input type="checkbox" name="safe_deposit_confirmed" ${r.safe_deposit_confirmed ? "checked" : ""}> Cash put in the safe</label>
        <label>Safe deposit amount ($) <span class="opt">(optional)</span><input name="safe_deposit_amount" inputmode="decimal" value="${v(r.safe_deposit_amount)}"></label>
        <label class="span2">Second person who checked <span class="opt">(optional)</span><input name="second_person" maxlength="100" value="${v(r.second_person)}"></label>
        <label class="check span2"><input type="checkbox" name="open_ticket" ${r.open_ticket ? "checked" : ""}> There is an open ticket (unpaid order)</label>
        <label class="span2 ticket">Open ticket details<input name="open_ticket_details" maxlength="2000" value="${v(r.open_ticket_details)}"></label>
        </div>
        <h4>Other items to count <span class="opt">(gift cards, coupons…)</span></h4>
        <div class="rows" data-rows="other_counts"></div>
        <button class="btn small ghost" type="button" data-add="other_counts">+ Add item</button>
      </section>

      <section><h3>6. Notes</h3><div class="grid">
        <label>Comments <span class="opt">(optional)</span><textarea name="comments" rows="2" maxlength="2000">${v(r.comments)}</textarea></label>
        <label>Note for the next shift <span class="opt">(optional)</span><textarea name="handover_note" rows="2" maxlength="2000">${v(r.handover_note)}</textarea></label>
      </div></section>

      <p class="error" hidden></p>
      <div class="actions sticky">
        ${canDelete ? '<button class="btn danger-ghost" type="button" data-act="delete">Remove</button>' : ""}
        <span class="grow"></span>
        <button class="btn ghost" type="button" data-act="close">Close</button>
        ${editable ? `<button class="btn ghost" type="submit" data-act="save">Save draft</button>
          <button class="btn primary" type="submit" data-act="submit">Submit</button>` : ""}
        ${canHandover ? `<button class="btn ghost" type="button" data-act="disagree">Question it</button>
          <button class="btn primary" type="button" data-act="accept">Accept handover</button>` : ""}
        ${canReview ? `<button class="btn ghost" type="button" data-act="send_back">Send back</button>
          <button class="btn primary" type="button" data-act="approve">Approve</button>` : ""}
      </div>
    </form>`, { wide: true });

  const f = d.querySelector("form"), err = f.querySelector(".error");
  const showErr = (m) => { err.textContent = m; err.hidden = !m; if (m) err.scrollIntoView({ block: "nearest" }); };

  // driver and other-count rows
  const rowSpecs = {
    drivers: [["name", "Driver", "text"], ["fees", "Fees ($)", "money"], ["tips", "Tips ($)", "money"]],
    other_counts: [["item", "Item", "text"], ["expected", "Expected", "money"], ["counted", "Counted", "money"]],
  };
  const addRow = (key, data = {}) => {
    const wrap = f.querySelector(`[data-rows=${key}]`);
    const div = document.createElement("div");
    div.className = "row3";
    div.innerHTML = rowSpecs[key].map(([k, label, t]) => `<label>${label}<input data-k="${k}"
      ${t === "money" ? 'inputmode="decimal" placeholder="0.00"' : 'maxlength="100"'} value="${v(data[k])}"></label>`).join("") +
      (editable ? `<button class="btn small ghost rm" type="button">Remove</button>` : "");
    div.querySelector(".rm")?.addEventListener("click", () => { div.remove(); calc(); });
    div.addEventListener("input", calc);
    wrap.append(div);
  };
  for (const key of Object.keys(rowSpecs)) (r[key] || []).forEach((x) => addRow(key, x));
  f.querySelectorAll("[data-add]").forEach((b) => b.addEventListener("click", () => addRow(b.dataset.add)));
  const readRows = (key) => [...f.querySelectorAll(`[data-rows=${key}] .row3`)].map((div) =>
    Object.fromEntries([...div.querySelectorAll("[data-k]")].map((i) =>
      [i.dataset.k, rowSpecs[key].find((s) => s[0] === i.dataset.k)[2] === "money" ? (parseFloat(i.value) || 0) : i.value.trim()])));

  // cash purchases for the date (live while editing; saved value once submitted)
  let purchases = [];
  const loadPurchases = async () => {
    if (!editable || !f.date.value) return;
    try {
      purchases = await api(`/api/cash-out/purchase?location_id=${CO.loc}&date_from=${f.date.value}&date_to=${f.date.value}`);
    } catch (_) { purchases = []; }
    calc();
  };
  const purchaseCents = () => editable ? purchases.filter((p) => p.payment === "cash" &&
    (!p.till || p.till.toLowerCase() === f.till.value.trim().toLowerCase())).reduce((a, p) => a + cents(p.amount), 0)
    : cents(r.cash_purchases);

  function calc() {
    let counted = 0;
    for (const x of den) {
      const n = parseInt(f[`c_${x.key}`].value, 10) || 0;
      const line = n * Math.round(x.value * 100);
      counted += line;
      f.querySelector(`[data-line=${x.key}]`).textContent = money(fromCents(line));
    }
    const drivers = readRows("drivers");
    const pay = drivers.reduce((a, x) => a + cents(x.fees) + cents(x.tips), 0);
    const toSafe = cents(f.cash_sales.value) - pay - purchaseCents();
    const expected = cents(f.opening_float.value) + toSafe;
    const over = counted - expected;
    const colour = Math.abs(over) < 1 ? "green" : Math.abs(over) <= cents(cfg.variance_alert) ? "yellow" : "red";
    const set = (k, c, sign) => { f.querySelector(`[data-out=${k}]`).textContent = money(fromCents(c), sign); };
    set("counted", counted); set("counted2", counted); set("expected", expected);
    set("over", over, true); set("safe", toSafe); set("purchases", purchaseCents());
    f.querySelector("[data-out-box]").className = `big cash-${colour}`;
    f.querySelector(".need-comment").classList.toggle("bad-text", colour === "red");
    f.querySelector(".ticket").hidden = !f.open_ticket.checked;
  }
  f.addEventListener("input", calc);
  f.date.addEventListener("change", loadPurchases);
  calc();
  loadPurchases();
  if (!editable) f.querySelectorAll("input, select, textarea").forEach((i) => { i.disabled = true; });
  if (!editable) f.querySelectorAll("[data-add]").forEach((b) => { b.hidden = true; });

  const body = () => ({
    location_id: rec ? rec.location_id : CO.loc, date: f.date.value, type: f.type.value,
    till: f.till.value, opening_float: f.opening_float.value === "" ? null : parseFloat(f.opening_float.value),
    cash_sales: f.cash_sales.value === "" ? null : parseFloat(f.cash_sales.value),
    counts: Object.fromEntries(den.map((x) => [x.key, parseInt(f[`c_${x.key}`].value, 10) || 0])),
    drivers: readRows("drivers"), other_counts: readRows("other_counts"),
    over_short_comment: f.over_short_comment.value, safe_deposit_confirmed: f.safe_deposit_confirmed.checked,
    safe_deposit_amount: f.safe_deposit_amount.value === "" ? null : parseFloat(f.safe_deposit_amount.value),
    second_person: f.second_person.value, open_ticket: f.open_ticket.checked,
    open_ticket_details: f.open_ticket_details.value, comments: f.comments.value, handover_note: f.handover_note.value,
  });

  d.addEventListener("close", done); // the list behind is refreshed whenever this closes
  const finish = (msg) => { d.close(); toast(msg); };
  const act = async (fn, msg) => {
    showErr("");
    f.querySelectorAll(".actions button").forEach((b) => { b.disabled = true; });
    try { await fn(); finish(msg); } catch (ex) { showErr(ex.message); }
    finally { f.querySelectorAll(".actions button").forEach((b) => { b.disabled = false; }); }
  };

  f.addEventListener("submit", (e) => {
    e.preventDefault();
    const submit = e.submitter?.dataset.act === "submit";
    if (submit && !confirm("Submit this cash out? It is locked after you submit it.")) return;
    act(async () => {
      const saved = rec ? await api(`/api/cash-out/cash_out/${rec.id}`, { method: "PUT", body: body() })
        : await api("/api/cash-out/cash_out", { method: "POST", body: body() });
      rec = saved;
      if (submit) await api(`/api/cash-out/cash_out/${saved.id}/submit`, { method: "POST" });
    }, submit ? "Cash out submitted" : "Draft saved");
  });
  const on = (name, fn) => f.querySelector(`[data-act=${name}]`)?.addEventListener("click", fn);
  on("close", () => d.close());
  on("approve", () => act(() => api(`/api/cash-out/cash_out/${rec.id}/review`, { method: "POST",
    body: { decision: "approve" } }), "Cash out approved"));
  on("send_back", () => {
    const note = prompt("What needs fixing?");
    if (note) act(() => api(`/api/cash-out/cash_out/${rec.id}/review`, { method: "POST",
      body: { decision: "send_back", note } }), "Sent back");
  });
  on("accept", () => act(() => api(`/api/cash-out/cash_out/${rec.id}/handover`, { method: "POST",
    body: { status: "accepted" } }), "Handover accepted"));
  on("disagree", () => {
    const comment = prompt("What is wrong? (e.g. the drawer is $20 short)");
    if (comment) act(() => api(`/api/cash-out/cash_out/${rec.id}/handover`, { method: "POST",
      body: { status: "disagreed", comment } }), "Handover questioned");
  });
  on("delete", () => {
    const reason = askRemoveReason("cash out");
    if (reason) act(() => api(`/api/cash-out/cash_out/${rec.id}?reason=${encodeURIComponent(reason)}`,
      { method: "DELETE" }), "Removed. It is kept and can be put back.");
  });
}

/** Ask why an entry is being removed. Returns the reason, or null to cancel. */
function askRemoveReason(what) {
  const reason = prompt(`Why are you removing this ${what}?\n\nIt is not erased: it is kept for at least ` +
    `${CO.cfg.keep_years} years, and a manager can put it back under "Show removed".`);
  if (reason === null) return null;
  if (reason.trim().length < 3) { toast("Please say why it is being removed", true); return null; }
  return reason.trim();
}

/* ---------- Purchases, wastage, staff meals ---------- */
const ENTRY_FIELDS = {
  purchase: [
    { k: "date", label: "Date", type: "date" },
    { k: "vendor", label: "Vendor (store)", placeholder: "e.g. Costco" },
    { k: "amount", label: "Amount ($)", type: "money" },
    { k: "payment", label: "Paid with", type: "select", options: () => CO.cfg.payments },
    { k: "till", label: "Till", opt: true, placeholder: "e.g. Till 1" },
    { k: "description", label: "What was bought", opt: true },
    { k: "photo_id", label: "Photo of the bill", type: "photo", span: true },
    { k: "no_receipt_reason", label: "No bill: manager's reason", opt: true, managerOnly: true, span: true },
  ],
  wastage: [
    { k: "date", label: "Date", type: "date" },
    { k: "item", label: "Item", placeholder: "e.g. Beef patty" },
    { k: "qty", label: "Quantity", type: "number" },
    { k: "unit", label: "Unit", opt: true, placeholder: "e.g. each, kg" },
    { k: "reason", label: "Reason", type: "select", options: () => CO.cfg.waste_reasons },
    { k: "unit_cost", label: "Cost of one ($)", type: "money", opt: true },
    { k: "note", label: "Note", opt: true, span: true },
  ],
  staff_meal: [
    { k: "date", label: "Date", type: "date" },
    { k: "employee", label: "Employee" },
    { k: "items", label: "What they had", span: true },
    { k: "cost", label: "Cost ($)", type: "money", opt: true },
  ],
};
const ENTRY_NAMES = { purchase: "local purchase", wastage: "wastage", staff_meal: "staff meal" };

function openEntry(kind, rec, done) {
  const cfg = CO.cfg;
  const fresh = rec && (Date.now() - new Date(rec.created_at + "Z").getTime()) < cfg.edit_hours * 3600 * 1000;
  const editable = !rec || cfg.is_manager || (rec.created_by === cfg.user_id && fresh);
  const r = rec || { date: today(), payment: "cash", reason: "expired" };
  const input = (fd) => {
    const val = r[fd.k] == null ? "" : r[fd.k];
    if (fd.type === "select") {
      return `<select name="${fd.k}">${Object.entries(fd.options()).map(([k, t]) =>
        `<option value="${esc(k)}" ${val === k ? "selected" : ""}>${esc(t)}</option>`).join("")}</select>`;
    }
    if (fd.type === "photo") {
      return `<input type="hidden" name="photo_id" value="${esc(val)}">
        <div class="photo-row"><span class="photo-state small">${val ? "Photo added ✓" : "No photo yet"}</span>
        ${val ? `<button class="btn small ghost" type="button" data-view>View</button>` : ""}
        ${editable ? `<label class="btn small ghost file">${val ? "Replace photo" : "Take or choose photo"}
          <input type="file" accept="image/*" capture="environment" hidden></label>` : ""}</div>`;
    }
    const attrs = fd.type === "date" ? `type="date" max="${today()}"`
      : fd.type === "money" || fd.type === "number" ? 'inputmode="decimal" placeholder="0.00"' : 'maxlength="300"';
    return `<input name="${fd.k}" ${attrs} placeholder="${esc(fd.placeholder || "")}" value="${esc(val)}">`;
  };
  const fields = ENTRY_FIELDS[kind].filter((fd) => !fd.managerOnly || cfg.is_manager || r[fd.k]);
  const d = modal(`${rec ? "Edit" : "Add"} ${ENTRY_NAMES[kind]}`, `
    <form class="grid" novalidate>
      ${fields.map((fd) => `<label class="${fd.span ? "span2" : ""}">${esc(fd.label)}${fd.opt ? ' <span class="opt">(optional)</span>' : ""}
        ${input(fd)}</label>`).join("")}
      ${kind === "purchase" && !cfg.is_manager ? '<p class="muted small span2">A photo of the bill is needed. If there is no bill, ask a manager.</p>' : ""}
      ${rec ? `<p class="muted small span2">Entered by ${esc(rec.created_by_name)}, ${esc(when(rec.created_at))}${
        editable ? "" : `. Only a manager can change it now.`}</p>` : ""}
      <p class="error span2" hidden></p>
      <div class="actions span2">
        ${rec && cfg.is_manager ? '<button class="btn danger-ghost" type="button" data-delete>Remove</button>' : ""}
        <span class="grow"></span>
        <button class="btn ghost" type="button" data-cancel>Close</button>
        ${editable ? '<button class="btn primary" type="submit">Save</button>' : ""}
      </div>
    </form>`);
  const f = d.querySelector("form"), err = f.querySelector(".error");
  if (!editable) f.querySelectorAll("input, select").forEach((i) => { i.disabled = true; });
  f.querySelector("[data-cancel]").addEventListener("click", () => d.close());
  const photoId = f.querySelector("[name=photo_id]");
  f.querySelector("[data-view]")?.addEventListener("click", () => showPhoto(photoId.value));
  f.querySelector("input[type=file]")?.addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const st = f.querySelector(".photo-state");
    st.textContent = "Adding photo…";
    try {
      const data_url = await shrinkPhoto(file);
      const p = await api("/api/photos", { method: "POST", body: { location_id: rec ? rec.location_id : CO.loc, data_url } });
      photoId.value = p.id;
      st.textContent = "Photo added ✓";
    } catch (ex) {
      st.textContent = "No photo yet";
      err.textContent = ex.message || "That photo could not be added";
      err.hidden = false;
    }
  });
  f.querySelector("[data-delete]")?.addEventListener("click", async () => {
    const reason = askRemoveReason(ENTRY_NAMES[kind]);
    if (!reason) return;
    try {
      await api(`/api/cash-out/${kind}/${rec.id}?reason=${encodeURIComponent(reason)}`, { method: "DELETE" });
      d.close(); toast("Removed. It is kept and can be put back."); done();
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = { location_id: rec ? rec.location_id : CO.loc };
    for (const fd of ENTRY_FIELDS[kind]) {
      const el = f.querySelector(`[name="${fd.k}"]`); // not f.elements[...]: "item" is a built-in name there
      if (!el) { if (fd.k in r) body[fd.k] = r[fd.k]; continue; }
      const val = el.value.trim();
      body[fd.k] = fd.type === "money" || fd.type === "number" ? (val === "" ? null : parseFloat(val))
        : fd.type === "photo" ? (val || null) : val;
    }
    try {
      if (rec) await api(`/api/cash-out/${kind}/${rec.id}`, { method: "PUT", body });
      else await api(`/api/cash-out/${kind}`, { method: "POST", body });
      d.close();
      toast("Saved");
      done();
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
}

/** Make a phone photo small enough to store (about 1400 px, JPEG). */
async function shrinkPhoto(file) {
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise((ok, bad) => {
      const i = new Image();
      i.onload = () => ok(i);
      i.onerror = () => bad(new Error("That file is not a photo"));
      i.src = url;
    });
    const scale = Math.min(1, 1400 / Math.max(img.naturalWidth, img.naturalHeight));
    const c = document.createElement("canvas");
    c.width = Math.round(img.naturalWidth * scale);
    c.height = Math.round(img.naturalHeight * scale);
    c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
    let q = 0.75, out = c.toDataURL("image/jpeg", q);
    while (out.length > 760000 && q > 0.3) { q -= 0.15; out = c.toDataURL("image/jpeg", q); }
    return out;
  } finally { URL.revokeObjectURL(url); }
}
