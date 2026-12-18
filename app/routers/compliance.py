"""Compliance Folder (Phase 1 Task Management, module 8), following SOP - Compliance Folder Module.

Six folders: staff certificates, licenses, safety services, insurance, tax filings and the
corporate registry. Every document has an expiry or due date and a status; reminders follow
the SOP's lead times; nothing is ever deleted. Who sees what is in app/compliance.py.
"""
import csv
import io
from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..audit import audit
from ..compliance import (CERTS, DOC_TYPES, EMPLOYEE_ROLES, FOLDER_DOCS, FOLDERS, FREQUENCIES,
                          KIND_FOLDER, LEAD, LICENSES, SERVICES, TAXES, YEAR_END_FILINGS, Ctx,
                          add_months, add_year_end, build_periods, can_edit, can_entity,
                          can_view, ctx_for, d, ensure_services, entity_locations, item_access,
                          lead_days, nice, person_locations, province_needs_pst, refresh,
                          registry_item, reminder_visible, role_name, settings_for, status_of,
                          today, visible_entities)
from ..db import get_db
from ..deps import current_user
from ..models import (AuditLog, Brand, ComplianceCheck, ComplianceDoc, ComplianceFile,
                      ComplianceItem, ComplianceReminder, ComplianceTask, InsuranceCoverage,
                      LegalEntity, Location, TaxSetup, User, UserLocation, utcnow)
from ..policy_reader import read_policy
from .emergency import primary_for

router = APIRouter(prefix="/api/compliance", tags=["compliance folder"])

MAX_FILE_BYTES = 4_000_000  # Vercel takes requests up to 4.5 MB
FILE_TYPES = {"application/pdf": b"%PDF-", "image/jpeg": b"\xff\xd8\xff",
              "image/png": b"\x89PNG", "image/webp": b"RIFF"}


# ----------------------------------------------------------------------------- helpers

def _ctx(db: Session, user: User) -> Ctx:
    return ctx_for(db, user)


def _loc(c: Ctx, location_id: str) -> Location:
    loc = c.locs.get(location_id or "")
    if not loc:
        raise HTTPException(404, "Location not found, or the Compliance Folder is not turned on there")
    return loc


def _deny(what: str = "You cannot do this here"):
    raise HTTPException(403, what)


def _item(db: Session, c: Ctx, item_id: str, action: str = "view") -> ComplianceItem:
    it = db.get(ComplianceItem, item_id)
    if not it or not item_access(c, db, it, "view"):
        raise HTTPException(404, "Not found")
    if action != "view" and not item_access(c, db, it, action):
        _deny()
    return it


def _day(v, what: str, required: bool = False) -> str | None:
    v = (v or "").strip() if isinstance(v, str) else v
    if not v:
        if required:
            raise HTTPException(422, f"{what} is required. An expiry or due date is needed "
                                     "before it can be saved." if "expiry" in what.lower()
                                or "due" in what.lower() else f"{what} is required")
        return None
    dd = d(v)
    if not dd or not 1990 <= dd.year <= 2100:
        raise HTTPException(422, f"Enter a valid date for {what.lower()}")
    return dd.isoformat()


def _txt(v, n: int = 300) -> str:
    return " ".join(str(v or "").split())[:n] if n <= 300 else str(v or "").strip()[:n]


def _entity(db: Session, entity_id: str | None) -> LegalEntity | None:
    return db.get(LegalEntity, entity_id) if entity_id else None


def _name_of(db: Session, model, id_, attr: str) -> str:
    row = db.get(model, id_) if id_ else None
    return getattr(row, attr) if row else ""


def _audit_loc(db: Session, item: ComplianceItem) -> str | None:
    if item.location_id:
        return item.location_id
    if item.person_id:
        locs = person_locations(db, item.person_id)
        return locs[0] if locs else None
    if item.entity_id:
        locs = entity_locations(db, item.entity_id)
        return locs[0] if locs else None
    return None


def _log(db: Session, user: User, action: str, item: ComplianceItem, summary: str,
         old: dict | None = None, new: dict | None = None) -> None:
    audit(db, user, action, "compliance", item.id, summary, old=old, new=new,
          location_id=_audit_loc(db, item))


def _file(db: Session, user: User, file_id: str | None, required: bool = True,
          what: str = "the document") -> ComplianceFile | None:
    if not file_id:
        if required:
            raise HTTPException(422, f"Attach {what} (PDF or photo)")
        return None
    f = db.get(ComplianceFile, file_id)
    if not f or f.created_by != user.id:
        raise HTTPException(422, "The file was not found; attach it again")
    if db.scalar(select(ComplianceDoc.id).where(ComplianceDoc.file_id == f.id)):
        raise HTTPException(422, "That file is already saved; attach it again")
    return f


def _add_doc(db: Session, user: User, item: ComplianceItem, f: ComplianceFile | None,
             doc_type: str, title: str = "", number: str = "", issue: str | None = None,
             expiry: str | None = None, notes: str = "", details: dict | None = None) -> ComplianceDoc:
    if doc_type not in FOLDER_DOCS[item.folder]:
        raise HTTPException(422, "Choose the kind of document")
    if DOC_TYPES[doc_type][1]:  # one current document of this kind: archive the one before
        for old in db.scalars(select(ComplianceDoc).where(ComplianceDoc.item_id == item.id,
                                                          ComplianceDoc.doc_type == doc_type,
                                                          ComplianceDoc.current.is_(True))):
            old.current, old.archived_at = False, utcnow()
            old.archived_reason, old.archived_by_name = "Replaced by a newer version", user.name
    doc = ComplianceDoc(item_id=item.id, file_id=f.id if f else None, doc_type=doc_type,
                        title=_txt(title, 200) or DOC_TYPES[doc_type][0], number=_txt(number, 120),
                        issue_date=issue, expiry_date=expiry, notes=_txt(notes, 2000),
                        details=details or {}, uploaded_by=user.id, uploaded_by_name=user.name)
    db.add(doc)
    db.flush()
    return doc


def doc_out(doc: ComplianceDoc, f: ComplianceFile | None = None) -> dict:
    return {"id": doc.id, "item_id": doc.item_id, "doc_type": doc.doc_type,
            "type_name": DOC_TYPES.get(doc.doc_type, ("Document",))[0], "title": doc.title,
            "number": doc.number, "issue_date": doc.issue_date, "expiry_date": doc.expiry_date,
            "details": doc.details or {}, "notes": doc.notes, "current": doc.current,
            "archived_at": doc.archived_at, "archived_reason": doc.archived_reason,
            "archived_by_name": doc.archived_by_name, "uploaded_at": doc.uploaded_at,
            "uploaded_by_name": doc.uploaded_by_name, "has_file": bool(doc.file_id),
            "file_type": f.content_type if f else None, "file_name": f.filename if f else None,
            "file_size": f.size if f else None}


def _docs(db: Session, item_ids: list[str], current_only: bool = False) -> dict[str, list]:
    if not item_ids:
        return {}
    q = select(ComplianceDoc, ComplianceFile).outerjoin(
        ComplianceFile, ComplianceFile.id == ComplianceDoc.file_id).where(
        ComplianceDoc.item_id.in_(item_ids)).order_by(ComplianceDoc.uploaded_at.desc())
    if current_only:
        q = q.where(ComplianceDoc.current.is_(True))
    out: dict[str, list] = {}
    for doc, f in db.execute(q):
        out.setdefault(doc.item_id, []).append(doc_out(doc, f))
    return out


def item_out(db: Session, c: Ctx, it: ComplianceItem, docs: list | None = None) -> dict:
    return {"id": it.id, "folder": it.folder, "kind": it.kind, "name": it.name,
            "number": it.number, "issue_date": it.issue_date, "due_date": it.due_date,
            "done_date": it.done_date, "status": it.status, "st": status_of(db, it),
            "fields": it.fields or {}, "notes": it.notes, "active": it.active,
            "location_id": it.location_id, "location_name": _name_of(db, Location, it.location_id, "name"),
            "entity_id": it.entity_id, "entity_name": _name_of(db, LegalEntity, it.entity_id, "legal_name"),
            "person_id": it.person_id, "person_name": _name_of(db, User, it.person_id, "name"),
            "parent_id": it.parent_id, "lead_days": lead_days(db, it),
            "created_by_name": it.created_by_name, "created_at": it.created_at,
            "updated_at": it.updated_at, "updated_by_name": it.updated_by_name,
            "docs": docs if docs is not None else [],
            "can": {a: item_access(c, db, it, a) for a in ("edit", "upload", "file", "remove")}}


def _touch(it: ComplianceItem, user: User) -> None:
    it.updated_at, it.updated_by_name = utcnow(), user.name


def _people_at(db: Session, location_id: str, roles=EMPLOYEE_ROLES, active=True) -> list[User]:
    q = select(User).join(UserLocation, UserLocation.user_id == User.id).where(
        UserLocation.location_id == location_id, User.role.in_(roles))
    if active:
        q = q.where(User.active.is_(True))
    return list(db.scalars(q.order_by(User.name)))


def _csv_cell(v) -> str:
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def _csv(rows: list[list], name: str) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    for r in rows:
        w.writerow([_csv_cell(x) for x in r])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"',
                             "Cache-Control": "no-store"})


# ----------------------------------------------------------------------------- overview

def _can_map(c: Ctx, loc_id: str) -> dict:
    return {"view": {f: can_view(c, f, loc_id, c.user.id) for f in FOLDERS},
            "edit": {f: can_edit(c, f, loc_id, "edit") for f in FOLDERS},
            "upload": {f: can_edit(c, f, loc_id, "upload", c.user.id) for f in FOLDERS},
            "file": {f: can_edit(c, f, loc_id, "file") for f in FOLDERS},
            "setup": can_edit(c, "tax", loc_id, "setup")}


def _unread(db: Session, c: Ctx) -> int:
    n = 0
    since = utcnow() - timedelta(days=60)
    for r in db.scalars(select(ComplianceReminder).where(ComplianceReminder.created_at >= since)):
        if c.user.id not in (r.read_by or []) and reminder_visible(c, db, r):
            n += 1
    return n


@router.get("/overview")
def overview(user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _ctx(db, user)
    refresh(db, list(c.roles))
    brands = {b.id: b.name for b in db.scalars(select(Brand))}
    locs = sorted(c.locs.values(), key=lambda l: (brands.get(l.brand_id, ""), l.city, l.name))
    ents = visible_entities(db, c)
    db.commit()
    return {
        "role": role_name(user), "me": {"id": user.id, "name": user.name},
        "full_package": c.full_package,
        "locations": [{"id": l.id, "name": l.name, "city": l.city, "province": l.province,
                       "brand_id": l.brand_id, "brand_name": brands.get(l.brand_id, ""),
                       "entity_id": l.entity_id,
                       "entity_name": _name_of(db, LegalEntity, l.entity_id, "legal_name"),
                       "role": c.roles[l.id], "needs_pst": province_needs_pst(l),
                       "can": _can_map(c, l.id)} for l in locs],
        "entities": [{"id": e.id, "legal_name": e.legal_name, "brand_id": e.brand_id,
                      "location_ids": [i for i in entity_locations(db, e.id) if i in c.roles]}
                     for e in ents],
        "reminders_unread": _unread(db, c),
        "folders": FOLDERS, "certs": CERTS, "licenses": LICENSES,
        "services": {k: {"name": v[0], "months": v[1]} for k, v in SERVICES.items()},
        "year_end_filings": YEAR_END_FILINGS, "taxes": TAXES, "frequencies": list(FREQUENCIES),
        "doc_types": {k: v[0] for k, v in DOC_TYPES.items()}, "folder_docs": FOLDER_DOCS,
        "lead": {k: {"days": v[0], "label": v[1], "scope": v[2]} for k, v in LEAD.items()},
        "max_file_mb": MAX_FILE_BYTES // 1_000_000,
    }


# ----------------------------------------------------------------------------- dashboards

def _flag(key, folder, kind, title, who, st, item=None, **extra) -> dict:
    return {"key": key, "folder": folder, "kind": kind, "title": title, "who": who,
            "bucket": st["bucket"], "label": st["label"], "days": st.get("days"),
            "date": st.get("date"), "item_id": item.id if item else None, **extra}


def location_flags(db: Session, c: Ctx, loc: Location) -> list[dict]:
    """Everything at a location the person may see, with its status (SOP section 6.4)."""
    out = []
    s = c.settings[loc.id]
    staff_view = c.roles[loc.id] == "staff"
    if can_view(c, "staff_certs", loc.id) or staff_view:
        people = _people_at(db, loc.id)
        if staff_view:
            people = [p for p in people if p.id == c.user.id]
        ids = [p.id for p in people]
        have = {}
        for it in db.scalars(select(ComplianceItem).where(
                ComplianceItem.folder == "staff_certs", ComplianceItem.active.is_(True),
                ComplianceItem.person_id.in_(ids)).order_by(ComplianceItem.created_at)) if ids else []:
            have[(it.person_id, it.kind)] = it
        for p in people:
            for kind in (s.required_certs or list(CERTS)):
                it = have.get((p.id, kind))
                out.append(_flag(f"cert:{p.id}:{kind}", "staff_certs", kind, CERTS[kind], p.name,
                                 status_of(db, it), it, person_id=p.id))
    if can_view(c, "licenses", loc.id):
        items = list(db.scalars(select(ComplianceItem).where(
            ComplianceItem.location_id == loc.id, ComplianceItem.folder == "licenses",
            ComplianceItem.active.is_(True))))
        by_kind = {i.kind: i for i in items if i.kind in LICENSES}
        for kind, name in LICENSES.items():
            it = by_kind.get(kind)
            out.append(_flag(f"license:{loc.id}:{kind}", "licenses", kind, name, loc.name,
                             status_of(db, it), it))
        for it in items:
            if it.kind == "other_license":
                out.append(_flag(f"item:{it.id}", "licenses", it.kind, it.name, loc.name,
                                 status_of(db, it), it))
    if can_view(c, "safety", loc.id):
        for it in ensure_services(db, loc.id):
            out.append(_flag(f"service:{loc.id}:{it.kind}", "safety", it.kind, it.name, loc.name,
                             status_of(db, it), it))
    if can_view(c, "insurance", loc.id):
        pols = _policies(db, loc)
        if not pols:
            out.append(_flag(f"insurance:{loc.id}", "insurance", "insurance_policy",
                             "Business insurance", loc.name, status_of(db, None)))
        for it in pols:
            out.append(_flag(f"item:{it.id}", "insurance", it.kind, it.name,
                             it.location_id and loc.name or _name_of(db, LegalEntity, it.entity_id,
                                                                     "legal_name"),
                             status_of(db, it), it,
                             unconfirmed=db.scalar(select(func.count()).select_from(
                                 InsuranceCoverage).where(InsuranceCoverage.item_id == it.id,
                                                          InsuranceCoverage.active.is_(True),
                                                          InsuranceCoverage.confirmed.is_(False)))))
    if can_view(c, "tax", loc.id):
        if not loc.entity_id:
            out.append(_flag(f"entity:{loc.id}", "tax", "entity", "Company (legal entity) not linked",
                             loc.name, {"bucket": "missing", "label": "Missing"}))
        setups = {t.tax: t for t in db.scalars(select(TaxSetup).where(
            TaxSetup.location_id == loc.id, TaxSetup.active.is_(True)))}
        for tax in ("gst", "pst"):
            if tax not in setups and (tax == "gst" or province_needs_pst(loc)):
                out.append(_flag(f"{tax}:{loc.id}", "tax", tax, f"{tax.upper()} filing set-up",
                                 loc.name, {"bucket": "missing", "label": "Missing"}))
        for it in db.scalars(select(ComplianceItem).where(
                ComplianceItem.location_id == loc.id, ComplianceItem.kind.in_(["gst", "pst"]),
                ComplianceItem.status == "open", ComplianceItem.active.is_(True))
                .order_by(ComplianceItem.due_date)):
            out.append(_flag(f"item:{it.id}", "tax", it.kind, it.name, loc.name,
                             status_of(db, it), it))
    return out


def _policies(db: Session, loc: Location) -> list[ComplianceItem]:
    conds = [ComplianceItem.location_id == loc.id]
    if loc.entity_id:
        conds.append(ComplianceItem.entity_id == loc.entity_id)
    from sqlalchemy import or_
    return list(db.scalars(select(ComplianceItem).where(
        ComplianceItem.kind == "insurance_policy", ComplianceItem.active.is_(True),
        or_(*conds)).order_by(ComplianceItem.due_date)))


def entity_flags(db: Session, c: Ctx, e: LegalEntity) -> list[dict]:
    out = []
    if can_entity(c, db, "tax", e.id):
        if not e.fiscal_year_end:
            out.append(_flag(f"ye:{e.id}", "tax", "year_end", "Fiscal year-end not set",
                             e.legal_name, {"bucket": "missing", "label": "Missing"}))
        for it in db.scalars(select(ComplianceItem).where(
                ComplianceItem.entity_id == e.id, ComplianceItem.parent_id.is_not(None),
                ComplianceItem.location_id.is_(None), ComplianceItem.active.is_(True),
                ComplianceItem.status == "open").order_by(ComplianceItem.due_date)):
            out.append(_flag(f"item:{it.id}", "tax", it.kind, it.name, e.legal_name,
                             status_of(db, it), it))
    if can_entity(c, db, "registry", e.id):
        it = registry_item(db, e)
        out.append(_flag(f"item:{it.id}", "registry", it.kind, it.name, e.legal_name,
                         status_of(db, it), it))
    if can_entity(c, db, "insurance", e.id):
        for it in db.scalars(select(ComplianceItem).where(
                ComplianceItem.entity_id == e.id, ComplianceItem.location_id.is_(None),
                ComplianceItem.kind == "insurance_policy", ComplianceItem.active.is_(True))):
            out.append(_flag(f"item:{it.id}", "insurance", it.kind, it.name, e.legal_name,
                             status_of(db, it), it))
    return out


def _counts(flags: list[dict]) -> dict:
    out = {"bad": 0, "soon": 0, "missing": 0, "ok": 0, "by_folder": {}}
    for f in flags:
        b = f["bucket"] if f["bucket"] in ("bad", "soon", "missing") else "ok"
        out[b] += 1
        fo = out["by_folder"].setdefault(f["folder"], {"bad": 0, "soon": 0, "missing": 0, "ok": 0})
        fo[b] += 1
    return out


def _tasks_for(db: Session, c: Ctx, flags: list[dict], location_id=None, entity_id=None) -> dict:
    """Open tasks by flag key. A task whose item is fixed closes by itself (only judged by
    someone who can see that folder)."""
    q = select(ComplianceTask).where(ComplianceTask.done_at.is_(None))
    q = q.where(ComplianceTask.location_id == location_id) if location_id \
        else q.where(ComplianceTask.entity_id == entity_id)
    open_keys = {f["key"] for f in flags if f["bucket"] in ("bad", "soon", "missing")}
    out = {}
    for t in db.scalars(q):
        if t.flag_key not in open_keys:
            if location_id:
                judge = c.roles.get(location_id) in ("owner", "manager", "corporate") and \
                    can_view(c, t.folder or "staff_certs", location_id)
            else:
                judge = can_entity(c, db, t.folder or "tax", entity_id)
            if judge:
                t.done_at = utcnow()
            continue
        out[t.flag_key] = {"id": t.id, "assigned_to": t.assigned_to, "assigned_name": t.assigned_name,
                           "due": t.due, "note": t.note, "created_by_name": t.created_by_name}
    return out


def _month() -> str:
    return today().isoformat()[:7]


@router.get("/dashboard")
def dashboard(location_id: str = "", entity_id: str = "", user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    c = _ctx(db, user)
    refresh(db, list(c.roles))
    month = _month()
    if location_id:
        loc = _loc(c, location_id)
        flags = location_flags(db, c, loc)
        tasks = _tasks_for(db, c, flags, location_id=loc.id)
        for f in flags:
            f["task"] = tasks.get(f["key"])
        checks = {k: None for k in ("manager", "owner")}
        for ch in db.scalars(select(ComplianceCheck).where(ComplianceCheck.location_id == loc.id,
                                                           ComplianceCheck.month == month)):
            checks[ch.kind] = {"done_at": ch.done_at, "done_by_name": ch.done_by_name,
                               "open_count": ch.open_count, "note": ch.note}
        db.commit()
        return {"location_id": loc.id, "name": loc.name, "month": month,
                "counts": _counts(flags), "flags": flags, "checks": checks,
                "can_check": c.roles[loc.id] in ("manager", "owner"),
                "can_assign": c.roles[loc.id] in ("manager", "owner")}
    if entity_id:
        e = _entity(db, entity_id)
        if not e or e not in visible_entities(db, c):
            raise HTTPException(404, "Company not found")
        flags = entity_flags(db, c, e)
        tasks = _tasks_for(db, c, flags, entity_id=e.id)
        for f in flags:
            f["task"] = tasks.get(f["key"])
        db.commit()
        return {"entity_id": e.id, "name": e.legal_name, "month": month, "counts": _counts(flags),
                "flags": flags, "can_assign": any(c.roles.get(l) == "owner"
                                                  for l in entity_locations(db, e.id))}
    # Side by side: every location and company (owners and Corporate; managers see theirs).
    rows = []
    for loc in sorted(c.locs.values(), key=lambda l: (l.city, l.name)):
        if c.roles[loc.id] in ("staff", "accountant"):
            continue
        flags = location_flags(db, c, loc)
        checked = db.scalar(select(ComplianceCheck.done_at).where(
            ComplianceCheck.location_id == loc.id, ComplianceCheck.month == month,
            ComplianceCheck.kind == "manager"))
        rows.append({"id": loc.id, "name": loc.name, "city": loc.city, "counts": _counts(flags),
                     "checked_at": checked})
    ents = []
    for e in visible_entities(db, c):
        flags = entity_flags(db, c, e)
        if flags:
            ents.append({"id": e.id, "name": e.legal_name, "counts": _counts(flags)})
    mine = [{"id": t.id, "title": t.title, "due": t.due, "note": t.note,
             "location_id": t.location_id, "entity_id": t.entity_id,
             "created_by_name": t.created_by_name}
            for t in db.scalars(select(ComplianceTask).where(ComplianceTask.assigned_to == user.id,
                                                             ComplianceTask.done_at.is_(None))
                                .order_by(ComplianceTask.due))]
    db.commit()
    return {"month": month, "locations": rows, "entities": ents, "my_tasks": mine}


class TaskIn(BaseModel):
    flag_key: str
    folder: str
    title: str
    location_id: str | None = None
    entity_id: str | None = None
    assigned_to: str
    due: str
    note: str = ""


@router.post("/tasks")
def add_task(body: TaskIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """SOP 16.3: an open item is given to a named person with a date."""
    c = _ctx(db, user)
    if body.location_id:
        loc = _loc(c, body.location_id)
        if c.roles[loc.id] not in ("manager", "owner"):
            _deny("Only a manager or owner can give out open items")
        allowed = {p.id for p in _people_at(db, loc.id, roles=("owner", "manager", "supervisor",
                                                                 "staff", "accountant"))}
    elif body.entity_id:
        e = _entity(db, body.entity_id)
        if not e or not can_entity(c, db, "tax", e.id, "setup"):
            _deny("Only the owner can give out the company's open items")
        allowed = set()
        for l in entity_locations(db, e.id):
            allowed |= {p.id for p in _people_at(db, l, roles=("owner", "manager", "accountant"))}
    else:
        raise HTTPException(422, "Choose the location or company")
    who = db.get(User, body.assigned_to)
    if not who or who.id not in allowed:
        raise HTTPException(422, "Choose a person who works there")
    due = _day(body.due, "The date", required=True)
    if body.folder not in FOLDERS:
        raise HTTPException(422, "Unknown folder")
    for t in db.scalars(select(ComplianceTask).where(ComplianceTask.flag_key == body.flag_key,
                                                     ComplianceTask.done_at.is_(None))):
        t.done_at = utcnow()  # given to someone else now
    t = ComplianceTask(flag_key=body.flag_key[:200], folder=body.folder, location_id=body.location_id,
                       entity_id=body.entity_id, title=_txt(body.title), assigned_to=who.id,
                       assigned_name=who.name, due=due, note=_txt(body.note, 1000),
                       created_by_name=user.name)
    db.add(t)
    audit(db, user, "assign", "compliance", t.flag_key,
          f"Gave '{t.title}' to {who.name}, to fix by {nice(due)}", location_id=body.location_id)
    db.commit()
    return {"id": t.id}


class CheckIn(BaseModel):
    location_ids: list[str]
    note: str = ""


@router.post("/checks")
def monthly_check(body: CheckIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """SOP 16: the manager's monthly check of a location, or the owner's review."""
    c = _ctx(db, user)
    month = _month()
    done = []
    for lid in body.location_ids:
        loc = _loc(c, lid)
        kind = c.roles[loc.id]
        if kind not in ("manager", "owner"):
            _deny("Only a manager or owner does the monthly check")
        flags = location_flags(db, c, loc)
        open_count = sum(1 for f in flags if f["bucket"] in ("bad", "soon", "missing"))
        db.add(ComplianceCheck(location_id=loc.id, month=month, kind=kind, open_count=open_count,
                               note=_txt(body.note, 1000), done_by_name=user.name))
        audit(db, user, "monthly_check", "compliance", loc.id,
              f"Monthly compliance check for {month} done at {loc.name} ({kind}); "
              f"{open_count} item(s) still open", location_id=loc.id)
        done.append(loc.id)
    db.commit()
    return {"done": done}


# ----------------------------------------------------------------------------- files

@router.post("/files")
async def upload_file(request: Request, location_id: str, filename: str = "", read: str = "",
                      user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The file is sent as it is (a PDF, or a photo made smaller on the phone). It is only
    shown through the document it is saved with."""
    c = _ctx(db, user)
    _loc(c, location_id)
    raw = await request.body()
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if not raw:
        raise HTTPException(422, "The file is empty")
    if len(raw) > MAX_FILE_BYTES:
        raise HTTPException(413, f"The file is larger than {MAX_FILE_BYTES // 1_000_000} MB. "
                                 "Upload a smaller PDF, or a photo of each page.")
    magic = FILE_TYPES.get(ctype)
    if not magic or not raw.startswith(magic) or (ctype == "image/webp" and raw[8:12] != b"WEBP"):
        raise HTTPException(422, "Upload a PDF or a photo (JPEG, PNG or WebP)")
    f = ComplianceFile(content_type=ctype, filename=_txt(filename, 200), size=len(raw),
                       content=raw, created_by=user.id)
    db.add(f)
    db.commit()
    out = {"id": f.id, "size": f.size, "content_type": ctype, "filename": f.filename}
    if read == "policy":
        out["reading"] = read_policy(raw) if ctype == "application/pdf" else {
            "coverages": [], "fields": {},
            "problem": "A photo cannot be read automatically. Enter the figures from the policy, "
                       "or upload the policy as a PDF."}
    return out


@router.get("/docs/{doc_id}/file")
def open_file(doc_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _ctx(db, user)
    doc = db.get(ComplianceDoc, doc_id)
    it = db.get(ComplianceItem, doc.item_id) if doc else None
    if not doc or not it or not item_access(c, db, it) or not doc.file_id:
        raise HTTPException(404, "Document not found")
    f = db.get(ComplianceFile, doc.file_id)
    _log(db, user, "view", it, f"Opened {doc.title} ({it.name}"
                               f"{', ' + describe_short(db, it) if describe_short(db, it) else ''})")
    db.commit()
    ext = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png",
           "image/webp": "webp"}.get(f.content_type, "bin")
    safe = "".join(ch for ch in (doc.title or "document") if ch.isalnum() or ch in " -_")[:60]
    return Response(f.content, media_type=f.content_type,
                    headers={"Content-Disposition": f'inline; filename="{safe or "document"}.{ext}"',
                             "Cache-Control": "private, no-store"})


def describe_short(db: Session, it: ComplianceItem) -> str:
    if it.person_id:
        return _name_of(db, User, it.person_id, "name")
    if it.location_id:
        return _name_of(db, Location, it.location_id, "name")
    return _name_of(db, LegalEntity, it.entity_id, "legal_name")


class RemoveIn(BaseModel):
    reason: str


@router.post("/docs/{doc_id}/remove")
def remove_doc(doc_id: str, body: RemoveIn, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    """Only an owner, and only to the archive: documents are never deleted (SOP 15)."""
    c = _ctx(db, user)
    doc = db.get(ComplianceDoc, doc_id)
    it = db.get(ComplianceItem, doc.item_id) if doc else None
    if not doc or not it or not item_access(c, db, it):
        raise HTTPException(404, "Document not found")
    if not item_access(c, db, it, "remove"):
        _deny("Only the owner can move a document to the archive. Managers and staff cannot "
              "remove documents.")
    reason = _txt(body.reason)
    if len(reason) < 3:
        raise HTTPException(422, "Give the reason")
    if not doc.current:
        raise HTTPException(409, "It is already in the archive")
    doc.current, doc.archived_at = False, utcnow()
    doc.archived_reason, doc.archived_by_name = f"Moved to the archive: {reason}", user.name
    _log(db, user, "archive", it, f"Moved {doc.title} of {it.name} to the archive: {reason}")
    db.commit()
    return doc_out(doc)


# ----------------------------------------------------------------------------- one item

@router.get("/items/{item_id}")
def read_item(item_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _ctx(db, user)
    it = _item(db, c, item_id)
    docs = _docs(db, [it.id]).get(it.id, [])
    out = item_out(db, c, it, docs)
    out["history"] = [{"at": a.at, "by": a.admin_name, "action": a.action, "summary": a.summary,
                       "old": a.old, "new": a.new}
                      for a in db.scalars(select(AuditLog).where(
                          AuditLog.entity == "compliance", AuditLog.entity_id == it.id)
                          .order_by(AuditLog.id.desc()).limit(200))]
    if it.kind == "insurance_policy":
        out["coverages"] = [_coverage_out(v) for v in _coverages(db, it.id)]
    if it.kind == "year_end":
        out["filings"] = [item_out(db, c, k, _docs(db, [k.id]).get(k.id, []))
                          for k in db.scalars(select(ComplianceItem).where(
                              ComplianceItem.parent_id == it.id, ComplianceItem.active.is_(True))
                              .order_by(ComplianceItem.due_date))]
    return out


EDITABLE = {
    "staff_certs": {"number", "issue_date", "due_date", "notes"},
    "licenses": {"number", "issue_date", "due_date", "notes", "name", "authority", "renewal_cost"},
    "safety": {"due_date", "notes"},
    "insurance": {"number", "issue_date", "due_date", "notes", "insurer", "broker_name",
                  "broker_contact", "premium", "period_end", "claims_contact"},
    "tax": {"due_date", "notes", "payment_due", "balance_due", "balance_paid_date",
            "prepared_date", "approved_date", "name"},
    "registry": {"due_date", "notes"},
}
DATE_FIELDS = {"issue_date", "due_date", "payment_due", "balance_due", "balance_paid_date",
               "prepared_date", "approved_date", "period_end"}
COLUMNS = {"number", "issue_date", "due_date", "notes", "name"}


class ItemPatch(BaseModel):
    values: dict


@router.put("/items/{item_id}")
def update_item(item_id: str, body: ItemPatch, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    """Correct the details (SOP 17: a wrong expiry date is corrected by a manager or owner).
    Every change is in the history, with the value before and after."""
    c = _ctx(db, user)
    it = _item(db, c, item_id, "edit")
    allowed = EDITABLE[it.folder]
    if it.kind not in ("other_license", "year_end_other"):
        allowed = allowed - {"name"}
    if it.kind == "year_end":
        _deny("Change the fiscal year-end on the company instead")
    old, new = {}, {}
    fields = dict(it.fields or {})
    for k, v in body.values.items():
        if k not in allowed:
            continue
        if k in DATE_FIELDS:
            v = _day(v, k.replace("_", " ").capitalize(),
                     required=(k == "due_date" and it.folder in ("staff_certs", "licenses",
                                                                "insurance")))
        elif k == "notes":
            v = _txt(v, 2000)
        else:
            v = _txt(v, 200)
        cur = getattr(it, k) if k in COLUMNS else fields.get(k)
        if (cur or None) == (v or None):
            continue
        old[k], new[k] = cur, v
        if k in COLUMNS:
            setattr(it, k, v if v is not None else ("" if k in ("number", "notes", "name") else None))
        else:
            fields[k] = v
    if it.kind == "fin_statements" and fields.get("approved_date"):
        it.status, it.done_date = "done", fields["approved_date"]
    elif it.kind == "fin_statements":
        it.status, it.done_date = "open", None
    if not new:
        return item_out(db, c, it, _docs(db, [it.id]).get(it.id, []))
    it.fields = fields
    _touch(it, user)
    _log(db, user, "update", it, f"Changed {it.name}" +
         (f" ({describe_short(db, it)})" if describe_short(db, it) else "") + ": " +
         ", ".join(k.replace("_", " ") for k in new), old=old, new=new)
    db.commit()
    return item_out(db, c, it, _docs(db, [it.id]).get(it.id, []))


class DocIn(BaseModel):
    file_id: str
    doc_type: str
    title: str = ""
    number: str = ""
    issue_date: str | None = None
    expiry_date: str | None = None
    notes: str = ""
    coverage_id: str | None = None


@router.post("/items/{item_id}/docs")
def add_document(item_id: str, body: DocIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """An extra document on an item (e.g. an endorsement, a payment confirmation, bylaws)."""
    c = _ctx(db, user)
    it = _item(db, c, item_id)
    if not (item_access(c, db, it, "upload") or item_access(c, db, it, "file")):
        _deny("You cannot add documents here")
    if it.folder in ("staff_certs", "licenses") and body.doc_type in ("certificate", "license"):
        raise HTTPException(422, "Use Renew to upload a new certificate or license")
    f = _file(db, user, body.file_id)
    doc = _add_doc(db, user, it, f, body.doc_type, body.title, body.number,
                   _day(body.issue_date, "Date"), _day(body.expiry_date, "Expiry date"),
                   body.notes)
    if body.coverage_id:
        cov = db.get(InsuranceCoverage, body.coverage_id)
        if not cov or cov.item_id != it.id:
            raise HTTPException(422, "Coverage line not found")
        cov.doc_ids = [*(cov.doc_ids or []), doc.id]
    _log(db, user, "upload", it, f"Uploaded {doc.title} to {it.name} ({describe_short(db, it)})")
    db.commit()
    return doc_out(doc, f)


# ----------------------------------------------------------------------------- staff certificates

@router.get("/certs")
def certs(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _ctx(db, user)
    loc = _loc(c, location_id)
    staff_view = c.roles[loc.id] == "staff"
    if not staff_view and not can_view(c, "staff_certs", loc.id):
        _deny()
    s = c.settings[loc.id]
    people = _people_at(db, loc.id)
    if staff_view:
        people = [p for p in people if p.id == user.id]
    ids = [p.id for p in people]
    items = list(db.scalars(select(ComplianceItem).where(
        ComplianceItem.folder == "staff_certs", ComplianceItem.active.is_(True),
        ComplianceItem.person_id.in_(ids)).order_by(ComplianceItem.created_at))) if ids else []
    docs = _docs(db, [i.id for i in items], current_only=True)
    by = {(i.person_id, i.kind): i for i in items}
    out = []
    for p in people:
        slots = {}
        for kind in CERTS:
            it = by.get((p.id, kind))
            slots[kind] = item_out(db, c, it, docs.get(it.id, [])) if it else None
        out.append({"id": p.id, "name": p.name, "role": p.role, "slots": slots})
    # People who left: their certificates are archived, never deleted (SOP 7.5).
    left = [] if staff_view else [
        {"id": p.id, "name": p.name} for p in _people_at(db, loc.id, active=False) if not p.active]
    return {"people": out, "required": s.required_certs or list(CERTS), "left": left,
            "can_edit": can_edit(c, "staff_certs", loc.id, "edit")}


class CertIn(BaseModel):
    location_id: str
    person_id: str
    kind: str
    number: str = ""
    issue_date: str | None = None
    expiry_date: str | None = None
    file_id: str | None = None
    notes: str = ""


@router.post("/certs")
def upload_cert(body: CertIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A new certificate, or a renewed one: the one before moves to the archive (SOP 5.6, 7)."""
    c = _ctx(db, user)
    loc = _loc(c, body.location_id)
    if body.kind not in CERTS:
        raise HTTPException(422, "Choose Food Safe, First Aid or WHMIS")
    if not can_edit(c, "staff_certs", loc.id, "upload", body.person_id):
        _deny("Staff can upload their own certificates only")
    person = db.get(User, body.person_id)
    if not person or loc.id not in person_locations(db, person.id):
        raise HTTPException(422, "This person does not work at this location")
    expiry = _day(body.expiry_date, "Expiry date", required=True)
    issue = _day(body.issue_date, "Issue date")
    if issue and issue > expiry:
        raise HTTPException(422, "The expiry date is before the issue date")
    f = _file(db, user, body.file_id, what="the certificate")
    it = db.scalar(select(ComplianceItem).where(
        ComplianceItem.folder == "staff_certs", ComplianceItem.kind == body.kind,
        ComplianceItem.person_id == person.id, ComplianceItem.active.is_(True)))
    renew = it is not None
    if not it:
        it = ComplianceItem(folder="staff_certs", kind=body.kind, person_id=person.id,
                            location_id=loc.id, name=CERTS[body.kind], fields={},
                            created_by_name=user.name)
        db.add(it)
        db.flush()
    old = {"number": it.number, "issue_date": it.issue_date, "due_date": it.due_date}
    it.number, it.issue_date, it.due_date = _txt(body.number, 120), issue, expiry
    it.notes = _txt(body.notes, 2000) or it.notes
    _touch(it, user)
    _add_doc(db, user, it, f, "certificate", f"{CERTS[body.kind]} certificate", it.number, issue,
             expiry, body.notes)
    _log(db, user, "upload", it, f"{'Renewed' if renew else 'Uploaded'} {CERTS[body.kind]} for "
                                 f"{person.name} (expires {nice(expiry)})",
         old=old if renew else None,
         new={"number": it.number, "issue_date": issue, "due_date": expiry})
    db.commit()
    return item_out(db, c, it, _docs(db, [it.id]).get(it.id, []))


# ----------------------------------------------------------------------------- licenses

@router.get("/licenses")
def licenses(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _ctx(db, user)
    loc = _loc(c, location_id)
    if not can_view(c, "licenses", loc.id):
        _deny()
    items = list(db.scalars(select(ComplianceItem).where(
        ComplianceItem.location_id == loc.id, ComplianceItem.folder == "licenses",
        ComplianceItem.active.is_(True)).order_by(ComplianceItem.created_at)))
    docs = _docs(db, [i.id for i in items], current_only=True)
    by = {i.kind: i for i in items if i.kind in LICENSES}
    return {"standard": {k: item_out(db, c, by[k], docs.get(by[k].id, [])) if k in by else None
                         for k in LICENSES},
            "other": [item_out(db, c, i, docs.get(i.id, [])) for i in items
                      if i.kind == "other_license"],
            "can_edit": can_edit(c, "licenses", loc.id)}


class LicenseIn(BaseModel):
    location_id: str
    kind: str
    item_id: str | None = None  # renew this one
    name: str = ""
    number: str = ""
    authority: str = ""
    issue_date: str | None = None
    expiry_date: str | None = None
    renewal_cost: str = ""
    file_id: str | None = None
    notes: str = ""


@router.post("/licenses")
def upload_license(body: LicenseIn, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    """One entry per location for each license (SOP 8). A renewal archives the one before."""
    c = _ctx(db, user)
    loc = _loc(c, body.location_id)
    if not can_edit(c, "licenses", loc.id, "upload"):
        _deny("Only a manager or owner can upload licenses")
    if body.kind not in (*LICENSES, "other_license"):
        raise HTTPException(422, "Choose the license")
    expiry = _day(body.expiry_date, "Expiry date", required=True)
    issue = _day(body.issue_date, "Issue date")
    if issue and issue > expiry:
        raise HTTPException(422, "The expiry date is before the issue date")
    f = _file(db, user, body.file_id, what="the license")
    if body.kind == "other_license":
        it = db.get(ComplianceItem, body.item_id) if body.item_id else None
        if it and (it.location_id != loc.id or it.kind != "other_license"):
            raise HTTPException(404, "License not found")
        name = _txt(body.name, 120) or (it.name if it else "")
        if not name:
            raise HTTPException(422, "Name the license, e.g. Liquor license")
    else:
        it = db.scalar(select(ComplianceItem).where(
            ComplianceItem.location_id == loc.id, ComplianceItem.kind == body.kind,
            ComplianceItem.active.is_(True)))
        name = LICENSES[body.kind]
    renew = it is not None
    if not it:
        it = ComplianceItem(folder="licenses", kind=body.kind, location_id=loc.id, name=name,
                            fields={}, created_by_name=user.name)
        db.add(it)
        db.flush()
    old = {"number": it.number, "issue_date": it.issue_date, "due_date": it.due_date}
    it.name, it.number, it.issue_date, it.due_date = name, _txt(body.number, 120), issue, expiry
    it.fields = {**(it.fields or {}), "authority": _txt(body.authority, 200),
                 "renewal_cost": _txt(body.renewal_cost, 40)}
    it.notes = _txt(body.notes, 2000) or it.notes
    _touch(it, user)
    _add_doc(db, user, it, f, "license", name, it.number, issue, expiry, body.notes)
    _log(db, user, "upload", it, f"{'Renewed' if renew else 'Uploaded'} {name} at {loc.name} "
                                 f"(expires {nice(expiry)})", old=old if renew else None,
         new={"number": it.number, "issue_date": issue, "due_date": expiry})
    db.commit()
    return item_out(db, c, it, _docs(db, [it.id]).get(it.id, []))


# ----------------------------------------------------------------------------- safety services

@router.get("/services")
def services(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _ctx(db, user)
    loc = _loc(c, location_id)
    if not can_view(c, "safety", loc.id):
        _deny()
    items = ensure_services(db, loc.id)
    db.commit()
    docs = _docs(db, [i.id for i in items])
    out = []
    for i in items:
        row = item_out(db, c, i, docs.get(i.id, []))
        # Emergency Contacts' Primary contact for this service (its SOP, section 10)
        row["ec_primary"] = primary_for(db, user, loc.id, i.kind)
        out.append(row)
    return {"services": out, "can_edit": can_edit(c, "safety", loc.id)}


class ProviderIn(BaseModel):
    company: str = ""
    contact: str = ""
    phone: str = ""
    email: str = ""
    account: str = ""


@router.put("/items/{item_id}/provider")
def set_provider(item_id: str, body: ProviderIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """SOP 13.1 and 13.7: reminders always use these details; the old ones stay in history."""
    c = _ctx(db, user)
    it = _item(db, c, item_id, "edit")
    if it.folder != "safety":
        raise HTTPException(422, "Providers are kept for safety services")
    new = {k: _txt(v, 200) for k, v in body.model_dump().items()}
    if not new["company"]:
        raise HTTPException(422, "Company name is required")
    fields = dict(it.fields or {})
    old = fields.get("provider") or {}
    if old == new:
        return item_out(db, c, it)
    if any(old.values()):
        fields["provider_history"] = [*(fields.get("provider_history") or []),
                                      {**old, "until": utcnow().isoformat(), "changed_by": user.name}]
    fields["provider"] = new
    it.fields = fields
    _touch(it, user)
    _log(db, user, "update", it, f"Provider for {it.name} at {describe_short(db, it)}: "
                                 f"{new['company']}", old=old or None, new=new)
    db.commit()
    return item_out(db, c, it, _docs(db, [it.id]).get(it.id, []))


class ServiceIn(BaseModel):
    service_date: str
    result: str = ""
    issues: str = ""
    file_id: str | None = None
    doc_type: str = "report"


@router.post("/items/{item_id}/service")
def record_service(item_id: str, body: ServiceIn, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    """SOP 13.6: Done only with the report or receipt and the service date; the next due date
    is then 6 months (fire safety, hood cleaning) or 3 months (grease trap) later."""
    c = _ctx(db, user)
    it = _item(db, c, item_id, "upload")
    if it.folder != "safety":
        raise HTTPException(422, "This is not a safety service")
    when = _day(body.service_date, "Service date", required=True)
    if d(when) > today():
        raise HTTPException(422, "The service date cannot be in the future")
    f = _file(db, user, body.file_id, what="the report or receipt")
    months = int((it.fields or {}).get("months") or SERVICES[it.kind][1])
    nxt = add_months(d(when), months).isoformat()
    doc = _add_doc(db, user, it, f, body.doc_type if body.doc_type in ("report", "receipt")
                   else "report", f"{it.name}: {nice(when)}", "", when, None, body.issues,
                   details={"service_date": when, "result": _txt(body.result, 300),
                            "issues": _txt(body.issues, 2000),
                            "provider": (it.fields or {}).get("provider") or {}})
    old = {"done_date": it.done_date, "due_date": it.due_date}
    if not it.done_date or when >= it.done_date:
        it.done_date, it.due_date = when, nxt
        it.fields = {**(it.fields or {}), "last_result": _txt(body.result, 300),
                     "last_issues": _txt(body.issues, 2000), "last_doc_id": doc.id}
    _touch(it, user)
    _log(db, user, "service", it, f"{it.name} done on {nice(when)} at {describe_short(db, it)}; "
                                  f"next due {nice(it.due_date)}", old=old,
         new={"done_date": it.done_date, "due_date": it.due_date})
    db.commit()
    return item_out(db, c, it, _docs(db, [it.id]).get(it.id, []))


# ----------------------------------------------------------------------------- insurance

def _coverages(db: Session, item_id: str) -> list[InsuranceCoverage]:
    return list(db.scalars(select(InsuranceCoverage).where(
        InsuranceCoverage.item_id == item_id, InsuranceCoverage.active.is_(True))
        .order_by(InsuranceCoverage.sort, InsuranceCoverage.name)))


def _coverage_out(v: InsuranceCoverage) -> dict:
    return {"id": v.id, "name": v.name, "limit": v.limit_text, "deductible": v.deductible_text,
            "notes": v.notes, "who_to_call": v.who_to_call, "claim_steps": v.claim_steps,
            "doc_ids": v.doc_ids or [], "suggested": v.suggested, "confirmed": v.confirmed,
            "source_text": v.source_text, "updated_at": v.updated_at,
            "updated_by_name": v.updated_by_name}


@router.get("/insurance")
def insurance(location_id: str, archived: bool = False, user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    c = _ctx(db, user)
    loc = _loc(c, location_id)
    if not can_view(c, "insurance", loc.id):
        _deny()
    pols = _policies(db, loc)
    if archived:
        from sqlalchemy import or_
        conds = [ComplianceItem.location_id == loc.id]
        if loc.entity_id:
            conds.append(ComplianceItem.entity_id == loc.entity_id)
        pols += list(db.scalars(select(ComplianceItem).where(
            ComplianceItem.kind == "insurance_policy", ComplianceItem.active.is_(False),
            or_(*conds)).order_by(ComplianceItem.due_date.desc())))
    docs = _docs(db, [p.id for p in pols])
    out = []
    for p in pols:
        o = item_out(db, c, p, docs.get(p.id, []))
        o["coverages"] = [_coverage_out(v) for v in _coverages(db, p.id)]
        out.append(o)
    return {"policies": out, "can_edit": can_edit(c, "insurance", loc.id),
            "entity_id": loc.entity_id,
            "entity_name": _name_of(db, LegalEntity, loc.entity_id, "legal_name")}


class CoverageIn(BaseModel):
    name: str
    limit: str = ""
    deductible: str = ""
    notes: str = ""
    who_to_call: str = ""
    claim_steps: str = ""
    confirmed: bool = False
    suggested: bool = False
    source_text: str = ""


class PolicyIn(BaseModel):
    location_id: str | None = None
    entity_id: str | None = None
    insurer: str
    broker_name: str = ""
    broker_contact: str = ""
    claims_contact: str = ""
    number: str = ""
    period_start: str | None = None
    period_end: str | None = None
    renewal_date: str | None = None
    premium: str = ""
    file_id: str | None = None
    notes: str = ""
    coverages: list[CoverageIn] = []


def _policy_place(db: Session, c: Ctx, body: PolicyIn) -> tuple[str | None, str | None, str]:
    if body.entity_id:
        e = _entity(db, body.entity_id)
        if not e or not can_entity(c, db, "insurance", e.id, "edit"):
            _deny("Only the owner adds insurance policies")
        return None, e.id, e.legal_name
    loc = _loc(c, body.location_id)
    if not can_edit(c, "insurance", loc.id):
        _deny("Only the owner adds insurance policies")
    return loc.id, None, loc.name


def _save_coverages(db: Session, user: User, item_id: str, rows: list[CoverageIn]) -> int:
    n = 0
    for i, cv in enumerate(rows):
        name = _txt(cv.name, 120)
        if not name:
            continue
        db.add(InsuranceCoverage(item_id=item_id, name=name, limit_text=_txt(cv.limit, 120),
                                 deductible_text=_txt(cv.deductible, 120),
                                 notes=_txt(cv.notes, 2000), who_to_call=_txt(cv.who_to_call, 2000),
                                 claim_steps=_txt(cv.claim_steps, 4000),
                                 suggested=cv.suggested, confirmed=cv.confirmed and not cv.suggested,
                                 source_text=_txt(cv.source_text, 2000), sort=i,
                                 updated_by_name=user.name, doc_ids=[]))
        n += 1
    return n


@router.post("/policies")
def add_policy(body: PolicyIn, renew_of: str = "", user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    """SOP 9: the owner uploads the policy; figures the system read stay Unconfirmed until the
    owner confirms them. Renewing makes a new policy and archives the old one."""
    c = _ctx(db, user)
    loc_id, ent_id, where = _policy_place(db, c, body)
    insurer = _txt(body.insurer, 200)
    if not insurer:
        raise HTTPException(422, "Insurer is required")
    renewal = _day(body.renewal_date or body.period_end, "Renewal date", required=True)
    start = _day(body.period_start, "Policy period start")
    end = _day(body.period_end, "Policy period end")
    f = _file(db, user, body.file_id, what="the policy")
    old = None
    if renew_of:
        old = _item(db, c, renew_of, "edit")
        if old.kind != "insurance_policy" or not old.active:
            raise HTTPException(409, "That policy is not current")
    name = f"{insurer}" + (f" {_txt(body.number, 60)}" if body.number else "")
    it = ComplianceItem(folder="insurance", kind="insurance_policy", location_id=loc_id,
                        entity_id=ent_id, name=name[:200], number=_txt(body.number, 120),
                        issue_date=start, due_date=renewal, notes=_txt(body.notes, 2000),
                        created_by_name=user.name,
                        fields={"insurer": insurer, "broker_name": _txt(body.broker_name, 200),
                                "broker_contact": _txt(body.broker_contact, 300),
                                "claims_contact": _txt(body.claims_contact, 300),
                                "premium": _txt(body.premium, 40), "period_end": end,
                                "renewed_from": old.id if old else None})
    db.add(it)
    db.flush()
    _add_doc(db, user, it, f, "policy", f"Policy {it.number}".strip(), it.number, start, end)
    rows = body.coverages
    if old and not rows:  # carry the lines over, to be checked against the new policy
        rows = [CoverageIn(name=v.name, limit=v.limit_text, deductible=v.deductible_text,
                           notes=v.notes, who_to_call=v.who_to_call, claim_steps=v.claim_steps,
                           suggested=True, source_text="From the policy before; check it against "
                                                       "the new policy.")
                for v in _coverages(db, old.id)]
    n = _save_coverages(db, user, it.id, rows)
    if old:
        old.active, old.status = False, "replaced"
        _touch(old, user)
        _log(db, user, "renew", old, f"{old.name} replaced by the renewed policy {it.name}")
    _log(db, user, "upload", it, f"{'Renewed' if old else 'Added'} insurance policy {it.name} "
                                 f"({where}), renews {nice(renewal)}; {n} coverage line(s)")
    db.commit()
    return item_out(db, c, it, _docs(db, [it.id]).get(it.id, []))


def _coverage(db: Session, c: Ctx, cov_id: str) -> tuple[InsuranceCoverage, ComplianceItem]:
    cov = db.get(InsuranceCoverage, cov_id)
    it = db.get(ComplianceItem, cov.item_id) if cov else None
    if not cov or not it or not item_access(c, db, it):
        raise HTTPException(404, "Coverage line not found")
    if not item_access(c, db, it, "edit"):
        _deny("Only the owner changes coverage lines")
    return cov, it


@router.post("/policies/{item_id}/coverages")
def add_coverage(item_id: str, body: CoverageIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    c = _ctx(db, user)
    it = _item(db, c, item_id, "edit")
    if it.kind != "insurance_policy":
        raise HTTPException(422, "Not a policy")
    body.suggested = False
    if not _save_coverages(db, user, it.id, [body]):
        raise HTTPException(422, "Name the coverage")
    _log(db, user, "update", it, f"Added the coverage line {body.name} to {it.name}")
    db.commit()
    return [_coverage_out(v) for v in _coverages(db, it.id)]


@router.put("/coverages/{cov_id}")
def edit_coverage(cov_id: str, body: CoverageIn, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    c = _ctx(db, user)
    cov, it = _coverage(db, c, cov_id)
    old = _coverage_out(cov)
    cov.name = _txt(body.name, 120) or cov.name
    cov.limit_text, cov.deductible_text = _txt(body.limit, 120), _txt(body.deductible, 120)
    cov.notes, cov.who_to_call = _txt(body.notes, 2000), _txt(body.who_to_call, 2000)
    cov.claim_steps = _txt(body.claim_steps, 4000)
    cov.confirmed = bool(body.confirmed)
    cov.updated_at, cov.updated_by_name = utcnow(), user.name
    keys = ("name", "limit", "deductible", "notes", "who_to_call", "claim_steps", "confirmed")
    new = _coverage_out(cov)
    changed = {k: (old[k], new[k]) for k in keys if old[k] != new[k]}
    if changed:
        _log(db, user, "update", it, f"Coverage {cov.name} of {it.name}: " +
             ("confirmed" if changed.keys() == {"confirmed"} and cov.confirmed else
              ", ".join(k.replace("_", " ") for k in changed)),
             old={k: v[0] for k, v in changed.items()}, new={k: v[1] for k, v in changed.items()})
    db.commit()
    return new


@router.post("/coverages/{cov_id}/remove")
def remove_coverage(cov_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _ctx(db, user)
    cov, it = _coverage(db, c, cov_id)
    cov.active = False
    cov.updated_at, cov.updated_by_name = utcnow(), user.name
    _log(db, user, "update", it, f"Took the coverage line {cov.name} off {it.name}",
         old=_coverage_out(cov))
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- companies

class EntityIn(BaseModel):
    legal_name: str
    operating_name: str = ""
    corporation_number: str = ""
    business_number: str = ""
    registered_with: str = ""
    registered_office: str = ""
    directors: str = ""
    officers: str = ""
    fiscal_year_end: str = ""  # MM-DD
    annual_filing_due: str | None = None
    accountant_name: str = ""
    accountant_contact: str = ""
    notes: str = ""
    location_ids: list[str] = []
    lead_days: dict | None = None


ENTITY_TEXT = ["legal_name", "operating_name", "corporation_number", "business_number",
               "registered_with", "registered_office", "directors", "officers",
               "accountant_name", "accountant_contact", "notes"]


def _mmdd(v: str) -> str | None:
    v = (v or "").strip()
    if not v:
        return None
    try:
        m, dd = (int(x) for x in v.split("-")[-2:])
        date(2024, m, dd)  # a leap year, so 02-29 is allowed
        return f"{m:02d}-{dd:02d}"
    except (ValueError, TypeError):
        raise HTTPException(422, "Enter the fiscal year-end as month and day")


def _leads(raw: dict | None, scope: tuple) -> dict:
    out = {}
    for k, v in (raw or {}).items():
        if k in LEAD and LEAD[k][2] in scope and v not in (None, ""):
            try:
                n = int(v)
            except (TypeError, ValueError):
                raise HTTPException(422, "Lead times are whole days")
            if not 0 <= n <= 730:
                raise HTTPException(422, "Lead times are between 0 and 730 days")
            if n != LEAD[k][0]:
                out[k] = n
    return out


def entity_out(db: Session, c: Ctx, e: LegalEntity) -> dict:
    reg = registry_item(db, e)
    can_reg = can_entity(c, db, "registry", e.id)
    docs = _docs(db, [reg.id]).get(reg.id, []) if can_reg else []
    return {"id": e.id, "brand_id": e.brand_id, **{k: getattr(e, k) for k in ENTITY_TEXT},
            "fiscal_year_end": e.fiscal_year_end, "lead_days": e.lead_days or {},
            "locations": [{"id": l.id, "name": l.name} for l in db.scalars(
                select(Location).where(Location.entity_id == e.id, Location.archived.is_(False))
                .order_by(Location.name))],
            "registry": item_out(db, c, reg, docs) if can_reg else None,
            "can_edit": can_entity(c, db, "registry", e.id, "edit"),
            "can_view_registry": can_reg, "created_by_name": e.created_by_name,
            "updated_at": e.updated_at}


@router.get("/companies")
def companies(user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _ctx(db, user)
    ents = visible_entities(db, c)
    out = [entity_out(db, c, e) for e in ents]
    db.commit()
    owned = [l for l in c.locs.values() if c.roles[l.id] == "owner"]
    return {"companies": out, "can_add": bool(owned),
            "my_locations": [{"id": l.id, "name": l.name, "entity_id": l.entity_id}
                             for l in sorted(owned, key=lambda l: l.name)]}


def _link(db: Session, c: Ctx, user: User, e: LegalEntity, ids: list[str]) -> list[str]:
    """Link the owner's own locations to this company (and unlink the ones not ticked)."""
    notes = []
    for loc in c.locs.values():
        if c.roles[loc.id] != "owner":
            continue
        want = loc.id in ids
        if want and loc.entity_id != e.id:
            was = loc.entity_id
            loc.entity_id = e.id
            for t in db.scalars(select(TaxSetup).where(TaxSetup.location_id == loc.id)):
                t.entity_id = e.id
            notes.append(f"linked {loc.name}" + (" (moved from another company)" if was else ""))
        elif not want and loc.entity_id == e.id:
            loc.entity_id = None
            notes.append(f"unlinked {loc.name}")
    bad = [i for i in ids if c.roles.get(i) != "owner"]
    if bad:
        raise HTTPException(422, "You can only link locations you own")
    return notes


@router.post("/companies")
def add_company(body: EntityIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _ctx(db, user)
    if user.role != "owner":
        _deny("Only an owner adds companies")
    if not body.location_ids:
        raise HTTPException(422, "Tick the location(s) this company holds")
    vals = {k: _txt(getattr(body, k), 300 if k in ("legal_name", "operating_name") else 2000)
            for k in ENTITY_TEXT}
    if not vals["legal_name"]:
        raise HTTPException(422, "Legal name is required")
    e = LegalEntity(brand_id=user.brand_id, **vals, fiscal_year_end=_mmdd(body.fiscal_year_end),
                    lead_days=_leads(body.lead_days, ("entity", "both")), created_by=user.id,
                    created_by_name=user.name)
    db.add(e)
    db.flush()
    notes = _link(db, c, user, e, body.location_ids)
    reg = registry_item(db, e)
    reg.due_date = _day(body.annual_filing_due, "Annual filing due date")
    if e.fiscal_year_end:
        add_year_end(db, e, _next_ye(e), user.name)
    audit(db, user, "create", "company", e.id, f"Added the company {e.legal_name}; " +
          ", ".join(notes), location_id=body.location_ids[0])
    db.commit()
    return entity_out(db, c, e)


def _next_ye(e: LegalEntity) -> date:
    from ..compliance import next_year_end
    return next_year_end(e.fiscal_year_end, today())


@router.put("/companies/{entity_id}")
def edit_company(entity_id: str, body: EntityIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """SOP 12.4: update directors, officers and addresses whenever they change."""
    c = _ctx(db, user)
    e = _entity(db, entity_id)
    if not e or e not in visible_entities(db, c):
        raise HTTPException(404, "Company not found")
    if not can_entity(c, db, "registry", e.id, "edit"):
        _deny("Only the owner changes the company's details")
    old, new = {}, {}
    for k in ENTITY_TEXT:
        v = _txt(getattr(body, k), 300 if k in ("legal_name", "operating_name") else 2000)
        if k == "legal_name" and not v:
            raise HTTPException(422, "Legal name is required")
        if v != getattr(e, k):
            old[k], new[k] = getattr(e, k), v
            setattr(e, k, v)
    ye = _mmdd(body.fiscal_year_end)
    if ye != e.fiscal_year_end:
        old["fiscal_year_end"], new["fiscal_year_end"] = e.fiscal_year_end, ye
        e.fiscal_year_end = ye
    if body.lead_days is not None:
        leads = _leads(body.lead_days, ("entity", "both"))
        if leads != (e.lead_days or {}):
            old["lead_days"], new["lead_days"] = e.lead_days, leads
            e.lead_days = leads
    reg = registry_item(db, e)
    due = _day(body.annual_filing_due, "Annual filing due date")
    if due != reg.due_date:
        old["annual_filing_due"], new["annual_filing_due"] = reg.due_date, due
        reg.due_date = due
        _touch(reg, user)
    notes = _link(db, c, user, e, body.location_ids) if user.role == "owner" else []
    if e.fiscal_year_end:
        add_year_end(db, e, _next_ye(e), user.name)
    if new or notes:
        e.updated_at = utcnow()
        audit(db, user, "update", "company", e.id, f"Changed the company {e.legal_name}: " +
              ", ".join([k.replace("_", " ") for k in new] + notes), old=old, new=new,
              location_id=(entity_locations(db, e.id) or [None])[0])
        _log(db, user, "update", reg, f"Company details of {e.legal_name} changed: " +
             ", ".join([k.replace("_", " ") for k in new] + notes), old=old, new=new)
    db.commit()
    return entity_out(db, c, e)


class FiledIn(BaseModel):
    filed_date: str
    confirmation_number: str = ""
    file_id: str | None = None
    doc_type: str = "confirmation"
    paid_date: str | None = None
    notes: str = ""


@router.post("/items/{item_id}/filed")
def mark_filed(item_id: str, body: FiledIn, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    """GST/PST (SOP 10.5): Filed only with the confirmation uploaded, the filed date and the
    confirmation number. Year-end filings (11.4) and the registry annual filing (12) need the
    filed document and date; the registry filing then moves to next year."""
    c = _ctx(db, user)
    it = _item(db, c, item_id)
    if not item_access(c, db, it, "file"):
        _deny("You cannot record this filing")
    if it.kind not in ("gst", "pst", "t2", "payroll_slips", "year_end_other", "registry_annual"):
        raise HTTPException(422, "This item is not a filing")
    if it.status == "filed":
        raise HTTPException(409, "It is already filed")
    filed = _day(body.filed_date, "Filed date", required=True)
    if d(filed) > today():
        raise HTTPException(422, "The filed date cannot be in the future")
    number = _txt(body.confirmation_number, 120)
    if it.kind in ("gst", "pst") and not number:
        raise HTTPException(422, "Enter the confirmation number")
    doc_type = "annual_filing" if it.kind == "registry_annual" else \
        (body.doc_type if body.doc_type in ("confirmation", "return") else "confirmation")
    f = _file(db, user, body.file_id, what="the filing confirmation"
              if it.kind != "registry_annual" else "the annual filing")
    _add_doc(db, user, it, f, doc_type, f"{DOC_TYPES[doc_type][0]}: {it.name}", number, filed,
             None, body.notes, details={"filed_date": filed, "for_due_date": it.due_date})
    old = {"status": it.status, "due_date": it.due_date, "done_date": it.done_date}
    if it.kind == "registry_annual":
        it.done_date = filed
        it.fields = {**(it.fields or {}), "last_filed": filed,
                     "filings": [*((it.fields or {}).get("filings") or []),
                                 {"due": it.due_date, "filed": filed}]}
        if it.due_date:
            it.due_date = add_months(d(it.due_date), 12).isoformat()
        summary = f"Annual registry filing recorded (filed {nice(filed)}); next due {nice(it.due_date)}"
    else:
        it.status, it.done_date, it.number = "filed", filed, number or it.number
        if body.paid_date:
            it.fields = {**(it.fields or {}), "paid_date": _day(body.paid_date, "Paid date")}
        summary = f"Marked {it.name} as filed on {nice(filed)}" + (f", confirmation {number}"
                                                                    if number else "")
    _touch(it, user)
    _log(db, user, "filed", it, summary, old=old,
         new={"status": it.status, "due_date": it.due_date, "done_date": it.done_date})
    db.commit()
    return item_out(db, c, it, _docs(db, [it.id]).get(it.id, []))


# ----------------------------------------------------------------------------- tax filings

def _setup_out(db: Session, c: Ctx, t: TaxSetup, docs: dict) -> dict:
    periods = list(db.scalars(select(ComplianceItem).where(ComplianceItem.parent_id == t.id)
                              .order_by(ComplianceItem.due_date.desc())))
    return {"id": t.id, "tax": t.tax, "tax_name": TAXES[t.tax], "frequency": t.frequency,
            "period_end": t.period_end, "due_months": t.due_months, "due_day": t.due_day,
            "account_number": t.account_number, "active": t.active, "updated_at": t.updated_at,
            "updated_by_name": t.updated_by_name,
            "periods": [item_out(db, c, p, docs.get(p.id, [])) for p in periods]}


@router.get("/tax")
def tax(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _ctx(db, user)
    loc = _loc(c, location_id)
    if not can_view(c, "tax", loc.id):
        _deny()
    setups = list(db.scalars(select(TaxSetup).where(TaxSetup.location_id == loc.id)
                             .order_by(TaxSetup.tax, TaxSetup.created_at)))
    ids = list(db.scalars(select(ComplianceItem.id).where(
        ComplianceItem.parent_id.in_([t.id for t in setups])))) if setups else []
    e = _entity(db, loc.entity_id)
    years = []
    if e:
        refresh(db, [loc.id])
        trackers = list(db.scalars(select(ComplianceItem).where(
            ComplianceItem.entity_id == e.id, ComplianceItem.kind == "year_end",
            ComplianceItem.active.is_(True)).order_by(ComplianceItem.due_date.desc())))
        kids = {t.id: list(db.scalars(select(ComplianceItem).where(
            ComplianceItem.parent_id == t.id, ComplianceItem.active.is_(True))
            .order_by(ComplianceItem.created_at))) for t in trackers}
        kid_docs = _docs(db, [k.id for v in kids.values() for k in v])
        years = [{**item_out(db, c, t), "filings": [item_out(db, c, k, kid_docs.get(k.id, []))
                                                    for k in kids[t.id]]} for t in trackers]
    docs = _docs(db, ids)
    return {"location": {"id": loc.id, "name": loc.name, "province": loc.province,
                         "needs_pst": province_needs_pst(loc)},
            "entity": {"id": e.id, "legal_name": e.legal_name, "fiscal_year_end": e.fiscal_year_end,
                       "accountant_name": e.accountant_name,
                       "accountant_contact": e.accountant_contact,
                       "business_number": e.business_number} if e else None,
            "setups": [_setup_out(db, c, t, docs) for t in setups],
            "year_ends": years, "can_setup": can_edit(c, "tax", loc.id, "setup"),
            "can_file": can_edit(c, "tax", loc.id, "file")}


class SetupIn(BaseModel):
    location_id: str
    tax: str
    frequency: str
    period_end: str
    due_months: int | None = None
    due_day: int | None = None
    account_number: str = ""


def _due_rule(tax: str, freq: str, months: int | None, day: int | None) -> tuple[int, int]:
    if months is None:
        months = 1 if tax == "pst" or freq != "annual" else 3
    if day is None:
        day = 20 if tax == "pst" else 0
    if not 0 <= months <= 12 or not 0 <= day <= 31:
        raise HTTPException(422, "Check the due date rule")
    return months, day


@router.post("/tax-setups")
def add_setup(body: SetupIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """SOP 10.1: the owner sets up GST and PST separately for each location."""
    c = _ctx(db, user)
    loc = _loc(c, body.location_id)
    if not can_edit(c, "tax", loc.id, "setup"):
        _deny("Only the owner sets up GST and PST")
    if not loc.entity_id:
        raise HTTPException(422, "First link this location to its company (Corporate registry)")
    if body.tax not in TAXES or body.frequency not in FREQUENCIES:
        raise HTTPException(422, "Choose the tax and how often it is filed")
    if db.scalar(select(TaxSetup).where(TaxSetup.location_id == loc.id, TaxSetup.tax == body.tax,
                                        TaxSetup.active.is_(True))):
        raise HTTPException(409, f"{body.tax.upper()} is already set up here. Change it instead.")
    end = _day(body.period_end, "Period end date", required=True)
    if d(end) < today() - timedelta(days=400):
        raise HTTPException(422, "Use the end of the current or the last period")
    months, day = _due_rule(body.tax, body.frequency, body.due_months, body.due_day)
    t = TaxSetup(location_id=loc.id, entity_id=loc.entity_id, tax=body.tax,
                 frequency=body.frequency, period_end=end, due_months=months, due_day=day,
                 account_number=_txt(body.account_number, 60), updated_by_name=user.name)
    db.add(t)
    db.flush()
    n = build_periods(db, t, user.name)
    audit(db, user, "create", "tax_setup", t.id, f"Set up {t.tax.upper()} at {loc.name}: "
          f"{t.frequency}, first period ends {nice(end)}; {n} period(s) made", location_id=loc.id)
    db.commit()
    return {"id": t.id, "periods": n}


@router.put("/tax-setups/{setup_id}")
def change_setup(setup_id: str, body: SetupIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """SOP 10.7: the future reminders are rebuilt; past records are kept."""
    c = _ctx(db, user)
    t = db.get(TaxSetup, setup_id)
    if not t or t.location_id not in c.roles:
        raise HTTPException(404, "Not found")
    loc = _loc(c, t.location_id)
    if not can_edit(c, "tax", loc.id, "setup"):
        _deny("Only the owner changes the GST and PST set-up")
    if body.frequency not in FREQUENCIES:
        raise HTTPException(422, "Choose how often it is filed")
    end = _day(body.period_end, "Period end date", required=True)
    months, day = _due_rule(t.tax, body.frequency, body.due_months, body.due_day)
    old = {"frequency": t.frequency, "period_end": t.period_end, "due_months": t.due_months,
           "due_day": t.due_day, "account_number": t.account_number}
    removed = 0
    has_docs = set(db.scalars(select(ComplianceDoc.item_id).where(
        ComplianceDoc.item_id.in_(select(ComplianceItem.id).where(
            ComplianceItem.parent_id == t.id)))))
    for p in db.scalars(select(ComplianceItem).where(ComplianceItem.parent_id == t.id,
                                                     ComplianceItem.status == "open")):
        if (p.fields or {}).get("period_end", "") >= end and p.id not in has_docs:
            db.delete(p)  # a future reminder nobody worked on: rebuilt below
            removed += 1
    db.flush()
    t.frequency, t.period_end, t.due_months, t.due_day = body.frequency, end, months, day
    t.account_number = _txt(body.account_number, 60)
    t.updated_at, t.updated_by_name = utcnow(), user.name
    made = build_periods(db, t, user.name)
    audit(db, user, "update", "tax_setup", t.id, f"Changed {t.tax.upper()} at {loc.name}: "
          f"{t.frequency} from the period ending {nice(end)}; {removed} future period(s) "
          f"rebuilt as {made}", old=old,
          new={"frequency": t.frequency, "period_end": end, "due_months": months, "due_day": day,
               "account_number": t.account_number}, location_id=loc.id)
    db.commit()
    return {"id": t.id, "removed": removed, "made": made}


class YearEndIn(BaseModel):
    year_end: str


@router.post("/companies/{entity_id}/year-ends")
def add_year(entity_id: str, body: YearEndIn, user: User = Depends(current_user),
             db: Session = Depends(get_db)):
    """Track another year (for example the year that just ended)."""
    c = _ctx(db, user)
    e = _entity(db, entity_id)
    if not e or not can_entity(c, db, "tax", e.id, "setup"):
        raise HTTPException(404, "Company not found")
    ye = _day(body.year_end, "Year-end date", required=True)
    t = add_year_end(db, e, d(ye), user.name)
    _log(db, user, "create", t, f"Tracking the year ended {nice(ye)} for {e.legal_name}")
    db.commit()
    return item_out(db, c, t)


class FilingIn(BaseModel):
    name: str
    due_date: str


@router.post("/year-ends/{item_id}/filings")
def add_filing(item_id: str, body: FilingIn, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    """Other year-end filings the accountant asks for (SOP 11.2)."""
    c = _ctx(db, user)
    t = _item(db, c, item_id, "setup")
    if t.kind != "year_end":
        raise HTTPException(422, "Not a year-end")
    name = _txt(body.name, 150)
    if not name:
        raise HTTPException(422, "Name the filing")
    k = ComplianceItem(folder="tax", kind="year_end_other", entity_id=t.entity_id, parent_id=t.id,
                       name=name, due_date=_day(body.due_date, "Due date", required=True),
                       fields={}, created_by_name=user.name)
    db.add(k)
    db.flush()
    _log(db, user, "create", k, f"Added the year-end filing {name} ({t.name}), due {nice(k.due_date)}")
    db.commit()
    return item_out(db, c, k)


# ----------------------------------------------------------------------------- reminders

@router.get("/reminders")
def reminders(user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _ctx(db, user)
    refresh(db, list(c.roles))
    since = utcnow() - timedelta(days=120)
    out, items = [], {}
    for r in db.scalars(select(ComplianceReminder).where(ComplianceReminder.created_at >= since)
                        .order_by(ComplianceReminder.created_at.desc()).limit(1000)):
        if not reminder_visible(c, db, r):
            continue
        it = items.get(r.item_id) or db.get(ComplianceItem, r.item_id)
        items[r.item_id] = it
        row = {"id": r.id, "at": r.created_at, "folder": r.folder, "message": r.message,
               "due_date": r.due_date, "read": user.id in (r.read_by or []),
               "item_id": r.item_id, "location_id": r.location_id or (it.location_id if it else None),
               "entity_id": r.entity_id,
               "fixed": bool(it and it.kind != "year_end"  # a year-end reminder is only a heads-up
                             and status_of(db, it)["bucket"] in ("ok", "done"))}
        if it and it.folder == "safety":  # always the current provider (SOP 13.7)
            f = it.fields or {}
            row["service"] = {"provider": f.get("provider") or {}, "last_done": it.done_date,
                              "due_date": it.due_date, "last_doc_id": f.get("last_doc_id"),
                              "ec_primary": primary_for(db, user, it.location_id, it.kind)
                              if it.location_id else None}
        out.append(row)
        if len(out) >= 300:
            break
    return out


class ReadIn(BaseModel):
    ids: list[int] = []
    all: bool = False


@router.post("/reminders/read")
def mark_read(body: ReadIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _ctx(db, user)
    q = select(ComplianceReminder)
    if not body.all:
        q = q.where(ComplianceReminder.id.in_(body.ids or [0]))
    n = 0
    for r in db.scalars(q):
        if user.id not in (r.read_by or []) and reminder_visible(c, db, r):
            r.read_by = [*(r.read_by or []), user.id]
            n += 1
    db.commit()
    return {"read": n}


# ----------------------------------------------------------------------------- records

def _records(db: Session, c: Ctx, location_id: str, entity_id: str, folder: str, since: str,
             until: str, archived: bool) -> list[tuple]:
    q = select(ComplianceDoc, ComplianceItem).join(ComplianceItem,
                                                   ComplianceItem.id == ComplianceDoc.item_id)
    if folder:
        q = q.where(ComplianceItem.folder == folder)
    if not archived:
        q = q.where(ComplianceDoc.current.is_(True))
    if since and d(since):
        q = q.where(ComplianceDoc.uploaded_at >= datetime.combine(d(since), time.min))
    if until and d(until):
        q = q.where(ComplianceDoc.uploaded_at < datetime.combine(d(until) + timedelta(days=1),
                                                                 time.min))
    rows = []
    for doc, it in db.execute(q.order_by(ComplianceDoc.uploaded_at.desc()).limit(5000)):
        if location_id:
            places = {it.location_id} | (set(person_locations(db, it.person_id))
                                         if it.person_id else set())
            if it.entity_id and not it.location_id:
                places |= set(entity_locations(db, it.entity_id))
            if location_id not in places:
                continue
        if entity_id:
            ent = it.entity_id or (c.locs[it.location_id].entity_id
                                   if it.location_id in c.locs else None)
            if ent != entity_id:
                continue
        if item_access(c, db, it):
            rows.append((doc, it))
    return rows


@router.get("/records")
def records(location_id: str = "", entity_id: str = "", folder: str = "", since: str = "",
            until: str = "", archived: bool = True, user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    """SOP 15: every version of every document, filtered by location, company, folder and date."""
    c = _ctx(db, user)
    rows = _records(db, c, location_id, entity_id, folder, since, until, archived)
    return [{**doc_out(doc), "folder": it.folder, "folder_name": FOLDERS[it.folder],
             "item_name": it.name, "who": describe_short(db, it)} for doc, it in rows[:1000]]


@router.get("/records.csv")
def records_csv(location_id: str = "", entity_id: str = "", folder: str = "", since: str = "",
                until: str = "", archived: bool = True, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    c = _ctx(db, user)
    rows = _records(db, c, location_id, entity_id, folder, since, until, archived)
    out = [["Folder", "Item", "Person, location or company", "Document", "Kind", "Number",
            "Issue or service date", "Expiry date", "Uploaded", "Uploaded by", "Current",
            "Archived", "Archive reason", "Notes"]]
    for doc, it in rows:
        out.append([FOLDERS[it.folder], it.name, describe_short(db, it), doc.title,
                    DOC_TYPES.get(doc.doc_type, ("",))[0], doc.number, doc.issue_date,
                    doc.expiry_date, doc.uploaded_at.strftime("%Y-%m-%d %H:%M"),
                    doc.uploaded_by_name, "yes" if doc.current else "no",
                    doc.archived_at.strftime("%Y-%m-%d") if doc.archived_at else "",
                    doc.archived_reason or "", doc.notes])
    audit(db, user, "export", "compliance", "records", f"Downloaded {len(rows)} compliance "
          "record(s)", location_id=location_id or None)
    db.commit()
    return _csv(out, f"compliance-records-{today().isoformat()}.csv")


@router.get("/report.csv")
def report_csv(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The compliance report: every item at every location and company you can see, with its
    status (Corporate runs this across all locations)."""
    c = _ctx(db, user)
    refresh(db, list(c.roles))
    out = [["Location or company", "Folder", "Item", "Person", "Status", "Due or expiry date",
            "Days left", "Given to", "Fix by"]]
    tasks = {t.flag_key: t for t in db.scalars(select(ComplianceTask).where(
        ComplianceTask.done_at.is_(None)))}
    def add(where, flags):
        for f in flags:
            t = tasks.get(f["key"])
            person = f["who"] if f["folder"] == "staff_certs" else ""
            out.append([where, FOLDERS[f["folder"]], f["title"], person, f["label"], f["date"] or "",
                        f["days"] if f["days"] is not None else "",
                        t.assigned_name if t else "", t.due if t else ""])
    for loc in sorted(c.locs.values(), key=lambda l: (l.city, l.name)):
        if c.roles[loc.id] in ("owner", "manager", "corporate", "accountant"):
            add(loc.name, location_flags(db, c, loc))
    for e in visible_entities(db, c):
        add(e.legal_name, entity_flags(db, c, e))
    audit(db, user, "export", "compliance", "report", "Downloaded the compliance report")
    db.commit()
    return _csv(out, f"compliance-report-{today().isoformat()}.csv")


# ----------------------------------------------------------------------------- settings

class SettingsIn(BaseModel):
    lead_days: dict = {}
    managers_see_insurance: bool = True
    tax_people: list[str] = []
    registry_people: list[str] = []
    required_certs: list[str] = []


def _settings_out(db: Session, c: Ctx, loc: Location) -> dict:
    s = c.settings[loc.id]
    people = _people_at(db, loc.id, roles=("manager", "accountant"))
    return {"location_id": loc.id, "lead_days": s.lead_days or {},
            "managers_see_insurance": s.managers_see_insurance,
            "tax_people": s.tax_people or [], "registry_people": s.registry_people or [],
            "required_certs": s.required_certs or list(CERTS),
            "people": [{"id": p.id, "name": p.name, "role": p.role} for p in people],
            "full_package": c.full_package, "updated_at": s.updated_at,
            "updated_by_name": s.updated_by_name}


@router.get("/settings/{location_id}")
def get_settings(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = _ctx(db, user)
    loc = _loc(c, location_id)
    if c.roles[loc.id] != "owner":
        _deny("Only the owner sees these settings")
    out = _settings_out(db, c, loc)
    db.commit()
    return out


@router.put("/settings/{location_id}")
def put_settings(location_id: str, body: SettingsIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """The owner: lead times (SOP 6.5), who sees Insurance, Tax Filings and the Corporate
    Registry (section 3), and which certificates are required."""
    c = _ctx(db, user)
    loc = _loc(c, location_id)
    if c.roles[loc.id] != "owner":
        _deny("Only the owner changes these settings")
    s = c.settings[loc.id]
    people = {p.id: p for p in _people_at(db, loc.id, roles=("manager", "accountant"))}
    tax_ids = [i for i in dict.fromkeys(body.tax_people) if i in people]
    if any(people[i].role == "accountant" for i in tax_ids) and not c.full_package:
        raise HTTPException(422, "An accountant can only be given Tax Filings with the full package")
    reg_ids = [i for i in dict.fromkeys(body.registry_people)
               if i in people and people[i].role == "manager"]
    certs_req = [k for k in CERTS if k in body.required_certs]
    if not certs_req:
        raise HTTPException(422, "Keep at least one required certificate")
    old = _settings_out(db, c, loc)
    s.lead_days = _leads(body.lead_days, ("location", "both"))
    s.managers_see_insurance = body.managers_see_insurance
    s.tax_people, s.registry_people, s.required_certs = tax_ids, reg_ids, certs_req
    s.updated_at, s.updated_by_name = utcnow(), user.name
    new = _settings_out(db, c, loc)
    keys = ("lead_days", "managers_see_insurance", "tax_people", "registry_people", "required_certs")
    changed = [k for k in keys if old[k] != new[k]]
    if changed:
        audit(db, user, "update", "compliance_settings", loc.id,
              f"Compliance settings at {loc.name}: " + ", ".join(k.replace("_", " ") for k in changed),
              old={k: old[k] for k in changed}, new={k: new[k] for k in changed}, location_id=loc.id)
    db.commit()
    return new


@router.get("/people")
def people(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """People at a location, to give an open item to."""
    c = _ctx(db, user)
    loc = _loc(c, location_id)
    if c.roles[loc.id] not in ("owner", "manager"):
        _deny()
    rows = _people_at(db, loc.id, roles=("owner", "manager", "supervisor", "staff", "accountant"))
    return [{"id": p.id, "name": p.name, "role": p.role} for p in rows]
