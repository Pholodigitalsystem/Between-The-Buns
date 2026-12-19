/* Keeps the app's own files (not data) on the device, so the page still opens with no internet
   and Emergency Contacts, saved manuals, saved checklists and the saved shift log and chat still show. Always tries the internet first, so updates
   show straight away. Nothing from /api is kept here. Manuals saved for offline reading are in
   their own cache ("rds-manuals", see manuals.js), and so are checklist photos taken with no
   internet ("rds-ck-photos", see checklist.js); this file leaves them alone. */
"use strict";
const CACHE = "rds-shell-v33";
const SHELL = ["/", "/app.js", "/cash-out.js", "/login-vault.js", "/compliance.js", "/emergency.js",
  "/manuals.js", "/checklist.js", "/shift-log.js", "/branding-orders.js", "/marketing.js", "/inspection.js", "/cleaning.js", "/temperature.js", "/prep-count.js", "/order-sheet.js", "/inventory.js", "/duties.js", "/corporate.js", "/fonts/barlow-condensed-800.woff2", "/styles.css", "/icon.svg", "/logo.svg", "/logo-white.svg"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).catch(() => {}).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k.startsWith("rds-shell-") && k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const req = e.request, url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== self.location.origin || url.pathname.startsWith("/api/") || url.pathname.startsWith("/site")) return;
  e.respondWith(fetch(req).then((res) => {
    if (res.ok && res.type === "basic") {
      const copy = res.clone();
      caches.open(CACHE).then((c) => c.put(req, copy)).catch(() => {});
    }
    return res;
  }).catch(() => caches.match(req, { ignoreSearch: true })
    .then((hit) => hit || (req.mode === "navigate" ? caches.match("/") : Response.error()))));
});
