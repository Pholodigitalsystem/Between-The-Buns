/* The OneNetSolution website (/site). Plain script, no build step.

   PRICES: change the plans here. Prices are per location per month, in Canadian dollars.
   "year" is the monthly price when paid yearly (2 months free). price: null shows "Let's talk". */
"use strict";
const CURRENCY = "CAD";
const PLANS = [
  { id: "starter", name: "Starter", month: 39, year: 32,
    about: "The everyday basics for a single location.",
    features: ["Checklists (opening, closing, mid-shift)", "Cleaning Schedule", "Temperature Log",
      "Emergency Contact List", "Manuals Library", "Up to 15 staff per location", "Email reminders"] },
  { id: "growth", name: "Growth", month: 79, year: 66, popular: true,
    about: "Every Task Management module for a busy location.",
    features: ["Everything in Starter", "All 14 Task Management modules", "Prep Count and Digital Order Sheet",
      "Cash Out, Inspections and Compliance", "Duty Board and Shift Log", "Unlimited staff", "Text message alerts",
      "Your logo, colours and theme"] },
  { id: "pro", name: "Pro", month: 129, year: 107,
    about: "Task Management plus inventory and food cost.",
    features: ["Everything in Growth", "Inventory Management", "Recipes and food cost", "Counts, transfers and wastage",
      "Actual vs. theoretical food cost", "Reports and PDF exports", "Priority support"] },
  { id: "enterprise", name: "Enterprise", month: null, year: null,
    about: "For head offices with many brands or locations.",
    features: ["Everything in Pro", "Brand and industry admins", "Corporate inspections and supply orders",
      "Marketing calendar and brand checks", "Modules built from your own procedures", "Data import and onboarding",
      "A dedicated account manager"] },
];
const PLAN_NOTE = "Prices are per location, per month, in Canadian dollars, plus GST/PST. " +
  "No setup fee. Change or cancel your plan at any time.";

/* The 14 Task Management modules: [name, what it does, icon] */
const FEATURES = [
  ["Checklist", "Opening, closing and mid-shift checklists with photos, critical items and sign-off.", "check"],
  ["Cleaning Schedule", "Daily and scheduled cleaning by equipment and area, with before and after photos.", "spark"],
  ["Temperature Log", "Coolers, freezers and hot holding checked on time, with alerts and an inspector-ready report.", "temp"],
  ["Prep Count Sheet", "Today's prep from your pars: what to make, what to pull, and who does each category.", "list"],
  ["Digital Order Sheet", "Order quantities from your pars in full cases, then receive and check every invoice.", "cart"],
  ["Cash Out", "Count the till, see over or short, payouts and wastage, with manager approval.", "cash"],
  ["Inspection", "Monthly in-house and surprise inspections, scored by area, with photos and actions.", "clip"],
  ["Compliance Folder", "Licences, certificates, insurance and tax dates, with reminders before they expire.", "shield"],
  ["Emergency Contact List", "Who to call for every service, one tap away, with step-by-step emergency steps.", "phone"],
  ["Login Vault", "Every login and code of a location, encrypted, with who opened what recorded.", "lock"],
  ["Manuals Library", "Every manual and guide in folders, searchable and readable offline.", "book"],
  ["Shift Log and Team Chat", "Shift notes, handovers and team chat with announcements and read receipts.", "chat"],
  ["Branding and Supply Orders", "Order branded and corporate supplies from head office, tracked to the door.", "box"],
  ["Marketing and Social Media", "The promotion and post calendar, with head office's brand check first.", "mega"],
];
const ICONS = {
  check: '<path d="M9 11l3 3 8-8"/><path d="M20 12v6a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h9"/>',
  spark: '<path d="M12 3l1.8 4.7L18.5 9.5 13.8 11.3 12 16l-1.8-4.7L5.5 9.5l4.7-1.8z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/>',
  temp: '<path d="M14 14.8V5a2 2 0 0 0-4 0v9.8a4 4 0 1 0 4 0z"/><path d="M12 9v7"/>',
  list: '<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4.5" cy="6" r="1"/><circle cx="4.5" cy="12" r="1"/><circle cx="4.5" cy="18" r="1"/>',
  cart: '<circle cx="9" cy="20" r="1.5"/><circle cx="18" cy="20" r="1.5"/><path d="M2 3h3l2.6 12.2a2 2 0 0 0 2 1.6h8.2a2 2 0 0 0 2-1.5L22 8H6"/>',
  cash: '<rect x="2" y="6" width="20" height="12" rx="2"/><circle cx="12" cy="12" r="2.5"/><path d="M6 9v.01M18 15v.01"/>',
  clip: '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V3h6v1"/><path d="M9 12l2 2 4-4"/>',
  shield: '<path d="M12 3l8 3v6c0 4.6-3.4 8.4-8 9-4.6-.6-8-4.4-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
  phone: '<path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1.9.4 1.8.7 2.7a2 2 0 0 1-.5 2.1L8 9.8a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.7.7a2 2 0 0 1 1.7 2z"/>',
  lock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
  book: '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20V3H6.5A2.5 2.5 0 0 0 4 5.5z"/><path d="M4 19.5A2.5 2.5 0 0 0 6.5 22H20v-5"/>',
  chat: '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 21l1.9-5.4A8 8 0 1 1 21 12z"/>',
  box: '<path d="M21 8l-9-5-9 5 9 5 9-5z"/><path d="M3 8v8l9 5 9-5V8"/><path d="M12 13v8"/>',
  mega: '<path d="M3 11v2a1 1 0 0 0 1 1h2l5 4V6L6 10H4a1 1 0 0 0-1 1z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13"/>',
};
/* Used when the industry list cannot be loaded. */
const FALLBACK_INDUSTRIES = ["Restaurants", "Hotels", "Coffee Shops", "Grocery Stores", "Retail Stores", "Clinics",
  "Dental Clinics", "Pharmacy", "Gyms and Fitness Centres", "Salons & Spas", "Car Wash", "Warehouses"];

const $ = (s, el = document) => el.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const svg = (name) => `<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8"
  stroke-linecap="round" stroke-linejoin="round">${ICONS[name] || ""}</svg>`;

/* Features */
$("#features-grid").innerHTML = FEATURES.map(([name, about, ic]) =>
  `<article class="feature card"><span class="f-icon">${svg(ic)}</span><h3>${esc(name)}</h3><p>${esc(about)}</p></article>`).join("");

/* Pricing */
let billing = "month";
function drawPlans() {
  $("#plans").innerHTML = PLANS.map((p) => {
    const price = p[billing];
    return `<article class="plan card ${p.popular ? "popular" : ""}">
      ${p.popular ? '<span class="plan-flag">Most popular</span>' : ""}
      <h3>${esc(p.name)}</h3><p class="plan-about">${esc(p.about)}</p>
      <div class="price">${price == null ? '<b class="talk">Let\'s talk</b>'
        : `<span class="cur">$</span><b>${price}</b><span class="per">/ location<br>/ month</span>`}</div>
      <p class="billed">${price == null ? "A plan made for your head office"
        : billing === "year" ? `$${price * 12} ${CURRENCY} a year per location` : `Billed monthly, ${CURRENCY}`}</p>
      <a class="btn ${p.popular ? "btn-primary" : "btn-outline"} wide" href="#demo" data-plan="${esc(p.name)}">
        ${price == null ? "Contact us" : "Book a demo"}</a>
      <ul class="checks">${p.features.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>
    </article>`;
  }).join("");
}
drawPlans();
$("#plan-note").textContent = PLAN_NOTE;
document.querySelectorAll("[data-bill]").forEach((b) => b.addEventListener("click", () => {
  billing = b.dataset.bill;
  document.querySelectorAll("[data-bill]").forEach((x) => x.classList.toggle("on", x === b));
  drawPlans();
}));
$("#f-plan").insertAdjacentHTML("beforeend", PLANS.map((p) => `<option>${esc(p.name)}</option>`).join(""));
document.addEventListener("click", (e) => {      // a plan's button fills in the form's plan
  const a = e.target.closest("[data-plan]");
  if (a) $("#f-plan").value = a.dataset.plan;
});

/* Industries */
let industries = FALLBACK_INDUSTRIES.map((name) => ({ name, ready: name === "Restaurants" }));
function drawIndustries() {
  const q = $("#ind-search").value.trim().toLowerCase();
  const list = industries.filter((i) => !q || i.name.toLowerCase().includes(q));
  $("#ind-list").innerHTML = list.map((i) => `<li class="${i.ready ? "ready" : ""}"><span>${esc(i.name)}</span>
    ${i.ready ? '<span class="badge ready">Ready today</span>' : ""}</li>`).join("");
  $("#ind-empty").hidden = !(q && !list.length);
}
function fillIndustryForm() {
  $("#f-industry").innerHTML = '<option value="">Choose your industry</option>' +
    industries.map((i) => `<option>${esc(i.name)}</option>`).join("") + "<option>Other</option>";
}
$("#ind-search").addEventListener("input", drawIndustries);
fetch("/api/public/site").then((r) => (r.ok ? r.json() : null)).then((j) => {
  if (j && Array.isArray(j.industries) && j.industries.length) {
    // ready industries first, then A to Z
    industries = j.industries.slice().sort((a, b) => (b.ready - a.ready) || a.name.localeCompare(b.name));
  }
}).catch(() => {}).finally(() => {
  const n = industries.length;
  $("#stat-industries").textContent = n >= 10 ? `${Math.floor(n / 10) * 10}+` : String(n);
  $("#ind-count").textContent = n >= 10 ? `${n} industries` : "every industry";
  drawIndustries();
  fillIndustryForm();
});

/* Book a demo */
$("#demo-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target, msg = $("#form-msg"), btn = f.querySelector("button[type=submit]");
  const data = Object.fromEntries(new FormData(f).entries());
  msg.className = "form-msg";
  if (!data.name.trim()) { msg.textContent = "Please enter your name."; msg.classList.add("bad"); f.name.focus(); return; }
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(data.email.trim())) {
    msg.textContent = "Please enter a valid email address."; msg.classList.add("bad"); f.email.focus(); return;
  }
  btn.disabled = true;
  btn.textContent = "Sending...";
  try {
    const r = await fetch("/api/public/enquiries", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : "Something went wrong. Please try again.");
    f.reset();
    msg.textContent = "Thank you! We have your request and will be in touch soon.";
    msg.classList.add("good");
  } catch (ex) {
    msg.textContent = ex.message;
    msg.classList.add("bad");
  } finally {
    btn.disabled = false;
    btn.textContent = "Book my demo";
  }
});

/* Phone menu */
$("#nav-menu").addEventListener("click", () => {
  const open = document.body.classList.toggle("menu-open");
  $("#nav-menu").setAttribute("aria-expanded", String(open));
});
$("#nav-links").addEventListener("click", (e) => {
  if (e.target.closest("a")) { document.body.classList.remove("menu-open"); $("#nav-menu").setAttribute("aria-expanded", "false"); }
});
$("#year").textContent = new Date().getFullYear();
