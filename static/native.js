/* Only does anything inside the iPhone and Android app (Capacitor). In a browser it stops at once.

   Phone web views cannot save the files the web app makes in the browser (an Excel, CSV or PDF
   export, a document opened in a new tab). Here those files are written to the app's own storage
   and the phone's Share sheet opens, so the person can open, save, print, email or AirDrop them.
   Loaded before app.js; every module keeps using its usual download code. */
"use strict";
(function () {
  const cap = window.Capacitor;
  if (!cap || !cap.isNativePlatform || !cap.isNativePlatform()) return;
  document.documentElement.classList.add("native-app", "native-" + cap.getPlatform());

  const P = cap.Plugins || {};
  const { Filesystem, Share } = P;
  if (!Filesystem || !Share) return;

  const EXT = { "application/pdf": "pdf", "text/csv": "csv", "image/jpeg": "jpg", "image/png": "png",
    "image/webp": "webp", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx", "text/plain": "txt",
    "application/zip": "zip", "video/mp4": "mp4", "video/quicktime": "mov" };

  function safeName(name, type) {
    let n = String(name || "file").replace(/[\\/:*?"<>|#%&{}$!'@+`=]/g, "_").trim() || "file";
    if (!/\.[A-Za-z0-9]{2,5}$/.test(n)) n += "." + (EXT[(type || "").split(";")[0]] || "bin");
    return n;
  }

  function toBase64(blob) {
    return new Promise((ok, bad) => {
      const r = new FileReader();
      r.onload = () => ok(String(r.result).split(",")[1] || "");
      r.onerror = () => bad(r.error);
      r.readAsDataURL(blob);
    });
  }

  let busy = false;
  async function shareUrl(href, name) {
    if (busy) return;
    busy = true;
    try {
      const blob = await (await fetch(href)).blob();
      const path = "downloads/" + safeName(name, blob.type);
      const res = await Filesystem.writeFile({ path, data: await toBase64(blob), directory: "CACHE", recursive: true });
      await Share.share({ title: path.slice(10), files: [res.uri], dialogTitle: "Save or open the file" });
    } catch (ex) {
      // Closing the Share sheet without choosing is not a problem.
      if (!/cancel/i.test(String(ex && ex.message))) {
        if (typeof window.toast === "function") window.toast("The file could not be saved on this phone", true);
        else console.error(ex);
      }
    } finally { busy = false; }
  }

  // Downloads: <a href="blob:..." download="name"> that the modules create and click.
  const nativeClick = HTMLAnchorElement.prototype.click;
  HTMLAnchorElement.prototype.click = function () {
    const href = this.href || "";
    if (href.startsWith("blob:") || href.startsWith("data:")) {
      shareUrl(href, this.getAttribute("download") || this.textContent || "file");
      return;
    }
    return nativeClick.call(this);
  };

  // Files opened "in a new tab": window.open(blobUrl), or window.open("") and then
  // w.location.href = blobUrl. Other links open in the phone's browser.
  const nativeOpen = window.open;
  window.open = function (url, target, features) {
    const u = String(url || "");
    if (u.startsWith("blob:") || u.startsWith("data:")) { shareUrl(u, "file"); return null; }
    if (u === "" || u === "about:blank") {
      let html = "";
      const fake = {
        closed: false,
        close() { this.closed = true; },
        focus() {},
        location: {
          set href(v) {
            const s = String(v || "");
            if (s.startsWith("blob:") || s.startsWith("data:")) shareUrl(s, "file");
            else if (s) nativeOpen.call(window, s, "_blank");
          },
          get href() { return "about:blank"; },
          replace(v) { this.href = v; },
        },
        // A page written into the new window (a printable order, a report): share it as an HTML file.
        document: {
          open() { html = ""; },
          write(s) { html += s; },
          writeln(s) { html += s + "\n"; },
          close() {
            if (html) shareUrl(URL.createObjectURL(new Blob([html], { type: "text/html" })), "page.html");
          },
          set title(_) {},
          get body() { return document.createElement("body"); },
        },
        print() {},
      };
      return fake;
    }
    return nativeOpen.call(window, url, target, features);
  };
})();
