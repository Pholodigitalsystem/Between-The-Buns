/* The OneNetSolution website (/site). Plain script, no build step.

   PRICES: change the plans here. Prices are per location per month, in Canadian dollars.
   "year" is the monthly price when paid yearly (2 months free). price: null shows "Let's talk". */
"use strict";
const CURRENCY = "CAD";
const PLANS = [
  { id: "starter", name: "Starter", month: 39, year: 32,
    about: "The everyday basics for a single location.",
    features: ["Checklists (opening, closing, daily)", "Cleaning and maintenance schedule", "Equipment and safety logs",
      "Emergency Contact List", "Manuals and training library", "Up to 15 staff per location", "Email reminders"] },
  { id: "growth", name: "Growth", month: 79, year: 66, popular: true,
    about: "Every Task Management module for a busy location.",
    features: ["Everything in Starter", "All Task Management modules", "Inspections and audits",
      "Ordering, receiving and cash out", "Compliance folder and Login Vault", "Duty Board, Shift Log and Team Chat",
      "Unlimited staff", "Text message alerts", "Your logo, colours and theme"] },
  { id: "pro", name: "Pro", month: 129, year: 107,
    about: "Task Management plus inventory and costs.",
    features: ["Everything in Growth", "Inventory Management", "Stock counts and low-stock alerts", "Transfers, usage and wastage",
      "Cost and usage reports", "Reports and PDF exports", "Priority support"] },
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
  ["Checklists", "Opening, closing and daily checklists with photos, critical items and manager sign-off.", "check"],
  ["Cleaning and Maintenance", "Cleaning and upkeep by area and equipment, daily or on a schedule, with before and after photos.", "spark"],
  ["Equipment and Safety Logs", "Temperatures, readings and safety checks done on time, with alerts when something is off.", "temp"],
  ["Daily Task Lists", "Each day's work from your standards: what to do, how much, and who does it.", "list"],
  ["Ordering and Receiving", "Order supplies from your par levels, then receive deliveries and check every invoice.", "cart"],
  ["Cash Out", "Count the till, see over or short, payouts and daily sales, with manager approval.", "cash"],
  ["Inspections and Audits", "In-house and surprise inspections, scored by area, with photos and follow-up actions.", "clip"],
  ["Compliance Folder", "Licences, certificates, insurance and tax dates, with reminders before they expire.", "shield"],
  ["Emergency Contacts", "Who to call for every service, one tap away, with step-by-step emergency steps.", "phone"],
  ["Login Vault", "Every login and code of a location, encrypted, with who opened what recorded.", "lock"],
  ["Manuals and Training", "Every manual, guide and procedure in folders, searchable and readable offline.", "book"],
  ["Shift Log and Team Chat", "Shift notes, handovers and team chat with announcements and read receipts.", "chat"],
  ["Supply Orders", "Order branded and head-office supplies, tracked from approval to the door.", "box"],
  ["Marketing and Social Media", "The promotion and post calendar, with head office's brand check first.", "mega"],
];

/* What we offer each kind of business: [title, the industries, what they get, icon] */
const SOLUTIONS = [
  ["Hotels and Motels", "Hotels, motels, event venues", ["Housekeeping and room checklists", "Room and property inspections",
    "Maintenance and repair list", "Linen and supply stock"], "bed"],
  ["Retail and Convenience", "Retail, grocery, convenience, liquor, cannabis, pharmacy", ["Opening and closing checklists",
    "Cash out and daily sales", "Stock counts and reorders", "Store audits with photos"], "bag"],
  ["Clinics and Health", "Clinics, dental, veterinary, home and senior care", ["Cleaning and sterilization logs",
    "Fridge and equipment temperature logs", "Staff licences and certificates", "Emergency steps for every room"], "cross"],
  ["Gyms, Salons and Spas", "Gyms, salons, spas, barber shops, sports complexes", ["Equipment cleaning schedules",
    "Daily safety walk-throughs", "Product and retail stock", "Staff duties and shift notes"], "dumbbell"],
  ["Warehouses and Logistics", "Warehouses, distribution, manufacturing, transportation", ["Pre-use equipment checks",
    "Safety inspections and audits", "Stock, transfers and supplies", "Shift handovers and team chat"], "truck"],
  ["Property and Facilities", "Property management, cleaning and security companies", ["Site checklists with photos",
    "Cleaning schedules for every site", "Repair list with recommended companies", "Contacts and logins for every building"], "building"],
  ["Care and Education", "Daycares, schools, learning and activity centres", ["Daily safety and room checks",
    "Cleaning and sanitizing logs", "Staff certificates and compliance", "Emergency contacts and steps"], "school"],
  ["Automotive", "Auto repair, dealerships, car wash, gas stations", ["Bay and equipment checks", "Parts and supply stock",
    "Cash out and daily sales", "Inspections and repair list"], "car"],
  ["Food and Hospitality", "Restaurants, cafes, catering", ["Prep, ordering and food safety logs", "Opening and closing checklists",
    "Inventory and food cost", "Inspections and cash out"], "cup"],
];
const ICONS = {
  bed: '<path d="M3 18V7M3 14h18v4M21 14v-2a3 3 0 0 0-3-3h-7v5"/><circle cx="7" cy="11" r="2"/>',
  bag: '<path d="M6 7h12l1 13H5z"/><path d="M9 7a3 3 0 0 1 6 0"/>',
  cross: '<rect x="3" y="3" width="18" height="18" rx="4"/><path d="M12 8v8M8 12h8"/>',
  dumbbell: '<path d="M6 7v10M18 7v10M3 10v4M21 10v4M6 12h12"/>',
  truck: '<path d="M2 6h12v10H2zM14 9h4l3 3v4h-7"/><circle cx="6" cy="18" r="2"/><circle cx="17" cy="18" r="2"/>',
  building: '<path d="M4 21V5a1 1 0 0 1 1-1h9a1 1 0 0 1 1 1v16M15 9h4a1 1 0 0 1 1 1v11M3 21h18"/><path d="M8 8h3M8 12h3M8 16h3"/>',
  school: '<path d="M2 9l10-5 10 5-10 5z"/><path d="M6 11v5c0 1.5 2.7 3 6 3s6-1.5 6-3v-5"/>',
  car: '<path d="M5 16l1.5-5a2 2 0 0 1 1.9-1.4h7.2a2 2 0 0 1 1.9 1.4L19 16"/><rect x="3" y="16" width="18" height="4" rx="1.5"/><circle cx="7.5" cy="18" r=".6"/><circle cx="16.5" cy="18" r=".6"/>',
  cup: '<path d="M4 8h13v5a6 6 0 0 1-6 6H10a6 6 0 0 1-6-6z"/><path d="M17 10h1.5a2.5 2.5 0 0 1 0 5H17M8 3v2M12 3v2"/>',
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

/* Solutions by industry */
$("#solutions-grid").innerHTML = SOLUTIONS.map(([title, who, items, ic]) =>
  `<article class="solution card"><div class="s-head"><span class="f-icon">${svg(ic)}</span><div><h3>${esc(title)}</h3>
    <p class="s-who">${esc(who)}</p></div></div><ul class="checks">${items.map((i) => `<li>${esc(i)}</li>`).join("")}</ul></article>`).join("");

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
let industries = FALLBACK_INDUSTRIES.map((name) => ({ name }));
function drawIndustries() {
  const q = $("#ind-search").value.trim().toLowerCase();
  const list = industries.filter((i) => !q || i.name.toLowerCase().includes(q));
  $("#ind-list").innerHTML = list.map((i) => `<li><span>${esc(i.name)}</span></li>`).join("");
  $("#ind-empty").hidden = !(q && !list.length);
}
function fillIndustryForm() {
  $("#f-industry").innerHTML = '<option value="">Choose your industry</option>' +
    industries.map((i) => `<option>${esc(i.name)}</option>`).join("") + "<option>Other</option>";
}
$("#ind-search").addEventListener("input", drawIndustries);
fetch("/api/public/site").then((r) => (r.ok ? r.json() : null)).then((j) => {
  if (j && Array.isArray(j.industries) && j.industries.length) {
    industries = j.industries.slice().sort((a, b) => a.name.localeCompare(b.name));
  }
}).catch(() => {}).finally(() => {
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
