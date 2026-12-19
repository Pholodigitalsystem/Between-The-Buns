/* Branding and Corporate Supply Orders (Phase 1 Task Management). Uses the helpers in app.js and
   the form and signature helpers in checklist.js (ckForm, ckChecked, ckSignPad).
   Locations: the catalog (sizes, colours, custom flyers), the order with GST and PST, pickup or
   delivery, their orders with every step, receipt with a signature, problems with photos,
   reorder, repeat orders, the starter kit, size lists and the staff allowed to order.
   Corporate: every order (approve, change, reject, delivery price, each step, parts, proofs,
   cancellation requests, problems), the catalog, stock, reports, budgets and settings.
   The order being built is kept on this device until it is sent. */
"use strict";

const BO = { st: null, loc: null, brand: null, home: null, corp: null, box: null, imgs: new Map(),
  catalog: [], filter: "", search: "", show: "open", corpShow: "attention", corpLoc: "",
  report: null };
const BO_CART = "rds_bo_cart_";
const BO_ICON = { new: "🆕", submitted: "📨", changed: "✏️", approved: "✅", rejected: "⛔", cancelled: "✖️",
  cancel_request: "🙋", cancel_answer: "💬", status: "🚚", delivery_price: "💲", received: "📦",
  problem: "⚠️", proof: "🖨", message: "💬", stock: "📉", confirm: "⏰", repeat: "🔁", setup: "👤", accepted: "👍" };

views["branding-orders"] = viewBranding;
viewBranding.module = true;

const boFail = (ex) => toast(ex.message, true);
const boQ = (o) => new URLSearchParams(Object.entries(o).filter(([, v]) => v !== "" && v != null && v !== false)).toString();
const boPlural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
const boCents = (c) => money((c || 0) / 100);
const boLocName = (l) => `${l.name}${l.city && !l.name.includes(l.city) ? ` (${l.city})` : ""}`;
const boOpt = (choice, size) => [choice, size].filter(Boolean).join(" · ");
const boCorp = () => BO.scope === "c";
const boHref = (...p) => "#branding-orders/" + (boCorp() ? ["c", BO.brand] : [BO.loc]).concat(p)
  .filter((x) => x !== undefined && x !== "").map(encodeURIComponent).join("/");
const boMeta = () => (boCorp() ? BO.corp : BO.home);
const boStatus = (s, name) => `<span class="badge bo-st bo-st-${esc(s)}">${esc(name || boMeta().statuses[s] || s)}</span>`;
function boWhen(iso) {
  if (!iso) return "";
  const d = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z");
  return d.toLocaleString(undefined, { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" });
}

/* ---------- The order being built, kept on this device ---------- */
function boCart() {
  try { return JSON.parse(localStorage.getItem(BO_CART + BO.loc) || "null") || { lines: [] }; } catch (_) { return { lines: [] }; }
}
function boCartPut(c) {
  try { localStorage.setItem(BO_CART + BO.loc, JSON.stringify(c)); } catch (_) { toast("This device's storage is full", true); }
}
function boCartAdd(rows, replace = false) {
  const c = replace ? { lines: [] } : boCart();
  for (const r of rows) {
    if (!(r.qty > 0)) continue;
    const key = JSON.stringify([r.item_id, r.choice || "", r.size || "", r.fields || {}]);
    const same = c.lines.find((x) => JSON.stringify([x.item_id, x.choice || "", x.size || "", x.fields || {}]) === key);
    if (same) same.qty += r.qty; else c.lines.push({ item_id: r.item_id, choice: r.choice || "", size: r.size || "", qty: r.qty, fields: r.fields || {} });
  }
  boCartPut(c);
  return c;
}
const boCartCount = () => boCart().lines.reduce((n, l) => n + (l.qty > 0 ? 1 : 0), 0);

/* ---------- Pictures and files (they need the sign-in, so they are fetched) ---------- */
async function boImages(root) {
  for (const img of root.querySelectorAll("img[data-bo-src]")) {
    const src = img.dataset.boSrc;
    if (BO.imgs.has(src)) { img.src = BO.imgs.get(src); continue; }
    try {
      const res = await api(src);
      const url = URL.createObjectURL(await res.blob());
      BO.imgs.set(src, url);
      img.src = url;
    } catch (_) { img.alt = "📷"; }
  }
}
async function boOpenFile(src, name = "file") {
  try {
    const res = await api(src);
    const href = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href, target: "_blank", rel: "noopener" });
    if (!/^image\/|pdf/.test(res.headers.get("content-type") || "")) a.download = name;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(href), 60000);
  } catch (ex) { boFail(ex); }
}
function boBlob(dataUrl) {
  const [head, b64] = dataUrl.split(",");
  const type = head.match(/data:([^;]+)/)?.[1] || "image/jpeg";
  const bin = atob(b64), arr = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
  return new Blob([arr], { type });
}
/** Photos are made smaller on the phone first; a proof can also be a PDF. */
async function boUpload(file, kind) {
  let blob = file, name = file.name || "photo.jpg";
  if (/^image\//.test(file.type)) {
    try {
      blob = boBlob(await shrinkImage(file, 1600, "image/jpeg", 2_000_000));
      name = name.replace(/\.(png|webp|heic|heif)$/i, ".jpg");
    } catch (_) { /* send it as it is */ }
  }
  if (blob.size > 4_000_000) throw new Error(`${name} is larger than 4 MB`);
  const scope = boCorp() ? { brand_id: BO.brand } : { location_id: BO.loc };
  const res = await fetch(`/api/branding/files?${boQ({ ...scope, kind, name })}`, {
    method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": blob.type || "application/octet-stream" }, body: blob,
  }).catch(() => { throw new Error("Photos need the internet"); });
  const j = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(j.detail || "The file could not be sent");
  return j;
}

/* ---------- The page ---------- */
async function viewBranding(box, scope = "", a = "", b = "", c = "") {
  BO.box = box;
  const st = BO.st = await api("/api/branding/status");
  if (st.is_admin) {
    if (!st.brands.length) return boNone(box, true);
    BO.scope = "c";
    const brand = scope === "c" ? a : "";
    BO.brand = st.brands.some((x) => x.id === brand) ? brand : (st.brands.some((x) => x.id === BO.brand) ? BO.brand : st.brands[0].id);
    BO.corp = await api(`/api/branding/corp?brand_id=${BO.brand}`);
    return boCorpPage(box, scope === "c" ? b : "", scope === "c" ? c : "");
  }
  if (!st.locations.length) return boNone(box, false);
  BO.scope = "loc";
  if (scope && st.locations.some((l) => l.id === scope)) BO.loc = scope;
  else if (!st.locations.some((l) => l.id === BO.loc)) BO.loc = st.locations[0].id;
  BO.home = await api(`/api/branding/home?location_id=${BO.loc}`);
  return boLocPage(box, a, b);
}

function boNone(box, admin) {
  box.innerHTML = `<div class="crumbs"><a href="#task-management">Task Management</a> › Branding Orders</div>
    <div class="page-head"><h1>Branding Orders</h1></div><div class="table-wrap"><div class="empty">Branding Orders
    is not turned on at any ${admin ? "" : "of your "}locations. ${admin ? "Turn it on in Task Management." : "Ask an admin to turn it on."}</div></div>`;
}

function boTabs(tabs, active) {
  return `<div class="tabs" role="tablist">${tabs.map(([k, v]) =>
    `<a role="tab" href="${boHref(k)}" class="${k === active ? "active" : ""}">${v}</a>`).join("")}</div>`;
}
const boN = (v) => v ? ` <span class="count">${v}</span>` : "";

function boKeepTabInView(box) {
  const bar = $(".tabs", box), on = $(".tabs a.active", box);
  if (!bar || !on) return;
  const r = on.getBoundingClientRect(), b = bar.getBoundingClientRect();
  if (r.right > b.right) bar.scrollLeft += r.left - b.left - 16;
}

async function boLocPage(box, page, a) {
  const h = BO.home, can = h.can, st = BO.st;
  const pages = { "": boCatalog, catalog: boCatalog, cart: boCartPage, orders: boOrders, order: boOrder,
    repeat: boRepeat, alerts: boAlerts };
  if (can.manage) Object.assign(pages, { setup: boSetup, spending: boSpending });
  const key = page in pages ? page : "";
  const tabs = [["catalog", "Catalog"], ["cart", "My order" + boN(boCartCount())],
    ["orders", (can.manage ? "Orders" : "My orders") + boN(h.counts.waiting)], ["repeat", "Repeat orders"]];
  if (can.manage) tabs.push(["setup", "Setup"], ["spending", "Spending"]);
  tabs.push(["alerts", "Alerts" + boN(h.counts.alerts)]);
  const active = key === "" ? "catalog" : key === "order" ? "orders" : key;
  const brands = [...new Set(st.locations.map((l) => l.brand_name))];
  const opt = (l) => `<option value="${esc(l.id)}" ${l.id === BO.loc ? "selected" : ""}>${esc(boLocName(l))}</option>`;
  box.innerHTML = `<div class="crumbs"><a href="#task-management">Task Management</a> › Branding Orders</div>
    <div class="page-head"><h1>Branding Orders</h1>
      ${st.locations.length > 1 ? `<select id="bo-loc" aria-label="Location">${brands.length > 1
        ? brands.map((b) => `<optgroup label="${esc(b)}">${st.locations.filter((l) => l.brand_name === b).map(opt).join("")}</optgroup>`).join("")
        : st.locations.map(opt).join("")}</select>` : `<span class="muted">${esc(boLocName(h.location))}</span>`}
      <span class="badge role-${esc(h.role)}">${esc(h.role_name)}</span></div>
    ${can.order ? "" : `<div class="note warn">You can see the catalog and your orders. To order, your manager adds you under <b>Setup</b>.</div>`}
    ${boTabs(tabs, active)}<div id="bo-body"></div>`;
  boKeepTabInView(box);
  $("#bo-loc", box)?.addEventListener("change", (e) => { location.hash = "#branding-orders/" + encodeURIComponent(e.target.value); });
  await pages[key]($("#bo-body", box), a);
}

async function boCorpPage(box, page, a) {
  const c = BO.corp, st = BO.st;
  const pages = { "": boCorpOrders, orders: boCorpOrders, order: boOrder, catalog: boCorpCatalog,
    stock: boStock, reports: boSpending, budgets: boBudgets, settings: boSettings, alerts: boAlerts };
  const key = page in pages ? page : "";
  const tabs = [["orders", "Orders" + boN(c.counts.new + c.counts.cancel + c.counts.problems)], ["catalog", "Catalog"],
    ["stock", "Stock" + boN(c.counts.low_stock)], ["reports", "Reports"], ["budgets", "Budgets"],
    ["settings", "Settings"], ["alerts", "Alerts" + boN(c.counts.alerts)]];
  const active = key === "" ? "orders" : key === "order" ? "orders" : key;
  box.innerHTML = `<div class="crumbs"><a href="#task-management">Task Management</a> › Branding Orders</div>
    <div class="page-head"><h1>Branding Orders</h1>
      ${st.brands.length > 1 ? `<select id="bo-brand" aria-label="Brand">${st.brands.map((b) =>
        `<option value="${esc(b.id)}" ${b.id === BO.brand ? "selected" : ""}>${esc(b.name)}</option>`).join("")}</select>`
        : `<span class="muted">${esc(c.brand.name)}</span>`}
      <span class="badge role-admin">Corporate</span></div>
    ${c.emails.length ? "" : `<div class="note warn">Add the Corporate email addresses under <a href="${boHref("settings")}">Settings</a>
      so every new order is emailed.</div>`}
    ${boTabs(tabs, active)}<div id="bo-body"></div>`;
  boKeepTabInView(box);
  $("#bo-brand", box)?.addEventListener("change", (e) => { location.hash = "#branding-orders/c/" + encodeURIComponent(e.target.value); });
  await pages[key]($("#bo-body", box), a);
}

/* ---------- Catalog (locations) ---------- */
function boStockBadge(state) {
  const names = boMeta().stock_names;
  return state && state !== "in_stock" ? `<span class="badge bo-stock-${esc(state)}">${esc(names[state])}</span>` : "";
}

async function boCatalog(body) {
  const h = BO.home, can = h.can;
  BO.catalog = await api(`/api/branding/catalog?location_id=${BO.loc}`);
  const cats = Object.entries(h.categories).filter(([k]) => BO.catalog.some((i) => i.category === k));
  const chip = (k, v) => `<button class="btn small ${BO.filter === k ? "primary" : "ghost"}" type="button" data-cat="${esc(k)}">${esc(v)}</button>`;
  body.innerHTML = `<div class="bo-bar">
      <input type="search" id="bo-search" placeholder="Search the catalog" value="${esc(BO.search)}" aria-label="Search">
      ${can.order && h.starter_kit ? `<button class="btn small" type="button" id="bo-kit">🎁 New location starter kit</button>` : ""}</div>
    <div class="bo-chips">${chip("", "All")}${BO.catalog.some((i) => i.favourite) ? chip("fav", "★ Favourites") : ""}${cats.map(([k, v]) => chip(k, v)).join("")}</div>
    <div id="bo-items"></div>`;
  const draw = () => {
    const q = BO.search.toLowerCase();
    const rows = BO.catalog.filter((i) => (!BO.filter || (BO.filter === "fav" ? i.favourite : i.category === BO.filter))
      && (!q || `${i.name} ${i.code} ${i.description}`.toLowerCase().includes(q)));
    $("#bo-items", body).innerHTML = rows.length ? `<div class="bo-grid">${rows.map((i) => `<button type="button" class="card bo-item" data-item="${esc(i.id)}">
        <div class="bo-photo">${i.photo ? `<img alt="" data-bo-src="${esc(i.photo)}">` : `<span>${esc(i.category_name.slice(0, 1))}</span>`}</div>
        <div class="bo-item-body"><div class="bo-item-name">${i.favourite ? "★ " : ""}${esc(i.name)}</div>
          <div class="small muted">${esc(i.code ? i.code + " · " : "")}${esc(i.sell_by)}</div>
          <div><b>${esc(i.price)}</b>${i.unit_price ? ` <span class="small muted">(${esc(i.unit_price)} each)</span>` : ""}</div>
          <div>${boStockBadge(i.stock_state)}${i.fields.length ? ` <span class="badge bo-custom">Custom</span>` : ""}</div></div></button>`).join("")}</div>`
      : `<div class="table-wrap"><div class="empty">${BO.catalog.length ? "Nothing matches." : "Corporate has not added any items yet. Ask Corporate to add the item."}</div></div>`;
    boImages(body);
  };
  draw();
  $("#bo-search", body).addEventListener("input", (e) => { BO.search = e.target.value; draw(); });
  body.querySelectorAll("[data-cat]").forEach((b) => b.addEventListener("click", () => { BO.filter = b.dataset.cat; boCatalog(body); }));
  body.addEventListener("click", (e) => {
    const t = e.target.closest("[data-item]");
    if (t) boItemDialog(BO.catalog.find((i) => i.id === t.dataset.item));
  });
  $("#bo-kit", body)?.addEventListener("click", async () => {
    try {
      const r = await api(`/api/branding/starter-kit?location_id=${BO.loc}`);
      if (boCartCount() && !confirm("Put the starter kit in your order? What is already there stays.")) return;
      const c = boCartAdd(r.lines);
      c.kind = "starter";
      boCartPut(c);
      toast(`Starter kit added${r.skipped.length ? `. Not in the catalog any more: ${r.skipped.join(", ")}` : ""}. Check the sizes and quantities.`);
      location.hash = boHref("cart");
    } catch (ex) { boFail(ex); }
  });
}

/** Choose the size, colour or style and the quantity for each (SOP 6). */
function boItemDialog(i) {
  const h = BO.home, can = h.can;
  const stateOf = (choice, size) => i.stock.find((s) => s.choice === choice && s.size === size)?.state;
  const lists = h.size_lists || [];
  const d = modal(i.name, `<div class="bo-detail">
      ${i.photo ? `<div class="bo-photo big"><img alt="" data-bo-src="${esc(i.photo)}"></div>` : ""}
      <div><div class="small muted">${esc(i.category_name)}${i.code ? " · " + esc(i.code) : ""}</div>
        <div><b>${esc(i.price)}</b> per ${esc(i.sell_by)}${i.unit_price ? ` <span class="muted small">(${esc(i.unit_price)} each)</span>` : ""}</div>
        ${i.description ? `<p class="small">${esc(i.description).replace(/\n/g, "<br>")}</p>` : ""}
        <div class="small">${boStockBadge(i.stock_state) || '<span class="ok-text">In stock</span>'}${i.lead_time ? ` · Usually ${esc(i.lead_time)}` : ""}</div>
        ${i.min_qty || i.max_qty ? `<div class="small muted">Order ${i.min_qty ? `at least ${i.min_qty}` : ""}${i.min_qty && i.max_qty ? " and " : ""}${i.max_qty ? `at most ${i.max_qty}` : ""}.</div>` : ""}
        ${i.notes ? `<div class="note small">${esc(i.notes)}</div>` : ""}
        <button class="btn small ghost" type="button" data-fav>${i.favourite ? "★ Favourite" : "☆ Add to favourites"}</button></div></div>
    ${can.order ? `<form class="grid bo-add" novalidate>
      ${i.choices.length ? `<label class="span2">${esc(i.choice_label || "Option")}<select name="choice" required><option value="">Choose…</option>
        ${i.choices.map((c) => `<option>${esc(c)}</option>`).join("")}</select></label>` : ""}
      ${i.sizes.length ? `<fieldset class="span2"><legend>Quantity for each size</legend>
        ${lists.length ? `<label class="small">Fill from a size list <select name="list"><option value="">—</option>${lists.map((l, n) =>
          `<option value="${n}">${esc(l.name)} (${l.people.length})</option>`).join("")}</select></label>` : ""}
        <div class="bo-sizes">${i.sizes.map((s) => `<label><span>${esc(s)}</span><input type="number" min="0" max="100000" inputmode="numeric" name="size" data-size="${esc(s)}" value="">
          <small data-state="${esc(s)}"></small></label>`).join("")}</div>
        <div class="small muted" id="bo-sum"></div></fieldset>`
        : `<label>Quantity (${esc(i.sell_by)})<input type="number" name="qty" min="0" max="100000" inputmode="numeric" value="${i.min_qty || 1}"></label>`}
      ${i.fields.map((f) => `<label class="span2">${esc(f)}<input name="field" data-field="${esc(f)}" maxlength="500" required></label>`).join("")}
      ${i.fields.length ? `<p class="small muted span2">Corporate makes a proof with these details and approves it before printing.</p>` : ""}
      <p class="error span2" hidden></p>
      <div class="actions span2"><span class="grow"></span><button class="btn ghost" type="button" data-close>Close</button>
        <button class="btn primary" type="submit">Add to my order</button></div></form>` : ""}`, { wide: true });
  boImages(d);
  $("[data-close]", d)?.addEventListener("click", () => d.close());
  $("[data-fav]", d).addEventListener("click", async (e) => {
    try {
      i.favourite = !i.favourite;
      await api(`/api/branding/items/${i.id}/favourite?on=${i.favourite}`, { method: "POST" });
      e.target.textContent = i.favourite ? "★ Favourite" : "☆ Add to favourites";
    } catch (ex) { boFail(ex); }
  });
  const form = $("form", d);
  if (!form) return;
  const sum = () => {
    const n = [...form.querySelectorAll("[name=size]")].reduce((t, x) => t + (Number(x.value) || 0), 0);
    if ($("#bo-sum", d)) $("#bo-sum", d).textContent = n ? `${n} in all · ${boCents(n * i.price_cents)}` : "";
    const choice = form.choice?.value || "";
    form.querySelectorAll("[data-state]").forEach((x) => {
      const s = stateOf(choice, x.dataset.state);
      x.textContent = s && s !== "in_stock" ? h.stock_names[s] : "";
      x.className = s === "out" ? "bad-text" : "muted";
    });
  };
  form.addEventListener("input", sum);
  form.choice?.addEventListener("change", sum);
  sum();
  form.list?.addEventListener("change", (e) => {
    const l = lists[Number(e.target.value)];
    if (!l) return;
    form.querySelectorAll("[name=size]").forEach((x) => { x.value = l.people.filter((p) => p.size === x.dataset.size).length || ""; });
    const other = l.people.filter((p) => !i.sizes.includes(p.size));
    sum();
    if (other.length) toast(`Not a size of this item: ${other.map((p) => `${p.name} (${p.size})`).join(", ")}`, true);
  });
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const err = $(".error", form);
    const choice = form.choice?.value || "";
    const fields = Object.fromEntries([...form.querySelectorAll("[data-field]")].map((x) => [x.dataset.field, x.value.trim()]));
    const fail = (m) => { err.textContent = m; err.hidden = false; };
    if (i.choices.length && !choice) return fail(`Choose the ${(i.choice_label || "option").toLowerCase()}`);
    if (Object.values(fields).some((v) => !v)) return fail("Fill in every detail for the flyer");
    const rows = i.sizes.length
      ? [...form.querySelectorAll("[name=size]")].map((x) => ({ item_id: i.id, choice, size: x.dataset.size, qty: Number(x.value) || 0, fields }))
      : [{ item_id: i.id, choice, size: "", qty: Number(form.qty.value) || 0, fields }];
    const total = rows.reduce((t, r) => t + r.qty, 0);
    if (!total) return fail("Enter a quantity");
    if (i.min_qty && total < i.min_qty) return fail(`The smallest order is ${i.min_qty}`);
    if (i.max_qty && total > i.max_qty) return fail(`The largest order is ${i.max_qty}`);
    boCartAdd(rows);
    d.close();
    toast(`${i.name} added to your order`);
    const tab = BO.box.querySelector(`.tabs a[href="${boHref("cart")}"]`);
    if (tab) tab.innerHTML = "My order" + boN(boCartCount());
  });
}

/* ---------- My order: review and submit (SOP 7) ---------- */
async function boCartPage(body) {
  const h = BO.home, can = h.can;
  const c = boCart();
  if (!c.lines.length) {
    body.innerHTML = `<div class="table-wrap"><div class="empty">Your order is empty. Add items from the <a href="${boHref("catalog")}">Catalog</a>${
      can.order && h.starter_kit ? ", or start with the starter kit" : ""}.</div></div>`;
    return;
  }
  if (!BO.catalog.length) BO.catalog = await api(`/api/branding/catalog?location_id=${BO.loc}`);
  const item = (id) => BO.catalog.find((i) => i.id === id);
  const method = c.method || "delivery";
  body.innerHTML = `${c.editing ? `<div class="note warn">You are changing order <b>${esc(c.editing_number || "")}</b>. Sending it replaces what Corporate has.
      <button class="btn small ghost" type="button" id="bo-stop-edit">Stop changing it</button></div>` : ""}
    <div class="card bo-scroll"><table class="bo-lines"><thead><tr><th>Item</th><th class="bo-r">Qty</th><th class="bo-r">Price</th><th class="bo-r">Total</th><th></th></tr></thead>
      <tbody>${c.lines.map((l, n) => { const i = item(l.item_id); return `<tr>
        <td><b>${esc(i ? i.name : "No longer in the catalog")}</b>${boOpt(l.choice, l.size) ? ` <span class="muted">${esc(boOpt(l.choice, l.size))}</span>` : ""}
          ${i ? `<div class="small muted">${esc(i.sell_by)}${boStockBadge(i.stock.find((s) => s.choice === l.choice && s.size === l.size)?.state) ? " · " + boStockBadge(i.stock.find((s) => s.choice === l.choice && s.size === l.size)?.state) : ""}</div>` : ""}
          ${i && i.fields.length ? `<div class="bo-cart-fields">${i.fields.map((k) => `<label class="small">${esc(k)}<input data-cf="${n}" data-key="${esc(k)}"
            value="${esc((l.fields || {})[k] || "")}" maxlength="500"></label>`).join("")}</div>` : ""}</td>
        <td class="bo-r"><input type="number" min="0" max="100000" value="${l.qty}" data-qty="${n}" aria-label="Quantity" class="bo-qty"></td>
        <td class="bo-r">${i ? esc(i.price) : "—"}</td><td class="bo-r">${i ? boCents(l.qty * i.price_cents) : "—"}</td>
        <td><button class="btn small ghost" type="button" data-rm="${n}" aria-label="Remove">✕</button></td></tr>`; }).join("")}</tbody></table></div>
    <form class="card grid bo-pad" id="bo-send" novalidate>
      <fieldset class="span2"><legend>Pickup or delivery</legend>
        <label class="check"><input type="radio" name="how" value="pickup" ${method === "pickup" ? "checked" : ""}> Pickup from head office (no delivery charge)${h.pickup_address ? `: ${esc(h.pickup_address)}` : ""}</label>
        <label class="check"><input type="radio" name="how" value="delivery" ${method === "delivery" ? "checked" : ""}> Delivery: Corporate sets the delivery price and shares it before the order ships</label></fieldset>
      <label class="span2" data-addr ${method === "pickup" ? "hidden" : ""}>Delivery address (if it is not the location)<textarea name="address" rows="2" maxlength="500" placeholder="${esc(h.location.address)}">${esc(c.address || "")}</textarea></label>
      <label>Needed by<input type="date" name="needed_by" value="${esc(c.needed_by || "")}" min="${today()}"></label>
      <label class="span2">Notes for Corporate<textarea name="notes" rows="2" maxlength="2000">${esc(c.notes || "")}</textarea></label>
      <div class="span2" id="bo-review"><p class="muted small">Working out the totals…</p></div>
      <label class="check span2" data-over hidden><input type="checkbox" name="over"> Send it anyway: Corporate decides when it approves the order</label>
      <p class="error span2" hidden></p>
      <div class="actions span2"><button class="btn small ghost" type="button" id="bo-empty">Empty the order</button>
        ${c.editing ? "" : `<button class="btn small ghost" type="button" id="bo-repeat">🔁 Make it a repeat order</button>`}<span class="grow"></span>
        <button class="btn primary" type="submit" ${can.order ? "" : "disabled"}>${c.editing ? "Send the changes" : "Submit the order"}</button></div></form>`;
  const form = $("#bo-send", body);
  const save = () => {
    const cc = boCart();
    Object.assign(cc, { method: form.how.value, address: form.address.value, needed_by: form.needed_by.value, notes: form.notes.value });
    boCartPut(cc);
    return cc;
  };
  let timer;
  const review = async () => {
    const cc = save(), out = $("#bo-review", body);
    try {
      const r = await api("/api/branding/orders/preview", { method: "POST", body: { location_id: BO.loc, lines: cc.lines, method: cc.method } });
      out.innerHTML = `<table class="bo-totals"><tbody>
        <tr><td>Items</td><td class="bo-r">${esc(r.subtotal)}</td></tr>
        <tr><td>Delivery</td><td class="bo-r">${cc.method === "pickup" ? "$0.00" : '<span class="muted small">set by Corporate</span>'}</td></tr>
        ${r.tax_lines.map((t) => `<tr><td>${esc(t.name)} (${esc(t.rate)}%)</td><td class="bo-r">${esc(t.amount)}</td></tr>`).join("")}
        <tr class="bo-total"><td>Total${cc.method === "delivery" ? " before delivery" : ""}</td><td class="bo-r">${esc(r.total)}</td></tr></tbody></table>
        ${r.stock.map((s) => `<div class="note warn small">📦 ${esc(s)}</div>`).join("")}
        ${r.budget.map((s) => `<div class="note warn small">💰 ${esc(s)}</div>`).join("")}`;
      $("[data-over]", body).hidden = !r.budget.length;
    } catch (ex) { out.innerHTML = `<p class="error">${esc(ex.message)}</p>`; }
  };
  review();
  body.querySelectorAll("[data-qty]").forEach((x) => x.addEventListener("input", () => {
    const cc = boCart();
    cc.lines[Number(x.dataset.qty)].qty = Math.max(0, Number(x.value) || 0);
    boCartPut(cc);
    clearTimeout(timer);
    timer = setTimeout(() => boCartPage(body), 700);
  }));
  body.querySelectorAll("[data-cf]").forEach((x) => x.addEventListener("change", () => {
    const cc = boCart(), l = cc.lines[Number(x.dataset.cf)];
    l.fields = { ...(l.fields || {}), [x.dataset.key]: x.value.trim() };
    boCartPut(cc);
  }));
  body.querySelectorAll("[data-rm]").forEach((b) => b.addEventListener("click", () => {
    const cc = boCart();
    cc.lines.splice(Number(b.dataset.rm), 1);
    boCartPut(cc);
    route();
  }));
  form.querySelectorAll("[name=how]").forEach((r) => r.addEventListener("change", () => {
    $("[data-addr]", body).hidden = form.how.value === "pickup";
    review();
  }));
  form.addEventListener("change", save);
  $("#bo-empty", body).addEventListener("click", () => {
    if (!confirm("Empty the whole order?")) return;
    localStorage.removeItem(BO_CART + BO.loc);
    route();
  });
  $("#bo-stop-edit", body)?.addEventListener("click", () => { localStorage.removeItem(BO_CART + BO.loc); route(); });
  $("#bo-repeat", body)?.addEventListener("click", () => boRepeatDialog(save()));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const cc = save(), err = $(".error", form), btn = form.querySelector("[type=submit]");
    err.hidden = true;
    btn.disabled = true;
    const payload = { lines: cc.lines.filter((l) => l.qty > 0), method: cc.method, address: cc.address, needed_by: cc.needed_by || null,
      notes: cc.notes, over_budget_ok: form.over.checked };
    try {
      const o = cc.editing
        ? await api(`/api/branding/orders/${cc.editing}`, { method: "PUT", body: payload })
        : await api("/api/branding/orders", { method: "POST", body: { ...payload, location_id: BO.loc, kind: cc.kind || "order" } });
      localStorage.removeItem(BO_CART + BO.loc);
      toast(cc.editing ? `Order ${o.number} changed` : `Order ${o.number} sent to Corporate`);
      location.hash = boHref("order", o.id);
    } catch (ex) { err.textContent = ex.message; err.hidden = false; btn.disabled = false; }
  });
}

function boRepeatDialog(cc) {
  const next = new Date(Date.now() + 7 * 864e5).toLocaleDateString("en-CA");
  ckForm("Make it a repeat order", `
    <p class="span2 small muted">The same order is placed again on its own, with the prices of that day, and Corporate approves it as usual.</p>
    <label class="span2">Name<input name="name" maxlength="120" placeholder="Gift card envelopes every quarter" required></label>
    <label>Every<select name="every"><option value="1">month</option><option value="3" selected>3 months (quarter)</option>
      <option value="6">6 months</option><option value="12">year</option></select></label>
    <label>First order on<input type="date" name="next" value="${next}" min="${next.slice(0, 8)}01"></label>`, "Save repeat order", async (f) => {
    const r = await api("/api/branding/recurring", { method: "POST", body: { location_id: BO.loc, name: f.name.value, lines: cc.lines.filter((l) => l.qty > 0),
      method: cc.method || "delivery", address: cc.address || "", notes: cc.notes || "", every_months: Number(f.every.value), next_date: f.next.value } });
    toast(`Repeat order saved: first on ${niceDate(r.next_date)}`);
    location.hash = boHref("repeat");
  });
}

/* ---------- Orders: list ---------- */
function boOrderRows(rows, withLoc = false) {
  return rows.length ? `<div class="table-wrap"><table class="bo-list"><thead><tr><th>Order</th>${withLoc ? "<th>Location</th>" : ""}<th>Placed</th>
      <th>Status</th><th class="bo-r">Total</th></tr></thead><tbody>${rows.map((o) => `<tr data-open="${esc(o.id)}" tabindex="0">
      <td><a href="${boHref("order", o.id)}"><b>${esc(o.number)}</b></a>${o.kind === "repeat" ? ' <span class="small muted">🔁</span>' : o.kind === "starter" ? ' <span class="small muted">🎁</span>' : ""}
        <div class="small muted">${esc(o.placed_by_name)} · ${boPlural(o.items, "item")}</div></td>
      ${withLoc ? `<td>${esc(o.location)}</td>` : ""}
      <td class="small">${esc(boWhen(o.placed_at))}${o.needed_by ? `<div class="muted">needed ${esc(niceDate(o.needed_by))}</div>` : ""}</td>
      <td>${boStatus(o.status, o.status_name)}${o.cancel_requested ? ' <span class="badge bo-flag">Cancel requested</span>' : ""}
        ${o.open_problems ? ' <span class="badge bo-flag">Problem</span>' : ""}${o.proofs_waiting ? ' <span class="badge bo-flag">Proof to check</span>' : ""}
        ${o.over_budget ? ' <span class="badge bo-flag">Over budget</span>' : ""}</td>
      <td class="bo-r">${esc(o.total)}</td></tr>`).join("")}</tbody></table></div>`
    : `<div class="table-wrap"><div class="empty">No orders here.</div></div>`;
}
function boWireRows(root) {
  root.querySelectorAll("[data-open]").forEach((tr) => tr.addEventListener("click", (e) => {
    if (e.target.closest("a")) return;
    location.hash = boHref("order", tr.dataset.open);
  }));
}

async function boOrders(body) {
  const seg = (k, v) => `<button class="btn small ${BO.show === k ? "primary" : "ghost"}" type="button" data-show="${k}">${v}</button>`;
  body.innerHTML = `<div class="bo-bar"><div class="seg">${seg("open", "Open")}${seg("done", "Closed and cancelled")}${seg("all", "All")}</div>
    <span class="grow"></span><input type="search" id="bo-q" placeholder="Order number or item" aria-label="Search orders"></div><div id="bo-rows"></div>`;
  const load = async () => {
    const rows = await api(`/api/branding/orders?${boQ({ location_id: BO.loc, show: BO.show, q: $("#bo-q", body).value })}`);
    $("#bo-rows", body).innerHTML = boOrderRows(rows);
    boWireRows(body);
  };
  body.querySelectorAll("[data-show]").forEach((b) => b.addEventListener("click", () => { BO.show = b.dataset.show; boOrders(body); }));
  let t;
  $("#bo-q", body).addEventListener("input", () => { clearTimeout(t); t = setTimeout(load, 400); });
  await load();
}

async function boCorpOrders(body) {
  const c = BO.corp;
  const seg = (k, v) => `<button class="btn small ${BO.corpShow === k ? "primary" : "ghost"}" type="button" data-show="${k}">${v}</button>`;
  body.innerHTML = `<div class="bo-bar"><div class="seg">${seg("attention", "Needs Corporate")}${seg("open", "Open")}${seg("done", "Closed and cancelled")}${seg("all", "All")}</div>
    <select id="bo-floc" aria-label="Location"><option value="">All locations</option>${c.locations.map((l) =>
      `<option value="${esc(l.id)}" ${BO.corpLoc === l.id ? "selected" : ""}>${esc(l.name)}</option>`).join("")}</select>
    <span class="grow"></span><input type="search" id="bo-q" placeholder="Order number or item" aria-label="Search orders"></div>
    <p class="small muted">${c.counts.new ? `<b>${boPlural(c.counts.new, "new order")}</b> to approve. ` : ""}${c.counts.cancel ? `${boPlural(c.counts.cancel, "cancellation request")}. ` : ""}${c.counts.problems ? `${boPlural(c.counts.problems, "problem")} reported.` : ""}</p>
    <div id="bo-rows"></div>`;
  const load = async () => {
    const rows = await api(`/api/branding/orders?${boQ({ brand_id: BO.brand, location_id: BO.corpLoc, show: BO.corpShow, q: $("#bo-q", body).value })}`);
    $("#bo-rows", body).innerHTML = boOrderRows(rows, true);
    boWireRows(body);
  };
  body.querySelectorAll("[data-show]").forEach((b) => b.addEventListener("click", () => { BO.corpShow = b.dataset.show; boCorpOrders(body); }));
  $("#bo-floc", body).addEventListener("change", (e) => { BO.corpLoc = e.target.value; load(); });
  let t;
  $("#bo-q", body).addEventListener("input", () => { clearTimeout(t); t = setTimeout(load, 400); });
  await load();
}

/* ---------- One order ---------- */
async function boOrder(body, id) {
  if (!id) { location.hash = boHref("orders"); return; }
  const o = await api(`/api/branding/orders/${id}`);
  boDrawOrder(body, o);
}

function boDrawOrder(body, o) {
  const can = o.can, corp = boCorp(), meta = boMeta();
  const linesHtml = o.lines.map((l) => `<tr class="${l.state !== "ok" ? "bo-line-" + esc(l.state) : ""}">
      <td><b>${esc(l.name)}</b>${l.option ? ` <span class="muted">${esc(l.option)}</span>` : ""}
        <div class="small muted">${esc(l.code ? l.code + " · " : "")}${esc(l.sell_by)}</div>
        ${Object.entries(l.fields).map(([k, v]) => `<div class="small">${esc(k)}: <b>${esc(v)}</b></div>`).join("")}
        ${Object.keys(l.fields).length ? boProofHtml(o, l) : ""}</td>
      <td class="bo-r">${l.qty}${l.qty_ok !== l.qty ? ` → <b>${l.qty_ok}</b>` : ""}${l.state_name ? `<div class="small bad-text">${esc(l.state_name)}</div>` : ""}</td>
      <td class="bo-r">${esc(l.price)}</td><td class="bo-r">${esc(l.total)}</td>
      <td class="bo-r small">${o.parts.length || l.sent ? `${l.sent} sent${l.to_come ? `<div class="muted">${l.to_come} to come</div>` : ""}` : ""}
        ${corp && l.to_come && o.parts.length && !["closed", "cancelled", "rejected"].includes(o.status) ? `<div><a href="#" class="small" data-rest="${esc(l.id)}">Will not send</a></div>` : ""}</td></tr>`).join("");
  const waiting = [];
  if (can.accept_changes) waiting.push(`<div class="note warn"><b>Corporate changed this order:</b> ${esc(o.change_note)}<br>
      <button class="btn small primary" type="button" data-act="accept">Accept the changes</button>
      <button class="btn small ghost" type="button" data-act="cancel">Cancel the order</button></div>`);
  if (can.answer_cancel) waiting.push(`<div class="note warn"><b>Cancellation requested</b> by ${esc(o.cancel_request.by)}: ${esc(o.cancel_request.reason)}<br>
      <button class="btn small primary" type="button" data-act="cancel-yes">Accept: cancel it</button>
      <button class="btn small ghost" type="button" data-act="cancel-no">Decline</button></div>`);
  if (!corp && o.cancel_request && !o.cancel_request.answer) waiting.push(`<div class="note">🙋 You asked Corporate to cancel this order (${esc(o.cancel_request.reason)}). Waiting for an answer.</div>`);
  if (o.over_budget) waiting.push(`<div class="note warn small">💰 ${esc(o.over_budget)}</div>`);
  if (corp && o.needs_delivery_price && !["rejected", "cancelled"].includes(o.status)) waiting.push(`<div class="note warn">Set the delivery price and share it with the location before the order ships.
      <button class="btn small primary" type="button" data-act="delivery">Set the delivery price</button></div>`);
  const acts = [];
  if (can.review) acts.push(`<button class="btn primary" type="button" data-act="review">Review: approve, change or reject</button>`);
  if (can.process && ["approved", "backordered"].includes(o.status)) acts.push(`<button class="btn" type="button" data-act="preparing">Preparing</button>`);
  if (can.process && o.to_come) acts.push(`<button class="btn primary" type="button" data-act="part">${o.method === "pickup" ? "Ready for pickup" : "Shipped"}${o.parts.length ? " (next part)" : ""}…</button>`);
  if (corp && o.method === "delivery" && !o.needs_delivery_price && !["closed", "cancelled", "rejected"].includes(o.status) && !o.parts.some((p) => p.status !== "ready"))
    acts.push(`<button class="btn small ghost" type="button" data-act="delivery">Change the delivery price</button>`);
  if (can.corp_cancel) acts.push(`<button class="btn small danger-ghost" type="button" data-act="corp-cancel">Cancel the order</button>`);
  if (can.edit) acts.push(`<button class="btn small" type="button" data-act="edit">Change the order</button>`);
  if (can.cancel && !can.accept_changes) acts.push(`<button class="btn small danger-ghost" type="button" data-act="cancel">Cancel the order</button>`);
  if (can.request_cancel) acts.push(`<button class="btn small ghost" type="button" data-act="request-cancel">Request cancellation</button>`);
  if (can.problem) acts.push(`<button class="btn small ghost" type="button" data-act="problem">Report a problem</button>`);
  if (can.reorder) acts.push(`<button class="btn small ghost" type="button" data-act="reorder">Order again</button>`);
  acts.push(`<button class="btn small ghost" type="button" data-act="slip">🖨 Packing slip</button>`);
  body.innerHTML = `<p><a href="${boHref("orders")}">‹ All orders</a></p>
    <div class="bo-head"><h2>Order ${esc(o.number)}</h2>${boStatus(o.status, o.status_name)}
      ${o.kind === "repeat" ? '<span class="badge">🔁 Repeat order</span>' : o.kind === "starter" ? '<span class="badge">🎁 Starter kit</span>' : ""}</div>
    ${waiting.join("")}
    <div class="bo-cols">
      <div class="card bo-pad bo-info"><dl>
        <dt>Location</dt><dd>${esc(o.location)}</dd>
        <dt>Ordered by</dt><dd>${esc(o.placed_by_name)}, ${esc(boWhen(o.placed_at))}</dd>
        <dt>${o.method === "pickup" ? "Pickup" : "Delivery"}</dt><dd>${o.method === "pickup" ? `From head office${o.pickup_address ? `: ${esc(o.pickup_address)}` : ""}` : esc(o.address)}</dd>
        <dt>Needed by</dt><dd>${o.needed_by ? esc(niceDate(o.needed_by)) : "—"}</dd>
        ${o.notes ? `<dt>Notes</dt><dd>${esc(o.notes).replace(/\n/g, "<br>")}</dd>` : ""}
        ${o.reason ? `<dt>Reason</dt><dd>${esc(o.reason)}</dd>` : ""}</dl></div>
      <div class="card bo-pad"><table class="bo-totals"><tbody>
        <tr><td>Items</td><td class="bo-r">${esc(o.subtotal)}</td></tr>
        <tr><td>Delivery</td><td class="bo-r">${o.delivery == null ? '<span class="muted small">set by Corporate before it ships</span>' : esc(o.delivery)}</td></tr>
        ${o.tax_lines.map((t) => `<tr><td>${esc(t.name)} (${esc(t.rate)}%)</td><td class="bo-r">${esc(t.amount)}</td></tr>`).join("")}
        <tr class="bo-total"><td>Total</td><td class="bo-r">${esc(o.total)}</td></tr></tbody></table>
        <p class="small muted">Billed by Corporate through its own billing system.</p></div></div>
    <div class="bo-acts">${acts.join("")}</div>
    <div class="card bo-scroll"><table class="bo-lines"><thead><tr><th>Item</th><th class="bo-r">Qty</th><th class="bo-r">Price</th><th class="bo-r">Total</th><th class="bo-r">Sent</th></tr></thead>
      <tbody>${linesHtml}</tbody></table></div>
    ${o.parts.length ? `<h3 class="bo-h">${o.parts.length > 1 ? "Parts" : o.method === "pickup" ? "Pickup" : "Shipment"}${o.to_come ? ` · <span class="small muted">${o.to_come} still to come</span>` : ""}</h3>
      <div class="bo-parts">${o.parts.map((p) => boPartHtml(o, p)).join("")}</div>` : ""}
    ${o.problems.length ? `<h3 class="bo-h">Problems</h3>${o.problems.map((p) => `<div class="card bo-pad bo-problem">
      <div><b>${esc(p.kind_name)}</b> · ${esc(p.by)}, ${esc(boWhen(p.at))} ${p.status === "open" ? '<span class="badge bo-flag">Open</span>' : '<span class="badge on">Answered</span>'}</div>
      <div>${esc(p.text)}</div>${p.items.length ? `<div class="small muted">${esc(p.items.join(", "))}</div>` : ""}
      ${p.photos.length ? `<div class="bo-thumbs">${p.photos.map((s) => `<img alt="Photo" data-bo-src="${esc(s)}" data-bo-view="${esc(s)}">`).join("")}</div>` : ""}
      ${p.answer ? `<div class="small"><b>Corporate:</b> ${esc(p.answer)}</div>` : corp ? `<button class="btn small" type="button" data-answer="${esc(p.id)}">Answer</button>` : ""}</div>`).join("")}` : ""}
    <div class="bo-cols">
      <div><h3 class="bo-h">Timeline</h3><ol class="bo-time">${o.timeline.slice().reverse().map((t) => `<li><b>${esc(meta.statuses[t.status] || t.status)}</b>
        <span class="small muted">${esc(boWhen(t.at))}${t.by ? ` · ${esc(t.by)}` : ""}</span>${t.note ? `<div class="small">${esc(t.note)}</div>` : ""}</li>`).join("")}</ol></div>
      <div><h3 class="bo-h">Messages ${corp ? "with the location" : "with Corporate"}</h3>
        <div class="bo-msgs">${o.messages.map((m) => `<div class="bo-msg ${m.corporate ? "corp" : ""}"><div class="small muted">${esc(m.by)}${m.corporate ? " (Corporate)" : ""} · ${esc(boWhen(m.at))}</div>${esc(m.text)}</div>`).join("") || '<p class="small muted">No messages yet.</p>'}</div>
        ${can.message ? `<form class="bo-msg-form" novalidate><textarea name="text" rows="2" maxlength="2000" placeholder="${corp ? "Message the location" : "Ask Corporate about this order"}" required></textarea>
          <button class="btn small primary" type="submit">Send</button></form>` : ""}</div></div>`;
  boImages(body);
  const redo = (r) => { boDrawOrder(body, r); };
  const post = (url, b = {}) => api(`/api/branding/orders/${o.id}${url}`, { method: "POST", body: b });
  body.querySelectorAll("[data-bo-view]").forEach((img) => img.addEventListener("click", () => boOpenFile(img.dataset.boView)));
  body.querySelectorAll("[data-proof-view]").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); boOpenFile(a.dataset.proofView, "proof"); }));
  body.querySelectorAll("[data-rest]").forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault();
    const l = o.lines.find((x) => x.id === a.dataset.rest);
    ckForm(`Not sending the rest of ${l.name}`, `<p class="span2">${l.to_come} still to come will not be sent, and the total goes down.</p>
      <label class="span2">Reason<input name="reason" maxlength="1000" placeholder="Discontinued"></label>`, "Will not send", async (f) => {
      redo(await post(`/lines/${l.id}/cancel-rest`, { reason: f.reason.value }));
    }, { danger: true });
  }));
  body.querySelectorAll("[data-answer]").forEach((b) => b.addEventListener("click", () => {
    ckForm("Answer the problem", `<label class="span2">Answer<textarea name="text" rows="3" maxlength="2000" placeholder="Replacement sent, or credit on the next bill" required></textarea></label>`,
      "Send", async (f) => { redo(await post(`/problems/${b.dataset.answer}/answer`, { text: f.text.value })); });
  }));
  body.querySelectorAll("[data-proof-ok],[data-proof-change],[data-proof-send],[data-proof-approve]").forEach((b) => b.addEventListener("click", () => boProofAct(o, b, redo, post)));
  body.querySelectorAll("[data-step]").forEach((b) => b.addEventListener("click", async () => {
    try { redo(await post(`/parts/${b.dataset.part}/status`, { status: b.dataset.step })); toast(meta.statuses[b.dataset.step]); } catch (ex) { boFail(ex); }
  }));
  body.querySelectorAll("[data-receive]").forEach((b) => b.addEventListener("click", () => boReceive(o, Number(b.dataset.receive), redo, post)));
  $(".bo-msg-form", body)?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const t = e.target.text.value.trim();
    if (!t) return;
    try { redo(await post("/messages", { text: t })); } catch (ex) { boFail(ex); }
  });
  body.querySelectorAll("[data-act]").forEach((b) => b.addEventListener("click", () => boOrderAct(b.dataset.act, o, redo, post)));
}

function boPartHtml(o, p) {
  const name = (id) => { const l = o.lines.find((x) => x.id === id); return l ? `${l.name}${l.option ? ` (${l.option})` : ""}` : ""; };
  const meta = boMeta(), corp = boCorp();
  return `<div class="card bo-pad bo-part"><div class="bo-part-head"><b>${o.parts.length > 1 ? `Part ${p.n}` : o.method === "pickup" ? "Pickup" : "Shipment"}</b> ${boStatus(p.status, p.status_name)}</div>
    <ul class="small">${Object.entries(p.lines).map(([id, q]) => `<li>${q} × ${esc(name(id))}</li>`).join("")}</ul>
    ${p.note ? `<div class="small">${esc(p.note)}</div>` : ""}
    <div class="small muted">${p.timeline.map((t) => `${esc(meta.statuses[t.status] || t.status)} ${esc(boWhen(t.at))}`).join(" → ")}</div>
    ${p.received_at ? `<div class="small ok-text">✓ Received ${esc(boWhen(p.received_at))}, signed by ${esc(p.signed_name)}${p.receive_note ? `: ${esc(p.receive_note)}` : ""}</div>
      ${p.signature ? `<img class="bo-sig" alt="Signature" data-bo-src="${esc(p.signature)}">` : ""}` : ""}
    <div class="bo-acts">${corp && p.next && !p.received_at ? `<button class="btn small primary" type="button" data-part="${p.n}" data-step="${p.next}">${esc(meta.statuses[p.next])}</button>` : ""}
      ${!corp && o.can.receive && !p.received_at ? `<button class="btn small primary" type="button" data-receive="${p.n}">${o.method === "pickup" ? "Picked up: sign for it" : "Confirm receipt"}</button>` : ""}</div></div>`;
}

function boProofHtml(o, l) {
  const corp = boCorp(), names = { "": "Waiting for Corporate's proof", sent: "Proof ready to check", checked: "Checked by the location",
    changes: "Change asked", approved: "Proof approved for printing" };
  return `<div class="bo-proof small"><span class="badge ${l.proof_state === "approved" ? "on" : "bo-flag"}">🖨 ${esc(names[l.proof_state] || "")}</span>
    ${l.proof ? ` <a href="#" data-proof-view="${esc(l.proof)}">Open the proof</a>` : ""}
    ${l.proof_note ? `<div>Change asked: ${esc(l.proof_note)}</div>` : ""}
    ${!corp && l.proof_state === "sent" ? `<div><button class="btn small primary" type="button" data-proof-ok="${esc(l.id)}">Looks right</button>
      <button class="btn small ghost" type="button" data-proof-change="${esc(l.id)}">Ask for a change</button></div>` : ""}
    ${corp && !["closed", "cancelled", "rejected", "submitted", "changed"].includes(o.status) && l.proof_state !== "approved" ? `<div>
      <button class="btn small" type="button" data-proof-send="${esc(l.id)}">${l.proof ? "Send a new proof" : "Send the proof"}</button>
      ${l.proof ? `<button class="btn small primary" type="button" data-proof-approve="${esc(l.id)}">Approve for printing</button>` : ""}</div>` : ""}</div>`;
}

async function boProofAct(o, b, redo, post) {
  try {
    if (b.dataset.proofOk) return redo(await post(`/lines/${b.dataset.proofOk}/proof-answer`, { ok: true }));
    if (b.dataset.proofApprove) return redo(await post(`/lines/${b.dataset.proofApprove}/proof-answer`, { ok: true }));
    if (b.dataset.proofChange) {
      return ckForm("Ask for a change", `<label class="span2">What should change<textarea name="note" rows="3" maxlength="1000" required></textarea></label>`, "Send",
        async (f) => { redo(await post(`/lines/${b.dataset.proofChange}/proof-answer`, { ok: false, note: f.note.value })); });
    }
    const pick = Object.assign(document.createElement("input"), { type: "file", accept: "image/*,.pdf" });
    pick.addEventListener("change", async () => {
      try {
        const f = await boUpload(pick.files[0], "proof");
        redo(await post(`/lines/${b.dataset.proofSend}/proof`, { file_id: f.id }));
        toast("Proof sent to the location");
      } catch (ex) { boFail(ex); }
    });
    pick.click();
  } catch (ex) { boFail(ex); }
}

/** The person receiving or picking up signs in the app (SOP 10 and 16). */
function boReceive(o, n, redo, post) {
  const d = ckForm(o.method === "pickup" ? "Sign for the pickup" : "Confirm receipt", `
    <p class="span2 small">Check everything against the packing slip. If something is missing, wrong or damaged, confirm what arrived and then use <b>Report a problem</b>.</p>
    <label class="span2">Name of the person receiving<input name="name" maxlength="120" value="${esc(state.me?.name || "")}" required></label>
    <div class="span2"><div class="small">Signature</div><canvas id="bo-sign" class="bo-sign" width="600" height="180" aria-label="Sign here"></canvas>
      <button type="button" class="btn small ghost" id="bo-sign-clear">Clear</button></div>
    <label class="span2">Note (optional)<input name="note" maxlength="1000"></label>`, "Confirm", async (f) => {
    if (!f.name.value.trim()) throw new Error("Write the name of the person receiving");
    const cv = $("#bo-sign", d);
    redo(await post(`/parts/${n}/receive`, { signed_name: f.name.value, note: f.note.value, signature: cv.drawn ? cv.toDataURL("image/png") : null }));
    toast("Receipt confirmed");
  }, { wide: true });
  const cv = $("#bo-sign", d);
  ckSignPad(cv);
  $("#bo-sign-clear", d).addEventListener("click", () => ckSignPad(cv, true));
}

async function boOrderAct(act, o, redo, post) {
  try {
    if (act === "accept") { redo(await post("/accept")); toast("Changes accepted"); return; }
    if (act === "preparing") { redo(await post("/status", { status: "preparing" })); return; }
    if (act === "cancel-yes" || act === "cancel-no") {
      const yes = act === "cancel-yes";
      return ckForm(yes ? "Accept the cancellation" : "Decline the cancellation", `<label class="span2">Note to the location (optional)<input name="note" maxlength="1000"
        placeholder="${yes ? "" : "Already packed"}"></label>`, yes ? "Cancel the order" : "Decline", async (f) => {
        redo(await post("/cancel-answer", { accept: yes, note: f.note.value }));
      }, { danger: yes });
    }
    if (act === "cancel" || act === "corp-cancel") {
      return ckForm("Cancel the order", `<label class="span2">Reason${act === "corp-cancel" ? "" : " (optional)"}<input name="reason" maxlength="1000"></label>`,
        "Cancel the order", async (f) => { redo(await post("/cancel", { reason: f.reason.value })); toast("Order cancelled"); }, { danger: true });
    }
    if (act === "request-cancel") {
      return ckForm("Request cancellation", `<p class="span2 small">After approval only Corporate can cancel. Corporate accepts if the order has not been packed or shipped yet.</p>
        <label class="span2">Reason<input name="reason" maxlength="1000" required></label>`, "Send the request", async (f) => {
        redo(await post("/cancel-request", { reason: f.reason.value }));
        toast("Request sent to Corporate");
      });
    }
    if (act === "delivery") {
      return ckForm("Delivery price", `<p class="span2 small">The location sees it on the order and is told before it ships.</p>
        <label>Delivery price ($)<input name="price" inputmode="decimal" value="${o.delivery_cents != null ? (o.delivery_cents / 100).toFixed(2) : ""}" required></label>`,
      "Share with the location", async (f) => { redo(await post("/delivery", { price: f.price.value })); toast("Delivery price shared"); });
    }
    if (act === "review") return boReview(o, redo, post);
    if (act === "part") return boPartDialog(o, redo, post);
    if (act === "problem") return boProblem(o, redo, post);
    if (act === "edit") {
      if (boCartCount() && !confirm("Your order being built is replaced by this order. Go on?")) return;
      boCartPut({ lines: o.lines.map((l) => ({ item_id: l.item_id, choice: l.choice, size: l.size, qty: l.qty, fields: l.fields })),
        method: o.method, address: o.method === "delivery" ? o.address : "", needed_by: o.needed_by || "", notes: o.notes,
        editing: o.id, editing_number: o.number });
      location.hash = boHref("cart");
      return;
    }
    if (act === "reorder") {
      const r = await api(`/api/branding/orders/${o.id}/reorder`);
      if (boCartCount() && !confirm("Add these items to the order you are building?")) return;
      const c = boCartAdd(r.lines);
      c.method = r.method;
      boCartPut(c);
      toast(`Added with today's prices${r.skipped.length ? `. Not in the catalog any more: ${r.skipped.join(", ")}` : ""}`);
      location.hash = boHref("cart");
      return;
    }
    if (act === "slip") return boSlip(o);
  } catch (ex) { boFail(ex); }
}

/** Corporate: approve, change a quantity, out of stock, backorder, or reject (SOP 9). */
function boReview(o, redo, post) {
  const meta = boMeta();
  const d = ckForm(`Review order ${o.number}`, `
    <table class="bo-lines span2"><thead><tr><th>Item</th><th class="bo-r">Ordered</th><th class="bo-r">Approve</th><th>State</th></tr></thead><tbody>
      ${o.lines.map((l) => `<tr data-line="${esc(l.id)}"><td>${esc(l.name)}${l.option ? ` <span class="muted">${esc(l.option)}</span>` : ""}</td><td class="bo-r">${l.qty}</td>
        <td class="bo-r"><input type="number" min="0" max="100000" value="${l.qty}" class="bo-qty" aria-label="Quantity approved"></td>
        <td><select aria-label="State"><option value="ok">OK</option><option value="backordered">${esc(meta.line_states.backordered)}</option>
          <option value="out">${esc(meta.line_states.out)}</option></select></td></tr>`).join("")}</tbody></table>
    ${o.method === "delivery" ? `<label>Delivery price ($), if you know it<input name="delivery" inputmode="decimal" placeholder="Later is fine, before it ships"></label>` : ""}
    <label class="span2">Note to the location (optional)<input name="note" maxlength="2000"></label>
    <p class="span2 small muted">If you change anything, the location accepts the changes or cancels.</p>
    <div class="span2"><button class="btn small danger-ghost" type="button" data-reject>Reject the order…</button></div>`, "Approve", async (f, form) => {
    const lines = [...form.querySelectorAll("[data-line]")].map((tr) => ({ id: tr.dataset.line,
      qty_ok: Number(tr.querySelector("input").value) || 0, state: tr.querySelector("select").value }));
    redo(await post("/review", { action: "approve", lines, note: f.note.value, delivery: f.delivery?.value || null }));
    toast("Saved");
  }, { wide: true });
  $("[data-reject]", d).addEventListener("click", () => {
    d.close();
    ckForm(`Reject order ${o.number}`, `<label class="span2">Reason<input name="reason" maxlength="1000" required></label>`, "Reject", async (f) => {
      redo(await post("/review", { action: "reject", reason: f.reason.value }));
    }, { danger: true });
  });
}

/** Corporate: everything left, or a part of it, is ready for pickup or shipped (SOP 11). */
function boPartDialog(o, redo, post) {
  const left = o.lines.filter((l) => l.to_come > 0);
  ckForm(o.method === "pickup" ? "Ready for pickup" : "Shipped", `
    <p class="span2 small">Everything still to come is filled in. Lower a quantity to send part of the order now and the rest later.</p>
    <table class="bo-lines span2"><thead><tr><th>Item</th><th class="bo-r">To come</th><th class="bo-r">In this part</th></tr></thead><tbody>
      ${left.map((l) => `<tr><td>${esc(l.name)}${l.option ? ` <span class="muted">${esc(l.option)}</span>` : ""}${l.state === "backordered" ? ' <span class="small bad-text">backordered</span>' : ""}</td>
        <td class="bo-r">${l.to_come}</td><td class="bo-r"><input type="number" min="0" max="${l.to_come}" value="${l.state === "backordered" ? 0 : l.to_come}" data-l="${esc(l.id)}" class="bo-qty"></td></tr>`).join("")}</tbody></table>
    <label class="span2">Note (optional)<input name="note" maxlength="1000" placeholder="${o.method === "pickup" ? "At the back door" : "2 boxes"}"></label>`,
  o.method === "pickup" ? "Ready for pickup" : "Shipped", async (f, form) => {
    const lines = Object.fromEntries([...form.querySelectorAll("[data-l]")].map((x) => [x.dataset.l, Number(x.value) || 0]).filter(([, q]) => q > 0));
    redo(await post("/parts", { lines, note: f.note.value }));
  }, { wide: true });
}

function boProblem(o, redo, post) {
  const meta = boMeta();
  const d = ckForm("Report a problem", `
    <label>What is wrong<select name="kind">${Object.entries(meta.problems).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></label>
    <fieldset class="span2"><legend>Which items</legend>${o.lines.map((l) => `<label class="check"><input type="checkbox" name="lines" value="${esc(l.id)}">
      ${esc(l.name)}${l.option ? ` (${esc(l.option)})` : ""}</label>`).join("")}</fieldset>
    <label class="span2">What happened<textarea name="text" rows="3" maxlength="2000" required></textarea></label>
    <label class="span2">Photos<input type="file" name="photos" accept="image/*" multiple></label>`, "Send to Corporate", async (f, form) => {
    if (!f.text.value.trim()) throw new Error("Write what happened");
    const ids = [];
    for (const file of [...f.photos.files].slice(0, 6)) ids.push((await boUpload(file, "problem")).id);
    redo(await post("/problems", { kind: f.kind.value, text: f.text.value, line_ids: ckChecked(form, "lines"), photos: ids }));
    toast("Problem sent to Corporate");
  }, { wide: true });
  return d;
}

/** A packing slip to print and put in the box (SOP 16). */
function boSlip(o) {
  const w = window.open("", "_blank");
  if (!w) return toast("Allow pop-ups to print the packing slip", true);
  const parts = o.parts.length ? o.parts : [{ n: 1, lines: Object.fromEntries(o.lines.filter((l) => l.qty_ok > 0).map((l) => [l.id, l.qty_ok])) }];
  const rows = (p) => Object.entries(p.lines).map(([id, q]) => { const l = o.lines.find((x) => x.id === id) || {};
    return `<tr><td>${esc(l.code || "")}</td><td>${esc(l.name || "")}${l.option ? ` (${esc(l.option)})` : ""}</td><td>${esc(l.sell_by || "")}</td><td style="text-align:right">${q}</td><td style="width:60px;border-bottom:1px solid #999"></td></tr>`; }).join("");
  w.document.write(`<!doctype html><html><head><meta charset="utf-8"><title>Packing slip ${esc(o.number)}</title>
    <style>body{font:14px system-ui,sans-serif;margin:24px;color:#111}h1{font-size:20px;margin:0 0 4px}table{width:100%;border-collapse:collapse;margin:10px 0}
    th,td{padding:6px;border-bottom:1px solid #ddd;text-align:left}.slip{page-break-after:always}.sign{margin-top:28px;display:flex;gap:30px}
    .sign div{flex:1;border-top:1px solid #333;padding-top:4px;font-size:12px}</style></head><body>
    ${parts.map((p) => `<div class="slip"><h1>Packing slip · ${esc(o.number)}${o.parts.length > 1 ? ` · part ${p.n}` : ""}</h1>
      <div>${esc(o.location)} · ${o.method === "pickup" ? "Pickup from head office" : esc(o.address)}</div>
      <div>Ordered by ${esc(o.placed_by_name)} on ${esc(boWhen(o.placed_at))}${o.needed_by ? ` · needed by ${esc(niceDate(o.needed_by))}` : ""}</div>
      <table><thead><tr><th>Code</th><th>Item</th><th>Sold by</th><th style="text-align:right">Qty</th><th>✓</th></tr></thead><tbody>${rows(p)}</tbody></table>
      ${o.notes ? `<p>Notes: ${esc(o.notes)}</p>` : ""}
      <div class="sign"><div>Packed by</div><div>Received by (name)</div><div>Signature and date</div></div></div>`).join("")}
    <script>window.onload=function(){window.print()}<\/script></body></html>`);
  w.document.close();
}

/* ---------- Repeat orders ---------- */
async function boRepeat(body) {
  const rows = await api(`/api/branding/recurring?location_id=${BO.loc}`);
  const every = { 1: "every month", 3: "every 3 months", 6: "every 6 months", 12: "every year" };
  body.innerHTML = `<p class="small muted">A repeat order is placed again on its own (for example gift card envelopes every quarter), with that day's prices,
      and Corporate approves it as usual. To make one, build an order under <a href="${boHref("cart")}">My order</a> and click <b>Make it a repeat order</b>.</p>
    ${rows.length ? rows.map((r) => `<div class="card bo-pad bo-rep"><div class="bo-part-head"><b>${esc(r.name)}</b>
        ${r.active ? `<span class="badge on">Next: ${esc(niceDate(r.next_date))}</span>` : '<span class="badge off">Paused</span>'}
        <span class="small muted">${esc(every[r.every_months] || `every ${r.every_months} months`)} · ${r.method === "pickup" ? "pickup" : "delivery"} · set up by ${esc(r.created_by_name)}</span></div>
      <div class="small">${r.items.map(esc).join(", ")}</div>
      ${r.paused_reason ? `<div class="small bad-text">${esc(r.paused_reason)}</div>` : ""}
      <div class="bo-acts">${r.active ? `<button class="btn small ghost" type="button" data-pause="${esc(r.id)}">Pause</button>
          <button class="btn small ghost" type="button" data-date="${esc(r.id)}">Change the next date</button>`
        : `<button class="btn small" type="button" data-resume="${esc(r.id)}">Start again</button>`}
        ${r.last_order_id ? `<a class="btn small ghost" href="${boHref("order", r.last_order_id)}">Last order</a>` : ""}
        <button class="btn small danger-ghost" type="button" data-del="${esc(r.id)}">Remove</button></div></div>`).join("")
      : `<div class="table-wrap"><div class="empty">No repeat orders.</div></div>`}`;
  const put = (id, b) => api(`/api/branding/recurring/${id}`, { method: "PUT", body: b }).then(() => route()).catch(boFail);
  body.querySelectorAll("[data-pause]").forEach((b) => b.addEventListener("click", () => put(b.dataset.pause, { active: false })));
  body.querySelectorAll("[data-resume]").forEach((b) => b.addEventListener("click", () => put(b.dataset.resume, { active: true })));
  body.querySelectorAll("[data-date]").forEach((b) => b.addEventListener("click", () => {
    const r = rows.find((x) => x.id === b.dataset.date);
    ckForm("Next order date", `<label>Next order on<input type="date" name="d" value="${esc(r.next_date)}" min="${today()}"></label>`, "Save",
      async (f) => { await api(`/api/branding/recurring/${r.id}`, { method: "PUT", body: { next_date: f.d.value } }); route(); });
  }));
  body.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("Remove this repeat order? Orders already placed stay.")) return;
    try { await api(`/api/branding/recurring/${b.dataset.del}`, { method: "DELETE" }); route(); } catch (ex) { boFail(ex); }
  }));
}

/* ---------- Setup (managers and owners) ---------- */
async function boSetup(body) {
  const h = BO.home;
  const s = await api(`/api/branding/setup?location_id=${BO.loc}`);
  body.innerHTML = `<form class="card bo-pad" id="bo-staff" novalidate><h2 class="bo-h">Staff who may order</h2>
      <p class="small muted">Managers and owners can always order. Tick the staff and supervisors who may place orders for this location.</p>
      <div class="bo-people">${s.staff.map((p) => `<label class="check"><input type="checkbox" name="staff" value="${esc(p.id)}" ${s.staff_ids.includes(p.id) ? "checked" : ""}>
        ${esc(p.name)} <span class="small muted">${esc(p.role_name)}</span></label>`).join("") || '<span class="muted small">No staff at this location yet.</span>'}</div>
      <div class="actions"><span class="grow"></span><button class="btn primary" type="submit">Save</button></div></form>
    <div class="card bo-pad"><div class="bo-part-head"><h2 class="bo-h">Size lists</h2><span class="grow"></span>
      <button class="btn small" type="button" id="bo-newlist">+ Size list</button></div>
      <p class="small muted">A team list with names and sizes fills in the size grid of a uniform in one tap.</p>
      ${s.size_lists.map((l, n) => `<div class="bo-list-row"><b>${esc(l.name)}</b> <span class="small muted">${l.people.map((p) => `${esc(p.name)} ${esc(p.size)}`).join(", ")}</span>
        <button class="btn small ghost" type="button" data-edit="${n}">Change</button></div>`).join("") || '<p class="muted small">No size lists yet.</p>'}</div>
    ${h.role === "owner" ? `<form class="card bo-pad" id="bo-copy"><h2 class="bo-h">Copy me</h2>
      <label class="check"><input type="checkbox" name="copy" ${h.copy_me ? "checked" : ""}> Tell me about every status change on my locations' orders</label></form>` : ""}`;
  $("#bo-staff", body).addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api(`/api/branding/setup?location_id=${BO.loc}`, { method: "PUT", body: { staff_ids: ckChecked(e.target, "staff") } });
      toast("Saved");
    } catch (ex) { boFail(ex); }
  });
  $("#bo-copy", body)?.addEventListener("change", async (e) => {
    try { await api("/api/branding/me/prefs", { method: "PUT", body: { copy_me: e.target.checked } }); h.copy_me = e.target.checked; toast("Saved"); } catch (ex) { boFail(ex); }
  });
  const edit = (n) => {
    const lists = s.size_lists.slice(), l = n == null ? { name: "", people: [] } : lists[n];
    const row = (p = {}) => `<div class="bo-size-row"><input name="pname" value="${esc(p.name || "")}" placeholder="Name" maxlength="80" aria-label="Name">
      <input name="psize" value="${esc(p.size || "")}" placeholder="Size" maxlength="20" list="bo-sizes" aria-label="Size">
      <button class="btn small ghost" type="button" data-x aria-label="Remove">✕</button></div>`;
    const d = ckForm(n == null ? "New size list" : l.name, `<label class="span2">Name of the list<input name="name" value="${esc(l.name)}" maxlength="80" placeholder="Kitchen team" required></label>
      <datalist id="bo-sizes">${h.sizes.map((x) => `<option>${esc(x)}</option>`).join("")}</datalist>
      <div class="span2" id="bo-rows">${(l.people.length ? l.people : [{}, {}, {}]).map(row).join("")}</div>
      <div class="span2"><button class="btn small ghost" type="button" id="bo-addrow">+ Person</button>
      ${n != null ? `<button class="btn small danger-ghost" type="button" id="bo-dellist">Remove the list</button>` : ""}</div>`, "Save", async (f, form) => {
      const people = [...form.querySelectorAll(".bo-size-row")].map((r) => ({ name: r.querySelector("[name=pname]").value, size: r.querySelector("[name=psize]").value }))
        .filter((p) => p.name.trim() && p.size.trim());
      const item = { id: l.id || "", name: f.name.value, people };
      if (n == null) lists.push(item); else lists[n] = item;
      await api(`/api/branding/setup?location_id=${BO.loc}`, { method: "PUT", body: { size_lists: lists } });
      BO.home = await api(`/api/branding/home?location_id=${BO.loc}`);
      route();
    }, { wide: true });
    $("#bo-rows", d).addEventListener("click", (e) => { if (e.target.matches("[data-x]")) e.target.closest(".bo-size-row").remove(); });
    $("#bo-addrow", d).addEventListener("click", () => $("#bo-rows", d).insertAdjacentHTML("beforeend", row()));
    $("#bo-dellist", d)?.addEventListener("click", async () => {
      if (!confirm("Remove this size list?")) return;
      lists.splice(n, 1);
      try { await api(`/api/branding/setup?location_id=${BO.loc}`, { method: "PUT", body: { size_lists: lists } }); d.close(); route(); } catch (ex) { boFail(ex); }
    });
  };
  $("#bo-newlist", body).addEventListener("click", () => edit(null));
  body.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => edit(Number(b.dataset.edit))));
}

/* ---------- Spending (managers, owners) and reports (Corporate) ---------- */
async function boSpending(body) {
  const corp = boCorp(), h = BO.home;
  const r = BO.report || (BO.report = { from: `${new Date().getFullYear()}-01-01`, to: today(), all: true, loc: "" });
  const scope = () => corp ? { brand_id: BO.brand, location_id: r.loc } : { location_id: BO.loc, all_locations: h.role === "owner" && r.all };
  body.innerHTML = `<form class="bo-bar" id="bo-range">
      <label class="small">From <input type="date" name="from" value="${esc(r.from)}"></label>
      <label class="small">To <input type="date" name="to" value="${esc(r.to)}"></label>
      ${corp ? `<select name="loc" aria-label="Location"><option value="">All locations</option>${BO.corp.locations.map((l) =>
        `<option value="${esc(l.id)}" ${r.loc === l.id ? "selected" : ""}>${esc(l.name)}</option>`).join("")}</select>`
        : h.role === "owner" ? `<label class="check small"><input type="checkbox" name="all" ${r.all ? "checked" : ""}> All my locations</label>` : ""}
      <span class="grow"></span><button class="btn small" type="button" id="bo-csv">⬇ Export orders (CSV)</button></form><div id="bo-rep"></div>`;
  const form = $("#bo-range", body);
  const load = async () => {
    Object.assign(r, { from: form.from.value, to: form.to.value, loc: form.loc?.value || "", all: !!form.all?.checked });
    const d = await api(`/api/branding/reports?${boQ({ ...scope(), date_from: r.from, date_to: r.to })}`);
    $("#bo-rep", body).innerHTML = `<div class="bo-stats">
        <div class="card bo-pad"><div class="small muted">Orders</div><b>${d.totals.orders}</b></div>
        <div class="card bo-pad"><div class="small muted">Items</div><b>${esc(d.totals.items)}</b></div>
        <div class="card bo-pad"><div class="small muted">Delivery</div><b>${esc(d.totals.delivery)}</b></div>
        <div class="card bo-pad"><div class="small muted">GST and PST</div><b>${esc(d.totals.tax)}</b></div>
        <div class="card bo-pad"><div class="small muted">Total</div><b>${esc(d.totals.total)}</b></div></div>
      <p class="small muted">Not counting rejected and cancelled orders.</p>
      <h3 class="bo-h">By location</h3><div class="table-wrap"><table><thead><tr><th>Location</th><th class="bo-r">Orders</th><th class="bo-r">Items</th>
        <th class="bo-r">Delivery</th><th class="bo-r">Taxes</th><th class="bo-r">Total</th></tr></thead><tbody>${d.locations.map((x) => `<tr><td>${esc(x.location)}</td>
        <td class="bo-r">${x.orders}</td><td class="bo-r">${esc(x.items)}</td><td class="bo-r">${esc(x.delivery)}</td><td class="bo-r">${esc(x.tax)}</td>
        <td class="bo-r"><b>${esc(x.total)}</b></td></tr>`).join("") || '<tr><td colspan="6" class="muted">No orders in these dates.</td></tr>'}</tbody></table></div>
      <h3 class="bo-h">Items, most ordered first</h3><div class="table-wrap"><table><thead><tr><th>Item</th><th class="bo-r">Quantity</th><th class="bo-r">Spend</th>
        ${corp ? '<th class="bo-r">Locations</th>' : ""}</tr></thead><tbody>${d.items.map((x) => `<tr><td>${esc(x.name)} <span class="small muted">${esc(x.sell_by)}</span></td>
        <td class="bo-r">${x.qty}</td><td class="bo-r">${esc(x.spend)}</td>${corp ? `<td class="bo-r">${x.locations}</td>` : ""}</tr>`).join("") || '<tr><td colspan="4" class="muted">—</td></tr>'}</tbody></table></div>
      ${d.categories.length ? `<h3 class="bo-h">By category</h3><div class="table-wrap"><table><tbody>${d.categories.map((x) => `<tr><td>${esc(x.category)}</td><td class="bo-r">${esc(x.spend)}</td></tr>`).join("")}</tbody></table></div>` : ""}`;
  };
  form.addEventListener("change", () => load().catch(boFail));
  $("#bo-csv", body).addEventListener("click", async () => {
    try {
      const res = await api(`/api/branding/orders.csv?${boQ({ ...scope(), date_from: r.from, date_to: r.to })}`);
      const href = URL.createObjectURL(await res.blob());
      const a = Object.assign(document.createElement("a"), { href, download: `branding-orders-${r.from}-to-${r.to}.csv` });
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(href), 1000);
    } catch (ex) { boFail(ex); }
  });
  await load();
}

/* ---------- Corporate: the catalog ---------- */
async function boCorpCatalog(body) {
  const c = BO.corp;
  const rows = BO.catalog = await api(`/api/branding/catalog?brand_id=${BO.brand}&all=true`);
  body.innerHTML = `<div class="bo-bar"><p class="small muted">Locations can only order what is here. Sizes and options are set here; a location cannot change them.</p>
      <span class="grow"></span><button class="btn ghost" type="button" id="bo-import">Upload Excel, CSV or PDF</button>
      <button class="btn primary" type="button" id="bo-new">+ New item</button></div>
    <div id="bo-imp"></div>
    ${rows.length ? `<div class="table-wrap"><table class="bo-list"><thead><tr><th></th><th>Item</th><th>Category</th><th class="bo-r">Price</th><th>Stock</th><th></th></tr></thead>
      <tbody>${rows.map((i) => `<tr class="${i.active ? "" : "muted"}"><td class="bo-mini">${i.photo ? `<img alt="" data-bo-src="${esc(i.photo)}">` : ""}</td>
        <td><b>${esc(i.name)}</b> <span class="small muted">${esc(i.code)}</span><div class="small muted">${esc(i.sell_by)}${i.sizes.length ? ` · sizes ${esc(i.sizes.join(", "))}` : ""}${i.choices.length ? ` · ${esc(i.choices.join(", "))}` : ""}${i.fields.length ? " · custom flyer" : ""}</div></td>
        <td>${esc(c.categories[i.category])}</td><td class="bo-r">${esc(i.price)}</td>
        <td>${boStockBadge(i.stock_state) || '<span class="ok-text small">In stock</span>'}${i.stock_mode === "count" ? ' <span class="small muted">counted</span>' : ""}</td>
        <td>${i.active ? "" : '<span class="badge off">Hidden</span>'} <button class="btn small ghost" type="button" data-edit="${esc(i.id)}">Change</button></td></tr>`).join("")}</tbody></table></div>`
      : `<div class="table-wrap"><div class="empty">No items yet. Add trays, liner paper, cups, POS printers, gift cards, uniforms and flyers.</div></div>`}`;
  boImages(body);
  $("#bo-new", body).addEventListener("click", () => boItemForm(null));
  $("#bo-import", body).addEventListener("click", () => boCatalogImport($("#bo-imp", body)));
  body.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => boItemForm(rows.find((i) => i.id === b.dataset.edit))));
}

/** Corporate uploads everything head office carries at once: an Excel, CSV or PDF list, or a plain
 *  text list (one item per line). The rows are checked on screen before anything is saved. */
function boCatalogImport(box) {
  const tpl = (format) => boOpenFile(`/api/branding/items/template?${boQ({ brand_id: BO.brand, format })}`, `branding-catalog.${format}`);
  box.innerHTML = `<div class="card bo-imp"><h2>Upload the catalog</h2>
    <p class="small">An Excel, CSV or PDF file with titles like <b>Item, Category, Item code, Sold by, Price, Sizes, Colours, Stock, Low at,
      Lead time, Description</b>, or a plain list with one item per line. Sizes can be written <i>S, M, L, XL</i> or <i>Small to XL</i>.
      Items with the same item code (or name) are updated. Nothing is saved until you check the rows.</p>
    <div class="actions ex-files"><span class="small muted">Example file:</span>
      <button class="btn small ghost" type="button" data-ex="xlsx">Excel</button><button class="btn small ghost" type="button" data-ex="csv">CSV</button>
      <button class="btn small ghost" type="button" data-ex="pdf">PDF</button></div>
    <div class="actions"><label class="btn primary">Choose a file<input type="file" accept=".xlsx,.csv,.pdf,.txt" hidden></label>
      <span class="grow"></span><button class="btn ghost" type="button" data-close>Close</button></div>
    <div class="bo-prev"></div></div>`;
  box.querySelectorAll("[data-ex]").forEach((b) => b.addEventListener("click", () => tpl(b.dataset.ex)));
  $("[data-close]", box).addEventListener("click", () => { box.innerHTML = ""; });
  $("input[type=file]", box).addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    e.target.value = "";
    try {
      if (file.size > 4_000_000) throw new Error("The file is larger than 4 MB");
      const res = await fetch(`/api/branding/items/import/preview?${boQ({ brand_id: BO.brand, filename: file.name })}`, {
        method: "POST", headers: { Authorization: "Bearer " + token, "Content-Type": "application/octet-stream" }, body: file,
      }).catch(() => { throw new Error("Uploading needs the internet"); });
      const p = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(p.detail || "The file could not be read");
      boCatalogPreview($(".bo-prev", box), p);
    } catch (ex) { toast(ex.message, true); }
  });
  box.scrollIntoView({ block: "start", behavior: "smooth" });
}

function boCatalogPreview(box, p) {
  const c = BO.corp, bad = p.rows.filter((r) => r.problem).length;
  box.innerHTML = `<h3>Check the rows</h3><p class="small">${p.rows.length} rows${bad ? `, <b class="bad-text">${bad} to fix</b> (not ticked)` : ""}.
      Change a category here if it was guessed wrong.</p>
    ${p.warnings.map((w) => `<p class="small note warn">${esc(w)}</p>`).join("")}
    <div class="bo-scroll"><table class="mk-list"><thead><tr><th>Use</th><th>Item</th><th>Category</th><th>Sold by</th><th class="bo-r">Price</th><th>Sizes / colours</th><th>Stock</th></tr></thead><tbody>
      ${p.rows.map((r, i) => `<tr><td><input type="checkbox" data-row="${i}" ${r.problem ? "disabled" : "checked"} aria-label="Use ${esc(r.name)}"></td>
        <td><b>${esc(r.name || "—")}</b> ${r.exists ? '<span class="badge">update</span>' : '<span class="badge on">new</span>'} <span class="small muted">${esc(r.code)}</span>
          ${r.problem ? `<div class="small bad-text">${esc(r.problem)}</div>` : r.warning ? `<div class="small muted">${esc(r.warning)}</div>` : ""}</td>
        <td><select data-cat="${i}" aria-label="Category">${Object.entries(c.categories).map(([k, v]) => `<option value="${k}" ${r.category === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></td>
        <td>${esc(r.sell_by)}</td><td class="bo-r">${r.price === "" ? "—" : esc("$" + r.price)}</td>
        <td>${esc([r.sizes.join(", "), r.choices.join(", ")].filter(Boolean).join(" · "))}</td><td>${esc(r.stock)}</td></tr>`).join("")}</tbody></table></div>
    <label class="check"><input type="checkbox" id="bo-upd" checked> Update items already in the catalog</label>
    <div class="actions"><span class="grow"></span><button class="btn primary" type="button" id="bo-isave">Save the ticked rows</button></div>`;
  box.querySelectorAll("[data-cat]").forEach((s) => s.addEventListener("change", () => { p.rows[Number(s.dataset.cat)].category = s.value; }));
  $("#bo-isave", box).addEventListener("click", async () => {
    const rows = [...box.querySelectorAll("[data-row]:checked")].map((x) => p.rows[Number(x.dataset.row)]);
    if (!rows.length) { toast("Tick at least one row", true); return; }
    try {
      const r = await api("/api/branding/items/import", { method: "POST", body: { brand_id: BO.brand, rows, update_existing: $("#bo-upd", box).checked } });
      toast(`${r.added} added, ${r.updated} updated`);
      route();
    } catch (ex) { toast(ex.message, true); }
  });
}

function boItemForm(i) {
  const c = BO.corp, x = i || { category: "packaging", sell_by: "each", pack_size: 1, sizes: [], choices: [], fields: [], stock_mode: "status",
    stock_status: "in_stock", low_at: 0, active: true, sort: 0, price_cents: 0 };
  let photo = x.photo ? { id: x.photo.split("/").pop() } : null;
  const d = ckForm(i ? i.name : "New catalog item", `
    <label>Category<select name="category">${Object.entries(c.categories).map(([k, v]) => `<option value="${k}" ${x.category === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
    <label>Item code<input name="code" value="${esc(x.code || "")}" maxlength="60"></label>
    <label class="span2">Name<input name="name" value="${esc(x.name || "")}" maxlength="200" required></label>
    <label class="span2">Description (size, material, what it is for)<textarea name="description" rows="2" maxlength="4000">${esc(x.description || "")}</textarea></label>
    <label>Sold by<input name="sell_by" value="${esc(x.sell_by)}" maxlength="80" placeholder="each, pack of 100, case of 500"></label>
    <label>Units in it<input type="number" name="pack_size" min="1" value="${x.pack_size}"></label>
    <label>Price ($ per ${esc(x.sell_by || "each")})<input name="price" inputmode="decimal" value="${(x.price_cents / 100).toFixed(2)}" required></label>
    <label>Lead time<input name="lead_time" value="${esc(x.lead_time || "")}" maxlength="80" placeholder="3 to 5 days"></label>
    <label>Smallest order<input type="number" name="min_qty" min="1" value="${x.min_qty || ""}"></label>
    <label>Largest order<input type="number" name="max_qty" min="1" value="${x.max_qty || ""}"></label>
    <fieldset class="span2"><legend>Size grid (a quantity for each size)</legend><div class="bo-people">${[...new Set([...c.sizes, ...x.sizes])].map((s) =>
      `<label class="check"><input type="checkbox" name="sizes" value="${esc(s)}" ${x.sizes.includes(s) ? "checked" : ""}> ${esc(s)}</label>`).join("")}</div>
      <input name="more_sizes" placeholder="Other sizes, with commas: One size, Adjustable" maxlength="200"></fieldset>
    <label>Choice name<input name="choice_label" value="${esc(x.choice_label || "")}" maxlength="40" placeholder="Colour, Style"></label>
    <label>Choices (with commas)<input name="choices" value="${esc(x.choices.join(", "))}" maxlength="600" placeholder="Black, White"></label>
    <label class="span2">Custom flyer: what the location fills in (with commas; a proof is then needed)<input name="fields" value="${esc(x.fields.join(", "))}" maxlength="600" placeholder="Location name, Address, Offer, Dates"></label>
    <label>Stock<select name="stock_mode"><option value="status" ${x.stock_mode !== "count" ? "selected" : ""}>Set the status by hand</option>
      <option value="count" ${x.stock_mode === "count" ? "selected" : ""}>Count it (under Stock)</option></select></label>
    <label data-status>Status<select name="stock_status">${Object.entries(c.stock_names).map(([k, v]) => `<option value="${k}" ${x.stock_status === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
    <label data-count>Low stock at (or below)<input type="number" name="low_at" min="0" value="${x.low_at || 0}"></label>
    <label class="span2">Notes<input name="notes" value="${esc(x.notes || "")}" maxlength="2000" placeholder="White only. Must be approved before printing."></label>
    <div class="span2 bo-photo-pick"><div class="bo-mini" id="bo-ph">${x.photo ? `<img alt="" data-bo-src="${esc(x.photo)}">` : ""}</div>
      <label class="btn small ghost">Photo<input type="file" accept="image/*" hidden id="bo-file"></label>
      <button class="btn small ghost" type="button" id="bo-nophoto" ${x.photo ? "" : "hidden"}>Remove the photo</button></div>
    <label>Order on the page<input type="number" name="sort" value="${x.sort || 0}"></label>
    <label class="check"><input type="checkbox" name="active" ${x.active ? "checked" : ""}> Shown to locations</label>`, i ? "Save" : "Add item", async (f, form) => {
    const list = (v) => v.split(",").map((s) => s.trim()).filter(Boolean);
    const b = { category: f.category.value, code: f.code.value, name: f.name.value, description: f.description.value, sell_by: f.sell_by.value,
      pack_size: Number(f.pack_size.value) || 1, price: f.price.value, lead_time: f.lead_time.value,
      min_qty: Number(f.min_qty.value) || null, max_qty: Number(f.max_qty.value) || null,
      sizes: [...ckChecked(form, "sizes"), ...list(f.more_sizes.value)], choice_label: f.choice_label.value, choices: list(f.choices.value),
      fields: list(f.fields.value), stock_mode: f.stock_mode.value, stock_status: f.stock_status.value, low_at: Number(f.low_at.value) || 0,
      notes: f.notes.value, sort: Number(f.sort.value) || 0, active: f.active.checked, photo_id: photo ? photo.id : null };
    await api(i ? `/api/branding/items/${i.id}` : `/api/branding/items?brand_id=${BO.brand}`, { method: i ? "PUT" : "POST", body: b });
    toast(i ? "Saved" : "Item added");
    route();
  }, { wide: true });
  boImages(d);
  const mode = () => { $("[data-status]", d).hidden = d.querySelector("[name=stock_mode]").value === "count"; $("[data-count]", d).hidden = !$("[data-status]", d).hidden; };
  d.querySelector("[name=stock_mode]").addEventListener("change", mode);
  mode();
  $("#bo-file", d).addEventListener("change", async (e) => {
    try {
      photo = await boUpload(e.target.files[0], "photo");
      $("#bo-ph", d).innerHTML = `<img alt="" data-bo-src="${esc(photo.url)}">`;
      $("#bo-nophoto", d).hidden = false;
      boImages(d);
    } catch (ex) { boFail(ex); }
  });
  $("#bo-nophoto", d).addEventListener("click", () => { photo = null; $("#bo-ph", d).innerHTML = ""; $("#bo-nophoto", d).hidden = true; });
}

/* ---------- Corporate: stock ---------- */
async function boStock(body) {
  const rows = await api(`/api/branding/catalog?brand_id=${BO.brand}`);
  const counted = rows.filter((i) => i.stock_mode === "count"), other = rows.filter((i) => i.stock_mode !== "count");
  body.innerHTML = `<p class="small muted">Stock goes down when an order (or part of it) is ready for pickup or shipped. Corporate is told when an item is low or out,
      so it can reorder from its suppliers. Choose <b>Count it</b> on an item in the Catalog to count it here.</p>
    ${counted.map((i) => `<form class="card bo-pad bo-stock" data-item="${esc(i.id)}" novalidate><div class="bo-part-head"><b>${esc(i.name)}</b> ${boStockBadge(i.stock_state)}
        <span class="small muted">low at ${i.low_at} or below · ${esc(i.sell_by)}</span></div>
      <table class="bo-lines"><thead><tr><th>Option</th><th class="bo-r">In stock</th><th class="bo-r">Received (+) or taken out (−)</th></tr></thead><tbody>
        ${i.stock.map((s) => `<tr><td>${esc(boOpt(s.choice, s.size) || "—")} ${boStockBadge(s.state)}</td>
          <td class="bo-r"><input type="number" min="0" value="${s.count}" data-set="${esc(s.choice + "|" + s.size)}" class="bo-qty" aria-label="In stock"></td>
          <td class="bo-r"><input type="number" value="" data-add="${esc(s.choice + "|" + s.size)}" class="bo-qty" aria-label="Received"></td></tr>`).join("")}</tbody></table>
      <div class="actions"><input name="note" placeholder="Note (supplier, recount…)" maxlength="200"><span class="grow"></span><button class="btn small primary" type="submit">Save</button></div></form>`).join("")
      || `<div class="table-wrap"><div class="empty">No items are counted yet.</div></div>`}
    ${other.length ? `<h3 class="bo-h">Status set by hand</h3><div class="table-wrap"><table><tbody>${other.map((i) => `<tr><td>${esc(i.name)}</td>
      <td>${boStockBadge(i.stock_state) || '<span class="ok-text small">In stock</span>'}</td></tr>`).join("")}</tbody></table></div>` : ""}`;
  body.querySelectorAll("form[data-item]").forEach((form) => form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const i = counted.find((x) => x.id === form.dataset.item);
    const counts = {}, add = {};
    form.querySelectorAll("[data-set]").forEach((x) => { const s = i.stock.find((y) => y.choice + "|" + y.size === x.dataset.set); if (s && Number(x.value) !== s.count) counts[x.dataset.set] = Number(x.value) || 0; });
    form.querySelectorAll("[data-add]").forEach((x) => { if (Number(x.value)) add[x.dataset.add] = Number(x.value); });
    try {
      await api(`/api/branding/items/${i.id}/stock`, { method: "POST", body: { counts, add, note: form.note.value } });
      toast("Stock saved");
      route();
    } catch (ex) { boFail(ex); }
  }));
}

/* ---------- Corporate: budgets ---------- */
async function boBudgets(body) {
  const c = BO.corp;
  const rows = await api(`/api/branding/budgets?brand_id=${BO.brand}`);
  body.innerHTML = `<p class="small muted">A spending limit for a location (or every location) and an item type (or all items), each month, quarter or year.
      A location sees a warning before it goes over; it can still send the order, and Corporate sees it marked <b>Over budget</b> when approving.</p>
    <div class="table-wrap"><table><thead><tr><th>Location</th><th>Items</th><th>Each</th><th class="bo-r">Limit</th><th></th></tr></thead><tbody>
      ${rows.map((b) => `<tr><td>${esc(b.location)}</td><td>${esc(b.category_name)}</td><td>${esc(b.period_name)}</td><td class="bo-r">${esc(b.amount)}</td>
        <td><button class="btn small ghost" type="button" data-del="${esc(b.id)}">Remove</button></td></tr>`).join("") || '<tr><td colspan="5" class="muted">No limits.</td></tr>'}</tbody></table></div>
    <form class="card grid bo-pad" id="bo-budget" novalidate><h3 class="bo-h span2">Add a limit</h3>
      <label>Location<select name="loc"><option value="">Every location</option>${c.locations.map((l) => `<option value="${esc(l.id)}">${esc(l.name)}</option>`).join("")}</select></label>
      <label>Items<select name="cat"><option value="">All items</option>${Object.entries(c.categories).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></label>
      <label>Each<select name="period">${Object.entries(c.periods).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></label>
      <label>Limit ($)<input name="amount" inputmode="decimal" required></label>
      <div class="actions span2"><span class="grow"></span><button class="btn primary" type="submit">Add</button></div></form>`;
  $("#bo-budget", body).addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      await api(`/api/branding/budgets?brand_id=${BO.brand}`, { method: "POST", body: { location_id: f.loc.value || null, category: f.cat.value, period: f.period.value, amount: f.amount.value } });
      route();
    } catch (ex) { boFail(ex); }
  });
  body.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async () => {
    try { await api(`/api/branding/budgets/${b.dataset.del}`, { method: "DELETE" }); route(); } catch (ex) { boFail(ex); }
  }));
}

/* ---------- Corporate: settings ---------- */
async function boSettings(body) {
  const s = await api(`/api/branding/settings?brand_id=${BO.brand}`);
  const cat = BO.catalog.length ? BO.catalog : (BO.catalog = await api(`/api/branding/catalog?brand_id=${BO.brand}&all=true`));
  const taxRow = (p, t = {}) => `<div class="bo-tax-row" data-prov="${esc(p)}"><input name="tname" value="${esc(t.name || "")}" maxlength="10" placeholder="Tax" aria-label="Tax">
    <input name="trate" value="${esc(t.rate || "")}" inputmode="decimal" placeholder="Rate" aria-label="Rate (%)"> %
    <label class="check small"><input type="checkbox" name="tdel" ${t.on_delivery !== false ? "checked" : ""}> on delivery</label></div>`;
  const kitRow = (k = {}) => { const it = cat.find((i) => i.id === k.item_id); return `<div class="bo-kit-row">
    <select name="kitem" aria-label="Item"><option value="">Item…</option>${cat.filter((i) => i.active).map((i) => `<option value="${esc(i.id)}" ${i.id === k.item_id ? "selected" : ""}>${esc(i.name)}</option>`).join("")}</select>
    <input name="kchoice" value="${esc(k.choice || "")}" placeholder="${esc(it?.choice_label || "Colour")}" aria-label="Choice" maxlength="60">
    <input name="ksize" value="${esc(k.size || "")}" placeholder="Size" aria-label="Size" maxlength="20">
    <input type="number" name="kqty" min="1" value="${k.qty || 1}" aria-label="Quantity" class="bo-qty">
    <button class="btn small ghost" type="button" data-x aria-label="Remove">✕</button></div>`; };
  body.innerHTML = `<form class="card grid bo-pad" id="bo-set" novalidate>
      <h2 class="bo-h span2">Order emails</h2>
      <label class="span2">Corporate email addresses (one per line). Every order goes to all of them.
        <textarea name="emails" rows="3">${esc(s.emails.join("\n"))}</textarea></label>
      <p class="small muted span2">Email is ${s.email_ready ? '<span class="ok-text">ready</span>' : "not set up yet (whoever looks after the app adds the email settings in Vercel)"}.</p>
      <label class="span2">Head office pickup address<textarea name="pickup" rows="2" maxlength="500">${esc(s.pickup_address)}</textarea></label>
      <label>Remind the location to confirm receipt after (days)<input type="number" name="days" min="1" max="60" value="${s.confirm_days}"></label>
      <h2 class="bo-h span2">GST and PST by province</h2>
      <p class="small muted span2">Check these against the Canada Revenue Agency and the province. They are copied into each order when it is submitted.</p>
      <div class="span2 bo-taxes">${Object.entries(s.taxes).map(([p, rows]) => `<div class="bo-prov"><b>${esc(p)}</b>${(rows.length ? rows : [{}]).map((t) => taxRow(p, t)).join("")}
        ${rows.length < 2 ? taxRow(p, { on_delivery: false }) : ""}</div>`).join("")}</div>
      <h2 class="bo-h span2">New location starter kit</h2>
      <p class="small muted span2">The standard opening set a new location orders in one tap: trays, cups, liner paper, gift cards, uniforms and flyers. The location checks sizes and quantities before sending.</p>
      <div class="span2" id="bo-kit">${(s.starter_kit.length ? s.starter_kit : [{}]).map(kitRow).join("")}</div>
      <div class="span2"><button class="btn small ghost" type="button" id="bo-kitadd">+ Item</button></div>
      <div class="actions span2"><span class="grow"></span><button class="btn primary" type="submit">Save settings</button></div></form>`;
  const form = $("#bo-set", body);
  $("#bo-kit", body).addEventListener("click", (e) => { if (e.target.matches("[data-x]")) e.target.closest(".bo-kit-row").remove(); });
  $("#bo-kitadd", body).addEventListener("click", () => $("#bo-kit", body).insertAdjacentHTML("beforeend", kitRow()));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const taxes = {};
    form.querySelectorAll(".bo-tax-row").forEach((r) => {
      const p = r.dataset.prov, name = r.querySelector("[name=tname]").value.trim(), rate = r.querySelector("[name=trate]").value.trim();
      taxes[p] = taxes[p] || [];
      if (name && rate) taxes[p].push({ name, rate, on_delivery: r.querySelector("[name=tdel]").checked });
    });
    const kit = [...form.querySelectorAll(".bo-kit-row")].map((r) => ({ item_id: r.querySelector("[name=kitem]").value,
      choice: r.querySelector("[name=kchoice]").value, size: r.querySelector("[name=ksize]").value, qty: Number(r.querySelector("[name=kqty]").value) || 1 }))
      .filter((k) => k.item_id);
    try {
      await api(`/api/branding/settings?brand_id=${BO.brand}`, { method: "PUT", body: {
        emails: form.emails.value.split(/[\n,;]+/).map((x) => x.trim()).filter(Boolean), pickup_address: form.pickup.value,
        confirm_days: Number(form.days.value) || 3, taxes, starter_kit: kit } });
      toast("Settings saved");
      BO.corp = await api(`/api/branding/corp?brand_id=${BO.brand}`);
      route();
    } catch (ex) { boFail(ex); }
  });
}

/* ---------- Alerts ---------- */
async function boAlerts(body) {
  const scope = boCorp() ? { brand_id: BO.brand } : { location_id: BO.loc };
  const rows = await api(`/api/branding/alerts?${boQ(scope)}`);
  const unread = rows.filter((n) => !n.read).length;
  body.innerHTML = `<div class="bo-bar"><span class="small muted">The last 60 days.</span><span class="grow"></span>
      ${unread ? `<button class="btn small" type="button" id="bo-readall">Mark all read</button>` : ""}</div>
    ${rows.length ? `<div class="card"><ul class="sl-alerts">${rows.map((n) => `<li class="${n.read ? "" : "unread"}">
      <span class="sl-alert-ic">${BO_ICON[n.kind] || "🔔"}</span>
      <div><a href="${n.link ? "#" + esc(n.link) : "#"}" data-read="${n.id}">${esc(n.message)}</a>
        <div class="small muted">${esc(boWhen(n.created_at))}${n.email === "sent" ? " · emailed" : ""}</div></div></li>`).join("")}</ul></div>`
      : `<div class="table-wrap"><div class="empty">No alerts.</div></div>`}`;
  $("#bo-readall", body)?.addEventListener("click", async () => {
    try { await api("/api/branding/alerts/read", { method: "POST", body: scope }); route(); } catch (ex) { boFail(ex); }
  });
  body.querySelectorAll("[data-read]").forEach((a) => a.addEventListener("click", () => {
    api("/api/branding/alerts/read", { method: "POST", body: { ...scope, ids: [Number(a.dataset.read)] } }).catch(() => {});
  }));
}
