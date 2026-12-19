/* Digital Order Sheet (Phase 1 Task Management, module 6). Uses the helpers in app.js, ckForm and
   ckChecked from checklist.js and boQ, boWhen, boLocName, boKeepTabInView, boImages, boOpenFile
   from branding-orders.js.
   No supplier website is connected: the manager places the order by hand with the supplier and
   types their order number in. Products and invoice lines can be uploaded from CSV, Excel or PDF.
   Staff: count their categories. Managers: the whole order, sending, receiving, invoices.
   Owners and Corporate: the product list, pars, price alerts and every location compared. */
"use strict";

const OS = { st: null, loc: null, home: null, preview: null, hist: { start: "", end: "", archived: false } };
const OS_ICON = { count: "🧮", submitted: "📤", shortage: "📦", price: "💲", invoice_missing: "🧾",
  special_late: "⏳", request: "✉️" };

views["order-sheet"] = viewOrderSheet;
viewOrderSheet.module = true;

const osFail = (ex) => toast(ex.message, true);
const osApi = (path, o = {}) => api(`/api/order-sheet/${path}${path.includes("?") ? "&" : "?"}${boQ({ location_id: OS.loc, ...o })}`);
const osSend = (method, path, body) => api(`/api/order-sheet/${path}`, { method, body: { location_id: OS.loc, ...(body || {}) } });
const osPost = (path, body) => osSend("POST", path, body);
const osPut = (path, body) => osSend("PUT", path, body);
const osHref = (...p) => "#order-sheet/" + [OS.loc].concat(p).filter((x) => x !== undefined && x !== "").map(encodeURIComponent).join("/");
const osN = (v) => (v ? ` <span class="count">${v}</span>` : "");
const osNum = (v) => (v == null || v === "" ? "" : String(Math.round(Number(v) * 100) / 100));
const osMoney = (v) => (v == null ? "" : "$" + Number(v).toFixed(2));
const osStatus = (o) => `<span class="badge os-s-${esc(o.status)}">${esc(o.status_name)}</span>`;
async function osDownload(path, o = {}) {
  try {
    const res = await osApi(path, o);
    const name = (res.headers.get("content-disposition") || "").match(/filename="([^"]+)"/)?.[1] || "order";
    const href = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href, download: name });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(href), 60000);
  } catch (ex) { osFail(ex); }
}
async function osUpload(file, kind) {
  let blob = file;
  if (kind === "photo" || (file.type || "").startsWith("image/")) {
    try { blob = boBlob(await shrinkImage(file, 1800, "image/jpeg", 3_000_000)); } catch (_) { /* as it is */ }
  }
  if (blob.size > 8_000_000) throw new Error("The file is larger than 8 MB");
  const res = await fetch(`/api/order-sheet/files?${boQ({ location_id: OS.loc, kind, name: file.name || "" })}`, {
    method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": blob.type || "application/octet-stream" }, body: blob,
  }).catch(() => { throw new Error("Uploading needs the internet"); });
  const j = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(j.detail || "The file could not be sent");
  return j;
}
async function osReadFile(path, file) {
  if (file.size > 4_000_000) throw new Error("The file is larger than 4 MB");
  const res = await fetch(`/api/order-sheet/${path}?${boQ({ location_id: OS.loc, filename: file.name })}`, {
    method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": "application/octet-stream" }, body: file,
  }).catch(() => { throw new Error("Uploading needs the internet"); });
  const j = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(j.detail || "The file could not be read");
  return j;
}

/* ---------- The page ---------- */
async function viewOrderSheet(box, loc = "", page = "", id = "") {
  const st = OS.st = await api("/api/order-sheet/status");
  if (!st.locations.length) {
    box.innerHTML = `<div class="crumbs"><a href="#task-management">Task Management</a> › Digital Order Sheet</div>
      <div class="page-head"><h1>Digital Order Sheet</h1></div><div class="table-wrap"><div class="empty">The Digital Order Sheet is not
      turned on at any of your locations. ${state.me.is_admin ? "Turn it on in Task Management." : "Ask an admin to turn it on."}</div></div>`;
    return;
  }
  if (loc && st.locations.some((l) => l.id === loc)) OS.loc = loc;
  else if (!st.locations.some((l) => l.id === OS.loc)) OS.loc = st.locations[0].id;
  OS.home = await osApi("home");
  const h = OS.home;
  const pages = { "": osHomePage, home: osHomePage, order: osOrder, alerts: osAlerts };
  const tabs = [["home", "Orders"]];
  if (h.sees_par) { Object.assign(pages, { products: osProducts, history: osHistory }); tabs.push(["products", "Products"]); }
  if (h.manages) {
    Object.assign(pages, { invoices: osInvoices, invoice: osInvoice, claims: osClaims, settings: osSettings });
    tabs.push(["invoices", "Invoices" + osN(h.review)], ["claims", "Claims" + osN(h.claims)], ["history", "History"]);
  }
  if (h.owns) {
    Object.assign(pages, { prices: osPrices, import: osImport, overview: osOverview });
    tabs.push(["prices", "Price alerts" + osN(h.price_alerts)], ["overview", "All locations"]);
  }
  if (h.manages) tabs.push(["settings", "Settings"]);
  tabs.push(["alerts", "Alerts" + osN(h.unread)]);
  const key = page in pages ? page : "";
  const active = { "": "home", order: "home", invoice: "invoices", import: "products" }[key] ?? key;
  const picker = st.locations.length > 1 ? `<select id="os-pick" aria-label="Location">${st.locations.map((l) =>
    `<option value="${esc(l.id)}" ${l.id === OS.loc ? "selected" : ""}>${esc(boLocName(l))}</option>`).join("")}</select>` : `<span class="muted">${esc(boLocName(h.location))}</span>`;
  box.innerHTML = `<div class="crumbs"><a href="#task-management">Task Management</a> › Digital Order Sheet</div>
    <div class="page-head"><h1>Digital Order Sheet</h1>${picker}<span class="badge role-${esc(h.role)}">${esc(h.role_name)}</span></div>
    <div class="tabs" role="tablist">${tabs.map(([k, v]) => `<a role="tab" href="${osHref(k)}" class="${k === active ? "active" : ""}">${v}</a>`).join("")}</div>
    <div id="os-body"></div>`;
  boKeepTabInView(box);
  $("#os-pick", box)?.addEventListener("change", (e) => { location.hash = "#order-sheet/" + e.target.value; });
  await pages[key]($("#os-body", box), id);
}

/* ---------- Orders (home) ---------- */
function osOrderCard(o) {
  return `<a class="card os-card" href="${osHref("order", o.id)}"><div class="os-card-h"><b>Order #${o.number}</b>${osStatus(o)}
    ${o.late ? '<span class="badge os-bad">Late delivery</span>' : ""}${o.short ? `<span class="badge os-bad">${o.short} short</span>` : ""}</div>
    <div class="small muted">${o.status === "counting" ? `Started ${esc(o.started)} by ${esc(o.started_by)} · ${o.counted} of ${o.lines} counted`
      : `Sent ${esc(o.submitted)} by ${esc(o.submitted_by)} · ${o.ordered} products`}${o.supplier_order_no ? ` · supplier no. ${esc(o.supplier_order_no)}` : ""}
      ${o.delivery_day ? ` · delivery ${esc(o.delivery_day)}` : ""}${o.received ? ` · received ${esc(o.received)}` : ""}${o.invoices ? ` · 🧾 ${o.invoices}` : ""}</div></a>`;
}

async function osHomePage(body) {
  const h = OS.home;
  let html = "";
  if (!h.has_products) {
    html += `<div class="table-wrap"><div class="empty">${h.owns ? `No products yet. Add them in <a href="${osHref("products")}">Products</a>, or
      <a href="${osHref("import")}">upload your list</a> from CSV, Excel or PDF.` : "The owner has not set up the product list yet."}</div></div>`;
  }
  if (!h.manages && h.my_categories.length) html += `<p class="small">You count: <b>${esc(h.my_categories.join(", "))}</b>.</p>`;
  html += `<h2>Order being counted</h2>${h.open ? osOrderCard(h.open)
    : `<div class="table-wrap"><div class="empty">No order is being counted.${h.manages && h.has_products ? ' <button class="btn primary small" id="os-start">Start an order</button>' : ""}</div></div>`}`;
  if (h.manages) {
    const todo = [[h.review, "invoices", "invoice(s) to review"], [h.claims, "claims", "shortage(s) to claim"],
      [h.requests, "products", "product request(s)"], [h.price_alerts, "prices", "price change(s)"]].filter((x) => x[0]);
    if (todo.length) html += `<div class="stats">${todo.map(([n, p, w]) => `<a class="stat" href="${osHref(p)}"><b>${n}</b><span>${esc(w)}</span></a>`).join("")}</div>`;
    if (h.low_supplies?.length) {
      html += `<h2>Low supplies from the Cleaning Schedule</h2><div class="card os-box"><ul class="small">${h.low_supplies.map((s) =>
        `<li>${esc(s.product)} <span class="muted">· ${esc(s.by)} · ${esc(s.when)}</span></li>`).join("")}</ul></div>`;
    }
  }
  if (h.recent.length) html += `<h2>Recent orders</h2>${h.recent.map(osOrderCard).join("")}`;
  if (!h.sees_par && !h.open) html += `<p class="small muted">When the manager starts an order, the products you count show here.</p>`;
  body.innerHTML = html;
  $("#os-start", body)?.addEventListener("click", async () => {
    try { const o = await osPost("orders"); location.hash = osHref("order", o.id); } catch (ex) { osFail(ex); }
  });
}

/* ---------- One order ---------- */
function osLine(ln, o, h) {
  const counting = o.status === "counting";
  const unit = ln.order_unit;
  const qty = counting ? ln.order_qty : ln.final;
  const last = ln.last || {};
  return `<div class="card os-line${ln.short ? " os-short" : ""}" data-line="${esc(ln.id)}">
    <div class="os-line-h"><b>${esc(ln.name)}</b><span class="grow"></span>${ln.special ? `<span class="badge os-special">${esc(ln.special_name)}</span>` : ""}
      ${ln.short_before ? `<span class="badge os-bad" title="Short on the last order">Short last time: ${esc(osNum(ln.short_before))}</span>` : ""}</div>
    <div class="small muted">${ln.code ? `#${esc(ln.code)} · ` : ""}${esc(ln.supplier)} · counted in ${esc(ln.unit)}${ln.case_size > 1 ? ` · ${esc(osNum(ln.case_size))} a case` : ""}
      ${h.sees_par && last.day ? ` · last order ${esc(last.day)}: ${esc(osNum(last.qty))}${last.received != null && last.received !== last.qty ? ` (got ${esc(osNum(last.received))})` : ""}${last.price ? ` at ${esc(osMoney(last.price))}` : ""}` : ""}</div>
    <div class="os-grid">
      ${h.sees_par ? `<div class="os-num"><span class="small muted">Par</span><b>${esc(osNum(ln.par) || "—")}</b></div>` : ""}
      <label>On hand (${esc(ln.unit)})<input name="on_hand" inputmode="decimal" value="${esc(osNum(ln.on_hand))}" ${ln.may_count ? "" : "disabled"} aria-label="On hand ${esc(ln.name)}"></label>
      ${h.sees_par ? `<div class="os-num os-order"><span class="small muted">Order</span><b>${qty == null ? "—" : esc(osNum(qty))}</b><span class="small">${esc(unit)}${ln.split ? " (split)" : ""}</span></div>` : ""}
      ${!counting ? `<div class="os-num"><span class="small muted">Received</span><b>${ln.received == null ? "—" : esc(osNum(ln.received))}</b></div>` : ""}
    </div>
    ${ln.counted_by ? `<div class="small muted">Counted by ${esc(ln.counted_by)} · ${esc(ln.counted_when)}</div>` : ""}
    ${ln.qty != null ? `<div class="small">Changed from ${esc(osNum(ln.suggested) || "0")}: ${esc(ln.qty_reason)}</div>` : ""}
    ${ln.split ? `<div class="small">Split case: ${esc(ln.split_reason)}</div>` : ""}
    ${ln.expected_day && ln.received == null ? `<div class="small">Expected by ${esc(ln.expected_day)}</div>` : ""}
    ${ln.corrections.map((c) => `<div class="small">⚠️ ${esc(c.type_name)}${c.note ? ": " + esc(c.note) : ""} <span class="muted">· ${esc(c.by)} · ${esc(boWhen(c.at))}</span>
      ${c.photos.length ? `<span class="cl-photos">${c.photos.map((p) => `<img class="cl-thumb" alt="Photo" data-bo-src="${esc(p.url)}" data-open="${esc(p.url)}">`).join("")}</span>` : ""}</div>`).join("")}
    <div class="actions">
      ${counting && h.manages ? '<button class="btn small ghost" data-do="qty">Change quantity</button><button class="btn small ghost" data-do="split">Split case</button>' : ""}
      ${ln.may_receive ? '<button class="btn small primary" data-do="receive">Receive</button>' : ""}
    </div></div>`;
}

async function osOrder(body, id) {
  const o = await osApi(`orders/${encodeURIComponent(id)}`);
  const h = OS.home;
  const groups = {};
  o.lines.forEach((ln) => (groups[ln.category || "Other"] ||= []).push(ln));
  let html = `<p><a href="${osHref("home")}">‹ Orders</a></p>
    <div class="card os-box"><div class="os-card-h"><h2>Order #${o.number}</h2>${osStatus(o)}${o.late ? '<span class="badge os-bad">Late delivery</span>' : ""}</div>
      <p class="small muted">Started ${esc(o.started)} by ${esc(o.started_by)}${o.submitted ? ` · sent ${esc(o.submitted)} by ${esc(o.submitted_by)}` : ""}${o.received ? ` · received ${esc(o.received)} by ${esc(o.received_by)}` : ""}</p>
      ${o.status === "counting" ? `<p class="small">${o.lines.filter((x) => x.on_hand != null || x.qty != null).length} of ${o.lines.length} counted.${o.blocking.length && h.manages ? ` Still to count: ${esc(o.blocking.slice(0, 8).join(", "))}${o.blocking.length > 8 ? "…" : ""}` : ""}</p>` : ""}
      ${o.status !== "counting" && h.sees_par ? `<p class="small note">Place this order yourself with the supplier (on their website or by phone), then enter the supplier's order number here.
        No supplier website is connected to this app.</p>
        <p>Supplier order no.: <b>${esc(o.supplier_order_no || "not entered yet")}</b>${o.delivery_day ? ` · delivery ${esc(o.delivery_day)}` : ""}</p>` : ""}
      <div class="actions">
        ${o.may_submit ? '<button class="btn primary small" id="os-submit">Send the order</button>' : ""}
        ${o.may_place ? '<button class="btn small" id="os-placed">Enter the supplier order number</button>' : ""}
        ${o.may_receive ? '<button class="btn small" id="os-received">Delivery received</button>' : ""}
        ${h.sees_par ? '<button class="btn small ghost" id="os-pdf">Print the order</button><button class="btn small ghost" id="os-csv">Download (CSV)</button>' : ""}
        ${o.may_reopen ? '<button class="btn small ghost" id="os-reopen">Reopen</button>' : ""}
        ${h.manages && o.status !== "counting" ? `<a class="btn small ghost" href="${osHref("invoices")}" id="os-inv">Upload the invoice</a>` : ""}
      </div>
      ${o.reopened.map((r) => `<p class="small muted">Reopened by ${esc(r.by)}: ${esc(r.reason)}</p>`).join("")}
    </div>`;
  if (o.invoices.length) {
    html += `<h2>Invoices</h2><div class="card os-box"><ul class="small">${o.invoices.map((i) => `<li><a href="${osHref("invoice", i.id)}">${esc(i.number || "Invoice")}</a>
      · ${esc(i.when)} · ${i.status === "matched" ? `${i.exceptions} exception(s)` : "lines not entered"}${i.review ? " · <b>to review</b>" : ""}</li>`).join("")}</ul></div>`;
  }
  if (!o.lines.length) html += `<div class="table-wrap"><div class="empty">${h.sees_par ? "No products on this order." : "None of your categories are on this order."}</div></div>`;
  for (const [cat, lines] of Object.entries(groups)) html += `<h2 class="os-cat">${esc(cat)}</h2>${lines.map((ln) => osLine(ln, o, h)).join("")}`;
  html += `<h2>Notes</h2><div class="card os-box">${o.notes.map((n) => `<p class="small">${esc(n.text)} <span class="muted">· ${esc(n.by)} · ${esc(boWhen(n.at))}</span></p>`).join("") || '<p class="small muted">No notes.</p>'}
    <button class="btn small ghost" id="os-note">Add a note</button></div>`;
  body.innerHTML = html;
  boImages(body);
  body.querySelectorAll("img[data-open]").forEach((i) => i.addEventListener("click", () => boOpenFile(i.dataset.open, "photo.jpg")));
  const again = () => osOrder(body, id).catch(osFail);
  body.querySelectorAll("[data-line]").forEach((card) => osBindLine(card, o.lines.find((x) => x.id === card.dataset.line), o, again));
  $("#os-submit", body)?.addEventListener("click", async () => {
    if (!confirm("Send the order? It is locked once sent.")) return;
    try { const r = await osPost(`orders/${o.id}/submit`); toast(`Sent: ${r.products} products. Now place it with the supplier.`); again(); } catch (ex) { osFail(ex); }
  });
  $("#os-placed", body)?.addEventListener("click", () => ckForm("Placed with the supplier", `
    <label>Supplier's order number<input name="no" maxlength="60" required value="${esc(o.supplier_order_no)}"></label>
    <label>Delivery day<input type="date" name="day" value="${esc(o.delivery_day)}"></label>`, "Save", async (f) => {
    await osPut(`orders/${o.id}/placed`, { supplier_order_no: f.no.value.trim(), delivery_day: f.day.value || null });
    again();
  }));
  $("#os-received", body)?.addEventListener("click", async () => {
    if (!confirm("Close the delivery? Products you did not change count as received in full (special orders stay open).")) return;
    try {
      const r = await osPost(`orders/${o.id}/received`);
      toast(r.short ? `${r.short} product(s) short: the owner is told` : "Received in full");
      again();
    } catch (ex) { osFail(ex); }
  });
  $("#os-reopen", body)?.addEventListener("click", () => ckForm("Reopen the order", `<label class="span2">Why?<input name="reason" maxlength="300" required></label>`,
    "Reopen", async (f) => { await osPost(`orders/${o.id}/reopen`, { reason: f.reason.value.trim() }); again(); }));
  $("#os-pdf", body)?.addEventListener("click", () => osDownload(`orders/${o.id}/pdf`));
  $("#os-csv", body)?.addEventListener("click", () => osDownload(`orders/${o.id}/csv`));
  $("#os-inv", body)?.addEventListener("click", (e) => { e.preventDefault(); osNewInvoice(o.id); });
  $("#os-note", body).addEventListener("click", () => ckForm("Note", `<label class="span2">Note<textarea name="text" rows="3" maxlength="1000" required></textarea></label>`,
    "Save", async (f) => { await osPost(`orders/${o.id}/note`, { text: f.text.value.trim() }); again(); }));
}

function osBindLine(card, ln, o, again) {
  if (!ln) return;
  const input = $("[name=on_hand]", card);
  input.addEventListener("change", async () => {
    try {
      const out = await osPut(`lines/${ln.id}`, { fields: ["on_hand"], on_hand: input.value.trim() || null });
      Object.assign(ln, out);
      const fresh = document.createElement("div");
      fresh.innerHTML = osLine(ln, o, OS.home);
      const node = fresh.firstElementChild;
      card.replaceWith(node);
      osBindLine(node, ln, o, again);
      toast(ln.order_qty != null ? `Order ${osNum(ln.order_qty)} ${ln.order_unit}` : "Saved");
    } catch (ex) { osFail(ex); }
  });
  card.querySelectorAll("[data-do]").forEach((b) => b.addEventListener("click", () => {
    const what = b.dataset.do;
    if (what === "qty") {
      ckForm(`Quantity: ${ln.name}`, `<p class="small muted span2">Suggested: ${esc(osNum(ln.suggested) || "count it first")} ${esc(ln.order_unit)}. Leave blank to use it.</p>
        <label>Quantity (${esc(ln.order_unit)})<input name="qty" inputmode="decimal" value="${esc(osNum(ln.qty))}"></label>
        <label>Reason<input name="reason" maxlength="300" value="${esc(ln.qty_reason)}" placeholder="Event, holiday weekend…"></label>`, "Save", async (f) => {
        await osPut(`lines/${ln.id}`, { fields: ["qty"], qty: f.qty.value.trim() || null, qty_reason: f.reason.value.trim() });
        again();
      });
    } else if (what === "split") {
      ckForm(`Split case: ${ln.name}`, `<p class="small muted span2">Order single ${esc(ln.unit)} instead of full cases. Only for products the owner allows.</p>
        <label class="check span2"><input type="checkbox" name="split" ${ln.split ? "checked" : ""}> Split this case</label>
        <label class="span2">Reason<input name="reason" maxlength="300" value="${esc(ln.split_reason)}"></label>`, "Save", async (f) => {
        await osPut(`lines/${ln.id}`, { fields: ["split"], split: f.split.checked, split_reason: f.reason.value.trim() });
        again();
      });
    } else if (what === "receive") {
      const photos = [];
      const d = ckForm(`Received: ${ln.name}`, `<p class="small muted span2">Ordered ${esc(osNum(ln.final))} ${esc(ln.order_unit)}.</p>
        <label>Quantity received<input name="received" inputmode="decimal" required value="${esc(osNum(ln.received ?? ln.final))}"></label>
        <label>What was wrong<select name="correction"><option value="">Nothing</option>${Object.entries(OS.home.meta.corrections).map(([k, v]) =>
          `<option value="${k}">${esc(v)}</option>`).join("")}</select></label>
        <label class="span2">Note<input name="note" maxlength="300"></label>
        <div class="span2"><div class="os-photos cl-photos"></div><label class="btn small ghost">Add a photo<input type="file" accept="image/*" capture="environment" hidden></label></div>`,
      "Save", async (f) => {
        await osPut(`lines/${ln.id}/receive`, { received: f.received.value.trim(), correction: f.correction.value, note: f.note.value.trim(), photos });
        again();
      });
      $("input[type=file]", d).addEventListener("change", async (e) => {
        for (const file of e.target.files) {
          try {
            const up = await osUpload(file, "photo");
            photos.push(up.id);
            $(".os-photos", d).insertAdjacentHTML("beforeend", `<img class="cl-thumb" alt="Photo" data-bo-src="${esc(up.url)}">`);
            boImages(d);
          } catch (ex) { osFail(ex); }
        }
        e.target.value = "";
      });
    }
  }));
}

/* ---------- Products ---------- */
async function osProducts(body) {
  const h = OS.home;
  const list = await osApi("products");
  const reqs = h.manages ? await osApi("requests") : [];
  body.innerHTML = `<div class="actions">${h.owns ? `<button class="btn primary small" id="os-add">Add a product</button>
      <a class="btn small ghost" href="${osHref("import")}">Upload a list (CSV, Excel or PDF)</a>` : '<button class="btn small" id="os-ask">Ask the owner for a change</button>'}
      <button class="btn small ghost" id="os-tpl">Download the list (Excel)</button></div>
    <p class="small muted">${h.owns ? "You add, rename and remove products. Managers set the pars." : "Only the owner adds, renames or removes products. You can set the pars."}</p>
    ${list.length ? `<div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Product</th><th>Category</th><th class="in-wide">Item code</th><th class="in-wide">Unit</th><th>Par</th><th class="in-wide">Last price</th><th></th></tr></thead><tbody>
      ${list.map((p) => `<tr class="${p.active ? "" : "muted"}"><td><b>${esc(p.name)}</b>${p.special ? ` <span class="badge os-special">${esc(p.special_name)}</span>` : ""}
          <div class="small muted">${esc(p.supplier)}${p.case_size > 1 ? ` · ${esc(osNum(p.case_size))} ${esc(p.unit)} a case` : ""}${p.split_ok ? " · split OK" : ""}${p.active ? "" : " · removed"}</div></td>
        <td>${esc(p.category)}</td><td class="in-wide">${esc(p.code)}</td><td class="in-wide">${esc(p.unit)}</td>
        <td><input class="os-par" data-par="${esc(p.id)}" inputmode="decimal" value="${esc(osNum(p.par))}" aria-label="Par ${esc(p.name)}" ${p.active ? "" : "disabled"}></td>
        <td class="in-wide">${esc(osMoney(p.last_price))}</td>
        <td class="mk-nowrap">${h.owns ? `<button class="btn small ghost" data-edit="${esc(p.id)}">Edit</button>
          <button class="btn small ghost" data-active="${esc(p.id)}">${p.active ? "Remove" : "Bring back"}</button>` : ""}</td></tr>`).join("")}</tbody></table></div>`
      : '<div class="table-wrap"><div class="empty">No products yet.</div></div>'}
    ${reqs.length ? `<h2>Product requests</h2><div class="card os-box"><ul class="small">${reqs.map((r) => `<li>${esc(r.text)} <span class="muted">· ${esc(r.by)} · ${esc(r.when)}</span>
      ${r.state === "open" ? (h.owns ? ` <button class="btn small ghost" data-req="${r.id}" data-state="done">Done</button><button class="btn small ghost" data-req="${r.id}" data-state="declined">Decline</button>` : " · waiting")
        : ` · <b>${esc(r.state)}</b>${r.answer ? ": " + esc(r.answer) : ""}`}</li>`).join("")}</ul></div>` : ""}`;
  $("#os-tpl", body).addEventListener("click", () => osDownload("template", { format: "xlsx" }));
  $("#os-add", body)?.addEventListener("click", () => osProductForm(null, list, body));
  $("#os-ask", body)?.addEventListener("click", () => ckForm("Ask the owner", `<label class="span2">What should change?
    <textarea name="text" rows="3" maxlength="600" required placeholder="Add oat milk, 1L, code 123456…"></textarea></label>`, "Send", async (f) => {
    await osPost("requests", { text: f.text.value.trim() });
    toast("Sent to the owner");
    osProducts(body);
  }));
  body.querySelectorAll("[data-par]").forEach((i) => i.addEventListener("change", async () => {
    try { await osPut(`products/${i.dataset.par}/par`, { par: i.value.trim() || null }); toast("Par saved: it applies from the next order"); } catch (ex) { osFail(ex); }
  }));
  body.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => osProductForm(list.find((x) => x.id === b.dataset.edit), list, body)));
  body.querySelectorAll("[data-active]").forEach((b) => b.addEventListener("click", async () => {
    const p = list.find((x) => x.id === b.dataset.active);
    try { await osPost(`products/${p.id}/active`, { active: !p.active }); osProducts(body); } catch (ex) { osFail(ex); }
  }));
  body.querySelectorAll("[data-req]").forEach((b) => b.addEventListener("click", async () => {
    try { await osPost(`requests/${b.dataset.req}`, { state: b.dataset.state }); osProducts(body); } catch (ex) { osFail(ex); }
  }));
}

function osProductForm(p, list, body) {
  const cats = [...new Set(list.map((x) => x.category).filter(Boolean))];
  ckForm(p ? `Edit ${p.name}` : "Add a product", `
    <label>Name<input name="name" maxlength="200" required value="${esc(p?.name || "")}"></label>
    <label>Category<input name="category" maxlength="80" list="os-cats" value="${esc(p?.category || "")}" placeholder="Frozen, Dairy, Dry goods…"></label>
    <datalist id="os-cats">${cats.map((c) => `<option value="${esc(c)}">`).join("")}</datalist>
    <label>Supplier's item code<input name="code" maxlength="40" value="${esc(p?.code || "")}"></label>
    <label>Supplier<input name="supplier" maxlength="80" value="${esc(p?.supplier || "GFS")}"></label>
    <label>Counted in<input name="unit" maxlength="40" value="${esc(p?.unit || "case")}" placeholder="case, each, bag"></label>
    <label>How many in a case<input name="case_size" inputmode="decimal" value="${esc(osNum(p?.case_size ?? 1))}"></label>
    <label>Par<input name="par" inputmode="decimal" value="${esc(osNum(p?.par))}"></label>
    <label>Type<select name="special">${Object.entries(OS.home.meta.specials).map(([k, v]) => `<option value="${k}" ${(p?.special || "") === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
    <label class="check span2"><input type="checkbox" name="split_ok" ${p?.split_ok ? "checked" : ""}> Can be ordered as a split case</label>`,
  p ? "Save" : "Add", async (f) => {
    const data = { name: f.name.value.trim(), category: f.category.value.trim(), code: f.code.value.trim(), supplier: f.supplier.value.trim(),
      unit: f.unit.value.trim(), case_size: f.case_size.value.trim() || 1, par: f.par.value.trim() || null, special: f.special.value, split_ok: f.split_ok.checked };
    if (p) await osPut(`products/${p.id}`, data);
    else await osPost("products", data);
    osProducts(body);
  }, { wide: true });
}

/* ---------- Import products ---------- */
async function osImport(body) {
  body.innerHTML = `<p><a href="${osHref("products")}">‹ Products</a></p>
    <div class="card os-box"><h2>Upload your product list</h2>
      <p class="small">A CSV file, an Excel file (.xlsx) or a PDF with text in it (for example the order guide you print from your supplier).
        Titles like <b>Product, Category, Item code, Supplier, Unit, Case size, Split, Special, Par</b> are read. Products with the same item code
        (or name) are updated. Nothing is saved until you check the rows.</p>
      <p class="small muted">A photo or a scanned PDF cannot be read.</p>
      <div class="actions ex-files"><span class="small muted">Example file:</span><button class="btn small ghost" type="button" data-osex="xlsx">Excel</button><button class="btn small ghost" type="button" data-osex="csv">CSV</button><button class="btn small ghost" type="button" data-osex="pdf">PDF</button></div>
      <label class="btn primary">Choose a file<input type="file" id="os-file" accept=".csv,.xlsx,.pdf" hidden></label></div>
    <div id="os-prev"></div>`;
  body.querySelectorAll("[data-osex]").forEach((b) => b.addEventListener("click", () => osDownload("template", { format: b.dataset.osex })));
  $("#os-file", body).addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    try { OS.preview = await osReadFile("import/preview", file); osImportPreview($("#os-prev", body)); } catch (ex) { osFail(ex); }
    e.target.value = "";
  });
}

function osImportPreview(box) {
  const p = OS.preview;
  const bad = p.rows.filter((r) => r.problem).length;
  box.innerHTML = `<div class="card os-box"><h2>Check the rows</h2>
    <p class="small">${p.rows.length} rows${bad ? `, <b class="bad-text">${bad} to fix</b> (not ticked)` : ""}.</p>
    ${p.warnings.map((w) => `<p class="small note warn">${esc(w)}</p>`).join("")}
    <div class="bo-scroll"><table class="mk-list"><thead><tr><th>Use</th><th>Product</th><th>Category</th><th>Item code</th><th>Unit</th><th>Case</th><th>Par</th><th>Type</th></tr></thead><tbody>
      ${p.rows.map((r, i) => `<tr><td><input type="checkbox" data-row="${i}" ${r.problem ? "disabled" : "checked"} aria-label="Use ${esc(r.name)}"></td>
        <td><b>${esc(r.name || "—")}</b> ${r.exists ? '<span class="badge">update</span>' : '<span class="badge on">new</span>'}${r.problem ? `<div class="small bad-text">${esc(r.problem)}</div>` : ""}</td>
        <td>${esc(r.category)}</td><td>${esc(r.code)}</td><td>${esc(r.unit)}${r.split_ok ? " (split OK)" : ""}</td><td>${esc(r.case_size)}</td><td>${esc(r.par)}</td>
        <td>${esc(OS.home.meta.specials[r.special] || "")}</td></tr>`).join("")}</tbody></table></div>
    <label class="check"><input type="checkbox" id="os-upd" checked> Update products already on the list</label>
    <div class="actions"><span class="grow"></span><button class="btn primary" id="os-save">Save the ticked rows</button></div></div>`;
  $("#os-save", box).addEventListener("click", async () => {
    const rows = [...box.querySelectorAll("[data-row]:checked")].map((c) => p.rows[Number(c.dataset.row)]);
    if (!rows.length) { osFail(new Error("Tick at least one row")); return; }
    try {
      const r = await osPost("import", { rows, update_existing: $("#os-upd", box).checked });
      toast(`${r.added} added, ${r.updated} updated`);
      location.hash = osHref("products");
    } catch (ex) { osFail(ex); }
  });
}

/* ---------- Invoices ---------- */
async function osNewInvoice(orderId) {
  const h = await osApi("history", {});
  const orders = h.orders.filter((o) => o.status !== "counting");
  const files = [];
  const d = ckForm("Upload an invoice", `<p class="small muted span2">The invoice from the delivery: a PDF or a photo of each page. It is kept with the order.</p>
    <label>Order<select name="order"><option value="">No order</option>${orders.map((o) => `<option value="${esc(o.id)}" ${o.id === orderId ? "selected" : ""}>#${o.number} · ${esc(o.submitted)}</option>`).join("")}</select></label>
    <label>Invoice number<input name="number" maxlength="60"></label>
    <label>Invoice date<input type="date" name="day"></label>
    <div class="span2"><ul class="small os-files"></ul><label class="btn small">Add the PDF or a photo<input type="file" accept="application/pdf,image/*" multiple hidden></label></div>`,
  "Save", async (f) => {
    if (!files.length) throw new Error("Add the invoice file first");
    const inv = await osPost("invoices", { order_id: f.order.value || null, number: f.number.value.trim(), day: f.day.value || null, files });
    location.hash = osHref("invoice", inv.id);
  });
  $("input[type=file]", d).addEventListener("change", async (e) => {
    for (const file of e.target.files) {
      try {
        const up = await osUpload(file, "invoice");
        files.push(up.id);
        $(".os-files", d).insertAdjacentHTML("beforeend", `<li>📄 ${esc(file.name || "photo")}</li>`);
      } catch (ex) { osFail(ex); }
    }
    e.target.value = "";
  });
}

async function osInvoices(body) {
  const q = new URLSearchParams(location.hash.split("?")[1] || "");
  const list = await osApi("invoices");
  body.innerHTML = `<div class="actions"><button class="btn primary small" id="os-up">Upload an invoice</button></div>
    <p class="small muted">Upload the invoice on the day of delivery. If it is not uploaded and checked within 48 hours, the manager is reminded.</p>
    ${list.length ? `<div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Invoice</th><th>Order</th><th>Date</th><th>Lines</th><th>Exceptions</th><th class="in-wide">Total</th></tr></thead><tbody>
      ${list.map((i) => `<tr><td><a href="${osHref("invoice", i.id)}"><b>${esc(i.number || "Invoice")}</b></a>${i.review ? ' <span class="badge os-bad">To review</span>' : ""}</td>
        <td>${i.order_number ? "#" + i.order_number : "—"}</td><td>${esc(i.day)}</td><td>${i.status === "matched" ? i.lines : "not entered"}</td>
        <td class="${i.exceptions ? "bad-text" : ""}">${i.exceptions}</td><td class="in-wide">${esc(osMoney(i.total))}</td></tr>`).join("")}</tbody></table></div>`
      : '<div class="table-wrap"><div class="empty">No invoices yet.</div></div>'}`;
  $("#os-up", body).addEventListener("click", () => osNewInvoice(q.get("order") || ""));
  if (q.get("order")) osNewInvoice(q.get("order"));
}

function osLinesTable(rows) {
  const row = (r = {}) => `<tr><td><input name="code" value="${esc(r.code || "")}" aria-label="Item code"></td>
    <td><input name="name" value="${esc(r.name || "")}" aria-label="Description"></td>
    <td><input name="qty" inputmode="decimal" value="${esc(osNum(r.qty))}" aria-label="Quantity"></td>
    <td><input name="price" inputmode="decimal" value="${esc(osNum(r.price))}" aria-label="Unit price"></td>
    <td>${r.problem ? `<span class="small bad-text">${esc(r.problem)}</span>` : ""}<button type="button" class="btn small ghost" data-del>✕</button></td></tr>`;
  return { row, html: `<div class="bo-scroll"><table class="mk-list os-inv-lines"><thead><tr><th>Item code</th><th>Description</th><th>Qty</th><th>Unit price</th><th></th></tr></thead>
    <tbody>${(rows.length ? rows : [{}, {}, {}]).map(row).join("")}</tbody></table></div>` };
}

async function osInvoice(body, id) {
  const inv = await osApi(`invoices/${encodeURIComponent(id)}`);
  OS.source = inv.read_from || "typed";
  const t = osLinesTable(inv.invoice_lines);
  body.innerHTML = `<p><a href="${osHref("invoices")}">‹ Invoices</a></p>
    <div class="card os-box"><h2>Invoice ${esc(inv.number || "")}</h2>
      <p class="small muted">${inv.order_number ? `Order #${inv.order_number} · ` : "No order · "}${esc(inv.day)} · uploaded by ${esc(inv.by)} · ${esc(inv.when)}${inv.read_from ? ` · lines ${inv.read_from === "typed" ? "typed in" : "read from " + esc(inv.read_from)}` : ""}</p>
      <div class="actions">${inv.files.map((f) => `<button class="btn small ghost" data-file="${esc(f.url)}" data-name="${esc(f.name || "invoice")}">📄 ${esc(f.name || (f.content_type === "application/pdf" ? "PDF" : "Photo"))}</button>`).join("")}</div>
      ${inv.review ? `<p class="note warn small">Flagged for review: the lines were typed in. Check them against the invoice, then mark it reviewed.
        <button class="btn small" id="os-reviewed">Reviewed</button></p>` : ""}</div>
    ${inv.status === "matched" ? `<h2>Exceptions</h2>${inv.exception_list.length ? `<div class="card os-box"><ul class="small">${inv.exception_list.map((e) => `<li>⚠️ ${esc(e.text)}</li>`).join("")}</ul></div>`
      : '<div class="table-wrap"><div class="empty">The invoice matches the order.</div></div>'}
      ${inv.alerts.length ? `<h2>Price changes</h2><div class="card os-box"><ul class="small">${inv.alerts.map((a) => `<li>${esc(a.name)}: ${esc(osMoney(a.old))} → ${esc(osMoney(a.new))}
        (${a.pct > 0 ? "+" : ""}${esc(String(a.pct))}%)${a.impact != null ? ` · about ${esc(osMoney(a.impact))} an order` : ""}</li>`).join("")}</ul></div>` : ""}` : ""}
    <h2>Invoice lines</h2>
    <p class="small muted">Read them from the invoice PDF, from a CSV or Excel file from the supplier, or type them in. A photo cannot be read: type its lines in.</p>
    <div class="actions"><button class="btn small" id="os-readpdf">Read the invoice PDF</button>
      <label class="btn small ghost">Read a CSV, Excel or PDF file<input type="file" id="os-linefile" accept=".csv,.xlsx,.pdf" hidden></label></div>
    <div id="os-warn"></div>
    <form id="os-lines">${t.html}<div class="actions"><button type="button" class="btn small ghost" id="os-addrow">Add a line</button><span class="grow"></span>
      <button class="btn primary">Save and check against the order</button></div></form>`;
  const tbody = $("#os-lines tbody", body);
  const bindDel = () => tbody.querySelectorAll("[data-del]").forEach((b) => { b.onclick = () => b.closest("tr").remove(); });
  const fill = (r) => {
    OS.source = r.source;
    tbody.innerHTML = r.rows.map(t.row).join("");
    $("#os-warn", body).innerHTML = r.warnings.map((w) => `<p class="small note warn">${esc(w)}</p>`).join("");
    bindDel();
    toast(`${r.rows.length} lines read: check them, then save`);
  };
  bindDel();
  body.querySelectorAll("[data-file]").forEach((b) => b.addEventListener("click", () => boOpenFile(b.dataset.file, b.dataset.name)));
  $("#os-addrow", body).addEventListener("click", () => { tbody.insertAdjacentHTML("beforeend", t.row()); bindDel(); });
  $("#os-readpdf", body).addEventListener("click", async () => {
    try { fill(await osPost(`invoices/${inv.id}/read`)); } catch (ex) { osFail(ex); }
  });
  $("#os-linefile", body).addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    try { fill(await osReadFile("invoices/lines/preview", file)); } catch (ex) { osFail(ex); }
    e.target.value = "";
  });
  tbody.addEventListener("input", () => { OS.source = "typed"; }, { once: true });
  $("#os-lines", body).addEventListener("submit", async (e) => {
    e.preventDefault();
    const lines = [...tbody.querySelectorAll("tr")].map((tr) => Object.fromEntries(["code", "name", "qty", "price"].map((k) => [k, $(`[name=${k}]`, tr).value.trim()])))
      .filter((x) => x.code || x.name || x.qty || x.price);
    try {
      await osPut(`invoices/${inv.id}/lines`, { lines, read_from: OS.source || "typed" });
      toast("Saved and checked");
      osInvoice(body, id);
    } catch (ex) { osFail(ex); }
  });
  $("#os-reviewed", body)?.addEventListener("click", async () => {
    try { await osPost(`invoices/${inv.id}/reviewed`); osInvoice(body, id); } catch (ex) { osFail(ex); }
  });
}

/* ---------- Claims ---------- */
async function osClaims(body) {
  const list = await osApi("claims");
  body.innerHTML = `<p class="small muted">Products received short. Ask the supplier for the credit, then mark it received.</p>
    ${list.length ? `<div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Product</th><th>Order</th><th>Ordered</th><th>Received</th><th>Short</th><th></th></tr></thead><tbody>
      ${list.map((c) => `<tr><td><b>${esc(c.name)}</b> <span class="small muted">${esc(c.code)}</span>
        ${c.corrections.filter((x) => x.type).map((x) => `<div class="small">${esc(x.type_name)}${x.note ? ": " + esc(x.note) : ""}</div>`).join("")}</td>
        <td><a href="${osHref("order", c.order_id)}">#${c.number}</a>${c.supplier_order_no ? `<div class="small muted">${esc(c.supplier_order_no)}</div>` : ""}</td>
        <td>${esc(osNum(c.ordered))}</td><td>${esc(osNum(c.received))}</td><td class="bad-text">${esc(osNum(c.short))} ${esc(c.unit)}</td>
        <td><button class="btn small ghost" data-credit="${esc(c.id)}">Credit received</button></td></tr>`).join("")}</tbody></table></div>`
      : '<div class="table-wrap"><div class="empty">No open claims.</div></div>'}`;
  body.querySelectorAll("[data-credit]").forEach((b) => b.addEventListener("click", () => ckForm("Credit received", `<label class="span2">Credit memo number or note
    <input name="reason" maxlength="300"></label>`, "Save", async (f) => {
    await osPost(`lines/${b.dataset.credit}/credited`, { reason: f.reason.value.trim() });
    osClaims(body);
  })));
}

/* ---------- Price alerts ---------- */
async function osPrices(body) {
  const list = await osApi("price-alerts", { all: true });
  body.innerHTML = `<p class="small muted">Prices that changed by more than ${esc(String(OS.home.threshold ?? 5))}% from one invoice to the next. You and Corporate are told.</p>
    ${list.length ? `<div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Product</th><th>Was</th><th>Now</th><th>Change</th><th class="in-wide">An order</th><th></th></tr></thead><tbody>
      ${list.map((a) => `<tr class="${a.state === "open" ? "" : "muted"}"><td><b>${esc(a.name)}</b> <span class="small muted">${esc(a.code)} · ${esc(a.when)}</span></td>
        <td>${esc(osMoney(a.old))}</td><td>${esc(osMoney(a.new))}</td><td class="${a.pct > 0 ? "bad-text" : ""}">${a.pct > 0 ? "+" : ""}${esc(String(a.pct))}%</td>
        <td class="in-wide">${a.impact != null ? esc(osMoney(a.impact)) : "—"}</td>
        <td>${a.state === "open" ? `<button class="btn small ghost" data-ok="${a.id}">Accept</button>` : `<span class="small">✓ ${esc(a.by)}${a.note ? ": " + esc(a.note) : ""}</span>`}</td></tr>`).join("")}</tbody></table></div>`
      : '<div class="table-wrap"><div class="empty">No price changes yet.</div></div>'}`;
  body.querySelectorAll("[data-ok]").forEach((b) => b.addEventListener("click", () => ckForm("Accept the new price", `<label class="span2">Note (optional)<input name="reason" maxlength="300"></label>`,
    "Accept", async (f) => { await osPost(`price-alerts/${b.dataset.ok}`, { reason: f.reason.value.trim() }); osPrices(body); })));
}

/* ---------- History ---------- */
async function osHistory(body) {
  const f = OS.hist;
  const d = await osApi("history", { start: f.start, end: f.end, archived: f.archived });
  body.innerHTML = `<form class="actions os-filter"><label>From<input type="date" name="start" value="${esc(d.start)}"></label>
      <label>To<input type="date" name="end" value="${esc(d.end)}"></label>
      <label class="check"><input type="checkbox" name="archived" ${f.archived ? "checked" : ""}> Include the archive</label>
      <button class="btn small">Show</button><span class="grow"></span><button class="btn small ghost" type="button" id="os-exp">Export (CSV)</button></form>
    <p class="small muted">Orders older than ${OS.home.meta.archive_days} days are archived: kept, never deleted.</p>
    ${d.orders.map(osOrderCard).join("") || '<div class="table-wrap"><div class="empty">No orders in these days.</div></div>'}`;
  $("form", body).addEventListener("submit", (e) => {
    e.preventDefault();
    OS.hist = { start: e.target.start.value, end: e.target.end.value, archived: e.target.archived.checked };
    osHistory(body).catch(osFail);
  });
  $("#os-exp", body).addEventListener("click", () => osDownload("export", { start: d.start, end: d.end }));
}

/* ---------- Settings ---------- */
async function osSettings(body) {
  const s = await osApi("settings");
  const cats = Object.keys(s.counters);
  body.innerHTML = `<form class="card grid os-box" novalidate>
    <h2 class="span2">Who counts each category</h2>
    ${cats.length ? cats.map((c) => `<fieldset class="span2"><legend>${esc(c)}</legend>${s.people.map((p) =>
      `<label class="check"><input type="checkbox" name="c:${esc(c)}" value="${esc(p.id)}" ${s.counters[c].includes(p.id) ? "checked" : ""}> ${esc(p.name)}</label>`).join("") || '<span class="small muted">No staff yet.</span>'}</fieldset>`).join("")
      : '<p class="small muted span2">Add products first: their categories show here.</p>'}
    <h2 class="span2">Alerts</h2>
    <fieldset class="span2"><legend>Send by</legend>${Object.entries(OS.home.meta.channels).map(([k, v]) =>
      `<label class="check"><input type="checkbox" name="channels" value="${k}" ${s.channels.includes(k) ? "checked" : ""} ${k === "app" ? "disabled" : ""}> ${esc(v)}</label>`).join("")}</fieldset>
    <label class="check span2"><input type="checkbox" name="tell_owner" ${s.tell_owner ? "checked" : ""}> Tell the owner each time an order is sent</label>
    <label>Special orders expected within (days)<input type="number" name="special_days" min="1" max="90" value="${s.special_days}"></label>
    <label>Price alert above (%)<input type="number" step="0.5" min="0.5" max="100" name="threshold" value="${s.threshold}" ${s.may_threshold ? "" : "disabled"}></label>
    <p class="error span2" hidden></p>
    <div class="actions span2"><span class="small muted">${s.updated_by_name ? "Last changed by " + esc(s.updated_by_name) : ""}</span><span class="grow"></span><button class="btn primary">Save</button></div></form>`;
  const form = $("form", body);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = $(".error", form);
    err.hidden = true;
    try {
      await osPut("settings", { counters: Object.fromEntries(cats.map((c) => [c, ckChecked(form, "c:" + c)])),
        channels: ["app", ...ckChecked(form, "channels")], tell_owner: form.elements.tell_owner.checked,
        special_days: Number(form.elements.special_days.value), threshold: s.may_threshold ? Number(form.elements.threshold.value) : null });
      toast("Saved");
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  });
}

/* ---------- Every location ---------- */
async function osOverview(body) {
  const d = await api("/api/order-sheet/overview?days=30");
  body.innerHTML = `<p class="small muted">The last 30 days at each of your locations.</p>
    <div class="card bo-scroll"><table class="mk-list"><thead><tr><th>Location</th><th>Orders</th><th>Late</th><th>Short lines</th><th>Open claims</th><th>No invoice</th><th>Price alerts</th></tr></thead><tbody>
    ${d.locations.map((l) => `<tr><td><a href="#order-sheet/${esc(l.id)}"><b>${esc(l.name)}</b></a></td><td>${l.orders}</td><td class="${l.late ? "bad-text" : ""}">${l.late}</td>
      <td>${l.short_lines}</td><td>${l.claims}</td><td class="${l.no_invoice ? "bad-text" : ""}">${l.no_invoice}</td><td>${l.price_alerts}</td></tr>`).join("")}</tbody></table></div>`;
}

/* ---------- Alerts ---------- */
async function osAlerts(body) {
  const rows = await osApi("alerts");
  body.innerHTML = `${rows.some((n) => !n.read) ? '<div class="actions"><span class="grow"></span><button class="btn small ghost" id="os-readall">Mark all read</button></div>' : ""}
    ${rows.length ? `<div class="card"><ul class="sl-alerts">${rows.map((n) => `<li class="${n.read ? "" : "unread"}">
      <span class="sl-alert-ic">${OS_ICON[n.kind] || "🔔"}</span>
      <div><a href="${n.link ? "#" + esc(n.link) : "#"}" data-read="${n.id}">${esc(n.message)}</a>
        <div class="small muted">${esc(boWhen(n.created_at))}${n.email === "sent" ? " · emailed" : ""}${n.text === "sent" ? " · texted" : ""}</div></div></li>`).join("")}</ul></div>`
    : `<div class="table-wrap"><div class="empty">No alerts.</div></div>`}`;
  $("#os-readall", body)?.addEventListener("click", async () => {
    try { await osPost("alerts/read", {}); route(); } catch (ex) { osFail(ex); }
  });
  body.querySelectorAll("[data-read]").forEach((a) => a.addEventListener("click", () => {
    osPost("alerts/read", { ids: [Number(a.dataset.read)] }).catch(() => {});
  }));
}
