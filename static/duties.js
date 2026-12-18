/* Duty Board (part of Task Management at a location). Before the shift the manager drags the
   day's duties onto people's names: checklists, cleaning tasks, temperature reading times, prep
   categories and duties written on the board. Each move is made in the duty's own module, so
   people find their work there as usual. Drag with the mouse, or with the ⠿ handle on a phone;
   tap a duty to choose the person from a list. Staff see "My duties today" on My modules.
   Uses api, modal, toast, esc, $ and niceDate from app.js, and ckForm from checklist.js. */
"use strict";

views.duties = viewDuties;
viewDuties.module = true;

const DT = { board: null, loc: null, day: null };
const dtColour = { checklist: "dt-ck", cleaning: "dt-cl", temperature_log: "dt-tl", prep_count: "dt-pc", custom: "dt-cu" };
const dtStates = { not_started: "", in_progress: "Started", overdue: "Overdue", missed: "Missed", complete: "Done",
  issues: "Done with issues", sent_back: "Sent back", done: "Done", not_done: "Not done", upcoming: "", due: "Due now",
  given: "", not_given: "", to_do: "" };
const dtRole = { manager: "Manager", supervisor: "Supervisor", staff: "Staff" };
const dtShift = (iso, n) => { const d = new Date(iso + "T12:00"); d.setDate(d.getDate() + n); return d.toLocaleDateString("en-CA"); };

async function viewDuties(box, locId = "", day = "") {
  if (!locId) {
    const w = await api("/api/duties/where");
    if (w.locations.length === 1) { location.replace(`#duties/${w.locations[0].id}`); return; }
    box.innerHTML = `<div class="page-head"><h1>Duty Board</h1></div>${w.locations.length
      ? `<div class="modules">${w.locations.map((l) => `<a class="module card" href="#duties/${esc(l.id)}"><h3>${esc(l.name)}</h3>
          <span class="muted small">${esc(l.city || "")}</span></a>`).join("")}</div>`
      : '<div class="table-wrap"><div class="empty">The Duty Board is for managers at locations with Task Management.</div></div>'}`;
    return;
  }
  DT.loc = locId;
  const b = await api(`/api/duties?${new URLSearchParams({ location_id: locId, ...(day ? { day } : {}) })}`);
  DT.board = b;
  DT.day = b.day;
  const working = new Set(b.working);
  const people = b.people.slice().sort((x, y) => (working.has(y.id) - working.has(x.id)));
  const lanes = working.size ? people.filter((p) => working.has(p.id)) : people;
  const off = working.size ? people.filter((p) => !working.has(p.id)) : [];
  const byUser = (id) => b.duties.filter((d) => (d.user_id || null) === id);
  const known = new Set(b.people.map((p) => p.id));
  const others = b.duties.filter((d) => d.user_id && !known.has(d.user_id));  // given to someone not on the list (owner, Corporate)
  const days = [];
  for (let d = b.today; d <= b.last_day; d = dtShift(d, 1)) days.push(d);
  const dayName = (d) => d === b.today ? "Today" : d === dtShift(b.today, 1) ? "Tomorrow" : niceDate(d).replace(/, \d{4}$/, "");
  box.innerHTML = `
    <div class="crumbs"><a href="#task-management">My modules</a> › Duty Board</div>
    <div class="page-head"><h1>Duty Board</h1><span class="muted">${esc(b.location.name)}${b.location.city ? ` (${esc(b.location.city)})` : ""}</span></div>
    <div class="dt-days">${b.past ? `<a class="btn small primary" href="#duties/${esc(locId)}/${esc(b.day)}">${esc(niceDate(b.day))}</a>` : ""}
      ${days.map((d) => `<a class="btn small ${d === b.day ? "primary" : "ghost"}" href="#duties/${esc(locId)}/${esc(d)}">${esc(dayName(d))}</a>`).join("")}</div>
    <p class="muted small">Drag each duty onto the person who does it${b.past ? "" : " (on a phone, drag by the ⠿ handle)"}, or tap it to choose.
      Checklists, cleaning, temperatures and prep move in their own modules, and the person is told there.</p>
    ${b.past ? '<p class="note warn small">A past day: shown only.</p>' : `<div class="actions">
      <button class="btn small primary" id="dt-add">Add a duty</button>
      <button class="btn small ghost" id="dt-work">Who is working${working.size ? ` (${working.size})` : ""}</button>
      <button class="btn small ghost" id="dt-copy">Copy board duties from another day</button></div>`}
    <div class="dt-board" id="dt-board">
      ${dtLane(null, "Not given yet", "", byUser(null), b.past)}
      ${lanes.map((p) => dtLane(p.id, p.name, dtRole[p.role] || p.role, byUser(p.id), b.past)).join("")}
      ${others.length ? dtLane("__others", "Others", "Owner or Corporate", others, true) : ""}
    </div>
    ${off.length ? `<details class="dt-off"><summary>Not working ${esc(dayName(b.day).toLowerCase())} (${off.length})</summary>
      <div class="dt-board">${off.map((p) => dtLane(p.id, p.name, dtRole[p.role] || p.role, byUser(p.id), b.past)).join("")}</div></details>` : ""}
    ${!b.modules.length ? '<p class="muted small">Checklist, Cleaning, Temperature Log and Prep Count Sheet are not on here: only duties written on the board.</p>' : ""}`;
  if (b.past) return;
  $("#dt-add", box).addEventListener("click", () => dtDutyForm());
  $("#dt-work", box).addEventListener("click", () => dtWorking());
  $("#dt-copy", box).addEventListener("click", () => dtCopy());
  box.querySelectorAll(".dt-card").forEach((c) => dtWire(c));
  box.querySelectorAll("[data-done]").forEach((x) => x.addEventListener("click", (e) => {
    e.stopPropagation();
    dtDone(x.dataset.done, x.dataset.state !== "1");
  }));
}

function dtLane(userId, name, sub, duties, locked) {
  return `<section class="dt-lane ${userId ? "" : "dt-pool"}" data-user="${esc(userId || "")}" ${userId === "__others" ? 'data-nodrop="1"' : ""}>
    <header><b>${esc(name)}</b><span class="muted small">${esc(sub)}${duties.length ? ` · ${duties.length}` : ""}</span></header>
    <div class="dt-drop">${duties.map((d) => dtCard(d, locked)).join("") || `<div class="dt-empty muted small">${userId ? "Drop duties here" : "Every duty is given"}</div>`}</div>
  </section>`;
}

function dtCard(d, locked) {
  const fixed = locked || d.locked;
  const st = d.done ? "Done" : dtStates[d.state] || "";
  return `<div class="dt-card ${dtColour[d.source]} ${fixed ? "dt-fixed" : ""} ${d.done ? "dt-isdone" : ""}" data-key="${esc(d.key)}" tabindex="0">
    ${fixed ? "" : '<span class="dt-grip" aria-hidden="true">⠿</span>'}
    <div class="dt-body"><div class="dt-src">${esc(d.source_name)}${d.time ? ` · ${esc(d.time)}` : ""}</div>
      <div class="dt-title">${esc(d.title)}</div>
      ${d.detail && d.source === "custom" ? `<div class="small muted">${esc(d.detail)}</div>` : ""}
      ${st ? `<span class="badge ${d.done ? "iv-good" : d.state === "missed" || d.state === "overdue" ? "iv-bad" : "iv-warn"}">${esc(st)}</span>` : ""}
      ${d.source === "custom" && d.user_id && !locked ? `<button class="btn small ghost" type="button" data-done="${esc(d.id)}" data-state="${d.done ? 1 : 0}">${d.done ? "Not done" : "Done"}</button>` : ""}
    </div></div>`;
}

/** Mouse: drag the card. Touch and pen: drag by the grip (so the board still scrolls). Tap: a list. */
function dtWire(card) {
  const d = DT.board.duties.find((x) => x.key === card.dataset.key);
  const fixed = card.classList.contains("dt-fixed");
  card.addEventListener("click", () => dtMenu(d));
  card.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); dtMenu(d); } });
  if (fixed) return;
  card.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || e.target.closest("button")) return;
    if (e.pointerType !== "mouse" && !e.target.closest(".dt-grip")) return;
    const x0 = e.clientX, y0 = e.clientY;
    let ghost = null, over = null, pt = null, tick = 0;
    // Near the screen's edge the page (and the row of people) scrolls, so far lanes can be reached.
    const edge = () => {
      if (!pt) return;
      const E = 60, sp = 14;
      const dy = pt.y < E ? -sp : pt.y > innerHeight - E ? sp : 0;
      if (dy) scrollBy(0, dy);
      const row = document.elementFromPoint(pt.x, pt.y)?.closest(".dt-board");
      if (row) {
        const r = row.getBoundingClientRect();
        const dx = pt.x < r.left + E ? -sp : pt.x > r.right - E ? sp : 0;
        if (dx) row.scrollLeft += dx;
      }
      const lane = laneAt(pt.x, pt.y);
      if (lane !== over) { over?.classList.remove("dt-over"); over = lane; over?.classList.add("dt-over"); }
    };
    const laneAt = (x, y) => document.elementFromPoint(x, y)?.closest(".dt-lane:not([data-nodrop])");
    const onMove = (ev) => {
      if (!ghost) {
        if (Math.abs(ev.clientX - x0) + Math.abs(ev.clientY - y0) < 6) return;
        ghost = card.cloneNode(true);
        ghost.classList.add("dt-ghost");
        ghost.style.width = card.offsetWidth + "px";
        document.body.append(ghost);
        card.classList.add("dt-dragging");
      }
      ev.preventDefault();
      ghost.style.left = ev.clientX - 20 + "px";
      ghost.style.top = ev.clientY - 16 + "px";
      pt = { x: ev.clientX, y: ev.clientY };
      if (!tick) tick = setInterval(edge, 30);
      edge();
    };
    const onUp = (ev) => {
      card.releasePointerCapture?.(ev.pointerId);
      card.removeEventListener("pointermove", onMove);
      card.removeEventListener("pointerup", onUp);
      card.removeEventListener("pointercancel", onUp);
      clearInterval(tick);
      if (!ghost) return;               // a tap: the click opens the list
      ghost.remove();
      card.classList.remove("dt-dragging");
      over?.classList.remove("dt-over");
      card.addEventListener("click", (c) => c.stopImmediatePropagation(), { capture: true, once: true });
      if (ev.type === "pointerup" && over) {
        const to = over.dataset.user || null;
        if (to !== (d.user_id || null)) dtGive(d, to);
      }
    };
    card.setPointerCapture?.(e.pointerId);
    card.addEventListener("pointermove", onMove);
    card.addEventListener("pointerup", onUp);
    card.addEventListener("pointercancel", onUp);
  });
}

function dtMenu(d) {
  const b = DT.board;
  const fixed = b.past || d.locked;
  const may = (p) => p.id !== d.user_id;
  const dlg = modal(d.title, `
    <p class="small">${esc(d.source_name)}${d.time ? ` · ${esc(d.time)}` : ""}${d.user_name ? ` · now: <b>${esc(d.user_name)}</b>` : " · not given yet"}</p>
    ${d.detail ? `<p class="small muted">${esc(d.detail)}</p>` : ""}
    ${d.reassigned_by ? `<p class="small muted">Moved by ${esc(d.reassigned_by)}</p>` : ""}
    ${fixed ? `<p class="note small">${d.done ? "Already done" : "This one cannot be moved now"}.</p>` : `
    <h3>Give it to</h3>
    <div class="dt-pick">${b.people.filter(may).map((p) => `<button class="btn small" type="button" data-to="${esc(p.id)}">${esc(p.name)}</button>`).join("")}
      ${d.user_id && (d.may_unassign || d.one_off) ? '<button class="btn small ghost" type="button" data-to="">Nobody</button>' : ""}</div>`}
    <div class="actions">${d.page ? `<a class="btn small ghost" href="#${esc(d.page)}">Open ${esc(d.source_name === "Prep" ? "Prep Count Sheet" : d.source_name)}</a>` : ""}
      ${d.may_delete && !b.past ? '<button class="btn small ghost" type="button" data-edit>Change</button><button class="btn small danger-ghost" type="button" data-del>Remove</button>' : ""}</div>`);
  dlg.querySelectorAll("[data-to]").forEach((x) => x.addEventListener("click", () => { dlg.close(); dtGive(d, x.dataset.to || null); }));
  dlg.querySelector("[data-edit]")?.addEventListener("click", () => { dlg.close(); dtDutyForm(d); });
  dlg.querySelector("[data-del]")?.addEventListener("click", async () => {
    if (!confirm(`Remove "${d.title}" from the board?`)) return;
    try { await api(`/api/duties/custom/${d.id}?location_id=${DT.loc}`, { method: "DELETE" }); dlg.close(); dtReload(); }
    catch (ex) { toast(ex.message, true); }
  });
}

async function dtGive(d, userId, times = null) {
  if (d.needs_times && userId && !times) {
    ckForm(`${d.title} for this day`, `
      <p class="span2 small muted">This checklist has no one on this day. It is given for this day only.</p>
      <label>Start at<input type="time" name="start" value="${esc(d.start_time || "")}" required></label>
      <label>Due by<input type="time" name="due" value="${esc(d.due_time || "")}" required></label>`, "Give it", async (f) => {
      if (!f.start.value || !f.due.value) throw new Error("Give the start time and the due time");
      await dtGive(d, userId, { start_time: f.start.value, due_time: f.due.value });
    });
    return;
  }
  try {
    await api("/api/duties/move", { method: "POST", body: { location_id: DT.loc, day: DT.day, key: d.key, user_id: userId, ...(times || {}) } });
    const who = DT.board.people.find((p) => p.id === userId);
    toast(who ? `${d.title}: given to ${who.name}` : `${d.title}: not given to anyone`);
  } catch (ex) {
    toast(ex.message, true);
    if (times) throw ex;
  }
  dtReload();
}

const dtReload = () => viewDuties($("#content"), DT.loc, DT.day);

function dtDutyForm(d = null) {
  const b = DT.board;
  ckForm(d ? "Change the duty" : "Add a duty", `
    <label class="span2">Duty<input name="title" maxlength="200" required value="${esc(d?.title || "")}" placeholder="Mop the walk-in, restock napkins, front counter…"></label>
    <label>By (time, optional)<input type="time" name="time" value="${esc(d?.time || "")}"></label>
    ${d ? "<span></span>" : `<label>Give it to<select name="who"><option value="">Not yet</option>${b.people.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("")}</select></label>`}
    <label class="span2">Note<textarea name="note" rows="2" maxlength="1000">${esc(d?.detail || "")}</textarea></label>`,
  d ? "Save" : "Add", async (f) => {
    const body = { location_id: DT.loc, day: DT.day, title: f.title.value.trim(), time: f.time.value, note: f.note.value.trim() };
    if (!body.title) throw new Error("Write the duty");
    if (d) await api(`/api/duties/custom/${d.id}`, { method: "PUT", body });
    else await api("/api/duties/custom", { method: "POST", body: { ...body, user_id: f.who.value || null } });
    dtReload();
  });
}

function dtWorking() {
  const b = DT.board, on = new Set(b.working);
  ckForm("Who is working", `<p class="span2 small muted">Tick who works this day: they are shown first. Leave all unticked to show everyone.</p>
    <div class="span2 switches">${b.people.map((p) => `<label class="check"><input type="checkbox" name="w" value="${esc(p.id)}" ${on.has(p.id) ? "checked" : ""}>
      ${esc(p.name)} <span class="muted small">${esc(dtRole[p.role] || p.role)}</span></label>`).join("")}</div>`, "Save", async (f, form) => {
    const ids = [...form.querySelectorAll("[name=w]:checked")].map((c) => c.value);
    await api("/api/duties/working", { method: "PUT", body: { location_id: DT.loc, day: DT.day, user_ids: ids } });
    dtReload();
  });
}

function dtCopy() {
  ckForm("Copy board duties", `<p class="span2 small muted">The duties written on the board that day (not checklists, cleaning,
    temperatures or prep, which come from their modules) are added here with the same people.</p>
    <label class="span2">From<input type="date" name="from" value="${esc(dtShift(DT.day, -7))}" required></label>`, "Copy", async (f) => {
    const r = await api("/api/duties/custom/copy", { method: "POST", body: { location_id: DT.loc, day: DT.day, from_day: f.from.value } });
    toast(`${r.copied} duty(ies) copied`);
    dtReload();
  });
}

async function dtDone(id, done, locId = DT.loc, after = dtReload) {
  try { await api(`/api/duties/custom/${id}/done`, { method: "POST", body: { location_id: locId, done } }); after(); }
  catch (ex) { toast(ex.message, true); }
}

/** On My modules: the Duty Board for managers, and everyone's duties for today. */
async function renderMyDuties(box) {
  const [where, mine] = await Promise.all([api("/api/duties/where").catch(() => ({ locations: [] })),
    api("/api/duties/mine").catch(() => ({ locations: [] }))]);
  if (!where.locations.length && !mine.locations.length) { box.innerHTML = ""; return; }
  box.innerHTML = `
    ${where.locations.length ? `<div class="card dt-entry"><div><h2>Duty Board</h2>
      <p class="small muted">Give today's (or tomorrow's) duties to your team: checklists, cleaning, temperatures, prep and more.</p></div>
      <div class="actions">${where.locations.map((l) => `<a class="btn primary" href="#duties/${esc(l.id)}">${where.locations.length > 1 ? esc(l.name) : "Open the Duty Board"}</a>`).join("")}</div></div>` : ""}
    ${mine.locations.map((l) => `<h2 class="group-head">My duties today${mine.locations.length > 1 ? ` · ${esc(l.location.name)}` : ""}</h2>
      <div class="dt-mine">${l.duties.map((d) => `<div class="dt-card ${dtColour[d.source]} ${d.done ? "dt-isdone" : ""}">
        <div class="dt-body"><div class="dt-src">${esc(d.source_name)}${d.time ? ` · ${esc(d.time)}` : ""}</div>
          <div class="dt-title">${esc(d.title)}</div>${d.detail && d.source === "custom" ? `<div class="small muted">${esc(d.detail)}</div>` : ""}
          ${d.done ? '<span class="badge iv-good">Done</span>' : ""}
          ${d.page ? `<a class="btn small ghost" href="#${esc(d.page)}">Open</a>` : `<button class="btn small ${d.done ? "ghost" : "primary"}" type="button"
            data-mdone="${esc(d.id)}" data-loc="${esc(l.location.id)}" data-state="${d.done ? 1 : 0}">${d.done ? "Not done" : "Done"}</button>`}
        </div></div>`).join("")}</div>`).join("")}`;
  box.querySelectorAll("[data-mdone]").forEach((x) => x.addEventListener("click", () =>
    dtDone(x.dataset.mdone, x.dataset.state !== "1", x.dataset.loc, () => renderMyDuties(box))));
}
