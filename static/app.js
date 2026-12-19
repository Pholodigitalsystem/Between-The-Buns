/* OneNetSolution: the platform admin (brands, their locations and people) and
   Phase 1 Task Management. Plain JavaScript, no build step. Module screens have their own
   files (cash-out.js). People of a brand see that brand's name, logo and colour. */
"use strict";

const $ = (sel, el = document) => el.querySelector(sel);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const PLATFORM_COLOUR = "#1f4e79";
const state = { me: null, options: null, platform: "OneNetSolution", filters: {} };
let token = localStorage.getItem("rds_token") || localStorage.getItem("btb_token") || "";

/* ---------- API ---------- */
async function api(path, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (token) headers.Authorization = "Bearer " + token;
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  let res;
  try {
    res = await fetch(path, { ...opts, headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined });
  } catch (_) { // no internet: Emergency Contacts can show its offline copy
    throw Object.assign(new Error("No internet connection. Try again when you are back online."), { offline: true });
  }
  if (res.status === 401 && path !== "/api/auth/login") {
    signedOut();
    throw new Error("Please sign in again");
  }
  if (!res.ok) {
    let msg = res.statusText;
    try { const j = await res.json(); msg = typeof j.detail === "string" ? j.detail : msg; } catch (_) {}
    throw Object.assign(new Error(msg || "Something went wrong"), { status: res.status });
  }
  const type = res.headers.get("content-type") || "";
  return type.includes("application/json") ? res.json() : res;
}

function toast(msg, bad = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.style.whiteSpace = "pre-line";
  t.className = "show" + (bad ? " bad" : "");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.className = ""), bad ? 5000 : 2500);
}

function when(iso) {
  if (!iso) return "—";
  const d = new Date(iso.endsWith("Z") ? iso : iso + "Z"); // server stores UTC
  return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

const money = (v, sign = false) => v == null || v === "" ? "—" :
  (sign && v > 0.004 ? "+" : "") + Number(v).toLocaleString("en-CA", { style: "currency", currency: "CAD" });
const today = () => new Date().toLocaleDateString("en-CA"); // YYYY-MM-DD, this device's time zone
const daysAgo = (n) => { const d = new Date(); d.setDate(d.getDate() - n); return d.toLocaleDateString("en-CA"); };
const niceDate = (iso) => iso ? new Date(iso + "T12:00").toLocaleDateString(undefined,
  { weekday: "short", month: "short", day: "numeric", year: "numeric" }) : "—";

/** A pop-up window. Returns the <dialog>; it removes itself when closed. */
function modal(title, html, { wide = false } = {}) {
  const d = document.createElement("dialog");
  if (wide) d.classList.add("wide");
  d.innerHTML = `<div class="dlg"><div class="dlg-head"><h2>${esc(title)}</h2>
    <button class="x" type="button" aria-label="Close">×</button></div>${html}</div>`;
  document.body.append(d);
  d.querySelector(".x").addEventListener("click", () => d.close());
  d.addEventListener("close", () => d.remove());
  d.showModal();
  return d;
}

function fillSelect(sel, obj, label = (k, v) => v) {
  sel.innerHTML = Object.entries(obj).map(([k, v]) =>
    `<option value="${esc(k)}">${esc(label(k, v))}</option>`).join("");
}

/* ---------- Look: platform blue for admins, the brand's colour and logo for its people ---------- */
/* Themes: how a brand's portal looks. The colour comes from the brand; a theme sets the header,
   the page background, the corners and the shadows. The names match THEMES in app/routers/brands.py. */
const THEMES = {
  classic: { name: "Classic", about: "Deep header in your colour" },
  fresh: { name: "Fresh", about: "White header with a colour line" },
  bold: { name: "Bold", about: "Dark header, strong contrast" },
  soft: { name: "Soft", about: "Gentle tints and round shapes" },
  sharp: { name: "Sharp", about: "Colour header, square corners" },
};

/** The CSS settings for a colour and a theme. */
function themeVars(hex, theme = "classic") {
  if (!/^#[0-9a-f]{6}$/i.test(hex || "")) hex = PLATFORM_COLOUR;
  const n = parseInt(hex.slice(1), 16);
  const c = [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  const hx = (v) => "#" + v.map((x) => Math.round(Math.max(0, Math.min(255, x))).toString(16).padStart(2, "0")).join("");
  const mix = (t, base = c) => base.map((x) => x + (255 - x) * t);
  const toward = (a, g, t) => a.map((x) => x + (g - x) * t);
  const shade = (f) => hx(c.map((x) => x * f));
  const lum = (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) / 255;
  const onBun = lum > 0.6 ? shade(0.3) : "#ffffff";
  const brown = shade(lum > 0.5 ? 0.32 : 0.55);
  const v = {
    "--bun": hx(c), "--bun-dark": shade(0.8), "--on-bun": onBun, "--brown": brown,
    "--brown-2": shade(lum > 0.5 ? 0.45 : 0.7), "--cream": hx(mix(0.95)), "--tint": hx(mix(0.9)),
    "--tint-2": hx(mix(0.8)), "--line": hx(toward(mix(0.8), 221, 0.5)), "--input-line": hx(toward(mix(0.6), 200, 0.5)),
    "--radius": "12px", "--r-btn": "10px", "--r-in": "9px",
    "--shadow": "0 1px 2px rgba(0,0,0,.06), 0 4px 14px rgba(0,0,0,.05)",
    "--top-bg": brown, "--top-fg": "#ffffff", "--top-dim": "rgba(255,255,255,.86)", "--top-hover": "rgba(255,255,255,.1)",
    "--top-line": "transparent", "--top-btn-line": "rgba(255,255,255,.3)", "--nav-on-bg": hx(c), "--nav-on-fg": onBun,
  };
  const rgba = (h, a) => { const m = parseInt(h.slice(1), 16); return `rgba(${(m >> 16) & 255},${(m >> 8) & 255},${m & 255},${a})`; };
  // banners with the brand's photo: dark brand colour over the picture, so white writing stays readable
  v["--overlay-a"] = rgba(brown, 0.92);
  v["--overlay-b"] = rgba(shade(lum > 0.5 ? 0.6 : 0.85), 0.55);
  if (theme === "fresh") {
    Object.assign(v, { "--top-bg": "#ffffff", "--top-fg": brown, "--top-dim": "#4b5563", "--top-hover": hx(mix(0.92)),
      "--top-line": hx(c), "--top-btn-line": hx(toward(mix(0.8), 221, 0.5)), "--nav-on-bg": hx(mix(0.85)), "--nav-on-fg": brown,
      "--cream": "#f6f7f9", "--radius": "14px", "--shadow": "0 1px 2px rgba(16,24,40,.05), 0 6px 18px rgba(16,24,40,.06)" });
  } else if (theme === "bold") {
    Object.assign(v, { "--top-bg": "#16181b", "--brown": "#16181b", "--brown-2": "#2b3036", "--cream": "#f1f2f4",
      "--tint": "#e6e8eb", "--tint-2": "#d3d7dc", "--line": "#d6d9dd", "--radius": "10px", "--r-btn": "8px", "--r-in": "8px",
      "--shadow": "0 1px 2px rgba(0,0,0,.08), 0 6px 16px rgba(0,0,0,.08)" });
  } else if (theme === "soft") {
    Object.assign(v, { "--top-bg": hx(mix(0.84)), "--top-fg": brown, "--top-dim": shade(lum > 0.5 ? 0.45 : 0.7),
      "--top-hover": "rgba(255,255,255,.5)", "--top-btn-line": hx(mix(0.6)), "--nav-on-bg": "#ffffff", "--nav-on-fg": brown,
      "--cream": hx(mix(0.965)), "--radius": "20px", "--r-btn": "999px", "--r-in": "14px",
      "--shadow": "0 2px 6px rgba(0,0,0,.04), 0 10px 24px rgba(0,0,0,.05)" });
  } else if (theme === "sharp") {
    const light = onBun !== "#ffffff";
    Object.assign(v, { "--top-bg": hx(c), "--top-fg": onBun, "--top-dim": light ? shade(0.35) : "rgba(255,255,255,.9)",
      "--top-hover": light ? "rgba(0,0,0,.08)" : "rgba(255,255,255,.14)",
      "--top-btn-line": light ? "rgba(0,0,0,.25)" : "rgba(255,255,255,.4)",
      "--nav-on-bg": light ? "rgba(0,0,0,.14)" : "rgba(255,255,255,.22)", "--nav-on-fg": onBun,
      "--cream": "#f5f6f7", "--radius": "4px", "--r-btn": "4px", "--r-in": "3px", "--shadow": "none" });
  }
  return v;
}

/* Typefaces kept in static/fonts (open font licence). The names match FONTS in app/routers/brands.py. */
const SYSTEM_FONT = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif';
const FONTS = {
  standard: { name: "Standard", about: "Inter and Plus Jakarta", body: `"Inter Var", ${SYSTEM_FONT}`,
    head: `"Jakarta Var", "Inter Var", ${SYSTEM_FONT}` },
  inter: { name: "Modern", about: "Inter", body: `"Inter Var", ${SYSTEM_FONT}` },
  "dm-sans": { name: "Clean", about: "DM Sans", body: `"DM Sans Var", ${SYSTEM_FONT}` },
  nunito: { name: "Friendly", about: "Nunito", body: `"Nunito Var", ${SYSTEM_FONT}` },
  montserrat: { name: "Strong", about: "Montserrat", body: `"Montserrat Var", ${SYSTEM_FONT}` },
  "playfair-display": { name: "Elegant", about: "Playfair Display titles", body: `"Inter Var", ${SYSTEM_FONT}`,
    head: '"Playfair Var", Georgia, "Times New Roman", serif' },
  lora: { name: "Classic", about: "Lora titles", body: `"Inter Var", ${SYSTEM_FONT}`, head: '"Lora Var", Georgia, serif' },
  outfit: { name: "Fresh", about: "Outfit", body: `"Outfit Var", ${SYSTEM_FONT}` },
};

/** Everything that makes the portal look like the brand: colour, theme, font, second colour and the
 *  browser tab's icon. No brand (admins, or nobody signed in): the platform's look. */
function applyLook(b) {
  applyTheme(b ? b.colour : PLATFORM_COLOUR, b?.theme);
  const f = FONTS[b?.font] || FONTS.standard, root = document.documentElement.style;
  root.setProperty("--font-body", f.body);
  root.setProperty("--font-head", f.head || f.body);
  root.setProperty("--accent", /^#[0-9a-f]{6}$/i.test(b?.accent || "") ? b.accent : "var(--bun)");
  root.setProperty("--cover", b?.cover_url ? `url("${b.cover_url}")` : "none");
  // the browser tab and home-screen icon: the logo, or the initials on the brand colour
  let href = "/icon.svg";
  if (b?.logo_url) href = b.logo_url;
  else if (b) {
    const c = /^#[0-9a-f]{6}$/i.test(b.colour || "") ? b.colour : PLATFORM_COLOUR;
    href = "data:image/svg+xml," + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="14" fill="${c}"/><text x="32" y="41" font-family="Arial,sans-serif" font-size="26" font-weight="700" text-anchor="middle" fill="${onColour(c)}">${initials(b.name).replace(/[<&>]/g, "")}</text></svg>`);
  }
  document.querySelectorAll('link[rel="icon"], link[rel="apple-touch-icon"]').forEach((l) => { l.href = href; });
}

function applyTheme(hex, theme = "classic") {
  if (!THEMES[theme]) theme = "classic";
  const v = themeVars(hex, theme), root = document.documentElement;
  for (const [k, x] of Object.entries(v)) root.style.setProperty(k, x);
  root.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", v["--top-bg"]);
}

/* Line icons (24 x 24, drawn with the text colour) for the menu and the modules. */
const ICONS = {
  grid: '<rect x="3.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.5"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.6-6.5 8-6.5s8 2.5 8 6.5"/>',
  building: '<path d="M3 21h18M5 21V8l6-4v17M11 21V10l8 3v8"/><path d="M8 11v.01M8 15v.01M15 15v.01M15 18v.01"/>',
  star: '<path d="M12 3l2.6 5.6 6 .7-4.5 4.1 1.2 6L12 16.5 6.7 19.4l1.2-6L3.4 9.3l6-.7z"/>',
  people: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c0-3.5 2.9-5.5 6.5-5.5s6.5 2 6.5 5.5"/><path d="M16 4.5a3.5 3.5 0 010 7M18 14.6c2 .7 3.5 2.4 3.5 5.4"/>',
  pulse: '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
  inbox: '<path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.5 5.1 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.5-6.9A2 2 0 0 0 16.8 4H7.2a2 2 0 0 0-1.7 1.1z"/>',
  palette: '<path d="M12 3a9 9 0 100 18c1.1 0 2-.9 2-2 0-.5-.2-1-.5-1.3-.3-.4-.5-.8-.5-1.3 0-1.1.9-2 2-2h2.4A4.6 4.6 0 0021 9.8C21 6 17 3 12 3z"/><circle cx="7.5" cy="11" r="1"/><circle cx="10" cy="7" r="1"/><circle cx="15" cy="7" r="1"/>',
  upload: '<path d="M12 16V4M7 9l5-5 5 5M4 16v3a2 2 0 002 2h12a2 2 0 002-2v-3"/>',
  checklist: '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V3h6v1M9 11l2 2 4-4M9 17h6"/>',
  cleaning: '<path d="M12 3l1.8 4.2L18 9l-4.2 1.8L12 15l-1.8-4.2L6 9l4.2-1.8z"/><path d="M19 15l.8 1.7 1.7.8-1.7.8L19 20l-.8-1.7-1.7-.8 1.7-.8zM5 16l.6 1.4L7 18l-1.4.6L5 20l-.6-1.4L3 18l1.4-.6z"/>',
  prep_count: '<path d="M7 18h10v3H7zM7 18v-5a4 4 0 01-.5-7.9A5 5 0 0112 3a5 5 0 015.5 2.1A4 4 0 0117 13v5"/>',
  temperature_log: '<path d="M14 14.8V5a2 2 0 00-4 0v9.8a4 4 0 104 0z"/><path d="M12 9v7"/>',
  cash_out: '<rect x="2.5" y="6" width="19" height="12" rx="2"/><circle cx="12" cy="12" r="2.5"/><path d="M6 9.5v.01M18 14.5v.01"/>',
  order_sheet: '<circle cx="9" cy="20" r="1.4"/><circle cx="18" cy="20" r="1.4"/><path d="M2.5 3.5h3l2.4 11.2a1.5 1.5 0 001.5 1.2h8.4a1.5 1.5 0 001.5-1.1L21 8H6.6"/>',
  inspection: '<circle cx="11" cy="11" r="6.5"/><path d="M20.5 20.5l-4.9-4.9M8.5 11l1.8 1.8 3.2-3.3"/>',
  compliance: '<path d="M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z"/><path d="M9 13l2 2 4-4"/>',
  emergency_contacts: '<path d="M5 4h3.5l1.5 4.5-2 1.3a11 11 0 006.2 6.2l1.3-2 4.5 1.5V19a2 2 0 01-2 2A16 16 0 013 6a2 2 0 012-2z"/>',
  login_vault: '<rect x="4.5" y="10.5" width="15" height="10" rx="2"/><path d="M8 10.5V7.5a4 4 0 018 0v3M12 15v2"/>',
  manuals: '<path d="M4 5.5A2.5 2.5 0 016.5 3H20v15H6.5A2.5 2.5 0 004 20.5z"/><path d="M4 20.5A2.5 2.5 0 016.5 18H20v3H6.5A2.5 2.5 0 014 20.5zM8 7h8"/>',
  branding_orders: '<path d="M21 8l-9-5-9 5 9 5 9-5zM3 8v8l9 5 9-5V8M12 13v8"/>',
  marketing: '<path d="M3 10v4a1 1 0 001 1h3l6 4V5L7 9H4a1 1 0 00-1 1zM16.5 8.5a5 5 0 010 7M19 6a8.5 8.5 0 010 12"/>',
  shift_log: '<path d="M4 5h16v11H9l-5 4z"/><path d="M8 9.5h8M8 12.5h5"/>',
  inventory: '<path d="M4 20V10M10 20V4M16 20v-7M21 20H3"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  pencil: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/>',
  trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  signin: '<path d="M10 17l5-5-5-5M15 12H3"/><path d="M14 4h4a2 2 0 012 2v12a2 2 0 01-2 2h-4"/>',
  download: '<path d="M12 4v12M7 11l5 5 5-5M4 20h16"/>',
  corporate: '<path d="M3 21h18M4 21V7l8-4 8 4v14"/><path d="M9 21v-5h6v5M8 10h.01M12 10h.01M16 10h.01M8 13.5h.01M16 13.5h.01"/>',
  board: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M3.5 9h17M9 9v10.5"/>',
};
const icon = (name, cls = "ic") => `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor"
  stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${ICONS[name] || ICONS.grid}</svg>`;

/** The icon beside each page's title (module pages use their module's icon). */
const PAGE_ICONS = { enquiries: "inbox", industries: "building", brands: "star", people: "people", activity: "pulse", account: "user",
  "brand-look": "palette", duties: "board" };
const pageIcon = (name) => PAGE_ICONS[name] || (ICONS[name.replace(/-/g, "_")] ? name.replace(/-/g, "_") : "");

/** Puts the page's icon in front of its title. Pages redraw themselves (tabs, filters), so this runs
 *  whenever the content changes. */
function decorateTitle() {
  if (!state.me) return;
  const ic = pageIcon((location.hash.slice(1) || homeView()).split("/")[0]);
  const head = document.querySelector("#content .page-head");
  if (!ic || !head || head.querySelector(".ph-icon") || !head.querySelector("h1")) return;
  head.classList.add("has-icon");
  head.querySelector("h1").insertAdjacentHTML("beforebegin", `<span class="ph-icon">${icon(ic)}</span>`);
}

/** A brand's own colours and photo on one element (admin pages show many brands at once). */
function lookStyle(b) {
  const v = themeVars(b.colour, b.theme);
  const accent = /^#[0-9a-f]{6}$/i.test(b.accent || "") ? b.accent : v["--bun"];
  const cover = b.cover_url ? `url('${encodeURI(b.cover_url)}')` : "none";
  return `--overlay-a:${v["--overlay-a"]};--overlay-b:${v["--overlay-b"]};--brown:${v["--brown"]};--accent:${accent};--cover:${cover}`;
}
const headFont = (b) => { const f = FONTS[b.font]; return f && b.font !== "standard" ? `font-family:${f.head || f.body}` : ""; };

const initials = (name) => (name || "?").split(/\s+/).filter((w) => /^[A-Za-z0-9]/.test(w))
  .filter((w, i, a) => a.length < 3 || !/^(the|of|and|&)$/i.test(w)).slice(0, 2).map((w) => w[0].toUpperCase()).join("");

/** Dark text on a light colour, white text on a dark one. */
function onColour(hex) {
  const n = parseInt((hex || PLATFORM_COLOUR).slice(1), 16);
  const c = [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  return (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) / 255 > 0.6
    ? "#" + c.map((x) => Math.round(x * 0.3).toString(16).padStart(2, "0")).join("") : "#ffffff";
}

/** A brand's logo, or its initials on its colour when there is no logo. */
function brandMark(b, cls = "mark") {
  const colour = /^#[0-9a-f]{6}$/i.test(b.colour || "") ? b.colour : PLATFORM_COLOUR;
  return b.logo_url ? `<img class="${cls} logo-img" src="${esc(b.logo_url)}" alt="${esc(b.name)} logo">`
    : `<span class="${cls}" style="background:${colour};color:${onColour(colour)}">${esc(initials(b.name))}</span>`;
}

/** The platform's name as its wordmark: OneNet in bold, Solution lighter (any other name as it is). */
function wordmark(name) {
  const m = /^(OneNet)(Solution)$/.exec(name || "");
  return m ? `<span class="wm"><b>${m[1]}</b><span>${m[2]}</span></span>` : esc(name || "");
}

function setIdentity() {
  const b = state.me?.brand;
  applyLook(b);
  // The sign-in page on this device shows the brand next time (a logo, a photo and colours are not secret).
  if (b) localStorage.setItem("rds_look", JSON.stringify({ name: b.name, colour: b.colour, theme: b.theme, font: b.font,
    accent: b.accent, tagline: b.tagline, logo_url: b.logo_url, cover_url: b.cover_url }));
  else localStorage.removeItem("rds_look");
  const me = state.me;
  if (me) $("#me-card").innerHTML = `<span class="avatar sm">${esc(initials(me.name))}</span>
    <span class="me-txt"><b>${esc(me.name)}</b><small>${esc(me.role_name || "")}</small></span>`;
  $("#identity").innerHTML = b ? `${brandMark(b, "logo")}<span>${esc(b.name)}</span>`
    : `<img src="/icon.svg" alt="" class="logo"><span>${wordmark(state.platform)}</span>`;
  document.title = b ? b.name : state.platform;
}

/* ---------- Sign in / out ---------- */
function savedLook() {
  try { return JSON.parse(localStorage.getItem("rds_look") || "null"); } catch (_) { return null; }
}

/** The sign-in card shows the brand last used on this device, or the platform. */
function loginLook() {
  const look = savedLook(), block = $("#login-view .brand-block");
  applyLook(look);
  // the photo side of the sign-in page (on a wide screen)
  $("#ls-mark").innerHTML = look ? brandMark(look, "mark ls-logo") : '<img src="/icon.svg" alt="" class="ls-logo">';
  $("#ls-name").innerHTML = look ? esc(look.name) : wordmark(state.platform);
  $("#ls-tag").textContent = look ? (look.tagline || "Welcome back. Sign in to start your shift.")
    : "Every location, every task and every team, in one place.";
  $("#ls-foot").hidden = !look;
  block.querySelector(".login-mark").innerHTML = look ? brandMark(look, "logo-lg mark") : '<img src="/icon.svg" alt="" class="logo-lg">';
  $("#platform-name").innerHTML = look ? esc(look.name) : wordmark(state.platform);
  $("#login-powered").hidden = !look;
  $("#login-other").hidden = !look;
  $(".login-foot").hidden = !look;
}
$("#login-other").addEventListener("click", () => { localStorage.removeItem("rds_look"); loginLook(); });

async function showLogin() {
  loginLook();
  $("#app-view").hidden = true;
  $("#login-view").hidden = false;
  const note = $("#setup-note");
  note.innerHTML = note.dataset.text || (note.dataset.text = note.innerHTML);
  try {
    const h = await fetch("/api/health").then((r) => r.json());
    if (h.platform) { state.platform = h.platform; if (!savedLook()) { $("#platform-name").innerHTML = wordmark(h.platform); $("#ls-name").innerHTML = wordmark(h.platform); } document.title = h.platform; }
    if (h.problem) note.textContent = "The system cannot start yet. " + h.problem;
    else if (h.setup_problem) note.append(Object.assign(document.createElement("p"), { textContent: h.setup_problem }));
    note.hidden = !!h.admin_ready && !h.problem;
  } catch (_) {}
  $("#login-form [name=email]").focus();
}

function signedOut() {
  clearTimeout(idle.timer);
  token = "";
  $("#toast").className = "";
  localStorage.removeItem("rds_token");
  localStorage.removeItem("btb_token");
  localStorage.removeItem("rds_ec_offline"); // the Emergency Contacts offline copy goes with the sign-in
  localStorage.removeItem("rds_ml_offline"); // and so do manuals saved for offline reading
  // and today's checklists kept for no internet, with anything done on them not sent yet
  ["rds_ck_offline", "rds_ck_queue", "rds_ck_problems"].forEach((k) => localStorage.removeItem(k));
  // and the shift log and chat kept for no internet, with messages not sent yet
  ["rds_sl_offline", "rds_sl_queue"].forEach((k) => localStorage.removeItem(k));
  // and Branding orders being built on this device and not sent yet
  Object.keys(localStorage).filter((k) => k.startsWith("rds_bo_cart_")).forEach((k) => localStorage.removeItem(k));
  // and inspections in progress kept on this device, with answers and photos not sent yet
  Object.keys(localStorage).filter((k) => k.startsWith("rds_in_q:") || k.startsWith("rds_in_snap:")).forEach((k) => localStorage.removeItem(k));
  if ("caches" in window) {
    caches.delete("rds-manuals").catch(() => {});
    caches.delete("rds-ck-photos").catch(() => {});
  }
  state.me = null;
  showLogin();
}

$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target, err = $("#login-error"), btn = f.querySelector("button");
  err.hidden = true;
  btn.disabled = true;
  try {
    const r = await api("/api/auth/login", { method: "POST",
      body: { email: f.email.value, password: f.password.value } });
    token = r.token;
    localStorage.setItem("rds_token", token);
    localStorage.removeItem("btb_token");
    f.reset();
    if (!/^#manuals\//.test(location.hash)) location.hash = ""; // a poster's QR code opens its manual after sign-in
    await start();
  } catch (ex) {
    err.textContent = ex.message;
    err.hidden = false;
  } finally {
    btn.disabled = false;
  }
});

$("#logout").addEventListener("click", async () => {
  const unsent = typeof ckUnsent === "function" ? ckUnsent() : 0; // checklist answers made with no internet
  if (unsent && !confirm(`${unsent} checklist change${unsent === 1 ? " was" : "s were"} made with no internet and not sent yet. ` +
    "Signing out deletes them from this device. Sign out anyway?")) return;
  try { await api("/api/auth/logout", { method: "POST" }); } catch (_) {}
  signedOut();
});

/* ---------- Routing ---------- */
const views = { industries: viewIndustries, brands: viewBrands, brand: viewBrand, people: viewPeople,
  "task-management": viewTaskManagement, activity: viewActivity, account: viewAccount, "brand-look": viewBrandLook,
  enquiries: viewEnquiries };
const ADMIN_ONLY = new Set(["industries", "brands", "brand", "people", "activity", "enquiries"]);  // brand-look checks its own
const NAV = [
  { view: "industries", label: "Industries", icon: "building", admin: true, show: () => state.me.role !== "brand_admin" },
  { view: "brands", label: "Brands", icon: "star", admin: true, show: () => state.me.role !== "brand_admin" },
  { view: "my-brand", label: "My brand", icon: "star", admin: true, show: () => state.me.role === "brand_admin" && state.me.brand,
    href: () => `brand/${state.me.brand.id}` },
  { view: "people", label: "People", icon: "people", admin: true },
  // Admins reach Task Management inside the Restaurants industry (each brand's Task Management
  // tab), not from the top menu. Staff get their own modules here.
  { view: "task-management", label: "My modules", icon: "grid", show: () => !state.me.is_admin && state.me.role !== "corporate" },
  // The Corporate Panel: head office's workspace (admins and the Corporate team).
  { view: "corporate", label: "Corporate", icon: "corporate", show: () => state.me.is_admin || state.me.role === "corporate" },
  { view: "task-management", label: "My modules", icon: "grid", show: () => state.me.role === "corporate" && state.me.has_modules },
  { view: "brand-look", label: "Brand look", icon: "palette", show: () => ["owner", "brand_admin"].includes(state.me.role) && !!state.me.brand },
  { view: "activity", label: "Activity", icon: "pulse", admin: true },
  { view: "enquiries", label: "Enquiries", icon: "inbox", admin: true, show: () => state.me.is_master },
  { view: "account", label: "My account", icon: "user" },
];

/** Master admin, industry admin or brand admin: who may add brands (the first two). */
const canFound = () => state.me.is_master || state.me.role === "industry_admin";

function homeView() {
  if (state.me.role === "brand_admin") return state.me.brand ? `brand/${state.me.brand.id}` : "account";
  return state.me.is_master ? "industries" : state.me.is_admin ? "brands" : state.me.role === "social_media" ? "marketing"
    : state.me.role === "inspector" ? "inspection" : state.me.role === "corporate" ? "corporate" : "task-management";
}

async function route() {
  if (!state.me) return;
  const [name, ...rest] = (location.hash || "#" + homeView()).slice(1).split("/");
  const view = views[name];
  if (!view || (ADMIN_ONLY.has(name) && !state.me.is_admin)) {
    location.replace("#" + homeView());
    return;
  }
  const adminHome = state.me.role === "brand_admin" ? "my-brand" : state.me.is_master ? "industries" : "brands";
  const navName = view.module || name === "task-management" ? (state.me.is_admin ? adminHome : "task-management")
    : name === "brand" ? (state.me.role === "brand_admin" ? "my-brand" : "brands") : name;
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.view === navName));
  const box = $("#content");
  if (name !== "brand-look" && state.me.brand) applyLook(state.me.brand);
  try {
    await view(box, ...rest.map(decodeURIComponent));
  } catch (ex) {
    box.innerHTML = `<p class="error">${esc(ex.message)}</p>`;
  }
}
window.addEventListener("hashchange", route);

async function start() {
  state.me = await api("/api/auth/me");
  state.platform = state.me.platform || state.platform;
  if (!state.options) state.options = await api("/api/locations/options");
  fillSelect($("#loc-form [name=province]"), state.options.provinces, (k, v) => `${v} (${k})`);
  fillSelect($("#loc-form [name=status]"), state.options.statuses);
  setIdentity();
  if (!start.watching) {
    start.watching = new MutationObserver(decorateTitle);
    start.watching.observe($("#content"), { childList: true, subtree: true });
  }
  $("#nav").innerHTML = NAV.filter((n) => (!n.admin || state.me.is_admin) && (!n.show || n.show()))
    .map((n) => `<a href="#${n.href ? n.href() : n.view}" data-view="${n.view}">${icon(n.icon)}<span>${esc(n.label)}</span></a>`).join("");
  $("#login-view").hidden = true;
  $("#app-view").hidden = false;
  idle();
  route();
}

/** Sign out after a time with no activity (shared tablets at a location). */
function idle() {
  clearTimeout(idle.timer);
  const mins = state.me?.idle_minutes;
  if (!mins || !token) return;
  idle.timer = setTimeout(async () => {
    try { await api("/api/auth/logout", { method: "POST" }); } catch (_) {}
    signedOut();
    toast(`Signed out after ${mins} minutes with no activity`);
  }, mins * 60 * 1000);
}
for (const ev of ["pointerdown", "keydown", "touchstart", "wheel"]) {
  window.addEventListener(ev, () => { if (state.me && Date.now() - (idle.last || 0) > 5000) { idle.last = Date.now(); idle(); } },
    { passive: true });
}

/* ---------- Industries ---------- */
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

async function viewIndustries(box) {
  const f = state.filters.industries || (state.filters.industries = { archived: false });
  const list = await api(`/api/industries?archived=${f.archived}`);
  list.sort((a, b) => (b.task_management ? 1 : 0) - (a.task_management ? 1 : 0));  // Restaurants (Task Management) first
  const master = state.me.is_master;
  const sum = (k) => list.reduce((t, i) => t + (i[k] || 0), 0);
  box.innerHTML = `
    ${f.archived ? "" : adminHero([plural(list.length, "industry", "industries"), plural(sum("brands"), "brand", "brands"),
      plural(sum("locations"), "location", "locations")])}
    <div class="page-head"><h1>${f.archived ? "Archived industries" : "Industries"}</h1><span class="grow"></span>
      ${master && !f.archived ? '<button id="add-industry" class="btn primary" type="button">+ Add industry</button>' : ""}</div>
    <div class="toolbar"><p class="muted grow">${master
      ? "The platform is split into industries. Each industry holds its brands, and each brand its locations. An <b>industry admin</b> runs one industry; a <b>brand admin</b> runs one brand. Add them under People."
      : "The industry you run. Open it to see its brands."}</p>
      ${master ? `<label class="check"><input id="show-archived" type="checkbox" ${f.archived ? "checked" : ""}> Show archived</label>` : ""}</div>
    ${list.length > 8 ? `<div class="toolbar"><input id="industry-search" type="search" placeholder="Search ${list.length} industries" aria-label="Search industries" value="${esc(f.q || "")}"></div>` : ""}
    ${list.length ? `<div class="brand-grid">${list.map((i) => `
      <div class="brand-card card industry-card" data-name="${esc(i.name.toLowerCase())}">
        <span class="ind-ic">${icon(i.task_management ? "grid" : "building")}</span>
        <a class="grow" href="#brands/${esc(i.id)}"><h3>${esc(i.name)}</h3>
          <div class="muted small">${plural(i.brands, "brand", "brands")} · ${plural(i.locations, "location", "locations")}
            · ${plural(i.admins, "industry admin", "industry admins")}</div>
          ${i.task_management ? `<div class="tm-badge small"><span class="badge on">Task Management</span> 14 modules
            <span class="badge on">Inventory Management</span> 1 module, chosen per brand or location</div>` : ""}
          ${i.notes ? `<div class="small">${esc(i.notes)}</div>` : ""}</a>
        ${master ? `<button class="btn small ghost" type="button" data-edit="${esc(i.id)}">${i.archived ? "Restore" : "Edit"}</button>` : ""}
      </div>`).join("")}</div>`
      : `<div class="table-wrap"><div class="empty">${f.archived ? "No archived industries." : "No industries yet."}</div></div>`}
    <div class="table-wrap" id="industry-none" hidden><div class="empty">No industry matches.</div></div>`;
  const search = () => {
    const q = (f.q || "").trim().toLowerCase();
    let shown = 0;
    box.querySelectorAll(".industry-card").forEach((c) => { c.hidden = !!q && !c.dataset.name.includes(q); shown += c.hidden ? 0 : 1; });
    $("#industry-none", box).hidden = !list.length || shown > 0;
  };
  $("#industry-search", box)?.addEventListener("input", (e) => { f.q = e.target.value; search(); });
  search();
  $("#add-industry", box)?.addEventListener("click", () => industryDialog(null, () => viewIndustries(box)));
  $("#show-archived", box)?.addEventListener("change", (e) => { f.archived = e.target.checked; viewIndustries(box); });
  box.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", async () => {
    const i = list.find((x) => x.id === b.dataset.edit);
    if (!i.archived) return industryDialog(i, () => viewIndustries(box));
    try { await api(`/api/industries/${i.id}/restore`, { method: "POST" }); toast(`${i.name} restored`); viewIndustries(box); }
    catch (ex) { toast(ex.message, true); }
  }));
  if (master && !f.archived) showStorage(box);
}

function industryDialog(i, done) {
  const d = modal(i ? `Edit ${i.name}` : "Add an industry", `
    <form class="grid" novalidate>
      <label class="span2">Industry name<input name="name" required maxlength="120" value="${esc(i?.name)}"
        placeholder="e.g. Car Washes"></label>
      <label class="span2">Notes <span class="opt">(optional)</span><textarea name="notes" rows="2" maxlength="5000">${esc(i?.notes)}</textarea></label>
      <p class="error span2" hidden></p>
      <div class="actions span2">
        ${i ? '<button class="btn danger-ghost" type="button" data-archive>Archive industry</button>' : ""}
        <span class="grow"></span>
        <button class="btn ghost" type="button" data-cancel>Cancel</button>
        <button class="btn primary" type="submit">${i ? "Save" : "Add industry"}</button></div>
    </form>`);
  const f = d.querySelector("form"), err = f.querySelector(".error");
  const fail = (m) => { err.textContent = m; err.hidden = false; };
  f.querySelector("[data-cancel]").addEventListener("click", () => d.close());
  f.querySelector("[data-archive]")?.addEventListener("click", async () => {
    if (!confirm(`Archive ${i.name}? Its industry admins, brands and their people will not be able to sign in. Nothing is deleted; you can restore it.`)) return;
    try { await api(`/api/industries/${i.id}/archive`, { method: "POST" }); d.close(); toast("Industry archived"); done(); }
    catch (ex) { fail(ex.message); }
  });
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = { name: f.querySelector("[name=name]").value, notes: f.notes.value };
    try {
      await api(i ? `/api/industries/${i.id}` : "/api/industries", { method: i ? "PUT" : "POST", body });
      d.close();
      toast(i ? "Industry saved" : "Industry added");
      done();
    } catch (ex) { fail(ex.message); }
  });
}

/* ---------- Brands ---------- */
async function viewBrands(box, industryId = "") {
  const f = state.filters.brands || (state.filters.brands = { archived: false });
  const [brands, industries] = await Promise.all([
    api(`/api/brands?archived=${f.archived}${industryId ? `&industry_id=${industryId}` : ""}`),
    api("/api/industries")]);
  const ind = industries.find((i) => i.id === industryId);
  const one = industries.length === 1;
  const groups = industryId || one ? [[ind || industries[0] || null, brands]]
    : industries.map((i) => [i, brands.filter((b) => b.industry_id === i.id)]).filter(([, bs]) => bs.length);
  const card = (b) => `
      <a class="brand-card bc card" href="#brand/${esc(b.id)}" style="${esc(lookStyle(b))}">
        <div class="bc-band"></div>
        <div class="bc-body">${brandMark(b, "mark big bc-logo")}
          <h3 style="${esc(headFont(b))}">${esc(b.name)}</h3>
          ${b.tagline ? `<p class="bc-tag">${esc(b.tagline)}</p>` : ""}
          <div class="bc-meta"><span>${icon("building")} ${plural(b.locations, "location", "locations")}</span>
            <span>${icon("people")} ${plural(b.people, "person", "people")}</span></div></div>
      </a>`;
  const home = !f.archived && !industryId && homeView() === "brands";
  box.innerHTML = `
    ${home ? adminHero([plural(brands.length, "brand", "brands"), plural(brands.reduce((t, b) => t + b.locations, 0), "location", "locations"),
      plural(brands.reduce((t, b) => t + b.people, 0), "person", "people")]) : ""}
    ${ind && !one ? `<div class="crumbs"><a href="#industries">Industries</a> › ${esc(ind.name)}</div>` : ""}
    <div class="page-head"><h1>${f.archived ? "Archived brands" : ind ? `${esc(ind.name)}: brands` : "Brands"}</h1><span class="grow"></span>
      ${industries.length > 1 ? `<select id="brand-industry" aria-label="Industry"><option value="">Every industry</option>
        ${industries.map((i) => `<option value="${esc(i.id)}" ${i.id === industryId ? "selected" : ""}>${esc(i.name)}</option>`).join("")}</select>` : ""}
      ${f.archived || !canFound() ? "" : '<button id="add-brand" class="btn primary" type="button">+ Add brand</button>'}</div>
    <div class="toolbar"><p class="muted grow">Each brand belongs to one industry and has its own locations and people.
      Its people see the brand's name, logo and colour when they sign in, and only their own locations.</p>
      <label class="check"><input id="show-archived" type="checkbox" ${f.archived ? "checked" : ""}> Show archived</label></div>
    ${ind?.task_management || (one && industries[0]?.task_management) ? `<div class="note tm-note"><b>Task Management</b> (14 modules)
      and <b>Inventory Management</b> (1 module) are part of ${esc((ind || industries[0]).name)}. Open a brand, then its
      <b>Task Management</b> or <b>Inventory Management</b> tab, to choose which modules each brand or location uses.
      New brands and locations start with every module off.</div>` : ""}
    ${brands.length ? groups.map(([i, bs]) => `
      ${groups.length > 1 && i ? `<h2 class="group-head"><a href="#brands/${esc(i.id)}">${esc(i.name)}</a></h2>` : ""}
      <div class="brand-grid">${bs.map(card).join("")}</div>`).join("")
      : `<div class="table-wrap"><div class="empty">${f.archived ? "No archived brands."
        : canFound() ? "No brands yet. Click <b>+ Add brand</b> to add the first one." : "No brands yet."}</div></div>`}`;
  $("#brand-industry", box)?.addEventListener("change", (e) => { location.hash = e.target.value ? `#brands/${e.target.value}` : "#brands"; });
  $("#add-brand", box)?.addEventListener("click", () => brandDialog(null, (b) => { location.hash = `#brand/${b.id}`; },
    industryId || (one ? industries[0]?.id : "")));
  $("#show-archived", box).addEventListener("change", (e) => { f.archived = e.target.checked; viewBrands(box, industryId); });
}

/** How much room the saved data takes, and whether the database has room to keep it. */
async function showStorage(box) {
  let s;
  try { s = await api("/api/storage"); } catch (_) { return; }
  const size = (mb) => mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb} MB`;
  const pct = Math.min(100, Math.round((s.used_mb / s.limit_mb) * 100));
  const warn = s.nearly_full || s.fits_keep_years === false;
  const el = document.createElement("div");
  el.className = "card panel storage" + (warn ? " warn" : "");
  el.innerHTML = `
    <h2>Saved data</h2>
    <div class="meter" role="img" aria-label="${pct}% used"><span style="width:${pct}%"></span></div>
    <p><b>${size(s.used_mb)}</b> used of <b>${size(s.limit_mb)}</b> (${pct}%). Photos and files: ${s.photos} (${size(s.photos_mb)}).
      Entries: ${s.entries}.</p>
    <p class="small">Cash Out is kept for at least ${s.keep_years} years. Nothing is cleared to make room.
      ${s.per_month_mb == null ? "Once the system has been used for a week, this shows how long the room will last."
        : `At the current rate it grows about <b>${size(s.per_month_mb)}</b> a month, so the room lasts about
           <b>${s.months_left >= 120 ? "10+ years" : s.months_left + " months"}</b>.`}</p>
    ${warn ? `<p class="note warn"><b>Plan for more room.</b> ${s.nearly_full ? "The database is nearly full."
      : `At this rate it fills up before ${s.keep_years} years.`} When it is full, new cash outs cannot be saved.
      In Vercel, open <b>Storage</b>, then the database, and move it to a paid plan with more space.</p>` : ""}`;
  box.append(el);
}

async function viewBrand(box, brandId, tab = "locations") {
  const b = await api(`/api/brands/${brandId}`);
  const tabs = { locations: "Locations", people: "People" };
  if (b.task_management) { tabs.modules = "Task Management"; tabs.inventory = "Inventory Management"; }
  tabs.corporate = "Corporate Panel";
  if (!tabs[tab]) tab = "locations";
  box.innerHTML = `
    ${state.me.role === "brand_admin" ? "" : `<div class="crumbs">${state.me.is_master
      ? `<a href="#industries">Industries</a> › <a href="#brands/${esc(b.industry_id)}">${esc(b.industry_name)}</a>`
      : `<a href="#brands">${esc(b.industry_name || "Brands")}</a>`} › ${esc(b.name)}</div>`}
    <section class="hero card brand-hero ${b.cover_url ? "has-cover" : ""}" style="${esc(lookStyle(b))}">
      <div class="hero-mark">${brandMark(b, "mark hero-logo")}</div>
      <div class="hero-text">${b.industry_name ? `<p class="hero-hi">${esc(b.industry_name)}</p>` : ""}
        <h1 style="${esc(headFont(b))}">${esc(b.name)}</h1>
        ${b.tagline ? `<p class="hero-tag" style="${esc(headFont(b))}">${esc(b.tagline)}</p>` : ""}
        <div class="chips"><span class="chip">${plural(b.locations, "location", "locations")}</span>
          <span class="chip">${plural(b.people, "person", "people")}</span>
          ${b.archived ? '<span class="chip">Archived</span>' : ""}</div></div>
      <button id="edit-brand" class="btn ghost small hero-act" type="button">Edit brand</button></section>
    ${b.archived ? `<div class="note warn">This brand is archived: its people cannot sign in and its locations are
      hidden. ${canFound() ? '<button id="restore-brand" class="btn small primary" type="button">Restore</button>' : ""}</div>` : ""}
    <div class="tabs" role="tablist">${Object.entries(tabs).map(([k, v]) =>
      `<a role="tab" href="#brand/${esc(b.id)}/${k}" class="${k === tab ? "active" : ""}">${esc(v)}</a>`).join("")}</div>
    <div id="brand-tab"></div>`;
  $("#edit-brand", box).addEventListener("click", () => brandDialog(b, () => route()));
  $("#restore-brand", box)?.addEventListener("click", async () => {
    try { await api(`/api/brands/${b.id}/restore`, { method: "POST" }); toast("Brand restored"); route(); }
    catch (ex) { toast(ex.message, true); }
  });
  const inner = $("#brand-tab", box);
  if (tab === "locations") await renderLocations(inner, b);
  else if (tab === "people") await renderPeople(inner, b);
  else if (tab === "corporate") await renderCorporatePlan(inner, b);
  else await renderModules(inner, b, tab === "inventory" ? 2 : 1);
}

async function brandDialog(b, done, industryId = "") {
  const pickIndustry = state.me.is_master;
  const industries = pickIndustry ? await api("/api/industries") : [];
  const startInd = b?.industry_id || industryId;
  const d = modal(b ? `Edit ${b.name}` : "Add a brand", `
    <form class="grid" novalidate>
      <label class="span2">Brand name<input name="name" required maxlength="120" value="${esc(b?.name)}"
        placeholder="e.g. Between the Buns"></label>
      ${pickIndustry ? `<label class="span2">Industry<select name="industry_id" required>
        <option value="">Choose the industry…</option>
        ${industries.map((i) => `<option value="${esc(i.id)}" ${i.id === startInd ? "selected" : ""}>${esc(i.name)}</option>`).join("")}</select></label>`
        : b ? `<p class="span2 muted small">Industry: <b>${esc(b.industry_name)}</b></p>` : ""}
      <div class="span2 logo-row">
        <div class="logo-preview">${b ? brandMark(b, "mark big") : '<span class="mark big empty-mark">Logo</span>'}</div>
        <div><b>Logo</b> <span class="opt">(optional)</span>
          <p class="muted small">A square picture works best. It is made smaller before it is saved.</p>
          <label class="btn small ghost file">Choose logo<input type="file" accept="image/*" hidden></label>
          ${b?.logo_url ? '<button class="btn small danger-ghost" type="button" data-remove-logo>Remove logo</button>' : ""}
        </div></div>
      <label>Brand colour<input name="colour" type="color" value="${esc(b?.colour || "#e8a317")}"></label>
      <label>Theme<select name="theme">${Object.entries(THEMES).map(([k, t]) =>
        `<option value="${k}" ${(b?.theme || "classic") === k ? "selected" : ""}>${esc(t.name)}: ${esc(t.about)}</option>`).join("")}</select></label>
      <p class="muted small span2">Its people see this colour, theme and logo after they sign in. The brand's owner can change them too.</p>
      <label class="span2">Notes <span class="opt">(optional)</span><textarea name="notes" rows="2" maxlength="5000">${esc(b?.notes)}</textarea></label>
      <label class="check span2" ${canFound() ? "" : "hidden"}><input type="checkbox" name="full_package" ${b?.full_package ? "checked" : ""}>
        Full package <span class="opt">(an outside accountant can be added, and given the Compliance Folder's Tax Filings)</span></label>
      <p class="error span2" hidden></p>
      <div class="actions span2">
        ${b && !b.archived && canFound() ? '<button class="btn danger-ghost" type="button" data-archive>Archive brand</button>' : ""}
        <span class="grow"></span>
        <button class="btn ghost" type="button" data-cancel>Cancel</button>
        <button class="btn primary" type="submit">${b ? "Save" : "Add brand"}</button></div>
    </form>`);
  const f = d.querySelector("form"), err = f.querySelector(".error");
  const fail = (m) => { err.textContent = m; err.hidden = false; };
  let logo = null, removeLogo = false;
  f.querySelector("[data-cancel]").addEventListener("click", () => d.close());
  f.querySelector("input[type=file]").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    try {
      logo = await shrinkImage(file, 512, "image/png");
      removeLogo = false;
      f.querySelector(".logo-preview").innerHTML = `<img class="mark big logo-img" src="${logo}" alt="New logo">`;
    } catch (ex) { fail(ex.message); }
  });
  f.querySelector("[data-remove-logo]")?.addEventListener("click", () => {
    logo = null;
    removeLogo = true;
    f.querySelector(".logo-preview").innerHTML = '<span class="mark big empty-mark">Logo</span>';
  });
  f.querySelector("[data-archive]")?.addEventListener("click", async () => {
    if (!confirm(`Archive ${b.name}? Its people will not be able to sign in, and its locations are hidden. Nothing is deleted; you can restore it.`)) return;
    try { await api(`/api/brands/${b.id}/archive`, { method: "POST" }); d.close(); toast("Brand archived"); location.hash = "#brands"; }
    catch (ex) { fail(ex.message); }
  });
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = { name: f.querySelector("[name=name]").value, colour: f.colour.value, theme: f.theme.value,
      notes: f.notes.value, full_package: f.full_package.checked };
    if (pickIndustry) {
      if (!f.industry_id.value) return fail("Choose the industry");
      body.industry_id = f.industry_id.value;
    }
    try {
      let saved = b ? await api(`/api/brands/${b.id}`, { method: "PUT", body })
        : await api("/api/brands", { method: "POST", body });
      if (logo) saved = await api(`/api/brands/${saved.id}/logo`, { method: "PUT", body: { data_url: logo } });
      else if (removeLogo) saved = await api(`/api/brands/${saved.id}/logo`, { method: "DELETE" });
      d.close();
      toast(b ? "Brand saved" : "Brand added");
      done(saved);
    } catch (ex) { fail(ex.message); }
  });
}

/** Make a picture smaller (and drop anything that is not the picture itself). */
async function shrinkImage(file, maxSide, type = "image/jpeg", maxChars = 520000) {
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise((ok, bad) => {
      const i = new Image();
      i.onload = () => ok(i);
      i.onerror = () => bad(new Error("That file is not a picture"));
      i.src = url;
    });
    let scale = Math.min(1, maxSide / Math.max(img.naturalWidth || maxSide, img.naturalHeight || maxSide));
    for (let tries = 0; tries < 6; tries++) {
      const c = document.createElement("canvas");
      c.width = Math.max(1, Math.round((img.naturalWidth || maxSide) * scale));
      c.height = Math.max(1, Math.round((img.naturalHeight || maxSide) * scale));
      c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
      const out = c.toDataURL(type, 0.8);
      if (out.length <= maxChars) return out;
      scale *= 0.75;
    }
    throw new Error("That picture is too large");
  } finally { URL.revokeObjectURL(url); }
}

/* ---------- Locations of a brand ---------- */
async function renderLocations(box, brand) {
  const f = state.filters[brand.id] || (state.filters[brand.id] = { q: "", status: "", archived: false });
  const all = await api(`/api/locations?brand_id=${brand.id}&archived=${f.archived}`);
  const counts = { all: all.length };
  for (const s of Object.keys(state.options.statuses)) counts[s] = all.filter((l) => l.status === s).length;
  const words = f.q.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = all.filter((l) => (!f.status || l.status === f.status) &&
    words.every((w) => [l.name, l.city, l.province, l.address, l.postal_code, l.phone,
      l.contact_name, l.contact_email, l.notes].join(" ").toLowerCase().includes(w)));
  const statChip = (key, label) =>
    `<button class="stat ${f.status === key ? "on" : ""}" data-status="${key}" type="button">
       <b>${counts[key || "all"]}</b><span>${esc(label)}</span></button>`;
  const redraw = () => renderLocations(box, brand);

  box.innerHTML = `
    <div class="toolbar">
      <input id="search" type="search" placeholder="Search name, city, address, contact…" value="${esc(f.q)}">
      <label class="check"><input id="show-archived" type="checkbox" ${f.archived ? "checked" : ""}> Show archived</label>
      <button id="export" class="btn ghost" type="button">Export CSV</button>
      ${f.archived || brand.archived ? "" : `<button id="add-loc" class="btn primary" type="button">+ Add location</button>`}
    </div>
    <div class="stats">
      ${statChip("", f.archived ? "Archived" : "All locations")}
      ${Object.entries(state.options.statuses).map(([k, v]) => statChip(k, v)).join("")}
    </div>
    <div class="table-wrap">${rows.length ? locTable(rows, brand.task_management) : `<div class="empty">${
      f.archived ? "No archived locations." : all.length ? "No locations match your search."
      : `No locations yet. Click <b>+ Add location</b> to add the first ${esc(brand.name)} restaurant.`}</div>`}</div>`;

  $("#search", box).addEventListener("input", (e) => {
    f.q = e.target.value;
    clearTimeout(renderLocations.t);
    renderLocations.t = setTimeout(async () => {
      await redraw();
      const s = $("#search", box);
      s.focus();
      s.setSelectionRange(s.value.length, s.value.length);
    }, 200);
  });
  $("#show-archived", box).addEventListener("change", (e) => { f.archived = e.target.checked; f.status = ""; redraw(); });
  box.querySelectorAll(".stat").forEach((b) => b.addEventListener("click", () => { f.status = b.dataset.status; redraw(); }));
  $("#add-loc", box)?.addEventListener("click", () => openLocation(null, brand));
  $("#export", box).addEventListener("click", () => exportCsv(brand));
  box.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () =>
    openLocation(all.find((l) => l.id === b.dataset.edit), brand)));
  box.querySelectorAll("[data-loc-modules]").forEach((b) => b.addEventListener("click", () =>
    locationModulesDialog(all.find((l) => l.id === b.dataset.locModules), false, redraw)));
  box.querySelectorAll("[data-restore]").forEach((b) => b.addEventListener("click", async () => {
    try {
      await api(`/api/locations/${b.dataset.restore}/restore`, { method: "POST" });
      toast("Location restored");
      redraw();
    } catch (ex) { toast(ex.message, true); }
  }));
}

function locTable(rows, modules = false) {
  const st = state.options.statuses;
  const tel = (p) => p.replace(/ ext\. .*/, "").replace(/[^\d+]/g, "");
  return `<table class="cards"><thead><tr>
      <th>Location</th><th>City or town</th><th>Address</th><th>Phone</th><th>Contact</th><th>Status</th><th></th>
    </tr></thead><tbody>
    ${rows.map((l) => `<tr>
      <td data-label="Location"><b>${esc(l.name)}</b>${l.notes ? `<div class="sub">${esc(l.notes.slice(0, 80))}${l.notes.length > 80 ? "…" : ""}</div>` : ""}</td>
      <td data-label="City or town">${esc(l.city)}, ${esc(l.province)}</td>
      <td data-label="Address">${esc(l.address)}${l.postal_code ? `<div class="sub">${esc(l.postal_code)}</div>` : ""}</td>
      <td data-label="Phone"><a href="tel:${esc(tel(l.phone))}">${esc(l.phone)}</a></td>
      <td data-label="Contact">${esc(l.contact_name)}<div class="sub"><a href="mailto:${esc(l.contact_email)}">${esc(l.contact_email)}</a></div></td>
      <td data-label="Status"><span class="badge ${esc(l.status)}">${esc(st[l.status] || l.status)}</span></td>
      <td><div class="row-actions">${l.archived
        ? `<button class="btn small ghost" data-restore="${esc(l.id)}" type="button">Restore</button>`
        : `${modules ? `<button class="btn small ghost" data-loc-modules="${esc(l.id)}" type="button">Modules</button>` : ""}
           <button class="btn small ghost" data-edit="${esc(l.id)}" type="button">Edit</button>`}</div></td>
    </tr>`).join("")}</tbody></table>`;
}

const dlg = $("#loc-dialog"), form = $("#loc-form");
let editing = null;

function openLocation(loc, brand) {
  editing = loc;
  openLocation.brand = brand;
  form.reset();
  $("#loc-error").hidden = true;
  $("#loc-title").textContent = loc ? `Edit location · ${brand.name}` : `Add a ${brand.name} location`;
  $("#loc-archive").hidden = !loc;
  const data = loc || { province: "AB", status: "open" };
  for (const el of form.elements) if (el.name && data[el.name] !== undefined) el.value = data[el.name];
  form.querySelector("[name=brand_id]").value = brand.id;
  dlg.showModal();
  form.querySelector("[name=name]").focus();
}

dlg.querySelector("[data-close]").addEventListener("click", () => dlg.close());

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = Object.fromEntries(new FormData(form).entries());
  const err = $("#loc-error"), btn = form.querySelector("[type=submit]");
  const missing = [...form.querySelectorAll("[required]")].filter((el) => !el.value.trim());
  if (missing.length) {
    err.textContent = "Please fill in: " + missing.map((el) => el.parentElement.firstChild.textContent.trim()).join(", ");
    err.hidden = false;
    missing[0].focus();
    return;
  }
  btn.disabled = true;
  try {
    const added = !editing, brand = openLocation.brand;
    const saved = editing ? await api(`/api/locations/${editing.id}`, { method: "PUT", body })
      : await api("/api/locations", { method: "POST", body });
    dlg.close();
    toast(editing ? "Location saved" : "Location added");
    route();
    // A new Restaurants location: choose its Task Management modules straight away
    if (added && brand?.task_management && saved?.id) locationModulesDialog(saved, true);
  } catch (ex) {
    err.textContent = ex.message;
    err.hidden = false;
  } finally {
    btn.disabled = false;
  }
});

$("#loc-archive").addEventListener("click", async () => {
  if (!editing || !confirm(`Archive ${editing.name}? It will be hidden from the list. You can restore it later.`)) return;
  try {
    await api(`/api/locations/${editing.id}/archive`, { method: "POST" });
    dlg.close();
    toast("Location archived");
    route();
  } catch (ex) { toast(ex.message, true); }
});

async function exportCsv(brand) {
  try {
    const res = await api(`/api/locations/export.csv?brand_id=${brand.id}`);
    const name = (res.headers.get("content-disposition") || "").match(/filename="([^"]+)"/)?.[1] || "locations.csv";
    const url = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href: url, download: name });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (ex) { toast(ex.message, true); }
}

/* ---------- People ---------- */
const ROLE_ORDER = ["staff", "supervisor", "manager", "owner", "accountant", "social_media", "inspector", "corporate",
  "brand_admin", "industry_admin", "admin"];
const ROLE_NAMES = { admin: "Master admin", industry_admin: "Industry admin", brand_admin: "Brand admin", owner: "Owner", manager: "Manager", supervisor: "Supervisor", staff: "Staff",
  accountant: "Accountant", social_media: "Social media team", inspector: "Corporate inspector", corporate: "Corporate team" };
const ADMIN_LEVELS = ["admin", "industry_admin", "brand_admin"];
/** The roles the signed-in admin may give. */
const givableRoles = () => ROLE_ORDER.filter((r) => state.me.is_master
  || (r !== "admin" && (r !== "industry_admin" || state.me.role === "industry_admin")));
const BRAND_WIDE = { social_media: "Every location (Marketing only)", inspector: "Every location (Inspection only)",
  corporate: "Set in the Corporate Panel (Team and access)" };
const ROLE_HELP = {
  staff: "Works at the chosen locations: does cash outs, purchases, wastage and staff meals.",
  supervisor: "Runs shifts at the chosen locations. In Cash Out the same as staff for now.",
  manager: "Runs the chosen locations: approves cash outs, fixes and deletes entries.",
  owner: "Owns the chosen locations: the same rights as a manager there.",
  accountant: "An outside accountant (full package brands only). Sees nothing but the Compliance Folder's Tax Filings, once the owner gives access.",
  social_media: "The outside social media agency: one login for each team member. Sees nothing but Marketing and Social Media, for every location of the brand. Turn the account off when they leave.",
  inspector: "A member of Corporate's inspection team: one login for each inspector. Does the surprise inspections of every location of the brand and enters the scores. Sees nothing else.",
  corporate: "Head office (area manager, director, marketing...): works in the Corporate Panel. A brand admin chooses which parts and which locations under Corporate → Team and access.",
  brand_admin: "Runs one brand: its locations, people and modules, and acts as Corporate for it. Can add more brand admins for the same brand.",
  industry_admin: "Runs one industry: adds its brands, their locations and people, and their brand admins. Sees nothing of other industries.",
  admin: "Master admin: runs the whole platform, every industry, brand, location, person and module.",
};

async function viewPeople(box) {
  const f = state.filters.people || (state.filters.people = { brand: "", industry: "" });
  const [brands, industries] = await Promise.all([api("/api/brands"), api("/api/industries")]);
  if (f.industry && !industries.some((i) => i.id === f.industry)) f.industry = "";
  const shown = f.industry ? brands.filter((b) => b.industry_id === f.industry) : brands;
  if (f.brand && !shown.some((b) => b.id === f.brand)) f.brand = "";
  box.innerHTML = `
    <div class="page-head"><h1>People</h1><span class="grow"></span>
      ${industries.length > 1 ? `<select id="people-industry" aria-label="Industry"><option value="">Every industry</option>
        ${industries.map((i) => `<option value="${esc(i.id)}" ${f.industry === i.id ? "selected" : ""}>${esc(i.name)}</option>`).join("")}</select>` : ""}
      ${brands.length > 1 ? `<select id="people-brand" aria-label="Brand"><option value="">${f.industry ? "Every brand and admin" : "All brands and admins"}</option>
        ${shown.map((b) => `<option value="${esc(b.id)}" ${f.brand === b.id ? "selected" : ""}>${esc(b.name)}</option>`).join("")}</select>` : ""}</div>
    <div id="people-list"></div>`;
  $("#people-industry", box)?.addEventListener("change", (e) => { f.industry = e.target.value; f.brand = ""; viewPeople(box); });
  $("#people-brand", box)?.addEventListener("change", (e) => { f.brand = e.target.value; viewPeople(box); });
  await renderPeople($("#people-list", box), brands.find((b) => b.id === f.brand) || null, brands, f.industry, industries);
}

/** People of one brand (brand given), or everyone (brand null). */
async function renderPeople(box, brand, brands = null, industryId = "", industries = null) {
  const people = await api(`/api/people${brand ? `?brand_id=${brand.id}` : industryId ? `?industry_id=${industryId}` : ""}`);
  brands = brands || await api("/api/brands");
  industries = industries || (state.me.is_master ? await api("/api/industries") : []);
  const locs = await api(`/api/locations${brand ? `?brand_id=${brand.id}` : ""}`);
  const locName = Object.fromEntries(locs.map((l) => [l.id, l.name]));
  box.innerHTML = `
    <div class="toolbar"><p class="muted grow">${brand ? `People of ${esc(brand.name)}. They only see their own locations
      and the modules turned on there.` : "The master admin runs the whole platform, an industry admin one industry, a brand admin one brand. Everyone else belongs to one brand and sees only their own locations."}</p>
      <button class="btn primary" type="button" data-add>+ Add person</button></div>
    <div class="table-wrap">${people.length ? `<table class="cards"><thead><tr>
      <th>Name</th><th>Role</th>${brand ? "" : "<th>Brand</th>"}<th>Locations</th><th>Status</th><th>Last sign-in</th><th></th></tr></thead><tbody>
      ${people.map((a) => `<tr>
        <td data-label="Name" class="who-cell"><div class="who"><span class="avatar sm">${esc(initials(a.name))}</span>
          <div><b>${esc(a.name)}</b>${a.id === state.me.id ? ' <span class="muted small">(you)</span>' : ""}
          <div class="sub"><a href="mailto:${esc(a.email)}">${esc(a.email)}</a></div></div></div></td>
        <td data-label="Role"><span class="badge role-${esc(a.role)}">${esc(a.role_name)}</span></td>
        ${brand ? "" : `<td data-label="Brand">${a.brand_name ? esc(a.brand_name) : a.industry_name ? esc(a.industry_name)
          : '<span class="muted">Platform</span>'}</td>`}
        <td data-label="Locations">${a.role === "admin" ? '<span class="muted">Every industry and brand</span>'
          : a.role === "industry_admin" ? '<span class="muted">Every brand of the industry</span>'
          : a.role === "brand_admin" ? '<span class="muted">Every location of the brand</span>'
          : BRAND_WIDE[a.role] ? `<span class="muted">${BRAND_WIDE[a.role]}</span>`
          : a.location_ids.map((id) => esc(locName[id] || "(archived)")).join(", ")}</td>
        <td data-label="Status"><span class="badge ${a.active ? "on" : "off"}">${a.active ? "Active" : "Turned off"}</span></td>
        <td data-label="Last sign-in">${esc(when(a.last_login_at))}</td>
        <td><div class="row-actions"><button class="btn small ghost" data-edit="${esc(a.id)}" type="button">Edit</button></div></td>
      </tr>`).join("")}</tbody></table>`
      : `<div class="empty">No people yet. Click <b>+ Add person</b>.</div>`}</div>`;
  const redraw = () => route(); // also refreshes the brand's people count
  box.querySelector("[data-add]").addEventListener("click", () => personDialog(null, brands, brand, redraw, industries));
  box.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () =>
    personDialog(people.find((p) => p.id === b.dataset.edit), brands, brand, redraw, industries)));
}

function personDialog(p, brands, brand, done, industries = []) {
  const self = p && p.id === state.me.id;
  const roles = givableRoles();
  if (p && !roles.includes(p.role)) roles.push(p.role);
  const openInd = industries.filter((i) => !i.archived);
  const startInd = p?.industry_id || (openInd.length === 1 ? openInd[0].id : "");
  const open = brands.filter((b) => !b.archived);
  const startBrand = p?.brand_id || brand?.id || (open.length === 1 ? open[0].id : "");
  const d = modal(p ? `Edit ${p.name}` : brand ? `Add a person to ${brand.name}` : "Add a person", `
    <form class="grid" novalidate>
      <label>Name<input name="name" required maxlength="200" value="${esc(p?.name)}"></label>
      <label>Email<input name="email" type="email" required maxlength="200" value="${esc(p?.email)}"
        ${p ? "disabled" : ""}></label>
      <label class="span2">Role<select name="role" ${self ? "disabled" : ""}>
        ${roles.map((r) => `<option value="${r}" ${(p?.role || "staff") === r ? "selected" : ""}>${ROLE_NAMES[r]}</option>`).join("")}</select>
        <span class="muted small role-help"></span></label>
      ${state.me.is_master ? `<label class="span2 industry-pick">Industry they run<select name="industry_id">
        <option value="">Choose the industry…</option>
        ${openInd.map((i) => `<option value="${esc(i.id)}" ${startInd === i.id ? "selected" : ""}>${esc(i.name)}</option>`).join("")}</select></label>`
        : state.me.industry ? `<p class="span2 muted small industry-pick">Industry they run: <b>${esc(state.me.industry.name)}</b></p>` : ""}
      <label class="span2 brand-pick">Brand<select name="brand_id">
        <option value="">Choose a brand…</option>
        ${open.map((b) => `<option value="${esc(b.id)}" ${startBrand === b.id ? "selected" : ""}>${esc(b.name)}</option>`).join("")}</select></label>
      <fieldset class="span2 locs"><legend>Locations they work at</legend><div class="loc-list"></div></fieldset>
      <label class="span2">${p ? 'New password <span class="opt">(only to reset it)</span>' : "Password"}
        <input name="password" type="text" autocomplete="new-password" placeholder="At least 10 characters"></label>
      ${p && !self ? `<label class="check span2"><input type="checkbox" name="active" ${p.active ? "checked" : ""}>
        Account turned on (turning it off signs them out straight away)</label>` : ""}
      <p class="error span2" hidden></p>
      <div class="actions span2"><span class="grow"></span>
        <button class="btn ghost" type="button" data-cancel>Cancel</button>
        <button class="btn primary" type="submit">${p ? "Save" : "Add person"}</button></div>
    </form>
    ${p ? "" : '<p class="muted small">Give them their password in person or by phone. They can change it under My account.</p>'}`);
  const f = d.querySelector("form"), err = f.querySelector(".error");
  const roleSel = f.querySelector("[name=role]"), brandSel = f.querySelector("[name=brand_id]");
  const list = f.querySelector(".loc-list");
  const loadLocs = async () => {
    if (!brandSel.value) { list.innerHTML = '<p class="muted small">Choose the brand first.</p>'; return; }
    const locs = await api(`/api/locations?brand_id=${brandSel.value}`);
    const keep = brandSel.value === p?.brand_id ? p.location_ids : [];
    list.innerHTML = locs.length ? `<label class="check"><input type="checkbox" data-all> <b>All of them</b></label>` +
      locs.map((l) => `<label class="check"><input type="checkbox" name="loc" value="${esc(l.id)}"
        ${keep.includes(l.id) ? "checked" : ""}> ${esc(l.name)} <span class="muted">· ${esc(l.city)}</span></label>`).join("")
      : '<p class="muted small">This brand has no locations yet. Add one first, in Brands.</p>';
    list.querySelector("[data-all]")?.addEventListener("change", (e) =>
      list.querySelectorAll("[name=loc]").forEach((c) => { c.checked = e.target.checked; }));
  };
  const sync = () => {
    const r = roleSel.value;
    f.querySelector(".brand-pick").hidden = r === "admin" || r === "industry_admin";
    const ip = f.querySelector(".industry-pick");
    if (ip) ip.hidden = r !== "industry_admin";
    f.querySelector(".locs").hidden = ADMIN_LEVELS.includes(r) || !!BRAND_WIDE[r];
    f.querySelector(".role-help").textContent = ROLE_HELP[roleSel.value];
  };
  roleSel.addEventListener("change", sync);
  brandSel.addEventListener("change", loadLocs);
  sync();
  loadLocs();
  f.querySelector("[data-cancel]").addEventListener("click", () => d.close());
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const role = roleSel.value;
    const body = { name: f.querySelector("[name=name]").value, role };
    if (role === "industry_admin") {
      body.industry_id = f.querySelector("[name=industry_id]")?.value || state.me.industry?.id || null;
      body.location_ids = [];
    } else if (role !== "admin") {
      body.brand_id = brandSel.value || null;
      body.location_ids = BRAND_WIDE[role] || role === "brand_admin" ? []
        : [...f.querySelectorAll("[name=loc]:checked")].map((c) => c.value);
    }
    if (f.password.value) body.password = f.password.value;
    try {
      if (p) {
        if (self) delete body.role;
        if (f.active) body.active = f.active.checked;
        await api(`/api/people/${p.id}`, { method: "PATCH", body });
      } else {
        body.email = f.email.value;
        if (!body.password) throw new Error("Give them a password (at least 10 characters)");
        await api("/api/people", { method: "POST", body });
      }
      d.close();
      toast(p ? "Saved" : "Person added");
      done();
    } catch (ex) {
      err.textContent = ex.message;
      err.hidden = false;
    }
  });
}

/* ---------- Task Management (Phase 1) ---------- */
/* It lives inside the Restaurants industry: admins choose modules on each brand's Task Management
   tab (per brand, or per location). Staff see the modules turned on at their own locations. */
async function viewTaskManagement(box, brandId = "") {
  const tm = await api(`/api/task-management${brandId ? `?brand_id=${brandId}` : ""}`);
  if (tm.can_set_up) {
    if (tm.brand_id) { location.replace(`#brand/${tm.brand_id}/modules`); return; }
    box.innerHTML = `<div class="page-head"><h1>Task Management</h1></div>
      <div class="table-wrap"><div class="empty">Task Management (the 14 modules) is part of the
      <b>${esc(tm.industry)}</b> industry. ${state.me.is_master
        ? `Add a ${esc(tm.industry)} brand and its locations first, in <a href="#industries">Industries</a>.`
        : "Modules for your industry will be built from its own SOPs."}</div></div>`;
    return;
  }
  const inv = await api("/api/task-management?phase=2").catch(() => ({ modules: [] }));
  box.innerHTML = `
    ${homeHero()}
    <div id="tm-duties"></div>
    <h2 class="group-head">${inv.modules.length ? "Task Management" : "Your modules"}</h2>
    <div id="tm-body"></div>
    ${inv.modules.length ? '<h2 class="group-head">Inventory Management</h2><div id="tm-inv"></div>' : ""}`;
  renderModuleTiles($("#tm-body", box), tm);
  if (inv.modules.length) renderModuleTiles($("#tm-inv", box), inv);
  if (tm.modules.length && typeof renderMyDuties === "function") renderMyDuties($("#tm-duties", box)).catch(() => {});
}

/** The top of a brand person's home page: a greeting, the date, their locations and the brand. */
function greeting() {
  const h = new Date().getHours();
  return { hi: h < 5 ? "Good evening" : h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening",
    day: new Date().toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" }),
    first: (state.me.name || "").split(/\s+/)[0] };
}

/** The top of an admin's home page: a greeting and what they look after. */
function adminHero(chips) {
  const { hi, day, first } = greeting();
  return `<section class="hero card admin-hero">
    <div class="hero-mark"><img src="/icon.svg" alt="" class="hero-logo"></div>
    <div class="hero-text"><p class="hero-hi">${esc(hi)}${first ? "," : ""}</p><h1>${esc(first || "Welcome")}</h1>
      <p class="hero-tag">${esc(state.platform)} · ${esc(state.me.role_name || "Admin")}</p>
      <p class="hero-day">${esc(day)}</p>
      <div class="chips">${chips.map((c) => `<span class="chip">${esc(c)}</span>`).join("")}</div></div>
  </section>`;
}

function homeHero() {
  const me = state.me, b = me.brand;
  const { hi, day, first } = greeting();
  return `<section class="hero card ${b?.cover_url ? "has-cover" : ""}">
    ${b ? `<div class="hero-mark">${brandMark(b, "mark hero-logo")}</div>` : ""}
    <div class="hero-text"><p class="hero-hi">${esc(hi)}${first ? "," : ""}</p><h1>${esc(first || "Welcome")}</h1>
      ${b?.tagline ? `<p class="hero-tag">${esc(b.tagline)}</p>` : ""}
      <p class="hero-day">${esc(day)}${b ? ` · ${esc(b.name)}` : ""}</p>
      ${me.locations.length ? `<div class="chips">${me.locations.map((l) => `<span class="chip">${esc(l.name)}</span>`).join("")}</div>` : ""}</div>
    ${["owner", "brand_admin"].includes(me.role) && b ? `<a class="btn ghost small hero-act" href="#brand-look">${icon("palette")} Change the look</a>` : ""}
  </section>`;
}

/** A brand person's modules as big tiles to tap. */
function renderModuleTiles(box, tm) {
  const open = tm.modules.filter((m) => m.ready && m.location_ids.length && views[m.key.replace(/_/g, "-")]);
  box.innerHTML = open.length ? `<div class="tiles">${open.map((m) => `
    <a class="tile card" href="#${m.key.replace(/_/g, "-")}">
      <span class="tile-ic">${icon(m.key)}</span>
      <span class="tile-txt"><b>${esc(m.name)}</b><small>${esc(m.about || "")}</small></span>
      <span class="tile-go" aria-hidden="true">›</span></a>`).join("")}</div>`
    : `<div class="table-wrap"><div class="empty">No modules are turned on at your location yet.
       Ask your administrator to turn them on.</div></div>`;
}

/* ---------- Brand look: the owner sets the logo, colour and theme, and sees it live ---------- */
const SWATCHES = ["#e8a317", "#d9480f", "#c92a2a", "#a61e4d", "#862e9c", "#5f3dc4", "#1f4e79", "#1971c2",
  "#0b7285", "#2b8a3e", "#5c940d", "#343a40"];

/** The main colours of a logo (to suggest a brand colour), most common first. */
async function logoColours(src) {
  const img = await new Promise((ok, bad) => { const i = new Image(); i.onload = () => ok(i); i.onerror = bad; i.src = src; });
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const g = c.getContext("2d", { willReadFrequently: true });
  g.drawImage(img, 0, 0, 64, 64);
  const px = g.getImageData(0, 0, 64, 64).data, count = {};
  for (let i = 0; i < px.length; i += 4) {
    const [r, gr, b, a] = [px[i], px[i + 1], px[i + 2], px[i + 3]];
    const mx = Math.max(r, gr, b), mn = Math.min(r, gr, b);
    if (a < 200 || mx > 240 && mn > 225 || mx < 28 || mx - mn < 28) continue;   // see-through, white, black, grey
    const k = [r, gr, b].map((x) => Math.round(x / 24) * 24).join(",");
    count[k] = (count[k] || 0) + 1;
  }
  const picked = [];
  for (const [k] of Object.entries(count).sort((a, b) => b[1] - a[1])) {
    const rgb = k.split(",").map(Number);
    if (picked.every((p) => Math.hypot(...p.map((x, i) => x - rgb[i])) > 70)) picked.push(rgb);
    if (picked.length === 4) break;
  }
  return picked.map((rgb) => "#" + rgb.map((x) => Math.min(255, x).toString(16).padStart(2, "0")).join(""));
}

/** A small picture of the portal in a colour and theme. */
function themeSample(hex, theme, name) {
  const v = themeVars(hex, theme);
  return `<span class="ts" style="background:${v["--cream"]};border-radius:${v["--radius"]}">
    <span class="ts-top" style="background:${v["--top-bg"]};border-bottom:3px solid ${v["--top-line"]}">
      <i style="background:${v["--top-fg"]}"></i><em style="background:${v["--nav-on-bg"]}"></em></span>
    <span class="ts-card" style="border-radius:${v["--radius"]};box-shadow:${v["--shadow"]}">
      <i style="background:${v["--brown"]}"></i><i class="short"></i>
      <b style="background:${v["--bun"]};border-radius:${v["--r-btn"]}"></b></span>
    <span class="ts-name">${esc(name)}</span></span>`;
}

async function viewBrandLook(box) {
  if (!["owner", "brand_admin"].includes(state.me.role) || !state.me.brand) { location.replace("#account"); return; }
  const saved = await api("/api/brand-look");
  const fresh = () => ({ colour: saved.colour, theme: saved.theme, font: saved.font, accent: saved.accent,
    tagline: saved.tagline, logo: null, removeLogo: false, cover: null, removeCover: false });
  const look = fresh();
  const logoSrc = () => look.logo || (look.removeLogo ? null : saved.logo_url);
  const coverSrc = () => look.cover || (look.removeCover ? null : saved.cover_url);
  const asBrand = () => ({ ...saved, colour: look.colour, theme: look.theme, font: look.font, accent: look.accent,
    tagline: look.tagline, logo_url: logoSrc(), cover_url: coverSrc() });
  const live = () => applyLook(asBrand());
  const swatchRow = (cols, kind) => `<div class="swatches">${cols.map((c) => `<button type="button" class="sw" data-${kind}="${c}"
    style="background:${c}" aria-label="Colour ${c}"></button>`).join("")}</div>`;
  box.innerHTML = `
    <div class="page-head"><h1>Brand look</h1><span class="grow"></span>
      <span class="muted small">Everyone at ${esc(saved.name)} sees this after they sign in.</span></div>
    <div class="look">
      <section class="card panel look-wide"><h2>${icon("star")} Logo and cover photo</h2>
        <div class="look-pics">
          <div class="look-pic"><b>Logo</b>
            <div class="look-logo-box" data-logo></div>
            <label class="drop" data-drop="logo">${icon("upload")}<b>Choose the logo</b>
              <span class="muted small">or drop it here. A square logo works best.</span>
              <input type="file" accept="image/png,image/jpeg,image/webp" hidden></label>
            <button class="btn small danger-ghost" type="button" data-remove="logo">Remove logo</button></div>
          <div class="look-pic"><b>Cover photo <span class="opt">(optional)</span></b>
            <div class="look-cover" data-cover></div>
            <label class="drop" data-drop="cover">${icon("upload")}<b>Choose a photo</b>
              <span class="muted small">Your food, your restaurant or your team. Wide photos work best. Shown on the home page and the sign-in page.</span>
              <input type="file" accept="image/png,image/jpeg,image/webp" hidden></label>
            <button class="btn small danger-ghost" type="button" data-remove="cover">Remove photo</button></div>
        </div>
        <label class="look-tag">Tagline <span class="opt">(optional, shown under the brand name)</span>
          <input name="tagline" maxlength="120" placeholder="e.g. Fresh burgers, made right" value="${esc(look.tagline)}"></label>
      </section>
      <section class="card panel"><h2>${icon("palette")} Colours</h2>
        <div data-from-logo></div>
        <p class="small muted">Main colour: buttons, menu and headings</p>
        ${swatchRow(SWATCHES, "colour")}
        <div class="look-custom"><label class="inline">Your own <input type="color" name="colour" value="${esc(look.colour)}"></label>
          <input name="hex" maxlength="7" value="${esc(look.colour)}" aria-label="Main colour code" spellcheck="false"></div>
        <p class="small muted look-gap">Second colour <span class="opt">(optional): highlights and the banner</span></p>
        <div class="swatches"><button type="button" class="sw sw-none" data-accent="" aria-label="No second colour">✕</button>
          ${["#f4b428", "#ffd43b", "#ff922b", "#f06595", "#74c0fc", "#63e6be", "#c0eb75", "#ffffff"].map((c) =>
            `<button type="button" class="sw" data-accent="${c}" style="background:${c}" aria-label="Second colour ${c}"></button>`).join("")}</div>
        <div class="look-custom"><label class="inline">Your own <input type="color" name="accent" value="${esc(look.accent || "#f4b428")}"></label></div>
      </section>
      <section class="card panel look-preview"><h2>Preview</h2>
        <div class="pv-hero" data-pv-hero></div>
        <div class="stats"><div class="stat static"><b>12</b><span>Done today</span></div>
          <div class="stat static on"><b>3</b><span>Waiting</span></div></div>
        <div class="tabs"><a class="active">Today</a><a>History</a></div>
        <div class="actions"><button class="btn primary" type="button" tabindex="-1">Main button</button>
          <button class="btn ghost" type="button" tabindex="-1">Other button</button></div>
        <p class="small muted">The whole page already shows your choice. Nothing changes for your team until you save.</p>
      </section>
      <section class="card panel look-wide"><h2>Font</h2>
        <div class="fonts" role="radiogroup" aria-label="Font">${Object.entries(FONTS).map(([k, f]) => `
          <button type="button" class="font-pick" role="radio" data-font="${k}" aria-checked="false">
            <span class="fp-aa" style="font-family:${esc(f.head || f.body)}">Aa</span>
            <span class="fp-txt"><b style="font-family:${esc(f.head || f.body)}">${esc(f.name)}</b><small>${esc(f.about)}</small></span></button>`).join("")}</div>
      </section>
      <section class="card panel look-wide"><h2>Theme</h2>
        <div class="themes" role="radiogroup" aria-label="Theme">${Object.entries(THEMES).map(([k, t]) => `
          <button type="button" class="theme-pick" role="radio" data-theme="${k}" aria-checked="false">
            <span data-sample="${k}"></span><small>${esc(t.about)}</small></button>`).join("")}</div>
      </section>
    </div>
    <div class="look-save card"><span class="grow small muted" data-state></span>
      <button class="btn ghost" type="button" data-undo>Undo changes</button>
      <button class="btn primary" type="button" data-save>Save the look</button></div>`;

  const changed = () => ["colour", "theme", "font", "accent", "tagline"].some((k) => (look[k] || "") !== (saved[k] || ""))
    || !!look.logo || look.removeLogo || !!look.cover || look.removeCover;
  const drawPics = () => {
    const src = logoSrc(), cov = coverSrc();
    $("[data-logo]", box).innerHTML = src
      ? `<img src="${esc(src)}" alt="Logo" class="look-img"><span class="look-on-top" style="background:var(--top-bg)"><img src="${esc(src)}" alt=""></span>`
      : `<span class="mark big" style="background:${look.colour};color:${onColour(look.colour)}">${esc(initials(saved.name))}</span>
         <span class="muted small">No logo yet: the initials are shown.</span>`;
    $("[data-cover]", box).innerHTML = cov ? `<img src="${esc(cov)}" alt="Cover photo">` : '<span class="muted small">No photo: the banner uses your colours.</span>';
    $('[data-remove="logo"]', box).hidden = !src;
    $('[data-remove="cover"]', box).hidden = !cov;
    const fromLogo = $("[data-from-logo]", box);
    fromLogo.innerHTML = "";
    if (src) logoColours(src).then((cols) => {
      if (!cols.length) return;
      fromLogo.innerHTML = `<p class="small muted">From your logo</p>${swatchRow(cols, "colour")}`;
      bind(fromLogo);
      mark();
    }).catch(() => {});
  };
  const mark = () => {
    box.querySelectorAll("[data-colour]").forEach((b) => b.classList.toggle("on", b.dataset.colour === look.colour));
    box.querySelectorAll("[data-accent]").forEach((b) => b.classList.toggle("on", b.dataset.accent === (look.accent || "")));
    box.querySelectorAll(".theme-pick").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.theme === look.theme)));
    box.querySelectorAll(".font-pick").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.font === look.font)));
    box.querySelectorAll("[data-sample]").forEach((el) => { el.innerHTML = themeSample(look.colour, el.dataset.sample, THEMES[el.dataset.sample].name); });
    $("[name=colour]", box).value = look.colour;
    $("[name=hex]", box).value = look.colour;
    if (look.accent) $("[name=accent]", box).value = look.accent;
    const b = asBrand();
    $("[data-pv-hero]", box).innerHTML = `<div class="hero ${b.cover_url ? "has-cover" : ""}" style="--cover:${b.cover_url ? `url('${b.cover_url}')` : "none"}">
      <div class="hero-mark">${brandMark(b, "mark hero-logo")}</div>
      <div class="hero-text"><p class="hero-hi">Good morning,</p><h1>Sam</h1>${b.tagline ? `<p class="hero-tag">${esc(b.tagline)}</p>` : ""}</div></div>`;
    $("[data-state]", box).textContent = changed() ? "Not saved yet." : "Saved. This is what your team sees.";
    $("[data-save]", box).disabled = $("[data-undo]", box).disabled = !changed();
  };
  const update = (k, v) => { look[k] = v; live(); mark(); };
  function bind(el) {
    el.querySelectorAll("[data-colour]").forEach((b) => b.addEventListener("click", () => update("colour", b.dataset.colour)));
  }
  bind(box);
  box.querySelectorAll("[data-accent]").forEach((b) => b.addEventListener("click", () => update("accent", b.dataset.accent)));
  $("[name=colour]", box).addEventListener("input", (e) => update("colour", e.target.value.toLowerCase()));
  $("[name=accent]", box).addEventListener("input", (e) => update("accent", e.target.value.toLowerCase()));
  $("[name=hex]", box).addEventListener("input", (e) => {
    const v = e.target.value.trim();
    if (/^#?[0-9a-f]{6}$/i.test(v)) update("colour", (v.startsWith("#") ? v : "#" + v).toLowerCase());
  });
  $("[name=tagline]", box).addEventListener("input", (e) => { look.tagline = e.target.value; mark(); });
  box.querySelectorAll(".theme-pick").forEach((b) => b.addEventListener("click", () => update("theme", b.dataset.theme)));
  box.querySelectorAll(".font-pick").forEach((b) => b.addEventListener("click", () => update("font", b.dataset.font)));
  const take = async (kind, file) => {
    if (!file) return;
    try {
      if (kind === "logo") { look.logo = await shrinkImage(file, 512, "image/png"); look.removeLogo = false; }
      else { look.cover = await shrinkImage(file, 1600, "image/jpeg", 1100000); look.removeCover = false; }
      live(); drawPics(); mark();
    } catch (ex) { toast(ex.message, true); }
  };
  box.querySelectorAll("[data-drop]").forEach((drop) => {
    const kind = drop.dataset.drop;
    drop.querySelector("input").addEventListener("change", (e) => take(kind, e.target.files[0]));
    drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
    drop.addEventListener("dragleave", () => drop.classList.remove("over"));
    drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); take(kind, e.dataTransfer.files[0]); });
  });
  box.querySelectorAll("[data-remove]").forEach((b) => b.addEventListener("click", () => {
    if (b.dataset.remove === "logo") Object.assign(look, { logo: null, removeLogo: true });
    else Object.assign(look, { cover: null, removeCover: true });
    live(); drawPics(); mark();
  }));
  $("[data-undo]", box).addEventListener("click", () => {
    Object.assign(look, fresh());
    $("[name=tagline]", box).value = look.tagline || "";
    live(); drawPics(); mark();
  });
  $("[data-save]", box).addEventListener("click", async (e) => {
    e.target.disabled = true;
    try {
      let out = await api("/api/brand-look", { method: "PUT", body: { colour: look.colour, theme: look.theme,
        font: look.font, accent: look.accent || "", tagline: look.tagline || "" } });
      if (look.logo) out = await api("/api/brand-look/logo", { method: "PUT", body: { data_url: look.logo } });
      else if (look.removeLogo) out = await api("/api/brand-look/logo", { method: "DELETE" });
      if (look.cover) out = await api("/api/brand-look/cover", { method: "PUT", body: { data_url: look.cover } });
      else if (look.removeCover) out = await api("/api/brand-look/cover", { method: "DELETE" });
      Object.assign(saved, out);
      Object.assign(look, fresh());
      const { themes, fonts, ...brand } = out;
      Object.assign(state.me.brand, brand);
      setIdentity();
      $("[name=tagline]", box).value = look.tagline || "";
      drawPics(); mark();
      toast("Saved. Your team sees the new look the next time they open or refresh the portal.");
    } catch (ex) { toast(ex.message, true); mark(); }
  });
  drawPics(); mark();
}

/** A brand's Task Management tab: turn modules on for the whole brand, or per location. */
async function renderModules(box, b, phase = 1) {
  const tm = await api(`/api/task-management?brand_id=${b.id}&phase=${phase}`);
  if (tm.brand_id !== b.id) {
    box.innerHTML = `<div class="table-wrap"><div class="empty">Task Management (the 14 modules) is part of the
      <b>${esc(tm.industry)}</b> industry, and all its data stays there. Modules for this brand's industry will be
      built from its own SOPs.</div></div>`;
    return;
  }
  const locs = tm.locations, ready = tm.modules.filter((m) => m.ready && m.taken);
  const countAt = (id) => ready.filter((m) => m.location_ids.includes(id)).length;
  const what = phase === 2 ? "Inventory Management (Phase 2: inventory and food cost)" : "Task Management (Phase 1)";
  const allReady = tm.modules.filter((m) => m.ready);
  const planName = { whole: `The whole phase (${allReady.length} module${allReady.length === 1 ? "" : "s"})`,
    some: `${ready.length} of ${allReady.length} modules`, none: "Not taken" }[tm.plan];
  box.innerHTML = `
    <div class="card plan-box">
      <h2 class="group-head">What ${esc(b.name)} has taken in ${esc(what)}</h2>
      ${tm.can_plan ? `<form id="plan-form" class="grid" novalidate>
        <div class="span2 switches">
          <label class="check"><input type="radio" name="plan" value="whole" ${tm.plan === "whole" ? "checked" : ""}> The whole phase</label>
          ${allReady.length > 1 ? `<label class="check"><input type="radio" name="plan" value="some" ${tm.plan === "some" ? "checked" : ""}> Only some modules</label>` : ""}
          <label class="check"><input type="radio" name="plan" value="none" ${tm.plan === "none" ? "checked" : ""}> Not taken</label></div>
        <div class="span2 switches tm-pick" id="plan-mods" ${tm.plan === "some" ? "" : "hidden"}>${allReady.map((m) => `<label class="check">
          <input type="checkbox" name="pm" value="${esc(m.key)}" ${m.taken ? "checked" : ""}> ${m.number}. ${esc(m.name)}</label>`).join("")}</div>
        <label class="check span2"><input type="checkbox" name="everywhere"> Also turn the added modules on at every location now</label>
        <p class="error span2" hidden></p>
        <div class="actions span2"><span class="grow"></span><button class="btn primary" type="submit">Save the plan</button></div>
      </form>` : `<p><b>${esc(planName)}</b>${tm.plan === "some" ? `: ${esc(ready.map((m) => m.name).join(", "))}` : ""}.
        <span class="muted small">Only the main admin changes what a brand has taken.</span></p>`}
    </div>
    ${tm.plan === "none" ? `<div class="table-wrap"><div class="empty">${esc(b.name)} has not taken ${esc(what)}.
      ${tm.can_plan ? "Choose above what it has taken, then turn the modules on at its locations." : "Ask the main admin to add it to the brand's plan."}</div></div>` : `
    <p class="muted">Choose where ${esc(b.name)} uses the modules it has taken: for the whole brand (every location) or
      location by location. New locations start with every module off; you are asked to choose when you add one.
      Only admins can change this. Turning a module off hides it from the team; nothing is deleted.</p>
    ${locs.length ? `
    <h2 class="group-head">By location</h2>
    <div class="table-wrap"><table class="cards"><thead><tr><th>Location</th><th>Modules on</th><th></th></tr></thead><tbody>
      ${locs.map((l) => `<tr><td data-label="Location"><b>${esc(l.name)}</b><div class="sub">${esc(l.city || "")}</div></td>
        <td data-label="Modules on">${countAt(l.id)} of ${ready.length}</td>
        <td><div class="row-actions"><button class="btn small primary" type="button" data-pick="${esc(l.id)}">Choose modules</button></div></td></tr>`).join("")}
    </tbody></table></div>
    <h2 class="group-head">By module</h2>` : ""}`}
    <div id="tm-cards"></div>`;
  const pf = $("#plan-form", box);
  if (pf) {
    const mods = $("#plan-mods", pf);
    pf.querySelectorAll("[name=plan]").forEach((r) => r.addEventListener("change", () => { mods.hidden = r.value !== "some" || !r.checked; }));
    pf.addEventListener("submit", async (e) => {
      e.preventDefault();
      const choice = pf.querySelector("[name=plan]:checked")?.value;
      const want = choice === "whole" ? allReady.map((m) => m.key) : choice === "none" ? []
        : [...pf.querySelectorAll("[name=pm]:checked")].map((c) => c.value);
      const had = allReady.filter((m) => m.taken).map((m) => m.key);
      const add = want.filter((k) => !had.includes(k)), drop = had.filter((k) => !want.includes(k));
      const err = $(".error", pf);
      if (choice === "some" && !want.length) { err.textContent = "Tick at least one module, or choose Not taken"; err.hidden = false; return; }
      if (drop.length && !confirm(`Take ${drop.length} module${drop.length === 1 ? "" : "s"} away from ${b.name}? ${drop.length === 1 ? "It is" : "They are"} turned off at every location of the brand. Nothing is deleted.`)) return;
      try {
        if (add.length) await api("/api/task-management/plan", { method: "PUT", body: { brand_id: b.id, modules: add, taken: true, everywhere: pf.everywhere.checked } });
        if (drop.length) await api("/api/task-management/plan", { method: "PUT", body: { brand_id: b.id, modules: drop, taken: false } });
        toast(add.length || drop.length ? "Plan saved" : "Nothing changed");
        renderModules(box, b, phase);
      } catch (ex) { err.textContent = ex.message; err.hidden = false; }
    });
  }
  if (tm.plan === "none") return;
  box.querySelectorAll("[data-pick]").forEach((btn) => btn.addEventListener("click", () =>
    locationModulesDialog({ ...locs.find((l) => l.id === btn.dataset.pick), brand_id: b.id }, false, () => renderModules(box, b, phase))));
  renderModuleCards($("#tm-cards", box), tm, () => renderModules(box, b, phase));
}

/** Tick the modules one location uses. */
async function locationModulesDialog(loc, isNew = false, done = () => route()) {
  let tm, inv;
  try {
    [tm, inv] = await Promise.all([api(`/api/task-management?brand_id=${loc.brand_id}`),
      api(`/api/task-management?brand_id=${loc.brand_id}&phase=2`)]);
  } catch (ex) { toast(ex.message, true); return; }
  const ready = tm.modules.filter((m) => m.ready && m.taken), ready2 = inv.modules.filter((m) => m.ready && m.taken);
  if (!ready.length && !ready2.length) {
    toast(`This brand has not taken any modules yet. ${tm.can_plan ? "Choose its plan on the brand's Task Management or Inventory Management tab first." : "Ask the main admin to choose the brand's plan."}`, true);
    done();
    return;
  }
  const tick = (m, n) => `<label class="check">
        <input type="checkbox" name="m" value="${esc(m.key)}" ${m.location_ids.includes(loc.id) ? "checked" : ""}>
        ${n}. ${esc(m.name)}</label>`;
  const d = modal(`Modules at ${loc.name}`, `
    <form class="grid" novalidate>
      <p class="span2 muted">${isNew ? "New location added. " : ""}Tick the modules this location uses, from what the brand has taken.
        Its team sees only these.</p>
      <div class="span2 actions"><button class="btn small ghost" type="button" data-all>Tick all</button>
        <button class="btn small ghost" type="button" data-none>Clear all</button></div>
      ${ready.length ? `<h3 class="span2 group-head">Task Management</h3>
      <div class="span2 switches tm-pick">${ready.map((m) => tick(m, m.number)).join("")}</div>` : ""}
      ${ready2.length ? `<h3 class="span2 group-head">Inventory Management</h3>
      <div class="span2 switches tm-pick">${ready2.map((m) => tick(m, m.number)).join("")}</div>` : ""}
      <p class="error span2" hidden></p>
      <div class="actions span2"><span class="grow"></span>
        <button class="btn ghost" type="button" data-cancel>${isNew ? "Later" : "Cancel"}</button>
        <button class="btn primary" type="submit">Save</button></div>
    </form>`);
  const f = d.querySelector("form"), boxes = [...f.querySelectorAll("[name=m]")];
  f.querySelector("[data-all]").addEventListener("click", () => boxes.forEach((c) => { c.checked = true; }));
  f.querySelector("[data-none]").addEventListener("click", () => boxes.forEach((c) => { c.checked = false; }));
  f.querySelector("[data-cancel]").addEventListener("click", () => d.close());
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const on = boxes.filter((c) => c.checked).map((c) => c.value), off = boxes.filter((c) => !c.checked).map((c) => c.value);
    const was = ready.concat(ready2).filter((m) => m.location_ids.includes(loc.id)).map((m) => m.key);
    const turningOff = off.filter((k) => was.includes(k));
    if (turningOff.length && !confirm(`Turn off ${turningOff.length} module${turningOff.length === 1 ? "" : "s"} at ${loc.name}? Its team will no longer see ${turningOff.length === 1 ? "it" : "them"}. Nothing is deleted.`)) return;
    try {
      if (on.length) await api("/api/task-management/switches", { method: "PUT", body: { modules: on, location_ids: [loc.id], enabled: true } });
      if (off.length) await api("/api/task-management/switches", { method: "PUT", body: { modules: off, location_ids: [loc.id], enabled: false } });
      d.close();
      toast(`${on.length} module${on.length === 1 ? "" : "s"} on at ${loc.name}`);
      done();
    } catch (ex) { const err = f.querySelector(".error"); err.textContent = ex.message; err.hidden = false; }
  });
}

function renderModuleCards(box, tm, redraw = null) {
  const locs = tm.locations, admin = tm.can_set_up;
  redraw = redraw || (async () => renderModuleCards(box, await api(`/api/task-management?brand_id=${tm.brand_id}`)));
  const card = (m) => {
    const on = m.location_ids;
    const page = m.key.replace(/_/g, "-");
    const openable = m.ready && on.length && views[page];
    let body;
    if (!m.ready) {
      body = `<p class="muted small">Waiting for the brand's SOP. It can be turned on once it is built.</p>`;
    } else if (admin && m.taken === false) {
      body = `<p class="muted small">Not taken by this brand. The main admin adds it to the brand's plan above.</p>`;
    } else if (admin) {
      body = `<p class="small">${esc(m.about || "")}</p>
        <div class="small muted">Turned on at ${on.length} of ${locs.length} location${locs.length === 1 ? "" : "s"}:</div>
        ${locs.length > 1 ? `<div class="actions brand-wide">
          ${on.length < locs.length ? `<button class="btn small ghost" type="button" data-brand-on="${esc(m.key)}">On at every location</button>` : ""}
          ${on.length ? `<button class="btn small ghost" type="button" data-brand-off="${esc(m.key)}">Off everywhere</button>` : ""}</div>` : ""}
        <div class="switches">${locs.length ? locs.map((l) => `<label class="check">
          <input type="checkbox" data-module="${esc(m.key)}" data-loc="${esc(l.id)}" data-name="${esc(l.name)}"
            ${on.includes(l.id) ? "checked" : ""}> ${esc(l.name)}</label>`).join("")
          : '<span class="muted small">This brand has no locations yet. Add one on the Locations tab.</span>'}</div>`;
    } else {
      body = `<p class="small">${esc(m.about || "")}</p>`;
    }
    return `<div class="module card ${m.ready && m.taken !== false ? "" : "waiting"}">
      <div class="module-head"><span class="num">${m.number}</span><h3>${esc(m.name)}</h3>
        <span class="badge ${m.ready && m.taken !== false ? "on" : "off"}">${!m.ready ? "Waiting for SOP" : m.taken === false ? "Not taken" : "Ready"}</span></div>
      ${body}
      ${openable ? `<a class="btn primary small open" href="#${page}">Open ${esc(m.name)}</a>` : ""}
    </div>`;
  };
  box.innerHTML = `
    ${tm.modules.length ? `<div class="modules">${tm.modules.map(card).join("")}</div>`
      : `<div class="table-wrap"><div class="empty">No modules are turned on at your location yet.
         Ask your administrator to turn them on.</div></div>`}`;
  const brandWide = async (key, enabled) => {
    const mod = tm.modules.find((m) => m.key === key).name;
    if (!enabled && !confirm(`Turn ${mod} off at every location? Their teams will no longer see it. Nothing is deleted.`)) return;
    try {
      await api("/api/task-management/switches", { method: "PUT",
        body: { modules: [key], location_ids: locs.map((l) => l.id), enabled } });
      toast(`${mod} turned ${enabled ? "on at every location" : "off everywhere"}`);
      redraw();
    } catch (ex) { toast(ex.message, true); }
  };
  box.querySelectorAll("[data-brand-on]").forEach((b) => b.addEventListener("click", () => brandWide(b.dataset.brandOn, true)));
  box.querySelectorAll("[data-brand-off]").forEach((b) => b.addEventListener("click", () => brandWide(b.dataset.brandOff, false)));
  box.querySelectorAll("[data-module]").forEach((c) => c.addEventListener("change", async () => {
    const name = c.dataset.name, mod = tm.modules.find((m) => m.key === c.dataset.module).name;
    if (!c.checked && !confirm(`Turn ${mod} off at ${name}? Its team will no longer see it. Nothing is deleted.`)) {
      c.checked = true;
      return;
    }
    try {
      await api(`/api/task-management/${c.dataset.module}/${c.dataset.loc}`, { method: "PUT",
        body: { enabled: c.checked } });
      toast(`${mod} turned ${c.checked ? "on" : "off"} at ${name}`);
      redraw();
    } catch (ex) {
      c.checked = !c.checked;
      toast(ex.message, true);
    }
  }));
}

/* ---------- Activity log ---------- */
async function viewActivity(box) {
  const rows = await api("/api/audit?limit=300");
  const label = (k) => k.replace(/_/g, " ");
  const diff = (r) => {
    const keys = Object.keys({ ...(r.old || {}), ...(r.new || {}) });
    if (!keys.length || !r.old) return "";
    return `<details><summary>What changed</summary><table>
      <tr><th>Field</th><th>Before</th><th>After</th></tr>
      ${keys.map((k) => `<tr><td>${esc(label(k))}</td><td>${esc(r.old?.[k])}</td><td>${esc(r.new?.[k])}</td></tr>`).join("")}
      </table></details>`;
  };
  // an icon for what kind of thing happened
  const kind = (r) => /sign_in|login/.test(r.action) || /signed in$/i.test(r.summary || "") ? ["signin", "k-in"]
    : /create|add|plan_add|starter/.test(r.action) ? ["plus", "k-add"]
    : /delete|remove|archive|deactivate|hide|inactive|decline|reject|cancel/.test(r.action) ? ["trash", "k-del"]
    : /approve|verify|sign_off|resolve|publish|submit|activate|active|restore/.test(r.action) ? ["check", "k-ok"]
    : /export/.test(r.action) ? ["download", "k-out"] : ["pencil", "k-edit"];
  // one heading per day: Today, Yesterday, then the date
  const dayKey = (at) => new Date(at).toDateString();
  const dayName = (at) => {
    const d = new Date(at), t = new Date(), y = new Date(Date.now() - 864e5);
    return d.toDateString() === t.toDateString() ? "Today" : d.toDateString() === y.toDateString() ? "Yesterday"
      : d.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric", year: "numeric" });
  };
  const time = (at) => new Date(at).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  let last = "";
  const items = rows.map((r) => {
    const [ic, cls] = kind(r), k = dayKey(r.at);
    const head = k !== last ? `<li class="log-day">${esc(dayName(r.at))}</li>` : "";
    last = k;
    return `${head}<li class="log-row"><span class="log-ic ${cls}">${icon(ic)}</span>
      <div class="log-txt"><b>${esc(r.admin_name || "System")}</b> ${esc(r.summary)}${diff(r)}</div>
      <time class="when" title="${esc(when(r.at))}">${esc(time(r.at))}</time></li>`;
  }).join("");
  box.innerHTML = `
    <div class="page-head"><h1>Activity</h1></div>
    <p class="muted">Every sign-in and every change, newest first.</p>
    <div class="table-wrap">${rows.length ? `<ul class="log log-v2">${items}</ul>`
      : `<div class="empty">Nothing yet.</div>`}</div>`;
}

/* ---------- Website enquiries (master admin) ---------- */
async function viewEnquiries(box) {
  const { statuses, enquiries, alert_email, email_ready } = await api("/api/enquiries");
  const ALERT = { sent: ["on", "Email sent"], failed: ["off", "Email not sent"], "not set up": ["", "No email: not set up"] };
  const site = `${location.origin}/site/`;
  const fresh = enquiries.filter((e) => e.status === "new").length;
  box.innerHTML = `
    <div class="page-head"><h1>Enquiries</h1></div>
    <div class="toolbar"><p class="muted grow">"Book a demo" requests from the website,
      <a href="${esc(site)}" target="_blank" rel="noopener">${esc(site)}</a>, newest first.${fresh ? ` <b>${fresh} new.</b>` : ""}</p>
      <a class="btn ghost" href="/site/" target="_blank" rel="noopener">Open the website</a></div>
    <form class="card panel" id="enq-alert"><div class="form-row">
      <label class="grow">Email me each new request at<input name="email" type="email" required maxlength="200" value="${esc(alert_email)}"></label>
      <button class="btn primary" type="submit" style="flex: 0 0 auto; align-self: flex-end">Save</button></div>
      <p class="small ${email_ready ? "muted" : "error"}">${email_ready
        ? "Email is set up: each request is emailed here the moment it is sent. Reply to the email to answer the person directly."
        : "Email is not set up yet, so requests show here only. Add the email settings in Vercel (SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, EMAIL_FROM) to turn the emails on."}</p></form>
    <div class="table-wrap">${enquiries.length ? `<table class="cards"><thead><tr>
      <th>From</th><th>Business</th><th>Interested in</th><th>Message</th><th>Received</th><th>Status</th></tr></thead><tbody>
      ${enquiries.map((e) => `<tr>
        <td data-label="From" class="who-cell"><div class="who"><span class="avatar sm">${esc(initials(e.name))}</span>
          <div><b>${esc(e.name)}</b><div class="sub"><a href="mailto:${esc(e.email)}">${esc(e.email)}</a>
          ${e.phone ? `<br><a href="tel:${esc(e.phone)}">${esc(e.phone)}</a>` : ""}</div></div></div></td>
        <td data-label="Business">${esc(e.business || "-")}<div class="sub muted">${esc(e.industry)}</div></td>
        <td data-label="Interested in">${esc(e.plan || "-")}${e.locations ? `<div class="sub muted">${esc(e.locations)} location(s)</div>` : ""}</td>
        <td data-label="Message" class="small">${esc(e.message || "")}</td>
        <td data-label="Received"><span title="${esc(when(e.at))}">${esc(new Date(e.at).toLocaleDateString())}</span>
          ${ALERT[e.alert] ? `<div><span class="badge ${ALERT[e.alert][0]}">${esc(ALERT[e.alert][1])}</span></div>` : ""}</td>
        <td data-label="Status"><select data-enq="${esc(e.id)}">${Object.entries(statuses).map(([k, v]) =>
          `<option value="${k}" ${k === e.status ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></td>
      </tr>`).join("")}</tbody></table>`
      : `<div class="empty">No enquiries yet. When someone sends "Book a demo" on the website, it shows here.</div>`}</div>`;
  $("#enq-alert", box).addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      await api("/api/enquiries-alert", { method: "PUT", body: { email: ev.target.email.value } });
      toast("Saved: new requests are emailed there");
    } catch (ex) { toast(ex.message, true); }
  });
  box.querySelectorAll("[data-enq]").forEach((sel) => sel.addEventListener("change", async () => {
    try {
      await api(`/api/enquiries/${sel.dataset.enq}`, { method: "PUT", body: { status: sel.value } });
      toast("Saved");
    } catch (ex) { toast(ex.message, true); }
  }));
}

/* ---------- My account ---------- */
async function viewAccount(box) {
  const me = state.me;
  box.innerHTML = `
    <div class="page-head"><h1>My account</h1></div>
    <div class="card panel profile">
      <span class="avatar">${esc(initials(me.name))}</span>
      <div class="grow"><h2>${esc(me.name)} <span class="badge role-${esc(me.role)}">${esc(me.role_name)}</span></h2>
        <div class="muted">${esc(me.email)}</div>
        ${me.brand ? `<div class="chips"><span class="chip strong">${esc(me.brand.name)}</span>${me.locations.map((l) =>
          `<span class="chip">${esc(l.name)}</span>`).join("") || '<span class="muted small">No locations yet</span>'}</div>` : ""}</div>
    </div>
    ${me.role === "owner" && me.brand ? `<a class="card panel look-link" href="#brand-look">
      ${brandMark(me.brand, "mark")}<span class="grow"><b>Your brand's look</b>
      <span class="muted small">Logo, colour and theme of the ${esc(me.brand.name)} portal: ${esc(THEMES[me.brand.theme]?.name || "Classic")}</span></span>
      <span class="btn ghost small">Change</span></a>` : ""}
    <form id="pw-form" class="card panel">
      <h2>Change my password</h2>
      <div class="form-row">
        <label>Current password<input name="current_password" type="password" required autocomplete="current-password"></label>
        <label>New password<input name="new_password" type="password" required minlength="10" autocomplete="new-password"></label>
        <label>New password again<input name="again" type="password" required autocomplete="new-password"></label>
        <button class="btn primary" type="submit">Change password</button>
      </div>
    </form>`;
  $("#pw-form", box).addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    if (f.new_password.value !== f.again.value) return toast("The two new passwords are not the same", true);
    try {
      await api("/api/auth/password", { method: "POST",
        body: { current_password: f.current_password.value, new_password: f.new_password.value } });
      f.reset();
      toast("Password changed");
    } catch (ex) { toast(ex.message, true); }
  });
}

/* ---------- No internet ---------- */
/* Screens that still work with no internet, from what is saved on this device (emergency.js,
   manuals.js add theirs): { view, label, has(), brand(), show(box) }. */
const OFFLINE = [];

function offlineStart(view = "") {
  const ready = OFFLINE.filter((o) => o.has());
  const list = ready.length ? ready : OFFLINE.slice(0, 1); // the emergency steps work with nothing saved
  const cur = list.find((o) => o.view === view) || list[0];
  if (!cur) return signedOut();
  const b = list.map((o) => o.brand?.()).find(Boolean);
  if (b) {
    applyLook(b);
    $("#identity").innerHTML = `${brandMark(b, "logo")}<span>${esc(b.name)}</span>`;
  }
  $("#login-view").hidden = true;
  $("#app-view").hidden = false;
  $("#nav").innerHTML = list.map((o) => `<a href="#${o.view}" data-off="${o.view}" class="${o === cur ? "active" : ""}">${esc(o.label)}</a>`).join("");
  $("#nav").querySelectorAll("[data-off]").forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault();
    offlineStart(a.dataset.off);
  }));
  cur.show($("#content"));
}

/* ---------- Start ---------- */
window.addEventListener("DOMContentLoaded", () => {
  // No internet but still signed in on this device: show what is saved on it.
  if (token) start().catch((ex) => (ex.offline ? offlineStart(location.hash.slice(1).split("/")[0]) : signedOut()));
  else showLogin();
  // Keeps the app's own files on the device, so the page opens without internet.
  if ("serviceWorker" in navigator && (location.protocol === "https:" || location.hostname === "localhost")) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
});
