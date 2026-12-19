/* Inventory Management and Food Cost (Phase 2, one module). Uses the helpers in app.js, ckForm from
   checklist.js and boQ, boLocName, boKeepTabInView, boBlob from branding-orders.js.
   Vendor platforms, emailed invoices and POS systems are NOT connected yet: invoices and sales are
   typed in or uploaded (CSV, Excel or text PDF). Counts can be entered without internet: they are
   kept on this device and sent when it is back.
   Staff: count. Supervisors: counts, deliveries, transfers, extras and yields. Managers and owners:
   everything at their location; only they approve counts. Corporate: brand products, recipes,
   prices, targets and settings, and every location compared. */
"use strict";

const IV = { st: null, loc: null, home: null, preview: null, saving: null };
const IV_QUEUE = "iv-count-queue";

views.inventory = viewInventory;
viewInventory.module = true;

const ivFail = (ex) => toast(ex.message, true);
const ivApi = (path, o = {}) => api(`/api/inventory/${path}${path.includes("?") ? "&" : "?"}${boQ({ location_id: IV.loc, ...o })}`);
const ivSend = (method, path, body) => api(`/api/inventory/${path}`, { method, body: { location_id: IV.loc, ...(body || {}) } });
const ivPost = (path, body) => ivSend("POST", path, body);
const ivPut = (path, body) => ivSend("PUT", path, body);
const ivHref = (...p) => "#inventory/" + [IV.loc].concat(p).filter((x) => x !== undefined && x !== "").map(encodeURIComponent).join("/");
const ivN = (v) => (v ? ` <span class="count">${v}</span>` : "");
const ivNum = (v) => (v == null || v === "" ? "" : String(Math.round(Number(v) * 1000) / 1000));
const ivPct = (v) => (v == null ? "—" : Number(v).toFixed(1) + "%");
const ivMoney = (v) => (v == null ? "—" : money(v));
const ivOpts = (obj, cur, blank = "") => (blank ? `<option value="">${esc(blank)}</option>` : "") + (Array.isArray(obj)
  ? obj.map((v) => `<option value="${esc(v)}" ${v === cur ? "selected" : ""}>${esc(v)}</option>`)
  : Object.entries(obj).map(([k, v]) => `<option value="${esc(k)}" ${k === cur ? "selected" : ""}>${esc(v)}</option>`)).join("");
const ivVal = (f, n) => (f[n]?.value ?? "").trim();
const ivNumOrNull = (f, n) => (ivVal(f, n) === "" ? null : Number(ivVal(f, n)));
const ivDays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const ivStatus = { over: ["Over target", "iv-bad"], warning: ["Close to target", "iv-warn"], on_target: ["On target", "iv-good"] };
const ivBadge = (s) => (ivStatus[s] ? `<span class="badge ${ivStatus[s][1]}">${ivStatus[s][0]}</span>` : "");
const ivTable = (head, rows, empty = "Nothing here yet.") => rows.length
  ? `<div class="card bo-scroll"><table class="mk-list"><thead><tr>${head.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead>
    <tbody>${rows.join("")}</tbody></table></div>` : `<div class="table-wrap"><div class="empty">${empty}</div></div>`;
const ivRange = (id, start, end) => `<div class="actions iv-range"><label>From <input type="date" id="${id}-s" value="${esc(start)}"></label>
  <label>To <input type="date" id="${id}-e" value="${esc(end)}"></label><button class="btn small" id="${id}-go">Show</button></div>`;
function ivOnRange(body, id, fn) {
  $(`#${id}-go`, body).addEventListener("click", () => fn($(`#${id}-s`, body).value, $(`#${id}-e`, body).value));
}

async function ivDownload(path, o = {}) {
  try {
    const res = await ivApi(path, o);
    const name = (res.headers.get("content-disposition") || "").match(/filename="([^"]+)"/)?.[1] || "inventory";
    const href = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href, download: name });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(href), 60000);
  } catch (ex) { ivFail(ex); }
}
async function ivReadFile(path, file, extra = {}) {
  if (file.size > 4_000_000) throw new Error("The file is larger than 4 MB");
  const res = await fetch(`/api/inventory/${path}?${boQ({ location_id: IV.loc, filename: file.name, ...extra })}`, {
    method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": "application/octet-stream" }, body: file,
  }).catch(() => { throw new Error("Uploading needs the internet"); });
  const j = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(j.detail || "The file could not be read");
  return j;
}
async function ivUpload(file, kind) {
  let blob = file;
  if ((file.type || "").startsWith("image/")) {
    try { blob = boBlob(await shrinkImage(file, 2000, "image/jpeg", 3_000_000)); } catch (_) { /* as it is */ }
  }
  if (blob.size > 8_000_000) throw new Error("The file is larger than 8 MB");
  const res = await fetch(`/api/inventory/files?${boQ({ location_id: IV.loc, kind, name: file.name || "" })}`, {
    method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": blob.type || "application/octet-stream" }, body: blob,
  }).catch(() => { throw new Error("Uploading needs the internet"); });
  const j = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(j.detail || "The file could not be sent");
  return j;
}
async function ivOpenFile(url) {
  try {
    const res = await api(url);
    const href = URL.createObjectURL(await res.blob());
    window.open(href, "_blank");
    setTimeout(() => URL.revokeObjectURL(href), 120000);
  } catch (ex) { ivFail(ex); }
}

/* ---------- Counts entered without internet wait on this device ---------- */
const ivQueue = () => { try { return JSON.parse(localStorage.getItem(IV_QUEUE) || "[]"); } catch (_) { return []; } };
const ivSaveQueue = (q) => localStorage.setItem(IV_QUEUE, JSON.stringify(q));
function ivQueueLines(countId, locId, lines) {
  const q = ivQueue();
  let job = q.find((j) => j.count_id === countId);
  if (!job) { job = { count_id: countId, location_id: locId, lines: {} }; q.push(job); }
  for (const ln of lines) job.lines[`${ln.item_kind}:${ln.item_id}`] = ln;
  ivSaveQueue(q);
}
async function ivFlush() {
  const q = ivQueue();
  if (!q.length || IV.saving) return 0;
  IV.saving = true;
  let sent = 0;
  const left = [];
  for (const job of q) {
    try {
      await api(`/api/inventory/counts/${job.count_id}/lines`, { method: "PUT", body: { location_id: job.location_id, lines: Object.values(job.lines) } });
      sent += Object.keys(job.lines).length;
    } catch (ex) {
      if (ex.offline) left.push(job);
      else toast(`Some counted quantities were not saved: ${ex.message}`, true);
    }
  }
  ivSaveQueue(left);
  IV.saving = false;
  return sent;
}
window.addEventListener("online", () => ivFlush().then((n) => n && toast(`${n} counted quantit${n === 1 ? "y" : "ies"} sent`)));

/* ---------- The page ---------- */
async function viewInventory(box, loc = "", page = "", id = "") {
  await ivFlush();
  const st = IV.st = await api("/api/inventory/status");
  if (!st.locations.length) {
    box.innerHTML = `<div class="crumbs"><a href="#task-management">Task Management</a> › Inventory Management</div>
      <div class="page-head"><h1>Inventory Management</h1></div><div class="table-wrap"><div class="empty">Inventory Management is not
      turned on at any of your locations. ${state.me.is_admin ? "Turn it on in the brand's Inventory Management tab." : "Ask an admin to turn it on."}</div></div>`;
    return;
  }
  if (loc && st.locations.some((l) => l.id === loc)) IV.loc = loc;
  else if (!st.locations.some((l) => l.id === IV.loc)) IV.loc = st.locations[0].id;
  IV.home = await ivApi("home");
  const h = IV.home;
  const pages = { "": ivHomePage, home: ivHomePage, counts: ivCounts, count: ivCount, alerts: ivNotices };
  const tabs = [["home", "Home"], ["counts", "Counts"]];
  if (h.supervises) {
    Object.assign(pages, { invoices: ivInvoices, invoice: ivInvoice, transfers: ivTransfers, extras: ivExtras });
    tabs.push(["invoices", "Deliveries" + ivN(h.drafts)], ["transfers", "Transfers" + ivN(h.in_transit)]);
  }
  if (h.sees_costs) Object.assign(pages, { recipes: ivRecipes, recipe: ivRecipe });
  if (h.manages) {
    Object.assign(pages, { "food-cost": ivFoodCost, products: ivProducts, import: ivImport, "recipe-upload": ivRecipeUpload, vendors: ivVendors,
      sales: ivSales, items: ivItems, local: ivLocal, waste: ivWaste, prep: ivPrep, reports: ivReports,
      issues: ivAlerts, settings: ivSettings, certs: ivCerts, suggest: ivSuggest, overview: ivOverview });
    tabs.push(["food-cost", "Food cost"], ["products", "Products"], ["recipes", "Recipes"], ["sales", "Sales" + ivN(h.unmapped)],
      ["local", "Cash Out" + ivN(h.unassigned)], ["issues", "Alerts" + ivN(h.alerts)], ["reports", "Reports"], ["settings", "Settings"]);
  } else if (h.sees_costs) tabs.push(["recipes", "Recipes"]);
  if (!h.manages && h.supervises) tabs.push(["extras", "Extras and yields"]);
  tabs.push(["alerts", "Notices" + ivN(h.unread)]);
  const key = page in pages ? page : "";
  const active = { "": "home", count: "counts", invoice: "invoices", recipe: "recipes", "recipe-upload": "recipes", import: "products", vendors: "products",
    certs: "products", items: "sales", waste: "local", prep: "food-cost", suggest: "products", overview: "home", extras: h.manages ? "food-cost" : "extras" }[key] ?? key;
  const picker = st.locations.length > 1 ? `<select id="iv-pick" aria-label="Location">${st.locations.map((l) =>
    `<option value="${esc(l.id)}" ${l.id === IV.loc ? "selected" : ""}>${esc(boLocName(l))}</option>`).join("")}</select>` : `<span class="muted">${esc(boLocName(h.location))}</span>`;
  box.innerHTML = `<div class="crumbs"><a href="#task-management">Task Management</a> › Inventory Management</div>
    <div class="page-head"><h1>Inventory Management</h1>${picker}<span class="badge role-${esc(h.role === "corporate" ? "admin" : h.role)}">${esc(h.role_name)}</span></div>
    ${ivQueue().length ? `<p class="note warn small">Counted quantities are waiting on this device for the internet. They are sent by themselves.</p>` : ""}
    <div class="tabs" role="tablist">${tabs.map(([k, v]) => `<a role="tab" href="${ivHref(k)}" class="${k === active ? "active" : ""}">${v}</a>`).join("")}</div>
    <div id="iv-body"></div>`;
  boKeepTabInView(box);
  $("#iv-pick", box)?.addEventListener("change", (e) => { location.hash = "#inventory/" + e.target.value; });
  await pages[key]($("#iv-body", box), id);
}

/* ---------- Home ---------- */
function ivCountCard(c) {
  return `<a class="card iv-card" href="${ivHref("count", c.id)}"><div class="iv-card-h"><b>${esc(c.kind_name)} count · ${esc(niceDate(c.day))}</b>
    <span class="badge iv-st-${esc(c.status)}">${esc({ draft: "Counting", submitted: "Waiting for approval", approved: "Approved" }[c.status])}</span>
    ${ivBadge(c.status_fc)}</div>
    <div class="small muted">Started by ${esc(c.started_by)} ${esc(c.started)}${c.submitted_by ? ` · submitted by ${esc(c.submitted_by)}` : ""}${c.approved_by ? ` · approved by ${esc(c.approved_by)}` : ""}
    ${c.value != null ? ` · stock ${esc(ivMoney(c.value))}` : ""}${c.actual_pct != null ? ` · food cost ${esc(ivPct(c.actual_pct))}` : ""}</div></a>`;
}

async function ivHomePage(body) {
  const h = IV.home;
  let html = "";
  if (!h.has_products) {
    html += `<div class="table-wrap"><div class="empty">${h.manages ? `No products yet. Add them in <a href="${ivHref("products")}">Products</a>,
      <a href="${ivHref("import")}">upload a list</a>${h.has_order_sheet ? `, or copy the Digital Order Sheet's products` : ""}.` : "The product list is not set up yet."}</div></div>`;
  }
  html += `<p class="small muted">Vendor platforms and POS systems are not connected yet: invoices and sales are typed in or uploaded.</p>`;
  html += `<h2>Count</h2>${h.draft ? ivCountCard(h.draft) : `<div class="table-wrap"><div class="empty">No count is open.
    ${h.supervises && h.has_products ? '<button class="btn primary small" id="iv-start">Start a count</button>' : ""}</div></div>`}`;
  html += `<div class="small">${h.due.map((d) => `${esc(d.name)} count due ${d.days === 0 ? "<b>today</b>" : d.days === 1 ? "<b>tomorrow</b>" : esc(niceDate(d.day))}`).join(" · ")}</div>`;
  if (h.manages) {
    const todo = [[h.urgent, "issues", "urgent alert(s)"], [h.alerts, "issues", "open alert(s)"], [h.drafts, "invoices", "invoice(s) to check"],
      [h.in_transit, "transfers", "transfer(s) arriving"], [h.unassigned, "local", "local purchase(s) to assign"],
      [h.unmapped, "items", "sold item(s) without a recipe"]].filter((x) => x[0]);
    if (todo.length) html += `<div class="stats">${todo.map(([n, p, w]) => `<a class="stat" href="${ivHref(p)}"><b>${n}</b><span>${esc(w)}</span></a>`).join("")}</div>`;
    const l = h.last;
    if (l) {
      html += `<h2>Last count</h2>${ivCountCard(l)}`;
      if (l.actual_pct != null) {
        html += `<div class="stats"><div class="stat"><b>${esc(ivPct(l.actual_pct))}</b><span>Actual food cost</span></div>
          <div class="stat"><b>${esc(ivPct(l.theoretical_pct))}</b><span>Theoretical</span></div>
          <div class="stat"><b>${esc(h.target?.pct != null ? ivPct(h.target.pct) : "—")}</b><span>Target</span></div></div>
          <p><a class="btn small" href="${ivHref("food-cost")}">See the food cost</a></p>`;
      }
    }
    html += `<div class="actions"><a class="btn small ghost" href="${ivHref("waste")}">Waste and staff meals</a>
      <a class="btn small ghost" href="${ivHref("prep")}">Prep usage</a><a class="btn small ghost" href="${ivHref("extras")}">Extras and yields</a>
      <a class="btn small ghost" href="${ivHref("overview")}">All my locations</a></div>`;
  }
  body.innerHTML = html;
  $("#iv-start", body)?.addEventListener("click", () => ivStartCount());
}

function ivStartCount() {
  const h = IV.home;
  ckForm("Start a count", `
    <label>Kind of count<select name="kind">${ivOpts(h.meta.count_kinds, "monthly")}</select></label>
    <label>Count date<input type="date" name="day" value="${esc(h.today)}" max="${esc(h.today)}"></label>
    <label class="span2">Second counter (needed for a quarterly count)<input name="second" maxlength="200"></label>
    <p class="span2 small muted">Weekly: critical and high-cost items. Monthly: everything. Quarterly: everything, by two people.</p>`,
  "Start", async (f) => {
    const c = await ivPost("counts", { kind: f.kind.value, day: f.day.value, second_counter: ivVal(f, "second") });
    location.hash = ivHref("count", c.id);
  });
}

async function ivOverview(body) {
  const o = await api("/api/inventory/overview");
  body.innerHTML = `<h2>All my locations</h2>${ivTable(["Location", "Last count", "Sales", "Actual", "Theoretical", "Target", "Stock", "Alerts"],
    o.locations.map((l) => `<tr><td><a href="#inventory/${esc(l.id)}"><b>${esc(l.name)}</b></a><div class="small muted">${esc(l.city || "")}</div></td>
      <td>${esc(l.last_count ? niceDate(l.last_count) : "—")}</td><td>${esc(ivMoney(l.sales))}</td>
      <td>${esc(ivPct(l.actual_pct))} ${ivBadge(l.status)}</td><td>${esc(ivPct(l.theoretical_pct))}</td><td>${esc(ivPct(l.target))}</td>
      <td>${esc(ivMoney(l.value))}</td><td>${l.alerts}${l.urgent ? ` <span class="badge iv-bad">${l.urgent} urgent</span>` : ""}</td></tr>`))}`;
}

/* ---------- Counts ---------- */
async function ivCounts(body) {
  const h = IV.home;
  const { counts } = await ivApi("counts");
  body.innerHTML = `<div class="actions">${h.supervises && !h.draft ? '<button class="btn primary small" id="iv-start">Start a count</button>' : ""}</div>
    ${counts.length ? counts.map(ivCountCard).join("") : `<div class="table-wrap"><div class="empty">${h.manages ? "No counts yet." : "No count is open right now."}</div></div>`}`;
  $("#iv-start", body)?.addEventListener("click", () => ivStartCount());
}

async function ivCount(body, id) {
  const h = IV.home;
  const c = await ivApi(`counts/${id}`);
  const open = c.status === "draft";
  const queued = ivQueue().find((j) => j.count_id === c.id)?.lines || {};
  const groups = {};
  for (const it of c.items) (groups[it.storage] = groups[it.storage] || []).push(it);
  const row = (it) => {
    const q = queued[`${it.kind}:${it.id}`];
    const v = q ? q.qty : it.qty;
    return `<tr class="${it.critical ? "iv-crit" : ""}"><td><b>${esc(it.name)}</b>${it.critical ? ' <span class="badge iv-bad">Critical</span>' : ""}
      ${it.no_price && h.sees_costs ? ' <span class="badge iv-warn">No price</span>' : ""}${it.corrected ? ' <span class="badge">Corrected</span>' : ""}
      <div class="small muted">${esc(it.category || "")}${it.by ? ` · ${esc(it.by)}` : ""}${q ? " · waiting to send" : ""}</div></td>
      <td><input class="iv-qty" inputmode="decimal" data-kind="${esc(it.kind)}" data-id="${esc(it.id)}" value="${esc(ivNum(v))}"
        aria-label="${esc(it.name)} in ${esc(it.unit)}" ${open ? "" : "disabled"}></td><td>${esc(it.unit)}</td></tr>`;
  };
  const r = c.result || {};
  body.innerHTML = `<p><a href="${ivHref("counts")}">‹ Counts</a></p>
    <h2>${esc(c.kind_name)} count · ${esc(niceDate(c.day))}</h2>
    <p class="small">${open ? `Counted ${c.counted} of ${c.items.length} lines (${c.required} needed). Each number is saved as you type, even without internet.`
      : `Submitted by ${esc(c.submitted_by)} ${esc(c.submitted)}${c.approved_by ? ` · approved by ${esc(c.approved_by)} ${esc(c.approved)}` : " · waiting for the location's Manager or Owner to approve"}.`}
      ${c.second_counter ? ` Second counter: <b>${esc(c.second_counter)}</b>.` : ""}</p>
    ${c.reason ? `<p class="small note">Reason given: ${esc(c.reason)}</p>` : ""}
    ${h.manages && !open && r.value != null ? `<div class="stats"><div class="stat"><b>${esc(ivMoney(r.value))}</b><span>Stock value</span></div>
      ${r.actual_pct != null ? `<div class="stat"><b>${esc(ivPct(r.actual_pct))}</b><span>Actual food cost</span></div>
      <div class="stat"><b>${esc(ivPct(r.theoretical_pct))}</b><span>Theoretical</span></div>
      <div class="stat"><b>${esc(ivMoney(r.variance))}</b><span>Variance</span></div>` : ""}</div>
      ${r.actual_pct != null ? `<p><a class="btn small" href="${ivHref("food-cost", c.id)}">Food cost for this period</a></p>` : ""}` : ""}
    <div class="actions">
      ${open && h.supervises ? '<button class="btn small ghost" id="iv-second">Second counter</button>' : ""}
      ${open && h.manages ? '<button class="btn primary small" id="iv-check">Check and submit</button>' : ""}
      ${c.status === "submitted" && h.runs_here ? '<button class="btn primary small" id="iv-approve">Approve</button>' : ""}
      ${!open && h.manages ? '<button class="btn small ghost" id="iv-correct">Correct a quantity</button>' : ""}
      <button class="btn small ghost" id="iv-print">Print the sheet</button></div>
    <input type="search" id="iv-find" placeholder="Find an item" class="iv-find">
    ${Object.entries(groups).map(([g, items]) => `<h3 class="group-head">${esc(g)}</h3><div class="card bo-scroll"><table class="mk-list iv-sheet">
      <thead><tr><th>Item</th><th>Count</th><th>Unit</th></tr></thead><tbody>${items.map(row).join("")}</tbody></table></div>`).join("")}
    ${c.corrections?.length ? `<h3>Corrections</h3>${ivTable(["Item", "Old", "New", "Reason", "By"], c.corrections.map((x) =>
      `<tr><td>${esc(x.item)}</td><td>${esc(ivNum(x.old))}</td><td>${esc(ivNum(x.new))}</td><td>${esc(x.reason)}</td><td>${esc(x.by)}</td></tr>`))}` : ""}`;
  const pending = {};
  let timer = null;
  const send = async () => {
    const lines = Object.values(pending);
    Object.keys(pending).forEach((k) => delete pending[k]);
    if (!lines.length) return;
    ivQueueLines(c.id, IV.loc, lines);
    const n = await ivFlush();
    if (!n && ivQueue().length) toast("No internet: the count is kept on this device and sent later");
  };
  body.querySelectorAll(".iv-qty").forEach((i) => i.addEventListener("input", () => {
    const v = i.value.trim().replace(",", ".");
    if (v !== "" && !(Number(v) >= 0)) { i.classList.add("bad"); return; }
    i.classList.remove("bad");
    pending[`${i.dataset.kind}:${i.dataset.id}`] = { item_kind: i.dataset.kind, item_id: i.dataset.id, qty: v === "" ? null : Number(v) };
    clearTimeout(timer);
    timer = setTimeout(send, 900);
  }));
  $("#iv-find", body).addEventListener("input", (e) => {
    const q = e.target.value.trim().toLowerCase();
    body.querySelectorAll(".iv-sheet tbody tr").forEach((tr) => { tr.hidden = q && !tr.textContent.toLowerCase().includes(q); });
  });
  $("#iv-print", body).addEventListener("click", () => ivDownload(`counts/${c.id}/sheet`));
  $("#iv-second", body)?.addEventListener("click", () => ckForm("Second counter", `<label class="span2">Name
    <input name="n" maxlength="200" value="${esc(c.second_counter)}"></label>`, "Save", async (f) => {
    await ivPut(`counts/${c.id}`, { second_counter: ivVal(f, "n") });
    ivCount(body, id);
  }));
  $("#iv-check", body)?.addEventListener("click", async () => {
    clearTimeout(timer);
    await send();
    if (ivQueue().length) { toast("Connect to the internet to send the count first", true); return; }
    try {
      const chk = await ivApi(`counts/${c.id}/check`);
      ckForm("Check and submit", `<div class="span2">
        ${chk.blocks.length ? `<p class="bad-text"><b>Fix these first</b></p><ul class="small">${chk.blocks.map((b) => `<li>${esc(b)}</li>`).join("")}</ul>` : '<p class="small">Every needed item is counted.</p>'}
        ${chk.warnings.length ? `<p><b>Please check</b></p><ul class="small">${chk.warnings.map((b) => `<li>${esc(b)}</li>`).join("")}</ul>` : ""}</div>
        ${chk.warnings.length && !chk.blocks.length ? '<label class="span2">Reason to submit anyway (recounted, a known delivery…)<textarea name="reason" rows="2" maxlength="500"></textarea></label>' : ""}`,
      chk.blocks.length ? "Close" : "Submit", async (f) => {
        if (chk.blocks.length) return true;
        await ivPost(`counts/${c.id}/submit`, { reason: f.reason ? ivVal(f, "reason") : "" });
        toast("Count submitted: the Manager or Owner approves it");
        viewInventory($("#view"), IV.loc, "count", c.id);
      }, { wide: true });
    } catch (ex) { ivFail(ex); }
  });
  $("#iv-approve", body)?.addEventListener("click", async () => {
    try { await ivPost(`counts/${c.id}/approve`); toast("Count approved"); viewInventory($("#view"), IV.loc, "count", c.id); } catch (ex) { ivFail(ex); }
  });
  $("#iv-correct", body)?.addEventListener("click", () => ckForm("Correct a quantity", `
    <label class="span2">Item<select name="item">${c.items.map((it) => `<option value="${esc(it.kind + ":" + it.id)}">${esc(it.name)} (${esc(ivNum(it.qty) || "not counted")} ${esc(it.unit)})</option>`).join("")}</select></label>
    <label>New quantity<input name="qty" inputmode="decimal" required></label>
    <label class="span2">Reason<input name="reason" maxlength="300" required></label>
    <p class="span2 small muted">The old quantity is kept. The food cost is worked out again and the count needs approving again.</p>`,
  "Save", async (f) => {
    const [kind, iid] = f.item.value.split(":");
    await ivPut(`counts/${c.id}/lines`, { reason: ivVal(f, "reason"), lines: [{ item_kind: kind, item_id: iid, qty: Number(ivVal(f, "qty")) }] });
    ivCount(body, id);
  }));
}

/* ---------- Products ---------- */
async function ivProducts(body) {
  const h = IV.home;
  const { products, vendors } = await ivApi("products", { all: true });
  const vname = Object.fromEntries(vendors.map((v) => [v.id, v.name]));
  body.innerHTML = `<div class="actions"><button class="btn primary small" id="iv-add">Add a product</button>
      <a class="btn small ghost" href="${ivHref("import")}">Upload a list (CSV, Excel or PDF)</a>
      ${h.has_order_sheet ? '<button class="btn small ghost" id="iv-os">Copy from the Order Sheet</button>' : ""}
      <button class="btn small ghost" id="iv-x">Download (Excel)</button><button class="btn small ghost" id="iv-pdf">Print (PDF)</button>
      <a class="btn small ghost" href="${ivHref("vendors")}">Vendors</a><a class="btn small ghost" href="${ivHref("certs")}">Certificates</a>
      <a class="btn small ghost" href="${ivHref("suggest")}">Suggested order</a></div>
    <p class="small muted">${h.corporate ? "Brand products are used at every location. A location can add its own." :
      "Brand products and prices are set by Corporate: you can mark them critical here and set pars. You can add this location's own products."}
      Prices are per purchase unit, before tax. "Price here" is this location's latest invoice price.</p>
    <input type="search" id="iv-find" placeholder="Find a product" class="iv-find">
    ${ivTable(["Product", "Storage", "Units", "Price", "Price here", ""], products.map((p) => `<tr class="${p.active ? "" : "muted"}" data-row>
      <td><b>${esc(p.name)}</b>${p.critical ? ' <span class="badge iv-bad">Critical</span>' : ""}${p.high_cost ? ' <span class="badge iv-warn">High cost</span>' : ""}
        ${p.brand_wide ? "" : ' <span class="badge">This location</span>'}
        <div class="small muted">${esc(p.category)}${p.code ? ` · ${esc(p.code)}` : ""}${p.vendor_id ? ` · ${esc(vname[p.vendor_id] || "")}` : ""}${p.active ? "" : " · removed"}</div></td>
      <td>${esc(p.storage)}</td><td class="small">${esc(p.purchase_unit)} = ${esc(ivNum(p.count_per_purchase))} ${esc(p.count_unit)}
        ${p.base_unit && p.count_unit !== p.base_unit ? `<div class="muted">1 ${esc(p.count_unit)} = ${esc(ivNum(p.per_count))} ${esc(p.base_unit)}</div>` : ""}</td>
      <td>${esc(ivMoney(p.price))}</td><td>${esc(ivMoney(p.price_here))}</td>
      <td class="mk-nowrap"><button class="btn small ghost" data-edit="${esc(p.id)}">${!p.brand_wide || h.corporate ? "Edit" : "Here"}</button>
        <button class="btn small ghost" data-hist="${esc(p.id)}">Prices</button></td></tr>`), "No products yet.")}`;
  $("#iv-find", body).addEventListener("input", (e) => {
    const q = e.target.value.trim().toLowerCase();
    body.querySelectorAll("[data-row]").forEach((tr) => { tr.hidden = q && !tr.textContent.toLowerCase().includes(q); });
  });
  $("#iv-add", body).addEventListener("click", () => ivProductForm(null, vendors, body));
  $("#iv-x", body).addEventListener("click", () => ivDownload("products/export", { format: "xlsx" }));
  $("#iv-pdf", body).addEventListener("click", () => ivDownload("products/export", { format: "pdf" }));
  $("#iv-os", body)?.addEventListener("click", async () => {
    if (!confirm("Copy the Digital Order Sheet's products into Inventory? Products already here are skipped. Check the units and prices after.")) return;
    try {
      const r = await ivPost("products/from-order-sheet", { brand_wide: h.corporate && confirm("For the whole brand? (Cancel: this location only)") });
      toast(`${r.added} product(s) copied`);
      ivProducts(body);
    } catch (ex) { ivFail(ex); }
  });
  body.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => {
    const p = products.find((x) => x.id === b.dataset.edit);
    if (p.brand_wide && !h.corporate) ivLocalForm(p, body);
    else ivProductForm(p, vendors, body);
  }));
  body.querySelectorAll("[data-hist]").forEach((b) => b.addEventListener("click", async () => {
    try {
      const r = await ivApi(`products/${b.dataset.hist}/prices`);
      modal(`Prices of ${r.product}`, ivTable(["Date", "Old", "New", "Change", "From", "Vendor", "By"], r.prices.map((x) =>
        `<tr><td>${esc(x.day)}</td><td>${esc(ivMoney(x.old))}</td><td>${esc(ivMoney(x.new))}</td><td>${x.pct == null ? "" : esc(ivPct(x.pct))}</td>
        <td>${esc(x.source)}${x.ref ? ` · ${esc(x.ref)}` : ""}${x.here_only ? " · this location" : ""}</td><td>${esc(x.vendor)}</td><td>${esc(x.by)}</td></tr>`),
      "No price changes yet."), { wide: true });
    } catch (ex) { ivFail(ex); }
  }));
}

function ivLocalForm(p, body) {
  ckForm(`${p.name} at this location`, `
    <label class="check span2"><input type="checkbox" name="critical" ${p.critical ? "checked" : ""}> Critical here (counted every week, tighter limits)</label>
    <p class="span2 small">Pars (in ${esc(p.count_unit)}), for the suggested order. Leave empty if not used.</p>
    ${ivDays.map((d, i) => `<label>${d}<input name="par${i}" inputmode="decimal" value="${esc(ivNum(p.pars?.[i]))}"></label>`).join("")}
    <label>Safety stock<input name="safety" inputmode="decimal" value="${esc(ivNum(p.safety))}"></label>`,
  "Save", async (f) => {
    const pars = ivDays.map((_, i) => ivNumOrNull(f, `par${i}`));
    await ivPut(`products/${p.id}/local`, { critical: f.critical.checked, pars: pars.some((x) => x != null) ? pars : [], safety: ivNumOrNull(f, "safety") });
    ivProducts(body);
  }, { wide: true });
}

function ivProductForm(p, vendors, body) {
  const h = IV.home, m = h.meta;
  const unitList = `<datalist id="iv-units">${m.units.map((u) => `<option value="${esc(u)}">`).join("")}</datalist>`;
  ckForm(p ? `Edit ${p.name}` : "Add a product", `
    <label>Name<input name="name" maxlength="200" required value="${esc(p?.name || "")}"></label>
    <label>Category<select name="category">${ivOpts(m.categories, p?.category || "", "—")}</select></label>
    <label>Storage area<select name="storage">${ivOpts(m.storage, p?.storage || "", "—")}</select></label>
    <label>Shelf order<input name="sort" inputmode="numeric" value="${esc(p?.sort ?? 0)}"></label>
    <label>Vendor<select name="vendor_id">${ivOpts(Object.fromEntries(vendors.map((v) => [v.id, v.name])), p?.vendor_id || "", "—")}</select></label>
    <label>Vendor's item code<input name="code" maxlength="40" value="${esc(p?.code || "")}"></label>
    <label>Bought by the<input name="purchase_unit" list="iv-units" maxlength="30" value="${esc(p?.purchase_unit || "case")}"></label>
    <label>Counted in<input name="count_unit" list="iv-units" maxlength="30" value="${esc(p?.count_unit || "kg")}"></label>
    <label>How many counted units in one purchase unit<input name="cpp" inputmode="decimal" value="${esc(ivNum(p?.count_per_purchase ?? 1))}"></label>
    <span></span>
    <p class="span2 small muted">Counted in kg, g, lb, oz, L, mL or each: nothing more is needed. Counted in a bag, tub or jar: say what one holds.</p>
    <label>One counted unit holds<input name="per_count" inputmode="decimal" value="${esc(p && !["kg", "g", "lb", "oz", "L", "mL", "each"].includes(p.count_unit) ? ivNum(p.per_count) : "")}"></label>
    <label>of<select name="base_unit">${ivOpts(m.base_units, p?.base_unit || "g")}</select></label>
    <label>Price per purchase unit ($, before tax)<input name="price" inputmode="decimal" value="${esc(ivNum(p?.price))}"></label>
    <label>Contract price<input name="contract_price" inputmode="decimal" value="${esc(ivNum(p?.contract_price))}"></label>
    <label>Contract from<input type="date" name="contract_from" value="${esc(p?.contract_from || "")}"></label>
    <label>Contract to<input type="date" name="contract_to" value="${esc(p?.contract_to || "")}"></label>
    <label class="check"><input type="checkbox" name="critical" ${p?.critical_brand || (!p?.brand_wide && p?.critical) ? "checked" : ""}> Critical</label>
    <label class="check"><input type="checkbox" name="high_cost" ${p?.high_cost ? "checked" : ""}> High cost (counted weekly)</label>
    <label>Own price alert: $ change<input name="alert_abs" inputmode="decimal" value="${esc(ivNum(p?.alert_abs))}"></label>
    <label>Own price alert: % change<input name="alert_pct" inputmode="decimal" value="${esc(ivNum(p?.alert_pct))}"></label>
    ${h.corporate && !p ? '<label class="check span2"><input type="checkbox" name="brand_wide" checked> For the whole brand</label>' : ""}
    ${p ? `<label class="check span2"><input type="checkbox" name="active" ${p.active ? "checked" : ""}> In use (untick to remove it from counts)</label>` : ""}
    ${unitList}`,
  p ? "Save" : "Add", async (f) => {
    const data = { name: ivVal(f, "name"), category: f.category.value, storage: f.storage.value, sort: Number(ivVal(f, "sort") || 0),
      vendor_id: f.vendor_id.value || null, code: ivVal(f, "code"), purchase_unit: ivVal(f, "purchase_unit"), count_unit: ivVal(f, "count_unit"),
      count_per_purchase: Number(ivVal(f, "cpp") || 1), per_count: ivNumOrNull(f, "per_count"), base_unit: f.base_unit.value,
      price: ivNumOrNull(f, "price"), contract_price: ivNumOrNull(f, "contract_price"), contract_from: f.contract_from.value,
      contract_to: f.contract_to.value, critical: f.critical.checked, high_cost: f.high_cost.checked,
      alert_abs: ivNumOrNull(f, "alert_abs"), alert_pct: ivNumOrNull(f, "alert_pct"),
      brand_wide: p ? p.brand_wide : !!f.brand_wide?.checked, active: p ? f.active.checked : true };
    if (p) await ivPut(`products/${p.id}`, data);
    else await ivPost("products", data);
    ivProducts(body);
  }, { wide: true });
}

async function ivImport(body) {
  const h = IV.home;
  body.innerHTML = `<p><a href="${ivHref("products")}">‹ Products</a></p>
    <div class="card iv-box"><h2>Upload a product list</h2>
      <p class="small">A CSV file, an Excel file (.xlsx) or a PDF with text in it. Titles like <b>Product, Category, Storage, Vendor, Item code,
        Purchase unit, Count unit, Count units per purchase unit, Price, Critical</b> are read. Products with the same item code (or name) are
        updated. Nothing is saved until you check the rows. A photo or a scan cannot be read.</p>
      <div class="actions ex-files"><span class="small muted">Example file:</span><button class="btn small ghost" type="button" data-ivex="xlsx">Excel</button><button class="btn small ghost" type="button" data-ivex="csv">CSV</button><button class="btn small ghost" type="button" data-ivex="pdf">PDF</button></div>
      <label class="btn primary">Choose a file<input type="file" id="iv-file" accept=".csv,.xlsx,.pdf" hidden></label></div>
    <div id="iv-prev"></div>`;
  body.querySelectorAll("[data-ivex]").forEach((b) => b.addEventListener("click", () => ivDownload("products/template", { format: b.dataset.ivex })));
  $("#iv-file", body).addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    try {
      const p = await ivReadFile("products/import/preview", file);
      const bad = p.rows.filter((r) => r.problem).length;
      const box = $("#iv-prev", body);
      box.innerHTML = `<div class="card iv-box"><h2>Check the rows</h2>
        <p class="small">${p.rows.length} rows${bad ? `, <b class="bad-text">${bad} to fix in the file</b>` : ""}.</p>
        ${p.warnings.map((w) => `<p class="small note warn">${esc(w)}</p>`).join("")}
        ${ivTable(["Product", "Category", "Vendor", "Code", "Units", "Price", ""], p.rows.map((r) => `<tr class="${r.problem ? "iv-badrow" : ""}">
          <td><b>${esc(r.name)}</b>${r.critical ? ' <span class="badge iv-bad">Critical</span>' : ""}</td><td>${esc(r.category)}</td>
          <td>${esc(r.vendor)}${r.new_vendor ? ' <span class="badge">new</span>' : ""}</td><td>${esc(r.code)}</td>
          <td class="small">${esc(r.purchase_unit)} = ${esc(r.count_per_purchase)} ${esc(r.count_unit)}</td><td>${esc(r.price)}</td>
          <td class="small">${r.problem ? `<span class="bad-text">${esc(r.problem)}</span>` : r.exists ? "Updates the product" : "New"}</td></tr>`))}
        ${h.corporate ? '<label class="check"><input type="checkbox" id="iv-wide" checked> For the whole brand</label>' : ""}
        <label class="check"><input type="checkbox" id="iv-upd" checked> Update products that are already here</label>
        <div class="actions"><button class="btn primary" id="iv-save" ${bad ? "disabled" : ""}>Save ${p.rows.length} products</button></div></div>`;
      $("#iv-save", box).addEventListener("click", async () => {
        try {
          const r = await ivPost("products/import", { rows: p.rows, brand_wide: !!$("#iv-wide", box)?.checked, update_existing: $("#iv-upd", box).checked });
          toast(`${r.added} added, ${r.updated} updated${r.skipped ? `, ${r.skipped} skipped` : ""}`);
          location.hash = ivHref("products");
        } catch (ex) { ivFail(ex); }
      });
    } catch (ex) { ivFail(ex); }
    e.target.value = "";
  });
}

/* ---------- Recipes from a file ---------- */
async function ivRecipeUpload(body, kind) {
  const h = IV.home, m = IV.home.meta;
  kind = kind === "menu" ? "menu" : "prep";
  const what = kind === "menu" ? "menu recipes" : "prep recipes";
  body.innerHTML = `<p><a href="${ivHref("recipes")}">‹ Recipes</a></p>
    <div class="card iv-box"><h2>Upload ${what}</h2>
      <p class="small">A <b>PDF</b> of recipe cards or a recipe book: each recipe's name, then lines like <b>Yield: 4 L</b>${kind === "menu" ? ", <b>Menu price: $12.99</b>" : ""},
        <b>Category: ${kind === "menu" ? "Burgers" : "Sauces"}</b>, the ingredients with their quantities (<b>Mayonnaise 2 L</b> or <b>150 g ground beef</b>), then the method.
        Several recipes in one file are fine. An <b>Excel</b> or <b>CSV</b> list with one row per ingredient (see the template) works too.</p>
      <p class="small">Nothing is saved until you check each recipe and choose which product${kind === "menu" ? " or prep recipe" : ""} each ingredient is.
        Add the products first (and the prep recipes before the menu recipes that use them). A photo or a scanned PDF has no text and cannot be read.</p>
      <div class="actions ex-files"><span class="small muted">Example file:</span><button class="btn small ghost" type="button" data-ivex="xlsx">Excel</button><button class="btn small ghost" type="button" data-ivex="csv">CSV</button><button class="btn small ghost" type="button" data-ivex="pdf">PDF</button></div>
      <label class="btn primary">Choose a file<input type="file" id="iv-file" accept=".pdf,.xlsx,.csv" hidden></label></div>
    <div id="iv-prev"></div>`;
  body.querySelectorAll("[data-ivex]").forEach((b) => b.addEventListener("click", () => ivDownload("recipes/template", { format: b.dataset.ivex })));
  $("#iv-file", body).addEventListener("change", async (e) => {
    const file = e.target.files[0];
    e.target.value = "";
    if (!file) return;
    try { ivRecipeCheck($("#iv-prev", body), await ivReadFile("recipes/import/preview", file, { kind }), kind, what); }
    catch (ex) { ivFail(ex); }
  });
}

function ivRecipeCheck(box, p, kind, what) {
  const h = IV.home, m = IV.home.meta;
  const units = (id) => p.products.find((x) => x.id === id)?.units || [];
  const opts = (ln) => {
    const cur = ln.match ? `${ln.match.kind}:${ln.match.id}` : "";
    return `<option value="">— leave this line out —</option><optgroup label="Products">${p.products.map((x) =>
      `<option value="product:${esc(x.id)}" ${cur === `product:${x.id}` ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</optgroup>
      ${p.preps.length ? `<optgroup label="Prep recipes">${p.preps.map((x) => `<option value="recipe:${esc(x.id)}" ${cur === `recipe:${x.id}` ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</optgroup>` : ""}`;
  };
  const card = (r, i) => `<div class="card iv-box iv-rup" data-r="${i}">
    <label class="check"><input type="checkbox" class="iv-keep" ${r.lines.length ? "checked" : ""}> <b>Save this recipe</b>
      ${r.exists ? `<span class="badge iv-warn">${r.exists_brand && !h.corporate ? "A brand recipe has this name: only Corporate can change it" : "Already here: saved as a new version"}</span>` : '<span class="badge">New</span>'}</label>
    ${r.problems.map((x) => `<p class="small bad-text">${esc(x)}</p>`).join("")}
    <div class="grid">
      <label>Name<input class="iv-rn" maxlength="200" value="${esc(r.name)}"></label>
      <label>Category<input class="iv-rc" maxlength="80" value="${esc(r.category)}" list="iv-rcats"></label>
      <label>Makes<input class="iv-ry" inputmode="decimal" value="${esc(ivNum(r.yield_qty))}"></label>
      <label>Unit made<input class="iv-ru" maxlength="30" list="iv-units" value="${esc(r.yield_unit)}"></label>
      ${kind === "menu" ? `<label>Menu price ($)<input class="iv-rp" inputmode="decimal" value="${esc(ivNum(r.price))}"></label>
        <label>Code in the sales report<input class="iv-rk" maxlength="40" value="${esc(r.code)}"></label>` : ""}
    </div>
    <table class="mk-list iv-lines"><thead><tr><th>In the file</th><th>Is this</th><th>Qty</th><th>Unit</th><th>Trim %</th></tr></thead><tbody>
      ${r.lines.map((ln) => `<tr data-line class="${ln.problem || !ln.match ? "iv-badrow" : ""}">
        <td class="small">${esc(ln.text)}</td>
        <td><select class="iv-item">${opts(ln)}</select>
          ${!ln.match ? '<div class="small bad-text">Not found: choose it, or leave it out</div>' : !ln.match.sure ? '<div class="small muted">Best guess: check it</div>' : ""}
          ${ln.problem ? `<div class="small bad-text">${esc(ln.problem)}</div>` : ""}</td>
        <td><input class="iv-lq" inputmode="decimal" value="${esc(ivNum(ln.qty))}" aria-label="Quantity"></td>
        <td><input class="iv-lu" maxlength="30" list="iv-units" value="${esc(ln.unit)}" aria-label="Unit"></td>
        <td><input class="iv-lt" inputmode="decimal" value="${esc(ln.trim ? ivNum(ln.trim) : "")}" aria-label="Trim loss %"></td></tr>`).join("")
        || '<tr><td colspan="5" class="muted small">No ingredients were found for this recipe.</td></tr>'}
    </tbody></table>
    <details><summary class="small">Method and notes</summary><textarea class="iv-rnote" rows="4" maxlength="4000">${esc(r.notes)}</textarea></details>
  </div>`;
  box.innerHTML = `<h2>Check the ${esc(what)}</h2>
    <p class="small">${p.recipes.length} recipe(s) found. Check each name, how much it makes, and which product each ingredient is.
      Lines in red need you. Untick a recipe to leave it out.</p>
    ${p.warnings.map((w) => `<p class="small note warn">${esc(w)}</p>`).join("")}
    <datalist id="iv-units">${m.units.map((u) => `<option value="${esc(u)}">`).join("")}</datalist>
    <datalist id="iv-rcats">${(kind === "prep" ? m.prep_categories : ["Burgers", "Sides", "Drinks", "Desserts", "Combos"]).map((c) => `<option value="${esc(c)}">`).join("")}</datalist>
    ${p.recipes.map(card).join("")}
    <div class="card iv-box">
      ${h.corporate ? '<label class="check"><input type="checkbox" id="iv-wide" checked> For the whole brand</label>' : ""}
      <label class="check"><input type="checkbox" id="iv-upd" checked> Recipes already here: save the file's version as a new version</label>
      <p class="error" hidden></p>
      <div class="actions"><button class="btn primary" id="iv-save">Save the ticked recipes</button></div></div>`;
  box.querySelectorAll(".iv-item").forEach((sel) => sel.addEventListener("change", () => {
    const tr = sel.closest("tr"), [k, id] = sel.value.split(":");
    tr.classList.toggle("iv-badrow", !sel.value);
    const u = tr.querySelector(".iv-lu");
    if (k === "product" && u.value && !units(id).some((x) => x.toLowerCase() === u.value.toLowerCase()) && units(id).length) u.title = `Units: ${units(id).join(", ")}`;
  }));
  const err = $(".error", box);
  $("#iv-save", box).addEventListener("click", async () => {
    err.hidden = true;
    const num = (v) => Number(String(v).replace(",", ".").trim());
    const out = [], miss = [];
    box.querySelectorAll(".iv-rup").forEach((c) => {
      if (!c.querySelector(".iv-keep").checked) return;
      const name = c.querySelector(".iv-rn").value.trim();
      const lines = [];
      c.querySelectorAll("[data-line]").forEach((tr) => {
        const v = tr.querySelector(".iv-item").value;
        if (!v) return;
        const [k, id] = v.split(":"), q = num(tr.querySelector(".iv-lq").value || 0);
        if (!(q > 0)) miss.push(`${name || "A recipe"}: a quantity is missing`);
        lines.push({ kind: k, id, qty: q, unit: tr.querySelector(".iv-lu").value.trim(), trim: num(tr.querySelector(".iv-lt").value || 0) });
      });
      const y = num(c.querySelector(".iv-ry").value || 0);
      if (!name) miss.push("A recipe has no name");
      if (!(y > 0)) miss.push(`${name || "A recipe"}: how much it makes is missing`);
      if (!lines.length) miss.push(`${name || "A recipe"}: no ingredient is chosen`);
      const price = c.querySelector(".iv-rp")?.value.trim();
      out.push({ name, category: c.querySelector(".iv-rc").value.trim(), yield_qty: y, yield_unit: c.querySelector(".iv-ru").value.trim() || "portion",
        price: price ? num(price) : null, code: c.querySelector(".iv-rk")?.value.trim() || "", notes: c.querySelector(".iv-rnote").value, lines });
    });
    if (!out.length) miss.push("Tick at least one recipe");
    if (miss.length) { err.textContent = [...new Set(miss)].slice(0, 6).join(". "); err.hidden = false; return; }
    try {
      const r = await ivPost("recipes/import", { kind, recipes: out, brand_wide: !!$("#iv-wide", box)?.checked, update_existing: $("#iv-upd", box).checked });
      toast(`${r.added} added, ${r.updated} updated${r.skipped ? `, ${r.skipped} unchanged or skipped` : ""}`);
      location.hash = ivHref("recipes");
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
}

/* ---------- Vendors ---------- */
async function ivVendors(body) {
  const h = IV.home, m = h.meta;
  const { vendors } = await ivApi("vendors");
  body.innerHTML = `<p><a href="${ivHref("products")}">‹ Products</a></p>
    <div class="actions"><button class="btn primary small" id="iv-add">Add a vendor</button></div>
    <p class="small muted">Vendor platforms are not connected yet: every vendor is "entered by hand or uploaded". When a connection is set up
      later it is chosen here, and nothing else changes.</p>
    ${ivTable(["Vendor", "Order days", "Delivery days", "Account here", "Connection", ""], vendors.map((v) => `<tr class="${v.active ? "" : "muted"}">
      <td><b>${esc(v.name)}</b>${v.brand_wide ? "" : ' <span class="badge">This location</span>'}<div class="small muted">${esc([v.contact, v.phone, v.email].filter(Boolean).join(" · "))}</div></td>
      <td>${esc(v.order_days.map((d) => ivDays[d]).join(", "))}${v.cutoff ? ` · by ${esc(v.cutoff)}` : ""}</td>
      <td>${esc(v.delivery_days.map((d) => ivDays[d]).join(", "))}</td><td>${esc(v.account)}</td>
      <td class="small">${esc(v.connection_name)}</td><td><button class="btn small ghost" data-edit="${esc(v.id)}">Edit</button></td></tr>`), "No vendors yet.")}`;
  const form = (v) => ckForm(v ? `Edit ${v.name}` : "Add a vendor", `
    <label>Name<input name="name" maxlength="160" required value="${esc(v?.name || "")}"></label>
    <label>Contact<input name="contact" maxlength="160" value="${esc(v?.contact || "")}"></label>
    <label>Phone<input name="phone" maxlength="40" value="${esc(v?.phone || "")}"></label>
    <label>Email<input name="email" type="email" maxlength="200" value="${esc(v?.email || "")}"></label>
    <label>This location's account number<input name="account" maxlength="60" value="${esc(v?.account || "")}"></label>
    <label>Order cut-off time<input name="cutoff" type="time" value="${esc(v?.cutoff || "")}"></label>
    <div class="span2"><span class="small">Order days</span><div class="ck-days">${ivDays.map((d, i) => `<label class="check"><input type="checkbox" name="od" value="${i}" ${(v?.order_days || []).includes(i) ? "checked" : ""}> ${d}</label>`).join("")}</div></div>
    <div class="span2"><span class="small">Delivery days</span><div class="ck-days">${ivDays.map((d, i) => `<label class="check"><input type="checkbox" name="dd" value="${i}" ${(v?.delivery_days || []).includes(i) ? "checked" : ""}> ${d}</label>`).join("")}</div></div>
    <label>Minimum order ($)<input name="min_order" inputmode="decimal" value="${esc(ivNum(v?.min_order))}"></label>
    <label>Payment terms<input name="terms" maxlength="120" value="${esc(v?.terms || "")}"></label>
    <label class="span2">How invoices and orders arrive<select name="connection">${Object.entries(m.connections).map(([k, n]) =>
      `<option value="${esc(k)}" ${k === (v?.connection || "manual") ? "selected" : ""} ${k === "manual" ? "" : "disabled"}>${esc(n)}</option>`).join("")}</select></label>
    <label class="span2">Notes<textarea name="notes" rows="2" maxlength="2000">${esc(v?.notes || "")}</textarea></label>
    ${h.corporate && !v ? '<label class="check span2"><input type="checkbox" name="brand_wide" checked> For the whole brand</label>' : ""}
    ${v ? `<label class="check span2"><input type="checkbox" name="active" ${v.active ? "checked" : ""}> In use</label>` : ""}
    ${v?.brand_wide && !h.corporate ? '<p class="span2 small muted">A brand vendor: only the account number is saved from here.</p>' : ""}`,
  v ? "Save" : "Add", async (f) => {
    const data = { name: ivVal(f, "name"), contact: ivVal(f, "contact"), phone: ivVal(f, "phone"), email: ivVal(f, "email"),
      account: ivVal(f, "account"), cutoff: f.cutoff.value, order_days: ckChecked(f.closest("form"), "od").map(Number),
      delivery_days: ckChecked(f.closest("form"), "dd").map(Number), min_order: ivNumOrNull(f, "min_order"), terms: ivVal(f, "terms"),
      connection: f.connection.value, notes: ivVal(f, "notes"), brand_wide: v ? v.brand_wide : !!f.brand_wide?.checked,
      active: v ? f.active.checked : true };
    if (v) await ivPut(`vendors/${v.id}`, data);
    else await ivPost("vendors", data);
    ivVendors(body);
  }, { wide: true });
  $("#iv-add", body).addEventListener("click", () => form(null));
  body.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => form(vendors.find((x) => x.id === b.dataset.edit))));
}

/* ---------- Certificates ---------- */
async function ivCerts(body) {
  const m = IV.home.meta;
  const [{ certs }, { products }, { vendors }] = await Promise.all([ivApi("certs"), ivApi("products"), ivApi("vendors")]);
  body.innerHTML = `<p><a href="${ivHref("products")}">‹ Products</a></p>
    <div class="actions"><button class="btn primary small" id="iv-add">Add a certificate</button></div>
    <p class="small muted">Halal, kosher, organic and other certificates of a vendor or a product. A recipe marked with a certification can
      only use products that have it. You are told 30 days before one expires.</p>
    ${ivTable(["Vendor or product", "Certificate", "Number", "Expires", "", ""], certs.map((c) => `<tr>
      <td><b>${esc(c.owner)}</b><div class="small muted">${esc(c.owner_type)}</div></td><td>${esc(c.type_name)}<div class="small muted">${esc(c.issuer)}</div></td>
      <td>${esc(c.number)}</td><td>${esc(c.expires || "—")} ${c.state === "expired" ? '<span class="badge iv-bad">Expired</span>' : c.state === "soon" ? '<span class="badge iv-warn">Soon</span>' : ""}</td>
      <td>${c.file ? `<button class="btn small ghost" data-file="${esc(c.file)}">Copy</button>` : ""}</td>
      <td><button class="btn small ghost" data-edit="${esc(c.id)}">Edit</button></td></tr>`), "No certificates yet.")}`;
  const owners = vendors.map((v) => [`vendor:${v.id}`, `Vendor: ${v.name}`]).concat(products.map((p) => [`product:${p.id}`, `Product: ${p.name}`]));
  const form = (c) => ckForm(c ? "Edit the certificate" : "Add a certificate", `
    <label class="span2">For<select name="owner">${owners.map(([k, n]) => `<option value="${esc(k)}" ${c && k === `${c.owner_type}:${c.owner_id}` ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></label>
    <label>Certificate<select name="type">${ivOpts(m.cert_types, c?.type || "halal")}</select></label>
    <label>Number<input name="number" maxlength="80" value="${esc(c?.number || "")}"></label>
    <label>Issued by<input name="issuer" maxlength="160" value="${esc(c?.issuer || "")}"></label>
    <label>Issued<input type="date" name="issued" value="${esc(c?.issued || "")}"></label>
    <label>Expires<input type="date" name="expires" value="${esc(c?.expires || "")}"></label>
    <label>Copy (PDF or photo)<input type="file" name="file" accept=".pdf,image/*"></label>
    ${c ? '<label class="check span2"><input type="checkbox" name="active" checked> Keep (untick to remove)</label>' : ""}`,
  c ? "Save" : "Add", async (f) => {
    const [owner_type, owner_id] = f.owner.value.split(":");
    let file_id = c?.file ? c.file.split("/").pop() : null;
    if (f.file.files[0]) file_id = (await ivUpload(f.file.files[0], "cert")).id;
    const data = { owner_type, owner_id, type: f.type.value, number: ivVal(f, "number"), issuer: ivVal(f, "issuer"),
      issued: f.issued.value, expires: f.expires.value, file_id, active: c ? f.active.checked : true };
    if (c) await ivPut(`certs/${c.id}`, data);
    else await ivPost("certs", data);
    ivCerts(body);
  }, { wide: true });
  $("#iv-add", body).addEventListener("click", () => form(null));
  body.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => form(certs.find((x) => x.id === b.dataset.edit))));
  body.querySelectorAll("[data-file]").forEach((b) => b.addEventListener("click", () => ivOpenFile(b.dataset.file)));
}

/* ---------- Recipes ---------- */
async function ivRecipes(body) {
  const h = IV.home;
  const { recipes } = await ivApi("recipes", { all: h.manages });
  const sect = (kind, title) => {
    const list = recipes.filter((r) => r.kind === kind);
    return `<h2>${title}</h2>${ivTable(h.manages ? ["Recipe", "Makes", "Cost", "Price", "Food cost", ""] : ["Recipe", "Makes", ""], list.map((r) => `<tr class="${r.active ? "" : "muted"}">
      <td><a href="${ivHref("recipe", r.id)}"><b>${esc(r.name)}</b></a>${r.brand_wide ? "" : r.parent_id ? ' <span class="badge">Local variation</span>' : ' <span class="badge">This location</span>'}
        ${r.certified.map((c) => ` <span class="badge iv-good">${esc(h.meta.cert_types[c] || c)}</span>`).join("")}
        <div class="small muted">${esc(r.category)}${r.code ? ` · code ${esc(r.code)}` : ""} · version ${r.version}${r.missing_prices?.length ? ` · <span class="bad-text">no price: ${esc(r.missing_prices.join(", "))}</span>` : ""}</div></td>
      <td>${esc(ivNum(r.yield_qty))} ${esc(r.yield_unit)}</td>
      ${h.manages ? `<td>${esc(ivMoney(r.cost))}${r.yield_qty !== 1 ? `<div class="small muted">${esc(ivMoney(r.cost_per))} each ${esc(r.yield_unit)}</div>` : ""}</td>
        <td>${esc(ivMoney(r.price))}</td><td>${r.cost_pct == null ? "—" : esc(ivPct(r.cost_pct))}</td>` : ""}
      <td><a class="btn small ghost" href="${ivHref("recipe", r.id)}">Open</a></td></tr>`), "None yet.")}`;
  };
  body.innerHTML = `<div class="actions">${h.manages ? `<a class="btn primary small" href="${ivHref("recipe", "new-menu")}">Add a menu recipe</a>
      <a class="btn small" href="${ivHref("recipe", "new-prep")}">Add a prep recipe</a>
      <a class="btn small ghost" href="${ivHref("recipe-upload", "prep")}">Upload prep recipes (PDF, Excel, CSV)</a>
      <a class="btn small ghost" href="${ivHref("recipe-upload", "menu")}">Upload menu recipes (PDF, Excel, CSV)</a><button class="btn small ghost" id="iv-swap">Replace a product in every recipe</button>` : ""}</div>
    <p class="small muted">Each change to a recipe makes a new version from that moment: past sales keep the recipe of their day.</p>
    ${sect("menu", "Menu items")}${sect("prep", "Prep recipes")}`;
  $("#iv-swap", body)?.addEventListener("click", async () => {
    const { products } = await ivApi("products");
    const opts = ivOpts(Object.fromEntries(products.map((p) => [p.id, p.name])), "");
    ckForm("Replace a product in every recipe", `<label>Replace<select name="a">${opts}</select></label><label>With<select name="b">${opts}</select></label>
      <label class="span2">Why (saved with each recipe's new version)<input name="note" maxlength="300" placeholder="New vendor, substitute…"></label>`,
    "Replace", async (f) => {
      const r = await ivPost("recipes/swap", { from_id: f.a.value, to_id: f.b.value, note: ivVal(f, "note") });
      toast(`${r.changed.length} recipe(s) changed${r.skipped.length ? `. Not changed: ${r.skipped.join("; ")}` : ""}`);
      ivRecipes(body);
    });
  });
}

async function ivRecipe(body, id) {
  const h = IV.home, m = h.meta;
  const isNew = id.startsWith("new-");
  const [{ products }, { recipes, prep_items }] = await Promise.all([ivApi("products"), ivApi("recipes")]);
  const r = isNew ? { kind: id.slice(4), name: "", category: "", code: "", price: null, yield_qty: 1,
    yield_unit: id === "new-prep" ? "kg" : "portion", lines: [], certified: [], notes: "", brand_wide: h.corporate, active: true, versions: [] }
    : await ivApi(`recipes/${id}`);
  const editable = h.manages && (isNew || !r.brand_wide || h.corporate);
  const preps = recipes.filter((x) => x.kind === "prep" && x.id !== r.id);
  const itemOpts = (ln) => `<optgroup label="Products">${products.map((p) => `<option value="product:${esc(p.id)}" ${ln?.kind !== "recipe" && ln?.id === p.id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</optgroup>
    <optgroup label="Prep recipes">${preps.map((p) => `<option value="recipe:${esc(p.id)}" ${ln?.kind === "recipe" && ln?.id === p.id ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</optgroup>`;
  const lineRow = (ln) => `<tr data-line><td><select class="iv-item" ${editable ? "" : "disabled"}>${itemOpts(ln)}</select>${ln?.problem ? `<div class="small bad-text">${esc(ln.problem)}</div>` : ""}</td>
    <td><input class="iv-lq" inputmode="decimal" value="${esc(ivNum(ln?.qty))}" ${editable ? "" : "disabled"} aria-label="Quantity"></td>
    <td><input class="iv-lu" list="iv-units" maxlength="30" value="${esc(ln?.unit || "")}" ${editable ? "" : "disabled"} aria-label="Unit"></td>
    <td><input class="iv-lt" inputmode="decimal" value="${esc(ln?.trim ? ivNum(ln.trim) : "")}" ${editable ? "" : "disabled"} aria-label="Trim loss %"></td>
    <td class="iv-lc">${ln?.cost != null ? esc(ivMoney(ln.cost)) : ""}</td>
    <td>${editable ? '<button class="btn small ghost" type="button" data-del>✕</button>' : ""}</td></tr>`;
  body.innerHTML = `<p><a href="${ivHref("recipes")}">‹ Recipes</a></p>
    <h2>${isNew ? (r.kind === "prep" ? "New prep recipe" : "New menu recipe") : esc(r.name)}</h2>
    ${!isNew && r.brand_wide && !h.corporate ? `<p class="small note">A brand recipe, set by Corporate.${r.variant_id && r.variant_id !== r.id
      ? ` This location uses <a href="${ivHref("recipe", r.variant_id)}">its own variation</a>.` : h.manages ? ' <button class="btn small ghost" id="iv-var">Make a local variation</button>' : ""}</p>` : ""}
    <form id="iv-rf" class="grid card iv-box" novalidate>
      <label>Name<input name="name" maxlength="200" required value="${esc(r.name)}" ${editable ? "" : "disabled"}></label>
      <label>Category<input name="category" maxlength="80" list="iv-rcat" value="${esc(r.category)}" ${editable ? "" : "disabled"}></label>
      <datalist id="iv-rcat">${(r.kind === "prep" ? m.prep_categories : ["Burgers", "Sides", "Drinks", "Desserts", "Combos"]).map((c) => `<option value="${esc(c)}">`).join("")}</datalist>
      <datalist id="iv-units">${m.units.map((u) => `<option value="${esc(u)}">`).join("")}</datalist>
      ${r.kind === "menu" ? `<label>Code in the sales report<input name="code" maxlength="40" value="${esc(r.code)}" ${editable ? "" : "disabled"}></label>
        <label>Menu price ($)<input name="price" inputmode="decimal" value="${esc(ivNum(r.price))}" ${editable ? "" : "disabled"}></label>` : ""}
      <label>Makes<input name="yield_qty" inputmode="decimal" value="${esc(ivNum(r.yield_qty))}" ${editable ? "" : "disabled"}></label>
      <label>Unit made<input name="yield_unit" list="iv-units" maxlength="30" value="${esc(r.yield_unit)}" ${editable ? "" : "disabled"}></label>
      ${r.kind === "prep" ? `<label class="span2">Prep Count Sheet item<select name="pc_item_id" ${editable ? "" : "disabled"}>${ivOpts(Object.fromEntries(prep_items.map((p) => [p.id, p.name])), r.pc_item_id || "", "— (matched by name)")}</select></label>` : ""}
      <div class="span2"><span class="small">Certified</span><div class="ck-days">${Object.entries(m.cert_types).map(([k, n]) =>
        `<label class="check"><input type="checkbox" name="cert" value="${esc(k)}" ${r.certified.includes(k) ? "checked" : ""} ${editable ? "" : "disabled"}> ${esc(n)}</label>`).join("")}</div></div>
      <div class="span2"><table class="mk-list iv-lines"><thead><tr><th>Ingredient</th><th>Qty</th><th>Unit</th><th>Trim %</th><th>Cost</th><th></th></tr></thead>
        <tbody>${(r.lines || []).map(lineRow).join("")}</tbody></table>
        ${editable ? '<button class="btn small ghost" type="button" id="iv-addl">Add an ingredient</button>' : ""}</div>
      ${h.manages ? `<div class="span2 stats" id="iv-rcost"></div>` : ""}
      <label class="span2">Method and notes<textarea name="notes" rows="3" maxlength="4000" ${editable ? "" : "disabled"}>${esc(r.notes)}</textarea></label>
      ${editable ? `${!isNew ? '<label class="span2">What changed (saved with the new version)<input name="note" maxlength="300"></label>' : ""}
        ${isNew && h.corporate ? '<label class="check span2"><input type="checkbox" name="brand_wide" checked> For the whole brand</label>' : ""}
        ${!isNew ? `<label class="check span2"><input type="checkbox" name="active" ${r.active ? "checked" : ""}> In use</label>` : ""}
        <p class="error span2" hidden></p>
        <div class="actions span2"><span class="grow"></span><button class="btn ghost" type="button" id="iv-prev">Work out the cost</button>
          <button class="btn primary" type="submit">${isNew ? "Add the recipe" : "Save a new version"}</button></div>` : ""}
    </form>
    ${!isNew && r.used_in?.length ? `<p class="small">Used in: ${esc(r.used_in.join(", "))}</p>` : ""}
    ${!isNew && r.versions?.length ? `<h3>Versions</h3>${ivTable(["Version", "From", "By", "What changed"], r.versions.map((v) =>
      `<tr><td>${v.version}</td><td>${esc(v.at)}</td><td>${esc(v.by)}</td><td>${esc(v.note)}</td></tr>`))}` : ""}`;
  const form = $("#iv-rf", body), tbody = $(".iv-lines tbody", body);
  const showCost = (x) => {
    const box = $("#iv-rcost", body);
    if (!box || x.cost == null) return;
    box.innerHTML = `<div class="stat"><b>${esc(ivMoney(x.cost))}</b><span>Cost of the recipe</span></div>
      ${x.yield_qty !== 1 ? `<div class="stat"><b>${esc(ivMoney(x.cost_per))}</b><span>Per ${esc(x.yield_unit)}</span></div>` : ""}
      ${x.cost_pct != null ? `<div class="stat"><b>${esc(ivPct(x.cost_pct))}</b><span>Food cost</span></div><div class="stat"><b>${esc(ivMoney(x.margin))}</b><span>Margin</span></div>` : ""}
      ${x.missing_prices?.length ? `<p class="small bad-text">No price yet: ${esc(x.missing_prices.join(", "))}</p>` : ""}`;
    (x.lines || []).forEach((ln, i) => { const c = tbody.querySelectorAll("[data-line] .iv-lc")[i]; if (c) c.textContent = ln.cost != null ? ivMoney(ln.cost) : ""; });
  };
  if (!isNew) showCost(r);
  const wire = (tr) => tr.querySelector("[data-del]")?.addEventListener("click", () => tr.remove());
  tbody?.querySelectorAll("[data-line]").forEach(wire);
  $("#iv-addl", body)?.addEventListener("click", () => {
    tbody.insertAdjacentHTML("beforeend", lineRow(null));
    wire(tbody.lastElementChild);
  });
  const data = () => {
    const f = form.elements;
    return { kind: r.kind, name: ivVal(f, "name"), category: ivVal(f, "category"), code: f.code ? ivVal(f, "code") : "",
      price: f.price ? ivNumOrNull(f, "price") : null, yield_qty: Number(ivVal(f, "yield_qty") || 1), yield_unit: ivVal(f, "yield_unit"),
      pc_item_id: f.pc_item_id?.value || null, certified: ckChecked(form, "cert"), notes: ivVal(f, "notes"),
      note: f.note ? ivVal(f, "note") : "", brand_wide: isNew ? !!f.brand_wide?.checked : r.brand_wide, active: f.active ? f.active.checked : true,
      lines: [...tbody.querySelectorAll("[data-line]")].map((tr) => {
        const [kind, iid] = tr.querySelector(".iv-item").value.split(":");
        return { kind, id: iid, qty: Number(tr.querySelector(".iv-lq").value.replace(",", ".") || 0), unit: tr.querySelector(".iv-lu").value.trim(),
          trim: Number(tr.querySelector(".iv-lt").value.replace(",", ".") || 0) };
      }) };
  };
  const err = $(".error", form);
  $("#iv-prev", body)?.addEventListener("click", async () => {
    err.hidden = true;
    try { showCost(await ivPost("recipes/preview", data())); } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!editable) return;
    err.hidden = true;
    try {
      const out = isNew ? await ivPost("recipes", data()) : await ivPut(`recipes/${r.id}`, data());
      toast(isNew ? "Recipe added" : `Saved (version ${out.version})`);
      location.hash = ivHref("recipe", out.id);
      if (!isNew) ivRecipe(body, out.id);
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
  $("#iv-var", body)?.addEventListener("click", async () => {
    try { const v = await ivPost(`recipes/${r.id}/variant`); location.hash = ivHref("recipe", v.id); } catch (ex) { ivFail(ex); }
  });
}

/* ---------- Sales (typed in or uploaded; no POS connected yet) ---------- */
async function ivSales(body, _id, start = "", end = "") {
  const s = await ivApi("sales", { start, end });
  body.innerHTML = `<p class="small muted">No POS is connected yet. Type in each day's sales (the total, or item by item for the
      theoretical food cost), or upload the POS sales report as CSV, Excel or PDF.</p>
    <div class="actions"><button class="btn primary small" id="iv-day">Enter a day</button>
      <label class="btn small">Upload a sales report<input type="file" id="iv-file" accept=".csv,.xlsx,.pdf" hidden></label>
<a class="btn small ghost" href="${ivHref("items")}">Match sold items to recipes${ivN(IV.home.unmapped)}</a></div>
    <div class="actions ex-files"><span class="small muted">Example file:</span><button class="btn small ghost" type="button" data-ivsx="xlsx">Excel</button><button class="btn small ghost" type="button" data-ivsx="csv">CSV</button><button class="btn small ghost" type="button" data-ivsx="pdf">PDF</button></div>
    ${ivRange("iv-sr", s.start, s.end)}
    ${s.missing.length ? `<p class="small note warn">No sales entered for ${s.missing.length} day(s): ${esc(s.missing.slice(0, 10).map(niceDate).join(", "))}${s.missing.length > 10 ? "…" : ""}</p>` : ""}
    ${ivTable(["Day", "Net sales", "Entered as", "Items sold", "By", ""], s.days.map((d) => `<tr><td>${esc(niceDate(d.day))}</td><td><b>${esc(ivMoney(d.net))}</b></td>
      <td>${d.kind === "item" ? "Item by item" : "Day's total only"} · ${esc(IV.home.meta.sale_sources[d.source] || d.source)}</td><td>${d.items ? esc(ivNum(d.qty)) : ""}</td>
      <td>${esc(d.by)}</td><td><button class="btn small ghost" data-day="${esc(d.day)}">See</button></td></tr>`), "No sales in these dates.")}
    <p><b>Total: ${esc(ivMoney(s.total))}</b></p><div id="iv-prev"></div>`;
  ivOnRange(body, "iv-sr", (a, b) => ivSales(body, "", a, b));
  body.querySelectorAll("[data-ivsx]").forEach((b) => b.addEventListener("click", () => ivDownload("sales/template", { format: b.dataset.ivsx })));
  $("#iv-day", body).addEventListener("click", () => ivSalesForm(body));
  body.querySelectorAll("[data-day]").forEach((b) => b.addEventListener("click", async () => {
    try {
      const d = await ivApi("sales/day", { day: b.dataset.day });
      modal(`Sales of ${niceDate(d.day)}`, ivTable(["Item", "Qty", "Gross", "Discounts", "Voids", "Net", "Channel", "Modifiers"], d.rows.map((x) =>
        `<tr><td>${esc(x.kind === "total" ? "Day's total" : x.name)}${x.code ? ` <span class="small muted">${esc(x.code)}</span>` : ""}</td><td>${esc(ivNum(x.qty))}</td>
        <td>${esc(ivMoney(x.gross))}</td><td>${esc(ivMoney(x.discounts))}</td><td>${esc(ivMoney(x.voids))}</td><td>${esc(ivMoney(x.net))}</td>
        <td>${esc(x.channel)}</td><td class="small">${esc(x.modifiers)}</td></tr>`)), { wide: true });
    } catch (ex) { ivFail(ex); }
  }));
  $("#iv-file", body).addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    try {
      const p = await ivReadFile("sales/import/preview", file);
      const bad = p.rows.filter((r) => r.problem).length;
      const box = $("#iv-prev", body);
      box.innerHTML = `<div class="card iv-box"><h2>Check the sales</h2>
        <p class="small">${p.rows.length} rows for ${p.days.length} day(s)${bad ? `, <b class="bad-text">${bad} to fix in the file</b>` : ""}.</p>
        ${p.warnings.map((w) => `<p class="small note warn">${esc(w)}</p>`).join("")}
        ${p.already.length ? `<p class="small note warn">Sales are already entered for ${esc(p.already.join(", "))}. Saving replaces them.</p>` : ""}
        ${ivTable(["Day", "Item", "Qty", "Net", "Modifiers", ""], p.rows.slice(0, 300).map((r) => `<tr class="${r.problem ? "iv-badrow" : ""}"><td>${esc(r.day || "")}</td>
          <td>${esc(r.name)} <span class="small muted">${esc(r.code || "")}</span></td><td>${esc(ivNum(r.qty))}</td><td>${esc(r.net == null ? "" : ivMoney(r.net))}</td>
          <td class="small">${esc(r.modifiers || "")}</td><td class="small bad-text">${esc(r.problem)}</td></tr>`))}
        <div class="actions"><button class="btn primary" id="iv-save" ${bad ? "disabled" : ""}>Save the sales</button></div></div>`;
      $("#iv-save", box).addEventListener("click", async () => {
        try {
          const r = await ivPost("sales/import", { rows: p.rows, replace: p.already.length > 0 });
          toast(`${r.saved} rows saved for ${r.days} day(s)`);
          ivSales(body);
        } catch (ex) { ivFail(ex); }
      });
    } catch (ex) { ivFail(ex); }
    e.target.value = "";
  });
}

function ivSalesForm(body) {
  const h = IV.home;
  const d = ckForm("Enter a day's sales", `
    <label>Day<input type="date" name="day" value="${esc(h.today)}" max="${esc(h.today)}" required></label>
    <label>Enter<select name="mode"><option value="total">The day's total only</option><option value="items">Item by item</option></select></label>
    <div class="span2 grid" id="iv-tot">
      <label>Gross sales ($)<input name="gross" inputmode="decimal"></label><label>Discounts ($)<input name="discounts" inputmode="decimal"></label>
      <label>Voids and refunds ($)<input name="voids" inputmode="decimal"></label><label>Net sales ($, or leave empty)<input name="net" inputmode="decimal"></label></div>
    <div class="span2" id="iv-items" hidden><p class="small muted">One line per menu item: name or code, quantity, net sales. Modifiers like "Extra cheese x2; Bacon".</p>
      <table class="mk-list"><thead><tr><th>Item</th><th>Code</th><th>Qty</th><th>Net $</th><th>Modifiers</th></tr></thead><tbody id="iv-irows"></tbody></table>
      <button class="btn small ghost" type="button" id="iv-more">More lines</button></div>
    <p class="span2 small muted">The theoretical food cost needs sales item by item. A day's total only gives the actual food cost %.</p>`,
  "Save", async (f) => {
    const base = { day: f.day.value };
    let send;
    if (f.mode.value === "total") {
      send = { ...base, total: { gross: ivVal(f, "gross"), discounts: ivVal(f, "discounts"), voids: ivVal(f, "voids"), net: ivVal(f, "net") } };
    } else {
      const items = [...$("#iv-irows", d).querySelectorAll("tr")].map((tr) => {
        const [n, c, q, net, mods] = [...tr.querySelectorAll("input")].map((i) => i.value.trim());
        return { name: n, code: c, qty: q, net, modifiers: mods };
      }).filter((x) => x.name || x.code);
      if (!items.length) throw new Error("Add at least one item");
      send = { ...base, items };
    }
    try { await ivPost("sales", send); } catch (ex) {
      if (ex.status !== 409 || !confirm(ex.message)) throw ex;
      await ivPost("sales", { ...send, replace: true });
    }
    toast("Sales saved");
    ivSales(body);
  }, { wide: true });
  const addRows = (n) => $("#iv-irows", d).insertAdjacentHTML("beforeend", Array.from({ length: n }, () =>
    `<tr><td><input maxlength="200" aria-label="Item"></td><td><input maxlength="40" aria-label="Code" size="6"></td>
     <td><input inputmode="decimal" aria-label="Quantity" size="5"></td><td><input inputmode="decimal" aria-label="Net sales" size="7"></td>
     <td><input maxlength="400" aria-label="Modifiers"></td></tr>`).join(""));
  addRows(6);
  $("#iv-more", d).addEventListener("click", () => addRows(6));
  $("[name=mode]", d).addEventListener("change", (e) => {
    $("#iv-tot", d).hidden = e.target.value !== "total";
    $("#iv-items", d).hidden = e.target.value === "total";
  });
}

async function ivItems(body) {
  const [it, { recipes }] = await Promise.all([ivApi("items"), ivApi("recipes", { kind: "menu" })]);
  const ropts = (cur) => ivOpts(Object.fromEntries(recipes.map((r) => [r.id, r.name])), cur || "", "— choose —");
  body.innerHTML = `<p><a href="${ivHref("sales")}">‹ Sales</a></p>
    <p class="small">Each item (or modifier) in the sales is matched once to a recipe, for the whole brand. Items not matched are left out of
      the theoretical food cost until they are. Gift cards, delivery fees and other non-food lines can be marked "not food".</p>
    <h2>Not matched yet (last 90 days)</h2>
    ${ivTable(["Sold as", "Qty", "Net sales", "Recipe", ""], it.unmapped.map((u, i) => `<tr><td><b>${esc(u.label)}</b>${u.modifier ? ' <span class="badge">Modifier</span>' : ""}
      ${u.code ? ` <span class="small muted">${esc(u.code)}</span>` : ""}</td><td>${esc(ivNum(u.qty))}</td><td>${esc(ivMoney(u.net))}</td>
      <td><select data-pick="${i}">${ropts()}</select></td>
      <td class="mk-nowrap"><button class="btn small primary" data-map="${i}">Match</button><button class="btn small ghost" data-ign="${i}">Not food</button></td></tr>`),
    "Every sold item is matched.")}
    <h2>Matched</h2>${ivTable(["Sold as", "Recipe", "By", ""], it.maps.map((m, i) => `<tr><td>${esc(m.label)}${m.modifier ? ' <span class="badge">Modifier</span>' : ""}</td>
      <td>${m.ignore ? '<span class="muted">Not food</span>' : esc(m.recipe)}</td><td>${esc(m.by)}</td>
      <td><select data-re="${i}">${ropts(m.recipe_id)}</select></td></tr>`), "Nothing matched yet.")}`;
  const save = async (u, recipe_id, ignore) => {
    try { await ivPut("items", { key: u.key, label: u.label, code: u.code || "", modifier: u.modifier, recipe_id, ignore }); ivItems(body); } catch (ex) { ivFail(ex); }
  };
  body.querySelectorAll("[data-map]").forEach((b) => b.addEventListener("click", () => {
    const u = it.unmapped[b.dataset.map], v = $(`[data-pick="${b.dataset.map}"]`, body).value;
    if (!v) { toast("Choose the recipe", true); return; }
    save(u, v, false);
  }));
  body.querySelectorAll("[data-ign]").forEach((b) => b.addEventListener("click", () => save(it.unmapped[b.dataset.ign], null, true)));
  body.querySelectorAll("[data-re]").forEach((s) => s.addEventListener("change", () => { if (s.value) save(it.maps[s.dataset.re], s.value, false); }));
}

/* ---------- Deliveries and invoices ---------- */
async function ivInvoices(body) {
  const [{ invoices, vendors }, drafts] = await Promise.all([ivApi("invoices"), ivApi("invoices", { status: "draft" })]);
  const row = (i) => `<tr><td><a href="${ivHref("invoice", i.id)}"><b>${esc(i.vendor)} · ${esc(i.number)}</b></a>
      <div class="small muted">${esc(niceDate(i.day))} · ${esc(i.source)} · ${i.lines_count} line(s) · ${esc(i.by)}</div></td>
    <td>${esc(ivMoney(i.subtotal))}${i.mismatch ? ' <span class="badge iv-warn">Total does not add up</span>' : ""}</td>
    <td>${i.status === "draft" ? '<span class="badge iv-warn">To check</span>' : '<span class="badge iv-good">Posted</span>'}
      ${i.credit_state ? ` <span class="badge">${esc(i.credit_state === "received" ? "Credit received" : "Credit requested")}</span>` : ""}${i.disputed ? ' <span class="badge iv-bad">Price disputed</span>' : ""}</td></tr>`;
  body.innerHTML = `<p class="small muted">Vendor invoices are not received automatically yet. Type them in, or upload the invoice file (CSV, Excel
      or a PDF with text); a photo is kept with the invoice and its lines are typed in. An invoice counts as a purchase only after the delivery is
      checked and a manager posts it.</p>
    <div class="actions"><button class="btn primary small" id="iv-new">Enter an invoice</button></div>
    <h2>To check</h2>${ivTable(["Invoice", "Amount", "State"], drafts.invoices.map(row), "Nothing to check.")}
    <h2>Last 90 days</h2>${ivTable(["Invoice", "Amount", "State"], invoices.filter((i) => i.status === "posted").map(row), "No invoices yet.")}`;
  $("#iv-new", body).addEventListener("click", () => ckForm("Enter an invoice", `
    <label class="span2">Vendor<select name="vendor" required>${ivOpts(Object.fromEntries(vendors.map((v) => [v.id, v.name])), "", "— choose —")}</select></label>
    <label>Invoice number<input name="number" maxlength="60" required></label>
    <label>Invoice date<input type="date" name="day" value="${esc(IV.home.today)}" required></label>
    <label class="span2">The invoice (PDF, photo, CSV or Excel), if you have it<input type="file" name="file" accept=".pdf,.csv,.xlsx,image/*"></label>
    <p class="span2 small muted">A CSV, Excel or text PDF file fills in the lines for you to check. With a photo, type the lines in.</p>`,
  "Next", async (f) => {
    if (!f.vendor.value) throw new Error("Choose the vendor");
    const file = f.file.files[0];
    let lines = [], source = "typed", files = [];
    if (file) {
      const name = (file.name || "").toLowerCase();
      if ((file.type || "").startsWith("image/")) { files = [(await ivUpload(file, "invoice")).id]; source = "photo"; }
      else {
        if (name.endsWith(".pdf")) files = [(await ivUpload(file, "invoice")).id];
        source = name.endsWith(".pdf") ? "pdf" : name.endsWith(".xlsx") ? "excel" : "csv";
        try {
          const p = await ivReadFile("invoices/preview", file, { vendor_id: f.vendor.value });
          lines = p.rows.map((r) => ({ product_id: r.product_id, name: r.name, code: r.code, qty: r.qty, unit_price: r.unit_price }));
          if (p.warnings.length) toast(p.warnings.join("\n"));
        } catch (ex) { toast(`${ex.message}. Type the lines in.`, true); }
      }
    }
    const inv = await ivPost("invoices", { vendor_id: f.vendor.value, number: ivVal(f, "number"), day: f.day.value, lines, source, files });
    location.hash = ivHref("invoice", inv.id);
  }));
}

async function ivInvoice(body, id) {
  const h = IV.home, m = h.meta;
  const [inv, { products }] = await Promise.all([ivApi(`invoices/${id}`), ivApi("products")]);
  const draft = inv.status === "draft";
  const popts = (cur) => ivOpts(Object.fromEntries(products.map((p) => [p.id, `${p.name}${p.code ? ` (${p.code})` : ""}`])), cur || "", "— not a product —");
  const row = (ln) => `<tr data-line>
    <td><select class="iv-p" ${draft ? "" : "disabled"}>${popts(ln.product_id)}</select>
      <input class="iv-n" maxlength="200" value="${esc(ln.name || "")}" placeholder="Description" ${draft ? "" : "disabled"}>
      <select class="iv-cat" ${draft ? "" : "disabled"} title="Purchase category, for a line that is not a product">${ivOpts(m.categories, ln.category || "", "Category…")}</select>
      ${ln.current_price != null && ln.unit_price != null && Math.abs(ln.current_price - ln.unit_price) >= 0.005 ? `<div class="small iv-warn-text">Price was ${esc(ivMoney(ln.current_price))}</div>` : ""}</td>
    <td><input class="iv-c" maxlength="40" size="8" value="${esc(ln.code || "")}" ${draft ? "" : "disabled"} aria-label="Item code"></td>
    <td><input class="iv-q" inputmode="decimal" size="5" value="${esc(ivNum(ln.qty))}" ${draft ? "" : "disabled"} aria-label="Quantity"><div class="small muted">${esc(ln.unit || "")}</div></td>
    <td><input class="iv-up" inputmode="decimal" size="7" value="${esc(ivNum(ln.unit_price))}" ${draft ? "" : "disabled"} aria-label="Unit price"></td>
    <td><select class="iv-chk" ${draft ? "" : "disabled"}>${ivOpts(m.checks, ln.check || "", "Check…")}</select>
      <input class="iv-got" inputmode="decimal" size="5" placeholder="Received" value="${esc(ivNum(ln.received))}" ${draft ? "" : "disabled"} aria-label="Quantity received">
      <label class="check small"><input type="checkbox" class="iv-sub" ${ln.substitute ? "checked" : ""} ${draft ? "" : "disabled"}> Substitute</label>
      <select class="iv-ss" ${draft ? "" : "disabled"}>${ivOpts({ accepted: "Accepted", rejected: "Rejected" }, ln.sub_state || "", "—")}</select>
      <input class="iv-note" maxlength="300" placeholder="Note" value="${esc(ln.note || "")}" ${draft ? "" : "disabled"}></td>
    <td><select class="iv-pa" ${draft ? "" : "disabled"} title="New price">${ivOpts({ accept: "Accept new price", keep: "Dispute" }, ln.price_action || "accept")}</select>
      ${draft ? '<button class="btn small ghost" type="button" data-del>✕</button>' : ""}${ln.posted_qty != null ? `<div class="small muted">Posted: ${esc(ivNum(ln.posted_qty))}</div>` : ""}</td></tr>`;
  body.innerHTML = `<p><a href="${ivHref("invoices")}">‹ Deliveries</a></p>
    <h2>${esc(inv.vendor)} · invoice ${esc(inv.number)}</h2>
    <p class="small">${esc(niceDate(inv.day))} · entered by ${esc(inv.by)} ${esc(inv.created)} (${esc(inv.source)})${inv.posted ? ` · posted by ${esc(inv.posted_by)} ${esc(inv.posted)}` : ""}
      ${inv.files.map((f, i) => ` · <button class="btn small ghost" data-file="${esc(f.url)}">Invoice file ${i + 1}</button>`).join("")}</p>
    ${draft && inv.review ? '<p class="small note warn">Check every line against the invoice and the delivery: typed and read lines can have mistakes.</p>' : ""}
    ${draft ? `<div class="actions"><label class="btn small">Add a file (PDF or photo)<input type="file" id="iv-af" accept=".pdf,image/*" hidden></label>
      ${inv.files.length ? '<button class="btn small ghost" id="iv-read">Read the lines from the PDF</button>' : ""}</div>` : ""}
    ${draft ? `<div class="card bo-scroll"><table class="mk-list iv-inv"><thead><tr><th>Item</th><th>Code</th><th>Qty</th><th>Unit price</th><th>Delivery check</th><th>Price</th></tr></thead>
      <tbody>${inv.lines.map(row).join("")}</tbody></table></div>`
    : ivTable(["Item", "Code", "Invoiced", "Unit price", "Amount", "Received", "Check", "Price"], inv.lines.map((ln) => `<tr>
      <td><b>${esc(ln.product || ln.name)}</b>${ln.category ? ` <span class="small muted">${esc(ln.category)}</span>` : ""}${ln.substitute ? ` <span class="badge">Substitute ${esc(ln.sub_state || "")}</span>` : ""}</td>
      <td>${esc(ln.code || "")}</td><td>${esc(ivNum(ln.qty))} ${esc(ln.unit || "")}</td><td>${esc(ivMoney(ln.unit_price))}</td><td>${esc(ivMoney(ln.amount))}</td>
      <td>${esc(ivNum(ln.posted_qty ?? ln.received ?? ln.qty))}</td><td>${esc(m.checks[ln.check] || "")}${ln.note ? `<div class="small">${esc(ln.note)}</div>` : ""}</td>
      <td>${ln.price_action === "keep" ? '<span class="badge iv-bad">Disputed</span>' : "Accepted"}</td></tr>`))}
    ${draft ? '<button class="btn small ghost" id="iv-addl">Add a line</button>' : ""}
    ${draft ? `<div class="grid iv-box"><label>Tax ($)<input id="iv-tax" inputmode="decimal" value="${esc(ivNum(inv.tax))}"></label>
      <label>Invoice total ($)<input id="iv-total" inputmode="decimal" value="${esc(ivNum(inv.total))}"></label>
      <label class="span2">Notes<textarea id="iv-notes" rows="2" maxlength="2000">${esc(inv.notes || "")}</textarea></label></div>`
    : `<p class="small">Tax ${esc(ivMoney(inv.tax))} · invoice total ${esc(ivMoney(inv.total))}${inv.notes ? ` · ${esc(inv.notes)}` : ""}</p>`}
    <p>Lines: <b>${esc(ivMoney(inv.subtotal))}</b>${inv.mismatch ? ' <span class="badge iv-warn">Lines + tax do not match the total</span>' : ""}</p>
    ${draft ? `<div class="actions"><button class="btn" id="iv-save">Save</button>${h.manages ? '<button class="btn primary" id="iv-post">Confirm the delivery and post</button>' : '<span class="small muted">A manager posts it.</span>'}</div>` : ""}
    ${inv.credit.length ? `<h3>Credit request</h3>${ivTable(["Item", "Invoiced", "Received", "Problem", "Credit"], inv.credit.map((c) =>
      `<tr><td>${esc(c.name)}</td><td>${esc(ivNum(c.invoiced))}</td><td>${esc(ivNum(c.received))}</td><td>${esc(c.problem)}${c.note ? ` · ${esc(c.note)}` : ""}</td><td>${esc(ivMoney(c.amount))}</td></tr>`))}
      ${h.manages ? `<div class="actions"><button class="btn small" id="iv-mail">Email text for the vendor</button>
        ${inv.credit_state !== "received" ? '<button class="btn small ghost" id="iv-got">Credit received</button>' : ""}</div>` : ""}` : ""}
    ${inv.history.length ? `<details class="small"><summary>History</summary><ul>${inv.history.map((x) => `<li>${esc(boWhen(x.at))} · ${esc(x.by)} · ${esc(x.what)}</li>`).join("")}</ul></details>` : ""}`;
  const tbody = $(".iv-inv tbody", body);
  const wire = (tr) => tr.querySelector("[data-del]")?.addEventListener("click", () => tr.remove());
  tbody?.querySelectorAll("[data-line]").forEach(wire);
  body.querySelectorAll("[data-file]").forEach((b) => b.addEventListener("click", () => ivOpenFile(b.dataset.file)));
  const lines = () => [...tbody.querySelectorAll("[data-line]")].map((tr) => ({
    product_id: tr.querySelector(".iv-p").value || null, name: tr.querySelector(".iv-n").value.trim(), category: tr.querySelector(".iv-cat").value,
    code: tr.querySelector(".iv-c").value.trim(), qty: tr.querySelector(".iv-q").value.trim(), unit_price: tr.querySelector(".iv-up").value.trim(),
    check: tr.querySelector(".iv-chk").value, received: tr.querySelector(".iv-got").value.trim(), substitute: tr.querySelector(".iv-sub").checked,
    sub_state: tr.querySelector(".iv-ss").value, note: tr.querySelector(".iv-note").value.trim(), price_action: tr.querySelector(".iv-pa").value }));
  const save = (extra = {}) => ivPut(`invoices/${inv.id}`, { vendor_id: inv.vendor_id, number: inv.number, day: inv.day, lines: lines(),
    tax: Number($("#iv-tax", body).value || 0), total: $("#iv-total", body).value.trim() === "" ? null : Number($("#iv-total", body).value),
    notes: $("#iv-notes", body).value.trim(), files: inv.files.map((f) => f.id), ...extra });
  $("#iv-addl", body)?.addEventListener("click", () => { tbody.insertAdjacentHTML("beforeend", row({})); wire(tbody.lastElementChild); });
  $("#iv-save", body)?.addEventListener("click", async () => { try { await save(); toast("Saved"); ivInvoice(body, id); } catch (ex) { ivFail(ex); } });
  $("#iv-post", body)?.addEventListener("click", async () => {
    if (!confirm("Post this invoice? The quantities received go to Purchases and it can no longer be changed.")) return;
    try {
      await save();
      const r = await ivPost(`invoices/${inv.id}/post`);
      toast(`Posted${r.credit.length ? `: credit request for ${r.credit.length} line(s)` : ""}${r.alerts ? ` · ${r.alerts} alert(s)` : ""}`);
      ivInvoice(body, id);
    } catch (ex) { ivFail(ex); }
  });
  $("#iv-af", body)?.addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    try { const up = await ivUpload(file, "invoice"); await save({ files: inv.files.map((f) => f.id).concat(up.id) }); ivInvoice(body, id); } catch (ex) { ivFail(ex); }
  });
  $("#iv-read", body)?.addEventListener("click", async () => {
    try {
      const p = await ivPost(`invoices/${inv.id}/read`);
      for (const r of p.rows) { tbody.insertAdjacentHTML("beforeend", row({ product_id: r.product_id, name: r.name, code: r.code, qty: r.qty, unit_price: r.unit_price })); wire(tbody.lastElementChild); }
      toast(`${p.rows.length} line(s) read. Check them, then Save.`);
    } catch (ex) { ivFail(ex); }
  });
  $("#iv-mail", body)?.addEventListener("click", async () => {
    try {
      const t = await ivApi(`invoices/${inv.id}/credit-text`);
      const d = modal("Credit request", `<p class="small">Copy this into an email to the vendor${t.to ? ` (${esc(t.to)})` : ""}.</p>
        <label>Subject<input readonly value="${esc(t.subject)}"></label><textarea readonly rows="12">${esc(t.body)}</textarea>
        <div class="actions"><button class="btn primary" id="iv-copy">Copy</button>${t.to ? `<a class="btn ghost" href="mailto:${esc(t.to)}?subject=${encodeURIComponent(t.subject)}&body=${encodeURIComponent(t.body)}">Open in email</a>` : ""}</div>`, { wide: true });
      $("#iv-copy", d).addEventListener("click", () => navigator.clipboard?.writeText(`${t.subject}\n\n${t.body}`).then(() => toast("Copied")));
    } catch (ex) { ivFail(ex); }
  });
  $("#iv-got", body)?.addEventListener("click", async () => {
    try { await ivPost(`invoices/${inv.id}/credit`, { state: "received" }); ivInvoice(body, id); } catch (ex) { ivFail(ex); }
  });
}

/* ---------- From Cash Out: local purchases, wastage and staff meals ---------- */
async function ivLocal(body, _id, start = "", end = "") {
  const [r, { products }] = await Promise.all([ivApi("local", { start, end }), ivApi("products")]);
  body.innerHTML = `<div class="actions"><a class="btn small ghost" href="${ivHref("waste")}">Waste and staff meals</a></div>
    <h2>Local purchases from Cash Out</h2>
    <p class="small muted">Things bought in a store during the day, entered in Cash Out. Give each one a purchase category (and the product and
      quantity when it is a stock item) so the food cost is right. You are reminded after ${esc(r.unassigned_days || "a few")} days.</p>
    ${ivRange("iv-lr", r.start, r.end)}
    ${ivTable(["Day", "Store", "Amount", "Category", ""], r.rows.map((x) => `<tr class="${x.assigned ? "" : "iv-todo"}"><td>${esc(niceDate(x.day))}</td>
      <td><b>${esc(x.vendor)}</b><div class="small muted">${esc(x.description)} · ${esc(x.by)}${x.no_receipt ? " · no receipt" : ""}</div></td>
      <td>${esc(ivMoney(x.amount))}</td><td>${x.assigned ? esc(x.category) + (x.item_id ? ` · ${esc(ivNum(x.qty))} ${esc(x.unit)}` : "") : '<span class="badge iv-warn">To assign</span>'}</td>
      <td><button class="btn small ${x.assigned ? "ghost" : "primary"}" data-as="${esc(x.id)}">${x.assigned ? "Change" : "Assign"}</button></td></tr>`), "No local purchases in these dates.")}`;
  ivOnRange(body, "iv-lr", (a, b) => ivLocal(body, "", a, b));
  body.querySelectorAll("[data-as]").forEach((b) => b.addEventListener("click", () => {
    const x = r.rows.find((y) => y.id === b.dataset.as);
    ckForm(`${x.vendor}: ${money(x.amount)}`, `
      <label>Purchase category<select name="cat">${ivOpts(r.categories, x.category || "")}</select></label>
      <label>Product (if it is a stock item)<select name="p">${ivOpts(Object.fromEntries(products.map((p) => [p.id, p.name])), x.item_id || "", "—")}</select></label>
      <label>Quantity bought<input name="qty" inputmode="decimal" value="${esc(ivNum(x.qty))}"></label>
      <label>Unit<input name="unit" maxlength="30" value="${esc(x.unit || "")}" placeholder="kg, L, each…"></label>`,
    "Save", async (f) => {
      await ivPut(`local/${x.id}`, { category: f.cat.value, product_id: f.p.value || null, qty: ivNumOrNull(f, "qty"), unit: ivVal(f, "unit") });
      ivLocal(body, "", r.start, r.end);
    });
  }));
}

async function ivWaste(body, _id, start = "", end = "") {
  const [r, { products }, { recipes }] = await Promise.all([ivApi("waste", { start, end }), ivApi("products"), ivApi("recipes", { kind: "prep" })]);
  const items = products.map((p) => [`product:${p.id}`, p.name]).concat(recipes.map((x) => [`recipe:${x.id}`, `${x.name} (prep)`]));
  body.innerHTML = `<p><a href="${ivHref("local")}">‹ Cash Out</a></p><h2>Waste and staff meals from Cash Out</h2>
    <p class="small muted">Lines whose item has the same name as a product or prep item are linked by themselves. Link the others so their
      value uses the current cost and they count in the food cost variance.</p>
    ${ivRange("iv-wr", r.start, r.end)}
    <div class="stats"><div class="stat"><b>${esc(ivMoney(r.total))}</b><span>Waste and staff meals</span></div>
      <div class="stat"><b>${r.unlinked}</b><span>Not linked</span></div></div>
    ${ivTable(["Day", "Item", "Qty", "Reason", "Value", ""], r.rows.map((x) => `<tr><td>${esc(niceDate(x.day))}</td>
      <td><b>${esc(x.item)}</b>${x.kind === "staff_meal" ? ' <span class="badge">Staff meal</span>' : ""}<div class="small muted">${esc(x.by)}</div></td>
      <td>${esc(ivNum(x.qty))} ${esc(x.unit)}</td><td>${esc(x.reason)}</td><td>${esc(ivMoney(x.value))}</td>
      <td><button class="btn small ${x.linked ? "ghost" : "primary"}" data-ln="${esc(x.id)}">${x.linked ? "Linked" : "Link"}</button></td></tr>`), "Nothing in these dates.")}`;
  ivOnRange(body, "iv-wr", (a, b) => ivWaste(body, "", a, b));
  body.querySelectorAll("[data-ln]").forEach((b) => b.addEventListener("click", () => {
    const x = r.rows.find((y) => y.id === b.dataset.ln);
    ckForm(`Link ${x.item}`, `<label class="span2">Product or prep item<select name="it">${ivOpts(Object.fromEntries(items), x.item_id ? `${x.item_kind}:${x.item_id}` : "", "— not linked —")}</select></label>
      <label>Quantity<input name="qty" inputmode="decimal" value="${esc(ivNum(x.qty))}"></label><label>Unit<input name="unit" maxlength="30" value="${esc(x.unit)}"></label>`,
    "Save", async (f) => {
      const [kind, id] = (f.it.value || ":").split(":");
      await ivPut(`waste/${x.id}`, { item_kind: kind, item_id: id || null, qty: ivNumOrNull(f, "qty"), unit: ivVal(f, "unit") });
      ivWaste(body, "", r.start, r.end);
    });
  }));
}

/* ---------- Transfers between locations ---------- */
async function ivTransfers(body) {
  const [t, { products }] = await Promise.all([ivApi("transfers"), ivApi("products")]);
  const brandProducts = products.filter((p) => p.brand_wide);
  body.innerHTML = `<div class="actions">${t.locations.length ? '<button class="btn primary small" id="iv-send">Send stock to another location</button>' : ""}</div>
    <p class="small muted">Stock moves at the sending location's current cost. The receiving location checks what arrived.</p>
    ${ivTable(["Date", "From → to", "Items", "Value", "State", ""], t.transfers.map((x) => `<tr><td>${esc(niceDate(x.day))}</td>
      <td>${esc(x.from)} → ${esc(x.to)}<div class="small muted">${esc(x.sent_by)}${x.note ? ` · ${esc(x.note)}` : ""}</div></td>
      <td class="small">${x.lines.map((l) => `${esc(l.name)}: ${esc(ivNum(l.qty))}${l.received != null && l.received !== l.qty ? ` (got ${esc(ivNum(l.received))})` : ""} ${esc(l.unit)}`).join("<br>")}</td>
      <td>${esc(ivMoney(x.value))}</td><td>${x.status === "in_transit" ? '<span class="badge iv-warn">On its way</span>' : `Received ${esc(x.received_day)}${x.difference ? ' <span class="badge iv-bad">Difference</span>' : ""}`}</td>
      <td>${x.status === "in_transit" && x.direction === "in" ? `<button class="btn small primary" data-rec="${esc(x.id)}">Check it in</button>` : ""}</td></tr>`), "No transfers yet.")}`;
  $("#iv-send", body)?.addEventListener("click", () => {
    const d = ckForm("Send stock", `<label>To<select name="to">${ivOpts(Object.fromEntries(t.locations.map((l) => [l.id, l.name])), "")}</select></label>
      <label>Date<input type="date" name="day" value="${esc(IV.home.today)}"></label>
      <div class="span2"><table class="mk-list"><thead><tr><th>Product</th><th>Quantity</th></tr></thead><tbody id="iv-tl"></tbody></table>
        <button class="btn small ghost" type="button" id="iv-tm">More lines</button></div>
      <label class="span2">Note<input name="note" maxlength="500"></label>`, "Send", async (f) => {
      const lines = [...$("#iv-tl", d).querySelectorAll("tr")].map((tr) => ({ product_id: tr.querySelector("select").value, qty: tr.querySelector("input").value.trim() }))
        .filter((l) => l.product_id && l.qty);
      if (!lines.length) throw new Error("Add the items sent");
      await ivPost("transfers", { to_id: f.to.value, day: f.day.value, lines, note: ivVal(f, "note") });
      toast("Sent: the other location checks it in");
      ivTransfers(body);
    }, { wide: true });
    const more = () => $("#iv-tl", d).insertAdjacentHTML("beforeend", Array.from({ length: 4 }, () =>
      `<tr><td><select aria-label="Product">${ivOpts(Object.fromEntries(brandProducts.map((p) => [p.id, `${p.name} (${p.count_unit})`])), "", "—")}</select></td>
       <td><input inputmode="decimal" size="6" aria-label="Quantity"></td></tr>`).join(""));
    more();
    $("#iv-tm", d).addEventListener("click", more);
  });
  body.querySelectorAll("[data-rec]").forEach((b) => b.addEventListener("click", () => {
    const x = t.transfers.find((y) => y.id === b.dataset.rec);
    ckForm(`Check in from ${x.from}`, `${x.lines.map((l, i) => `<label>${esc(l.name)} (sent ${esc(ivNum(l.qty))} ${esc(l.unit)})
      <input name="r${i}" inputmode="decimal" value="${esc(ivNum(l.qty))}"></label>`).join("")}
      <label>Arrived on<input type="date" name="day" value="${esc(IV.home.today)}"></label>`, "Save", async (f) => {
      await ivPost(`transfers/${x.id}/receive`, { received: x.lines.map((_, i) => Number(ivVal(f, `r${i}`) || 0)), day: f.day.value });
      ivTransfers(body);
    });
  }));
}

/* ---------- Food cost ---------- */
async function ivFoodCost(body, countId = "") {
  const [fc, { periods }] = await Promise.all([ivApi("food-cost", countId ? { count_id: countId } : {}), ivApi("periods")]);
  const nav = `<div class="actions"><a class="btn small ghost" href="${ivHref("prep")}">Prep usage</a><a class="btn small ghost" href="${ivHref("extras")}">Extras and yields</a>
    <a class="btn small ghost" href="${ivHref("waste")}">Waste</a></div>`;
  if (fc.empty) { body.innerHTML = `${nav}<div class="table-wrap"><div class="empty">${esc(fc.message)}</div></div>`; return; }
  const tile = (v, label, sub = "") => `<div class="stat"><b>${v}</b><span>${esc(label)}</span>${sub ? `<small>${sub}</small>` : ""}</div>`;
  body.innerHTML = `${nav}
    <label>Period <select id="iv-per">${periods.map((p) => `<option value="${esc(p.count_id)}" ${p.count_id === fc.close_count ? "selected" : ""}>${esc(niceDate(p.start))} to ${esc(niceDate(p.end))}</option>`).join("")}</select></label>
    <h2>${esc(niceDate(fc.start))} to ${esc(niceDate(fc.end))} <span class="small muted">(${fc.days} days, ${fc.method === "average" ? "average cost" : "latest price"})</span> ${ivBadge(fc.status)}</h2>
    <div class="stats">${tile(esc(ivMoney(fc.sales)), "Net sales", fc.sales_breakdown ? "" : "some days total only")}
      ${tile(esc(ivPct(fc.actual_pct)), "Actual food cost", esc(ivMoney(fc.actual)))}
      ${tile(esc(ivPct(fc.theoretical_pct)), "Theoretical", esc(ivMoney(fc.theoretical)))}
      ${tile(esc(fc.target != null ? ivPct(fc.target) : "—"), "Target")}
      ${tile(esc(ivMoney(fc.variance)), "Variance", fc.variance_pts != null ? esc(fc.variance_pts.toFixed(1) + " points") : "")}
      ${tile(esc(ivMoney(fc.waste)), "Recorded waste")}${tile(esc(ivMoney(fc.unexplained)), "Not explained")}</div>
    <p class="small">Opening stock ${esc(ivMoney(fc.opening))} + purchases ${esc(ivMoney(fc.purchases))} + transfers in ${esc(ivMoney(fc.transfers_in))}
      − transfers out ${esc(ivMoney(fc.transfers_out))} − closing stock ${esc(ivMoney(fc.closing))} = <b>${esc(ivMoney(fc.actual))}</b> food used.
      ${fc.in_transit ? ` ${esc(ivMoney(fc.in_transit))} is still on its way from another location.` : ""}</p>
    ${fc.unmapped.length ? `<p class="note warn small">${fc.unmapped.length} sold item(s) have no recipe, so the theoretical cost leaves them out:
      ${esc(fc.unmapped.slice(0, 8).map((u) => u.name).join(", "))}. <a href="${ivHref("items")}">Match them</a>.</p>` : ""}
    <h3>By category</h3>${ivTable(["Category", "Actual", "Actual %", "Theoretical", "Target", ""], fc.categories.map((c) => `<tr><td>${esc(c.category)}</td>
      <td>${esc(ivMoney(c.actual))}</td><td>${esc(ivPct(c.actual_pct))}</td><td>${esc(ivMoney(c.theoretical))}</td><td>${esc(c.target != null ? ivPct(c.target) : "")}</td><td>${ivBadge(c.status)}</td></tr>`))}
    <h3>Products: used against the recipes</h3>${ivTable(["Product", "Actual use", "Recipes", "Waste", "Extras", "Variance", "Not explained"],
      fc.products.slice(0, 60).map((r) => `<tr class="${Math.abs(r.unexplained_value) >= 5 ? "iv-todo" : ""}"><td><b>${esc(r.name)}</b>${r.critical ? ' <span class="badge iv-bad">Critical</span>' : ""}</td>
      <td>${esc(ivNum(r.actual_use))} ${esc(r.unit)}</td><td>${esc(ivNum(r.theoretical_use))}</td><td>${esc(ivNum(r.waste))}</td><td>${esc(ivNum(r.extras))}</td>
      <td>${esc(ivNum(r.variance_units))} · ${esc(ivMoney(r.variance_value))}</td><td>${esc(ivMoney(r.unexplained_value))}</td></tr>`))}
    <h3>Menu items</h3>${ivTable(["Item", "Sold", "Net sales", "Recipe cost", "Cost %"], fc.items.map((x) => `<tr><td>${esc(x.name)}</td><td>${esc(ivNum(x.qty))}</td>
      <td>${esc(ivMoney(x.net))}</td><td>${esc(ivMoney(x.cost))}</td><td>${esc(ivPct(x.cost_pct))}</td></tr>`), "No sales item by item in this period.")}
    <div class="actions"><button class="btn small ghost" data-dl="variance">Products (Excel)</button><button class="btn small ghost" data-dl="items">Menu items (Excel)</button>
      <button class="btn small ghost" data-pdf="variance">Print (PDF)</button></div>`;
  $("#iv-per", body).addEventListener("change", (e) => { location.hash = ivHref("food-cost", e.target.value); });
  body.querySelectorAll("[data-dl]").forEach((b) => b.addEventListener("click", () => ivDownload(`reports/${b.dataset.dl}`, { count_id: fc.close_count, format: "xlsx" })));
  body.querySelectorAll("[data-pdf]").forEach((b) => b.addEventListener("click", () => ivDownload(`reports/${b.dataset.pdf}`, { count_id: fc.close_count, format: "pdf" })));
}

async function ivPrep(body, _id, start = "", end = "") {
  const r = await ivApi("prep", { start, end });
  const sug = { lower: "Prepare less", higher: "Prepare more" };
  body.innerHTML = `<p><a href="${ivHref("food-cost")}">‹ Food cost</a></p><h2>Prep usage</h2>
    <p class="small muted">From the Prep Count Sheet: what was prepared (Made), used, left over and wasted, against what the sales say was needed.</p>
    ${ivRange("iv-pr", r.start, r.end)}
    ${ivTable(["Prep item", "Prepared", "Used", "Recipes say", "Left over", "Wasted", "Over-prepared", "Suggestion"], r.rows.map((x) => `<tr>
      <td><b>${esc(x.name)}</b><div class="small muted">${esc(x.unit)} · ${x.days} day(s)${x.recipe ? "" : " · no recipe linked"}</div></td>
      <td>${esc(ivNum(x.prepared))}</td><td>${esc(ivNum(x.used))}</td><td>${esc(x.theoretical_use == null ? "—" : ivNum(x.theoretical_use))}</td>
      <td>${esc(ivNum(x.left_over))}</td><td>${esc(ivNum(x.wasted))}</td><td>${esc(ivNum(x.over_prepared))}</td>
      <td>${x.par_suggestion ? `<span class="badge iv-warn">${esc(sug[x.par_suggestion])}</span>` : ""}${x.ran_out_days ? `<div class="small">Ran out ${x.ran_out_days} day(s)</div>` : ""}</td></tr>`),
    "No Prep Count Sheet entries in these dates.")}`;
  ivOnRange(body, "iv-pr", (a, b) => ivPrep(body, "", a, b));
}

async function ivExtras(body) {
  const h = IV.home, m = h.meta;
  const [ev, { products }, rec] = await Promise.all([ivApi("events"), ivApi("products"), h.sees_costs ? ivApi("recipes", { kind: "prep" }) : { recipes: [] }]);
  body.innerHTML = `${h.manages ? `<p><a href="${ivHref("food-cost")}">‹ Food cost</a></p>` : ""}
    <div class="actions"><button class="btn primary small" id="iv-ex">Extra product used</button><button class="btn small" id="iv-y">Prep batch yield</button></div>
    <p class="small muted">Record extra product used on purpose (extra portions, a promotion) so it is not counted as unexplained, and the real
      yield of prep batches. A batch far below its recipe yield sends an alert.</p>
    ${ivTable(["Date", "What", "Item", "Qty", "Reason", "By"], ev.events.map((e) => `<tr><td>${esc(niceDate(e.day))}</td><td>${e.kind === "extra" ? "Extra use" : "Yield"}</td>
      <td>${esc(e.item)}</td><td>${esc(ivNum(e.qty))} ${esc(e.unit)}${e.batches ? ` from ${esc(ivNum(e.batches))} batch(es)` : ""}</td><td>${esc(e.reason)}</td><td>${esc(e.by)}</td></tr>`), "Nothing recorded in the last 30 days.")}`;
  $("#iv-ex", body).addEventListener("click", () => ckForm("Extra product used", `
    <label class="span2">Product<select name="p">${ivOpts(Object.fromEntries(products.map((p) => [p.id, p.name])), "")}</select></label>
    <label>Quantity<input name="qty" inputmode="decimal" required></label><label>Unit<input name="unit" maxlength="30" placeholder="kg, each…"></label>
    <label>Reason<select name="reason">${ivOpts(m.extra_reasons, "extra_portions")}</select></label><label>Date<input type="date" name="day" value="${esc(h.today)}"></label>`,
  "Save", async (f) => {
    await ivPost("events", { kind: "extra", item_id: f.p.value, qty: Number(ivVal(f, "qty")), unit: ivVal(f, "unit"), reason: f.reason.value, day: f.day.value });
    ivExtras(body);
  }));
  $("#iv-y", body).addEventListener("click", () => ckForm("Prep batch yield", `
    <label class="span2">Prep recipe<select name="r">${ivOpts(Object.fromEntries(rec.recipes.map((r) => [r.id, `${r.name} (makes ${ivNum(r.yield_qty)} ${r.yield_unit})`])), "")}</select></label>
    <label>Batches made<input name="batches" inputmode="decimal" value="1"></label><label>Amount it actually made<input name="qty" inputmode="decimal" required></label>
    <label>Unit<input name="unit" maxlength="30"></label><label>Date<input type="date" name="day" value="${esc(h.today)}"></label>`,
  "Save", async (f) => {
    const r = await ivPost("events", { kind: "yield", item_id: f.r.value, qty: Number(ivVal(f, "qty")), unit: ivVal(f, "unit"), batches: Number(ivVal(f, "batches") || 1), day: f.day.value });
    if (r.note) toast(`Yield low: ${r.note}. The manager is told.`, true);
    ivExtras(body);
  }));
}

/* ---------- Suggested order (optional) ---------- */
async function ivSuggest(body, vendorId = "") {
  const { vendors } = await ivApi("vendors");
  const active = vendors.filter((v) => v.active);
  body.innerHTML = `<p><a href="${ivHref("products")}">‹ Products</a></p><h2>Suggested order</h2>
    <p class="small muted">Worked out from what was used since the last count, the pars and safety stock you set, and the stock at the last count.
      The order is still placed with the vendor by hand (or with the Digital Order Sheet).</p>
    <div class="actions"><select id="iv-v">${ivOpts(Object.fromEntries(active.map((v) => [v.id, v.name])), vendorId, "Choose the vendor")}</select>
      <label>Busier or quieter (%)<input id="iv-boost" inputmode="decimal" size="5" value="0"></label><button class="btn small" id="iv-go">Show</button></div><div id="iv-sg"></div>`;
  const show = async () => {
    const v = $("#iv-v", body).value;
    if (!v) return;
    try {
      const s = await ivApi("suggest", { vendor_id: v, boost: $("#iv-boost", body).value || 0 });
      $("#iv-sg", body).innerHTML = `<p class="small">For the delivery of ${esc(niceDate(s.delivery))}${s.next_delivery ? `, until ${esc(niceDate(s.next_delivery))}` : ""}.
        ${s.last_count ? `Stock from the count of ${esc(niceDate(s.last_count))}.` : "No count yet."} ${s.note ? `<b>${esc(s.note)}</b>` : ""}</p>
        ${ivTable(["Product", "Code", "On hand", "Par", "Suggested", "Cost"], s.rows.map((r) => `<tr><td>${esc(r.name)}</td><td>${esc(r.code)}</td>
          <td>${esc(ivNum(r.on_hand))} ${esc(r.count_unit)}</td><td>${esc(ivNum(r.par))}</td><td><b>${r.suggested}</b> ${esc(r.unit)}</td><td>${esc(ivMoney(r.cost))}</td></tr>`),
        "No products of this vendor have pars or use yet.")}<p><b>Total ${esc(ivMoney(s.total))}</b></p>`;
    } catch (ex) { ivFail(ex); }
  };
  $("#iv-go", body).addEventListener("click", show);
  if (vendorId) show();
}

/* ---------- Reports ---------- */
async function ivReports(body, kind = "summary") {
  const names = { summary: "Food cost by period", variance: "Variance by product (last period)", items: "Menu items (last period)", prep: "Prep usage",
    purchases: "Purchases", prices: "Price changes", deliveries: "Delivery problems", waste: "Waste and staff meals", value: "Inventory value",
    transfers: "Transfers", certs: "Certificates", counts: "Count corrections" };
  body.innerHTML = `<div class="actions"><select id="iv-rk">${ivOpts(names, kind)}</select></div>
    ${ivRange("iv-rr", daysAgo(90), today())}
    <div class="actions"><button class="btn small ghost" data-f="csv">CSV</button><button class="btn small ghost" data-f="xlsx">Excel</button><button class="btn small ghost" data-f="pdf">PDF</button></div>
    <div id="iv-rep"></div>`;
  const params = () => ({ start: $("#iv-rr-s", body).value, end: $("#iv-rr-e", body).value });
  const show = async () => {
    try {
      const r = await ivApi(`reports/${$("#iv-rk", body).value}`, params());
      $("#iv-rep", body).innerHTML = `<h2>${esc(r.title)}</h2>` + ivTable(r.header, r.rows.map((row) =>
        `<tr>${row.map((v) => `<td>${esc(typeof v === "number" ? ivNum(v) : v ?? "")}</td>`).join("")}</tr>`), "Nothing in these dates.");
    } catch (ex) { ivFail(ex); }
  };
  $("#iv-rk", body).addEventListener("change", show);
  $("#iv-rr-go", body).addEventListener("click", show);
  body.querySelectorAll("[data-f]").forEach((b) => b.addEventListener("click", () => ivDownload(`reports/${$("#iv-rk", body).value}`, { ...params(), format: b.dataset.f })));
  show();
}

/* ---------- Alerts (with who saw them and what was done) ---------- */
async function ivAlerts(body, _id, st = "open") {
  const m = IV.home.meta;
  const { alerts } = await ivApi("alerts", { state: st });
  body.innerHTML = `<div class="actions"><select id="iv-as">${ivOpts({ open: "Open", done: "Done", all: "All" }, st)}</select></div>
    ${alerts.length ? alerts.map((a) => `<div class="card iv-alert ${a.urgent ? "iv-urgent" : ""}">
      <div class="iv-card-h"><b>${esc(a.kind_name)}</b>${a.urgent ? ' <span class="badge iv-bad">Urgent</span>' : ""}<span class="small muted">${esc(a.at)}</span></div>
      <p>${esc(a.message)}</p>
      ${a.detail?.menu_items?.length ? `<p class="small muted">In: ${esc(a.detail.menu_items.join(", "))}</p>` : ""}
      ${a.state === "done" ? `<p class="small">Done by ${esc(a.acted_by)} ${esc(a.acted)}${a.reason ? ` · ${esc(a.reason_name)}` : ""}${a.note ? ` · ${esc(a.note)}` : ""}</p>` : ""}
      <div class="actions">${a.link ? `<a class="btn small ghost" href="#${esc(a.link)}">Open</a>` : ""}
        ${a.state === "open" ? `<button class="btn small primary" data-done="${a.id}">Done</button>` : `<button class="btn small ghost" data-re="${a.id}">Open again</button>`}
        <span class="small muted">Seen by ${a.seen_count}</span></div></div>`).join("") : '<div class="table-wrap"><div class="empty">No alerts.</div></div>'}`;
  $("#iv-as", body).addEventListener("change", (e) => ivAlerts(body, "", e.target.value));
  alerts.filter((a) => !a.seen).forEach((a) => ivPost(`alerts/${a.id}`, { action: "seen" }).catch(() => {}));
  body.querySelectorAll("[data-done]").forEach((b) => b.addEventListener("click", () => {
    const a = alerts.find((x) => String(x.id) === b.dataset.done);
    const needs = ["extra_use", "less_use", "stock", "variance"].includes(a.kind);
    ckForm("What was done", `${needs ? `<label class="span2">Reason<select name="reason">${ivOpts(m.extra_reasons, "")}</select></label>` : ""}
      <label class="span2">Note<textarea name="note" rows="2" maxlength="500"></textarea></label>`, "Done", async (f) => {
      await ivPost(`alerts/${a.id}`, { action: "done", reason: f.reason ? f.reason.value : "", note: ivVal(f, "note") });
      ivAlerts(body, "", st);
    });
  }));
  body.querySelectorAll("[data-re]").forEach((b) => b.addEventListener("click", async () => {
    try { await ivPost(`alerts/${b.dataset.re}`, { action: "reopen" }); ivAlerts(body, "", st); } catch (ex) { ivFail(ex); }
  }));
}

async function ivNotices(body) {
  const { notices } = await ivApi("notices");
  body.innerHTML = notices.length ? notices.map((n) => `<div class="card iv-alert ${n.read ? "muted" : ""}"><p>${esc(n.message)}</p>
    <div class="small muted">${esc(boWhen(n.created_at))}${n.link ? ` · <a href="#${esc(n.link)}">Open</a>` : ""}</div></div>`).join("")
    : '<div class="table-wrap"><div class="empty">No notices.</div></div>';
  if (notices.some((n) => !n.read)) ivPost("notices/read").catch(() => {});
}

/* ---------- Settings and targets ---------- */
async function ivSettings(body) {
  const [s, t, { recipes }] = await Promise.all([ivApi("settings"), ivApi("targets"), ivApi("recipes", { kind: "menu" })]);
  const b = s.brand, l = s.location, e = s.effective, corp = s.corporate;
  const num = (k, label, scope = "brand") => `<label>${esc(label)}<input name="${k}" inputmode="decimal" value="${esc(ivNum(scope === "brand" ? b[k] : l[k]))}"
    ${scope === "brand" && !corp ? "disabled" : ""} ${scope === "location" ? `placeholder="Brand: ${esc(ivNum(b[k]))}"` : ""}></label>`;
  body.innerHTML = `<h2>This location</h2>
    <form id="iv-ls" class="grid card iv-box" novalidate>
      <p class="span2 small muted">Leave a box empty to use the brand's setting.</p>
      ${num("price_abs", "Price alert from ($ change)", "location")}${num("price_pct", "Price alert from (% change)", "location")}
      ${num("unassigned_days", "Remind about local purchases after (days)", "location")}${num("invoice_days", "Remind about unchecked invoices after (days)", "location")}
      ${num("over_prep_days", "Over-prepared alert after (days in a row)", "location")}
      <label>Costing method<select name="costing" ${b.location_costing || corp ? "" : "disabled"}>${ivOpts({ "": `Brand (${b.costing})`, latest: "Latest price", average: "Average cost" }, l.costing || "")}</select></label>
      <label class="check"><input type="checkbox" name="pars_on" ${e.pars_on ? "checked" : ""}> Use pars and order-day reminders</label>
      <label class="span2">Storage areas (one per line, in walking order)<textarea name="storage" rows="4">${esc((l.storage || b.storage).join("\n"))}</textarea></label>
      <div class="actions span2"><span class="grow"></span><button class="btn primary" type="submit">Save</button></div></form>
    <h2>Brand settings</h2>${corp ? "" : '<p class="small muted">Set by Corporate.</p>'}
    <form id="iv-bs" class="grid card iv-box" novalidate>
      ${num("count_pct", "Count far from expected (%)")}${num("critical_pct", "…for critical items (%)")}
      ${num("usage_pct", "Extra ingredient use (%)")}${num("usage_critical_pct", "…for critical items (%)")}
      ${num("variance_pts", "Actual vs theoretical (points)")}${num("yield_pct", "Prep yield below recipe (%)")}
      ${num("price_abs", "Price alert from ($)")}${num("price_pct", "Price alert from (%)")}
      ${num("target", "Food cost target (%)")}${num("warn", "Warning above target (points)")}${num("urgent", "Urgent above target (points)")}
      <label>Weekly count day<select name="weekly_day" ${corp ? "" : "disabled"}>${ivOpts(Object.fromEntries(ivDays.map((d, i) => [String(i), d])), String(b.weekly_day))}</select></label>
      <label>Costing method<select name="costing" ${corp ? "" : "disabled"}>${ivOpts({ latest: "Latest price", average: "Average cost" }, b.costing)}</select></label>
      <label class="check"><input type="checkbox" name="location_costing" ${b.location_costing ? "checked" : ""} ${corp ? "" : "disabled"}> Locations choose their costing method</label>
      <label class="check"><input type="checkbox" name="monthly" ${b.monthly ? "checked" : ""} ${corp ? "" : "disabled"}> Monthly count</label>
      <label class="check"><input type="checkbox" name="quarterly" ${b.quarterly ? "checked" : ""} ${corp ? "" : "disabled"}> Quarterly count</label>
      <label class="check"><input type="checkbox" name="local_recipes" ${b.local_recipes ? "checked" : ""} ${corp ? "" : "disabled"}> Locations add their own recipes</label>
      <label class="span2">Purchase categories (one per line)<textarea name="categories" rows="4" ${corp ? "" : "disabled"}>${esc(b.categories.join("\n"))}</textarea></label>
      ${corp ? '<div class="actions span2"><span class="grow"></span><button class="btn primary" type="submit">Save the brand settings</button></div>' : ""}</form>
    <h2>Food cost targets</h2>
    ${ivTable(["For", "Target", "Warning", "Urgent", ""], t.targets.map((x) => `<tr><td>${x.here_only ? "This location" : "Brand"}${x.category ? ` · ${esc(x.category)}` : ""}${x.recipe ? ` · ${esc(x.recipe)}` : ""}</td>
      <td>${esc(ivPct(x.pct))}</td><td>+${esc(ivNum(x.warn))}</td><td>+${esc(ivNum(x.urgent))}</td>
      <td>${corp ? `<button class="btn small ghost" data-rm="${x.id}">Remove</button>` : ""}</td></tr>`), "No targets yet.")}
    ${corp ? '<button class="btn small" id="iv-tg">Set a target</button>' : '<p class="small muted">Targets are set by Corporate.</p>'}`;
  const lines = (v) => v.split("\n").map((x) => x.trim()).filter(Boolean);
  $("#iv-ls", body).addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = ev.target.elements;
    const values = { price_abs: ivVal(f, "price_abs"), price_pct: ivVal(f, "price_pct"), unassigned_days: ivVal(f, "unassigned_days"),
      invoice_days: ivVal(f, "invoice_days"), over_prep_days: ivVal(f, "over_prep_days"), pars_on: f.pars_on.checked };
    const st = lines(f.storage.value);
    values.storage = st.join("\n") === b.storage.join("\n") ? null : st;
    if (!f.costing.disabled) values.costing = f.costing.value;
    try { await ivPut("settings", { scope: "location", values }); toast("Saved"); } catch (ex) { ivFail(ex); }
  });
  $("#iv-bs", body).addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = ev.target.elements;
    const values = Object.fromEntries(["count_pct", "critical_pct", "usage_pct", "usage_critical_pct", "variance_pts", "yield_pct", "price_abs",
      "price_pct", "target", "warn", "urgent"].map((k) => [k, ivVal(f, k)]));
    Object.assign(values, { weekly_day: f.weekly_day.value, costing: f.costing.value, location_costing: f.location_costing.checked,
      monthly: f.monthly.checked, quarterly: f.quarterly.checked, local_recipes: f.local_recipes.checked, categories: lines(f.categories.value) });
    try { await ivPut("settings", { scope: "brand", values }); toast("Brand settings saved"); } catch (ex) { ivFail(ex); }
  });
  $("#iv-tg", body)?.addEventListener("click", () => ckForm("Set a food cost target", `
    <label class="check span2"><input type="checkbox" name="here"> This location only (else the whole brand)</label>
    <label>Category (optional)<select name="cat">${ivOpts(b.categories, "", "— all food —")}</select></label>
    <label>Menu item (optional)<select name="r">${ivOpts(Object.fromEntries(recipes.map((r) => [r.id, r.name])), "", "—")}</select></label>
    <label>Target (%)<input name="pct" inputmode="decimal" required></label><span></span>
    <label>Warning when over by (points)<input name="warn" inputmode="decimal" value="1"></label>
    <label>Urgent when over by (points)<input name="urgent" inputmode="decimal" value="2"></label>`, "Save", async (f) => {
    await ivPut("targets", { here_only: f.here.checked, category: f.cat.value, recipe_id: f.r.value || null, pct: Number(ivVal(f, "pct")),
      warn: Number(ivVal(f, "warn") || 1), urgent: Number(ivVal(f, "urgent") || 2) });
    ivSettings(body);
  }));
  body.querySelectorAll("[data-rm]").forEach((btn) => btn.addEventListener("click", async () => {
    const x = t.targets.find((y) => String(y.id) === btn.dataset.rm);
    if (!confirm("Remove this target?")) return;
    try {
      await ivPut("targets", { here_only: x.here_only, category: x.category, recipe_id: x.recipe_id, pct: null });
      ivSettings(body);
    } catch (ex) { ivFail(ex); }
  }));
}
