"""Manuals Library (Phase 1 Task Management, module 11), following SOP - Manuals and Training
Library Module. Who may do what is in app/manuals.py.

Corporate (admins) add franchise-wide manuals; a manager or owner adds manuals for their own
locations, and staff see those once Corporate approves them. A manual has one or more files or
links, in one or more languages. A new version replaces the old one; only the previous version is
kept. Printing is for manuals set as Print allowed, and every print is logged.
"""
import csv
import io
import re
from datetime import date, timedelta

import segno
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..deps import current_user, is_admin
from ..manuals import is_corp
from ..manuals import (FOLDER_KEYS, FOLDERS, KINDS, LANGUAGES, MAX_FILE_BYTES, MAX_FOLDER_DEPTH,
                       NOTICE_DAYS, RECENT, ROLE_NAMES, ROLES, FileProblem, adds, adds_folders,
                       applies_at, clear_unsaved_uploads, custom_folders, drop_version,
                       edits, files_of, folder_at, folder_depth, folder_fits,
                       folder_path, location_ids, make_current, read_upload, role_at, sees,
                       sees_log, snippet, tags, versions)
from ..models import (Brand, Location, MlBlob, MlFile, MlFolder, MlManual, MlNotice,
                      MlNoticeRead, MlOpen, MlPin, MlPrint, MlVersion, User, utcnow)

router = APIRouter(prefix="/api/manuals", tags=["manuals library"])

MAX_PARTS = 20


# ----------------------------------------------------------------------------- checks

def _ctx(db: Session, user: User, location_id: str) -> tuple[str, Location]:
    role = role_at(db, user, location_id or "")
    if not role:
        raise HTTPException(404, "Location not found, or the Manuals Library is not turned on there")
    return role, db.get(Location, location_id)


def _need(ok: bool, what: str) -> None:
    if not ok:
        raise HTTPException(403, what)


def _manual(db: Session, user: User, role: str, loc: Location, manual_id: str) -> MlManual:
    m = db.get(MlManual, manual_id)
    if not m or not sees(user, role, m, loc.id, loc.brand_id):
        raise HTTPException(404, "Manual not found. It may have been removed, or it is not for "
                                 "your location and role.")
    return m


def _editable(db: Session, user: User, role: str, loc: Location, manual_id: str) -> MlManual:
    m = _manual(db, user, role, loc, manual_id)
    if not edits(user, role, m):
        raise HTTPException(403, "This is a Corporate manual: only Corporate (an admin) can change "
                                 "it." if m.corporate else "Only the person who added this manual, "
                                 "the owner or Corporate can change it.")
    return m


def _iso(v) -> str | None:
    return v.isoformat() if v else None


def _txt(v: str | None, n: int) -> str:
    return (v or "").strip()[:n]


def _locations(db: Session, ids: list[str]) -> list[tuple[Location, str]]:
    if not ids:
        return []
    return db.execute(select(Location, Brand.name).join(Brand, Brand.id == Location.brand_id)
                      .where(Location.id.in_(ids))
                      .order_by(Brand.name, Location.city, Location.name)).all()


def _brand_locations(db: Session, brand_id: str) -> list[Location]:
    return list(db.scalars(select(Location).where(Location.brand_id == brand_id,
                                                  Location.archived.is_(False))
                           .order_by(Location.city, Location.name)))


def _choosable(db: Session, user: User, role: str, loc: Location) -> list[Location]:
    """The locations this person can show a manual at: every location of the brand for
    Corporate; their own locations (where the module is on) for a manager or owner."""
    locs = _brand_locations(db, loc.brand_id)
    if role == "admin":
        return locs
    mine = set(location_ids(db, user))
    return [l for l in locs if l.id in mine]


def _folder_changeable(db: Session, user: User, role: str, f: MlFolder) -> bool:
    if role == "admin":
        return True
    if role != "owner" or f.location_ids is None:
        return False
    return set(f.location_ids) <= set(location_ids(db, user))


def _visible(db: Session, user: User, role: str, loc: Location) -> list[MlManual]:
    rows = db.scalars(select(MlManual).where(MlManual.brand_id == loc.brand_id)
                      .order_by(MlManual.title))
    return [m for m in rows if sees(user, role, m, loc.id, loc.brand_id)]


def _versions_of(db: Session, ids: list[str]) -> dict[str, dict[str, MlVersion]]:
    out: dict[str, dict[str, MlVersion]] = {}
    if ids:
        for v in db.scalars(select(MlVersion).where(MlVersion.manual_id.in_(ids))
                            .order_by(MlVersion.created_at)):
            out.setdefault(v.manual_id, {})[v.state] = v
    return out


def _shown(vs: dict[str, MlVersion], m: MlManual) -> MlVersion | None:
    """The version a person opens: the current one; before approval, the waiting one."""
    return vs.get("current") or (vs.get("pending") or vs.get("declined")
                                 if m.status != "live" else None)


def _who(db: Session, m: MlManual) -> dict:
    names = []
    if not m.all_locations and m.location_ids:
        names = [l.name for l in db.scalars(select(Location).where(
            Location.id.in_(m.location_ids)).order_by(Location.city, Location.name))]
    return {"all_locations": m.all_locations, "location_names": names,
            "role_names": [ROLES[r] for r in ROLES if r in (m.roles or [])]}


def _waiting(m: MlManual, vs: dict[str, MlVersion]) -> dict | None:
    v = vs.get("pending") or vs.get("declined")
    if not v:
        return None
    return {"state": v.state, "number": v.number, "first": m.status != "live",
            "reason": v.decline_reason or (m.decline_reason if m.status == "declined" else ""),
            "by": v.created_by_name, "at": _iso(v.created_at)}


def summary(user: User, role: str, m: MlManual, vs: dict[str, MlVersion],
            parts: dict[str, list[tuple[str, str]]], pins: set[str],
            opens: dict[str, object]) -> dict:
    v = _shown(vs, m)
    p = parts.get(v.id, []) if v else []
    editor = edits(user, role, m)
    return {"id": m.id, "title": m.title, "description": m.description, "folder": m.folder,
            "status": m.status, "print_allowed": m.print_allowed, "corporate": m.corporate,
            "number": v.number if v else "", "effective_date": _iso(v.effective_date) if v else None,
            "version_id": v.id if v else None, "tags": tags(m), "pinned": m.id in pins,
            "opened_at": _iso(opens.get(m.id)), "version_at": _iso(m.version_at),
            "languages": sorted({lang for _, lang in p}),
            "kinds": sorted({k for k, _ in p}), "parts": len(p), "can_edit": editor,
            "waiting": _waiting(m, vs) if (editor or role == "admin") else None}


def _parts_by_version(db: Session, version_ids: list[str]) -> dict[str, list[tuple[str, str]]]:
    out: dict[str, list[tuple[str, str]]] = {}
    if version_ids:
        for vid, kind, lang in db.execute(select(MlFile.version_id, MlFile.kind, MlFile.language)
                                          .where(MlFile.version_id.in_(version_ids))
                                          .order_by(MlFile.position)):
            out.setdefault(vid, []).append((kind, lang))
    return out


# ----------------------------------------------------------------------------- library

@router.get("/status")
def status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    ids = location_ids(db, user)
    return {"is_admin": is_corp(user), "user_id": user.id,
            "locations": [{"id": l.id, "name": l.name, "city": l.city, "brand_id": l.brand_id,
                           "brand_name": bn, "role": role_at(db, user, l.id, ids)}
                          for l, bn in _locations(db, ids)]}


def _folders_out(db: Session, user: User, role: str, loc: Location) -> list[dict]:
    out = [{**f, "parent": "", "custom": False, "can_change": False, "scope": "built-in"}
           for f in FOLDERS]
    for f in custom_folders(db, loc.brand_id, loc.id):
        out.append({"key": f.id, "name": f.name, "about": "", "parent": f.parent, "custom": True,
                    "scope": "brand" if f.location_ids is None else "locations",
                    "can_change": _folder_changeable(db, user, role, f),
                    "created_by_name": f.created_by_name})
    return out


def _notices(db: Session, user: User, live: list[MlManual]) -> list[dict]:
    by_id = {m.id: m for m in live if m.status == "live"}
    if not by_id:
        return []
    read = set(db.scalars(select(MlNoticeRead.notice_id).where(MlNoticeRead.user_id == user.id)))
    rows = db.scalars(select(MlNotice).where(
        MlNotice.manual_id.in_(list(by_id)),
        MlNotice.created_at >= utcnow() - timedelta(days=NOTICE_DAYS))
        .order_by(MlNotice.created_at.desc(), MlNotice.id.desc()).limit(40))
    out, seen = [], set()
    for n in rows:
        # Only the newest notice of a manual counts: an older one is out of date.
        if n.manual_id in seen:
            continue
        seen.add(n.manual_id)
        if n.id in read or n.created_by == user.id:
            continue
        out.append({"id": n.id, "manual_id": n.manual_id, "title": by_id[n.manual_id].title,
                    "kind": n.kind, "message": n.message, "version": n.version,
                    "created_at": _iso(n.created_at), "created_by_name": n.created_by_name})
    return out[:10]


def _approvals(db: Session, brand_id: str) -> list[MlManual]:
    waiting = set(db.scalars(select(MlVersion.manual_id).where(MlVersion.state == "pending")))
    if not waiting:
        return []
    return list(db.scalars(select(MlManual).where(MlManual.brand_id == brand_id,
                                                  MlManual.id.in_(waiting))
                           .order_by(MlManual.updated_at)))


@router.get("/library")
def library(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    role, loc = _ctx(db, user, location_id)
    ms = _visible(db, user, role, loc)
    ids = [m.id for m in ms]
    vers = _versions_of(db, ids)
    shown = [v.id for m in ms if (v := _shown(vers.get(m.id, {}), m))]
    parts = _parts_by_version(db, shown)
    pins = set(db.scalars(select(MlPin.manual_id).where(MlPin.user_id == user.id)))
    opens = dict(db.execute(select(MlOpen.manual_id, MlOpen.opened_at)
                            .where(MlOpen.user_id == user.id)).all())
    rows = [summary(user, role, m, vers.get(m.id, {}), parts, pins, opens) for m in ms]
    recent = sorted((r for r in rows if r["opened_at"] and r["version_id"]),
                    key=lambda r: r["opened_at"], reverse=True)[:RECENT]
    mine_waiting = sum(1 for r in rows if r["can_edit"] and r["waiting"]
                       and (role != "admin" or r["waiting"]["state"] == "declined"))
    return {"location": {"id": loc.id, "name": loc.name, "city": loc.city},
            "role": role, "role_name": ROLE_NAMES[role],
            "can": {"add": adds(role), "folders": adds_folders(role), "approve": role == "admin",
                    "log": sees_log(role), "manage": adds(role)},
            "folders": _folders_out(db, user, role, loc), "manuals": rows,
            "recent": [r["id"] for r in recent], "notices": _notices(db, user, ms),
            "approvals": len(_approvals(db, loc.brand_id)) if role == "admin" else 0,
            "mine_waiting": mine_waiting,
            "choose_locations": [{"id": l.id, "name": l.name, "city": l.city}
                                 for l in _choosable(db, user, role, loc)] if adds(role) else [],
            "roles": ROLES, "languages": LANGUAGES, "kinds": KINDS,
            "max_file_mb": MAX_FILE_BYTES // 1_000_000, "max_depth": MAX_FOLDER_DEPTH}


@router.get("/search")
def search(location_id: str, q: str = "", user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    """Titles, descriptions, file names and the words inside PDFs and Word files (SOP 6.1).
    Every word must be found somewhere in the manual."""
    role, loc = _ctx(db, user, location_id)
    words = list(dict.fromkeys(w for w in re.findall(r"[\w'’&-]+", q.lower()) if len(w) > 1))[:6]
    if not words:
        return {"q": q, "results": []}
    ms = _visible(db, user, role, loc)
    vers = _versions_of(db, [m.id for m in ms])
    vid_to_m: dict[str, str] = {}
    for m in ms:
        v = _shown(vers.get(m.id, {}), m)
        if v:
            vid_to_m[v.id] = m.id
    vids = list(vid_to_m)
    hits: set[str] | None = None
    in_title: set[str] = set()
    for w in words:
        found = {m.id for m in ms if w in f"{m.title} {m.description}".lower()}
        in_title |= {m.id for m in ms if w in m.title.lower()}
        if vids:
            found |= {vid_to_m[v] for v in db.scalars(select(MlFile.version_id).where(
                MlFile.version_id.in_(vids),
                func.lower(MlFile.text).contains(w, autoescape=True)
                | func.lower(MlFile.label).contains(w, autoescape=True)).distinct())}
        hits = found if hits is None else hits & found
        if not hits:
            break
    by_id = {m.id: m for m in ms}
    order = sorted(hits or [], key=lambda i: (i not in in_title, by_id[i].title.lower()))[:40]
    parts = _parts_by_version(db, [v for v, m in vid_to_m.items() if m in set(order)])
    pins = set(db.scalars(select(MlPin.manual_id).where(MlPin.user_id == user.id)))
    out = []
    for mid in order:
        m = by_id[mid]
        v = _shown(vers.get(mid, {}), m)
        found_in = []
        for w in words:
            rows = db.execute(select(MlFile.id, MlFile.kind, MlFile.label, MlFile.language,
                                     MlFile.text).where(
                MlFile.version_id == v.id,
                func.lower(MlFile.text).contains(w, autoescape=True)).limit(3)).all()
            for fid, kind, label, lang, text in rows:
                snip, page = snippet(text, w, kind)
                found_in.append({"file_id": fid, "label": label, "language": lang,
                                 "page": page, "snippet": snip})
            if found_in:
                break
        out.append({**summary(user, role, m, vers.get(mid, {}), parts, pins, {}),
                    "found_in": found_in})
    return {"q": q, "words": words, "results": out}


# ----------------------------------------------------------------------------- one manual

def _file_out(f: MlFile, with_doc: bool) -> dict:
    out = {"id": f.id, "kind": f.kind, "label": f.label, "language": f.language,
           "filename": f.filename, "content_type": f.content_type, "size": f.size,
           "pages": f.pages, "url": f.url}
    if with_doc and f.kind == "word":
        out["doc"] = f.doc or []
    return out


def _version_out(db: Session, v: MlVersion | None) -> dict | None:
    if not v:
        return None
    return {"id": v.id, "number": v.number, "effective_date": _iso(v.effective_date),
            "state": v.state, "note": v.note, "notice": v.notice,
            "decline_reason": v.decline_reason, "live_at": _iso(v.live_at),
            "created_at": _iso(v.created_at), "created_by_name": v.created_by_name,
            "files": [_file_out(f, True) for f in files_of(db, v.id)]}


@router.get("/m/{manual_id}")
def manual(manual_id: str, location_id: str, quiet: bool = False,
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    role, loc = _ctx(db, user, location_id)
    m = _manual(db, user, role, loc, manual_id)
    vs = versions(db, m.id)
    editor = edits(user, role, m)
    reviewer = editor or role == "admin"
    cur = vs.get("current")
    shown = _shown(vs, m)
    parts = _parts_by_version(db, [shown.id] if shown else [])
    pinned = bool(db.get(MlPin, (user.id, m.id)))
    out = summary(user, role, m, vs, parts, {m.id} if pinned else set(), {})
    out.update({
        "folder_path": folder_path(db, m.folder), "roles": m.roles or [],
        "all_locations": m.all_locations, "location_ids": m.location_ids or [],
        "who": _who(db, m), "created_by_name": m.created_by_name, "created_at": _iso(m.created_at),
        "updated_at": _iso(m.updated_at), "updated_by_name": m.updated_by_name,
        "approved_by_name": m.approved_by_name, "decline_reason": m.decline_reason,
        "live_at": _iso(m.live_at),
        "current": _version_out(db, shown),
        "previous": _version_out(db, vs.get("previous")) if reviewer else None,
        "pending": _version_out(db, vs.get("pending") or vs.get("declined"))
        if reviewer and m.status == "live" else None,
        "can": {"edit": editor, "approve": role == "admin" and "pending" in vs,
                "print": bool(m.print_allowed and m.status == "live" and cur),
                "download": bool(cur and (m.print_allowed or reviewer)),
                "restore": editor and m.status == "live" and "previous" in vs,
                "notice": editor and m.status == "live", "set_print": role == "admin",
                "log": sees_log(role), "link": sees_log(role)},
        "prints": db.scalar(select(func.count(MlPrint.id)).where(
            MlPrint.manual_id == m.id, MlPrint.location_id == loc.id)) if sees_log(role) else None,
    })
    if not quiet:
        try:
            row = db.get(MlOpen, (user.id, m.id))
            if row:
                row.opened_at = utcnow()
            else:
                db.add(MlOpen(user_id=user.id, manual_id=m.id))
            db.commit()
        except IntegrityError:
            db.rollback()
    return out


@router.get("/files/{file_id}")
def file_content(file_id: str, location_id: str, download: bool = False,
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    role, loc = _ctx(db, user, location_id)
    f = db.get(MlFile, file_id)
    v = db.get(MlVersion, f.version_id) if f and f.version_id else None
    m = db.get(MlManual, v.manual_id) if v else None
    if not f or not f.blob_id or not m or not sees(user, role, m, loc.id, loc.brand_id):
        raise HTTPException(404, "File not found")
    reviewer = edits(user, role, m) or role == "admin"
    if v.state != "current" and not reviewer:
        raise HTTPException(404, "File not found")
    if (download or f.kind == "word") and not (m.print_allowed or reviewer):
        raise HTTPException(403, "This manual is Read only: it can be read in the app, but not "
                                 "downloaded or printed.")
    blob = db.get(MlBlob, f.blob_id)
    ext = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png",
           "image/webp": "webp", "image/gif": "gif", "video/mp4": "mp4",
           "video/quicktime": "mov", "video/webm": "webm"}.get(f.content_type, "docx")
    safe = "".join(ch for ch in (f.label or m.title) if ch.isalnum() or ch in " -_")[:60].strip()
    how = "attachment" if download else "inline"
    return Response(blob.content, media_type=f.content_type,
                    headers={"Content-Disposition": f'{how}; filename="{safe or "manual"}.{ext}"',
                             "Cache-Control": "private, no-store"})


@router.post("/uploads")
async def upload(request: Request, location_id: str, filename: str = "",
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    """One file at a time, sent as it is. It is saved with a manual by add or new version."""
    role, loc = _ctx(db, user, location_id)
    _need(adds(role), "Only a manager, an owner or Corporate can add manuals")
    raw = await request.body()
    try:
        info = await run_in_threadpool(read_upload, raw)
    except FileProblem as ex:
        raise HTTPException(413 if len(raw) > MAX_FILE_BYTES else 422, str(ex))
    clear_unsaved_uploads(db)
    blob = MlBlob(size=len(raw), content=raw)
    db.add(blob)
    db.flush()
    name = _txt(filename, 200)
    stem = re.sub(r"[_]+", " ", name.rsplit(".", 1)[0]).strip()[:120]
    f = MlFile(version_id=None, kind=info["kind"], label=stem, filename=name,
               content_type=info["content_type"], size=len(raw), blob_id=blob.id,
               pages=info["pages"], text=info["text"], doc=info["doc"], created_by=user.id)
    db.add(f)
    db.commit()
    return {"id": f.id, "kind": f.kind, "label": f.label, "filename": f.filename,
            "content_type": f.content_type, "size": f.size, "pages": f.pages,
            "has_text": bool(info["text"].strip())}


# ----------------------------------------------------------------------------- add and change

class PartIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    id: str | None = None      # an upload, or a file of this manual to keep
    url: str | None = None     # a link
    label: str = Field("", max_length=120)
    language: str = Field("English", max_length=40)


class ManualIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    folder: str
    title: str = Field("", max_length=200)
    description: str = Field("", max_length=1000)
    number: str = Field("1", max_length=30)
    effective_date: date | None = None
    all_locations: bool = False
    location_ids: list[str] = []
    roles: list[str] = Field(default_factory=lambda: list(ROLES))
    print_allowed: bool | None = None
    parts: list[PartIn] = []
    notice: str = Field("", max_length=400)


def _audience(db: Session, user: User, role: str, loc: Location, all_locations: bool,
              ids: list[str], roles: list[str], before: MlManual | None = None):
    roles = [r for r in ROLES if r in set(roles)]
    if not roles:
        raise HTTPException(422, "Choose at least one role that can see this manual")
    if all_locations:
        _need(role == "admin", "Only Corporate can show a manual at every location")
        return True, [], roles
    allowed = {l.id for l in _choosable(db, user, role, loc)}
    if before:  # keep locations someone else chose, even if this person does not work there
        allowed |= set(before.location_ids or [])
    locs = [i for i in dict.fromkeys(ids) if i in allowed]
    if not locs:
        raise HTTPException(422, "Choose at least one location")
    return False, locs, roles


def _check_folder(db: Session, loc: Location, key: str, all_l: bool, locs: list[str]) -> None:
    if not key or not folder_at(db, key, loc.brand_id, loc.id):
        raise HTTPException(422, "Choose a folder")
    problem = folder_fits(db, key, all_l, locs)
    if problem:
        raise HTTPException(422, problem)


def _parts(db: Session, user: User, parts: list[PartIn], keep_from: set[str]) -> list[tuple]:
    if not parts:
        raise HTTPException(422, "Add at least one file or link")
    if len(parts) > MAX_PARTS:
        raise HTTPException(422, f"A manual can have up to {MAX_PARTS} files and links")
    out, seen = [], set()
    for p in parts:
        lang = _txt(p.language, 40) or "English"
        label = _txt(p.label, 120)
        if p.url:
            url = p.url.strip()
            if len(url) > 500 or not re.match(r"^https?://[^\s<>\"']+$", url, re.I):
                raise HTTPException(422, "A link must start with https:// (copy it from the "
                                         "browser's address bar)")
            out.append(("link", url, label or re.sub(r"^https?://(www\.)?", "", url)[:120], lang))
            continue
        f = db.get(MlFile, p.id) if p.id else None
        if not f or f.id in seen:
            raise HTTPException(422, "A file was not found. Upload it again.")
        seen.add(f.id)
        if f.version_id is None and f.created_by == user.id:
            out.append(("new", f, label or f.label, lang))
        elif f.id in keep_from:
            out.append(("keep", f, label or f.label, lang))
        else:
            raise HTTPException(422, "A file was not found. Upload it again.")
    return out


def _attach(db: Session, v: MlVersion, parts: list[tuple], user: User) -> None:
    for i, (how, what, label, lang) in enumerate(parts):
        if how == "link":
            db.add(MlFile(version_id=v.id, kind="link", url=what, label=label, language=lang,
                          position=i, created_by=user.id))
        elif how == "new":
            what.version_id, what.label, what.language, what.position = v.id, label, lang, i
        else:  # a file kept from the version before: the same bytes, no copy
            db.add(MlFile(version_id=v.id, kind=what.kind, label=label, language=lang,
                          position=i, filename=what.filename, content_type=what.content_type,
                          size=what.size, url=what.url, blob_id=what.blob_id, pages=what.pages,
                          text=what.text, doc=what.doc, created_by=user.id))
    db.flush()


def _notice(db: Session, m: MlManual, v: MlVersion, kind: str, message: str, by_id: str | None,
            by_name: str) -> None:
    if message.strip():
        db.add(MlNotice(manual_id=m.id, kind=kind, message=message.strip()[:400],
                        version=v.number, created_by=by_id, created_by_name=by_name))


def _place(db: Session, m: MlManual) -> str:
    return "every location" if m.all_locations else ", ".join(_who(db, m)["location_names"])


@router.post("")
def add_manual(body: ManualIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    role, loc = _ctx(db, user, body.location_id)
    _need(adds(role), "Only a manager, an owner or Corporate can add manuals")
    if not body.title:
        raise HTTPException(422, "Enter the manual's title")
    if not body.number:
        raise HTTPException(422, "Enter the version number, for example 1")
    all_l, locs, roles = _audience(db, user, role, loc, body.all_locations, body.location_ids,
                                   body.roles)
    _check_folder(db, loc, body.folder, all_l, locs)
    parts = _parts(db, user, body.parts, set())
    corporate = role == "admin"
    m = MlManual(brand_id=loc.brand_id, folder=body.folder, title=body.title,
                 description=body.description, all_locations=all_l, location_ids=locs,
                 roles=roles, print_allowed=bool(body.print_allowed) if corporate else False,
                 corporate=corporate, status="pending", created_by=user.id,
                 created_by_name=user.name, updated_by_name=user.name)
    db.add(m)
    db.flush()
    v = MlVersion(manual_id=m.id, number=body.number, state="pending",
                  effective_date=body.effective_date or date.today(), notice=body.notice,
                  created_by=user.id, created_by_name=user.name)
    db.add(v)
    db.flush()
    _attach(db, v, parts, user)
    if corporate:
        make_current(db, m, v)
        m.approved_by_name = user.name
        _notice(db, m, v, "new", body.notice, user.id, user.name)
        audit(db, user, "add", "manual", m.id, f"Added the manual {m.title} (version {v.number}) "
                                               f"for {_place(db, m)}", location_id=loc.id)
    else:
        audit(db, user, "add", "manual", m.id, f"Added the manual {m.title} at {loc.name} and "
                                               "sent it to Corporate for approval",
              location_id=loc.id)
    db.commit()
    return {"id": m.id, "status": m.status}


class DetailsIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    folder: str
    title: str = Field("", max_length=200)
    description: str = Field("", max_length=1000)
    all_locations: bool = False
    location_ids: list[str] = []
    roles: list[str] = []
    print_allowed: bool | None = None
    files: list[PartIn] = []   # labels and languages of the files staff see now


@router.put("/m/{manual_id}")
def change_details(manual_id: str, body: DetailsIn, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    """The title, description, folder, who sees it, file names and languages. The files
    themselves change with a new version."""
    role, loc = _ctx(db, user, body.location_id)
    m = _editable(db, user, role, loc, manual_id)
    if not body.title:
        raise HTTPException(422, "Enter the manual's title")
    all_l, locs, roles = _audience(db, user, role, loc, body.all_locations, body.location_ids,
                                   body.roles, m)
    _check_folder(db, loc, body.folder, all_l, locs)
    old = {"title": m.title, "folder": m.folder, "all_locations": m.all_locations,
           "location_ids": m.location_ids, "roles": m.roles, "print_allowed": m.print_allowed}
    m.title, m.description, m.folder = body.title, body.description, body.folder
    m.all_locations, m.location_ids, m.roles = all_l, locs, roles
    if role == "admin" and body.print_allowed is not None:
        m.print_allowed = body.print_allowed
    vs = versions(db, m.id)
    shown = _shown(vs, m)
    mine = {f.id: f for f in files_of(db, shown.id)} if shown else {}
    for p in body.files:
        f = mine.get(p.id or "")
        if f:
            f.label = _txt(p.label, 120) or f.label
            f.language = _txt(p.language, 40) or f.language
    m.updated_at, m.updated_by_name = utcnow(), user.name
    new = {"title": m.title, "folder": m.folder, "all_locations": m.all_locations,
           "location_ids": m.location_ids, "roles": m.roles, "print_allowed": m.print_allowed}
    audit(db, user, "update", "manual", m.id, f"Changed the details of the manual {m.title}",
          old=old, new=new, location_id=loc.id)
    db.commit()
    return {"id": m.id}


class VersionIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    number: str = Field("", max_length=30)
    effective_date: date | None = None
    note: str = Field("", max_length=400)
    parts: list[PartIn] = []
    notice: str = Field("", max_length=400)


@router.post("/m/{manual_id}/versions")
def new_version(manual_id: str, body: VersionIn, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    """A new version over the old one (SOP 8). From Corporate it is live at once; from a
    location it waits for Corporate, and staff keep the version they have until then."""
    role, loc = _ctx(db, user, body.location_id)
    m = _editable(db, user, role, loc, manual_id)
    vs = versions(db, m.id)
    cur = vs.get("current")
    if not body.number:
        raise HTTPException(422, "Enter the new version number")
    if cur and body.number == cur.number:
        raise HTTPException(422, f"Version {cur.number} is the one staff see now. Enter the new "
                                 "version number.")
    keep = {f.id for state in ("current", "pending", "declined") if vs.get(state)
            for f in files_of(db, vs[state].id)}
    parts = _parts(db, user, body.parts, keep)
    v = MlVersion(manual_id=m.id, number=body.number, state="pending",
                  effective_date=body.effective_date or date.today(), note=body.note,
                  notice=body.notice, created_by=user.id, created_by_name=user.name)
    db.add(v)
    db.flush()
    _attach(db, v, parts, user)
    m.updated_at, m.updated_by_name = utcnow(), user.name
    if role == "admin":
        first = m.status != "live"
        make_current(db, m, v)
        m.approved_by_name = user.name
        _notice(db, m, v, "new" if first else "updated", body.notice, user.id, user.name)
        audit(db, user, "update", "manual", m.id, f"Uploaded version {v.number} of the manual "
                                                  f"{m.title}", location_id=loc.id)
    else:
        for state in ("pending", "declined"):
            if vs.get(state):
                drop_version(db, vs[state])
        if m.status == "declined":
            m.status, m.decline_reason = "pending", ""
        audit(db, user, "update", "manual", m.id, f"Uploaded version {v.number} of the manual "
                                                  f"{m.title} and sent it to Corporate for "
                                                  "approval", location_id=loc.id)
    db.commit()
    return {"id": m.id, "status": m.status, "version": v.state}


class ApproveIn(BaseModel):
    location_id: str
    print_allowed: bool


@router.post("/m/{manual_id}/approve")
def approve(manual_id: str, body: ApproveIn, user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    role, loc = _ctx(db, user, body.location_id)
    _need(role == "admin", "Only Corporate (an admin) approves manuals")
    m = _manual(db, user, role, loc, manual_id)
    v = versions(db, m.id).get("pending")
    if not v:
        raise HTTPException(409, "Nothing is waiting for approval on this manual")
    first = m.status != "live"
    make_current(db, m, v)
    m.print_allowed, m.approved_by_name, m.decline_reason = body.print_allowed, user.name, ""
    _notice(db, m, v, "new" if first else "updated", v.notice, v.created_by, v.created_by_name)
    audit(db, user, "approve", "manual", m.id,
          f"Approved {'the manual' if first else f'version {v.number} of'} {m.title} "
          f"({'Print allowed' if m.print_allowed else 'Read only'})", location_id=loc.id)
    db.commit()
    return {"id": m.id, "status": m.status}


class DeclineIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    reason: str = Field("", max_length=400)


@router.post("/m/{manual_id}/decline")
def decline(manual_id: str, body: DeclineIn, user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    role, loc = _ctx(db, user, body.location_id)
    _need(role == "admin", "Only Corporate (an admin) approves manuals")
    if not body.reason:
        raise HTTPException(422, "Say why, so the location knows what to change")
    m = _manual(db, user, role, loc, manual_id)
    vs = versions(db, m.id)
    v = vs.get("pending")
    if not v:
        raise HTTPException(409, "Nothing is waiting for approval on this manual")
    if vs.get("declined"):
        drop_version(db, vs["declined"])
    v.state, v.decline_reason = "declined", body.reason
    if m.status != "live":
        m.status, m.decline_reason = "declined", body.reason
    audit(db, user, "decline", "manual", m.id, f"Declined version {v.number} of the manual "
                                               f"{m.title}: {body.reason}", location_id=loc.id)
    db.commit()
    return {"id": m.id, "status": m.status}


class LocIn(BaseModel):
    location_id: str


@router.post("/m/{manual_id}/restore")
def restore(manual_id: str, body: LocIn, user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    """Go back to the previous version (it was live before, so no approval is needed)."""
    role, loc = _ctx(db, user, body.location_id)
    m = _editable(db, user, role, loc, manual_id)
    vs = versions(db, m.id)
    prev, cur = vs.get("previous"), vs.get("current")
    if not prev or not cur or m.status != "live":
        raise HTTPException(409, "There is no previous version to go back to")
    cur.state, prev.state, prev.live_at = "previous", "current", utcnow()
    m.version_at, m.updated_at, m.updated_by_name = utcnow(), utcnow(), user.name
    audit(db, user, "restore", "manual", m.id, f"Went back to version {prev.number} of the "
                                               f"manual {m.title} (from {cur.number})",
          location_id=loc.id)
    db.commit()
    return {"id": m.id, "number": prev.number}


@router.delete("/m/{manual_id}/waiting")
def withdraw(manual_id: str, location_id: str, user: User = Depends(current_user),
             db: Session = Depends(get_db)):
    """Take back a version that waits for Corporate, or was declined."""
    role, loc = _ctx(db, user, location_id)
    m = _editable(db, user, role, loc, manual_id)
    if m.status != "live":
        raise HTTPException(409, "This manual is not live yet: remove the manual instead")
    vs = versions(db, m.id)
    v = vs.get("pending") or vs.get("declined")
    if not v:
        raise HTTPException(409, "Nothing is waiting on this manual")
    drop_version(db, v)
    audit(db, user, "update", "manual", m.id, f"Took back version {v.number} of the manual "
                                              f"{m.title}", location_id=loc.id)
    db.commit()
    return {"id": m.id}


@router.delete("/m/{manual_id}")
def remove(manual_id: str, location_id: str, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    role, loc = _ctx(db, user, location_id)
    m = _editable(db, user, role, loc, manual_id)
    for v in list(db.scalars(select(MlVersion).where(MlVersion.manual_id == m.id))):
        drop_version(db, v)
    notice_ids = list(db.scalars(select(MlNotice.id).where(MlNotice.manual_id == m.id)))
    if notice_ids:
        db.execute(delete(MlNoticeRead).where(MlNoticeRead.notice_id.in_(notice_ids)))
        db.execute(delete(MlNotice).where(MlNotice.id.in_(notice_ids)))
    db.execute(delete(MlPin).where(MlPin.manual_id == m.id))
    db.execute(delete(MlOpen).where(MlOpen.manual_id == m.id))
    audit(db, user, "delete", "manual", m.id, f"Removed the manual {m.title} "
                                              f"({_place(db, m)})", location_id=loc.id)
    db.delete(m)
    db.commit()
    return {"removed": True}


class NoticeIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    message: str = Field("", max_length=400)


@router.post("/m/{manual_id}/notice")
def send_notice(manual_id: str, body: NoticeIn, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    """A short notice to the staff the manual applies to (SOP 8.4 and 11)."""
    role, loc = _ctx(db, user, body.location_id)
    m = _editable(db, user, role, loc, manual_id)
    if m.status != "live":
        raise HTTPException(409, "Staff cannot see this manual until Corporate approves it")
    if not body.message:
        raise HTTPException(422, "Write the notice")
    cur = versions(db, m.id).get("current")
    kind = "updated" if m.version_at and m.live_at and m.version_at > m.live_at else "new"
    _notice(db, m, cur, kind, body.message, user.id, user.name)
    audit(db, user, "notice", "manual", m.id, f"Sent a notice about the manual {m.title}",
          location_id=loc.id)
    db.commit()
    return {"sent": True}


@router.post("/notices/{notice_id}/read")
def notice_read(notice_id: int, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    if not db.get(MlNoticeRead, (notice_id, user.id)):
        try:
            db.add(MlNoticeRead(notice_id=notice_id, user_id=user.id))
            db.commit()
        except IntegrityError:
            db.rollback()
    return {"read": True}


class PinIn(BaseModel):
    location_id: str
    pinned: bool


@router.put("/m/{manual_id}/pin")
def pin(manual_id: str, body: PinIn, user: User = Depends(current_user),
        db: Session = Depends(get_db)):
    role, loc = _ctx(db, user, body.location_id)
    m = _manual(db, user, role, loc, manual_id)
    row = db.get(MlPin, (user.id, m.id))
    if body.pinned and not row:
        try:
            db.add(MlPin(user_id=user.id, manual_id=m.id))
            db.commit()
        except IntegrityError:
            db.rollback()
    elif not body.pinned and row:
        db.delete(row)
        db.commit()
    return {"pinned": body.pinned}


# ----------------------------------------------------------------------------- printing

class PrintIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    what: str = Field("Whole manual", max_length=160)


@router.post("/m/{manual_id}/prints")
def log_print(manual_id: str, body: PrintIn, user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    """Called just before printing: only a Print allowed manual can be printed, and every print
    is logged with the name, date and time (SOP 7.7). The printed pages show no name."""
    role, loc = _ctx(db, user, body.location_id)
    m = _manual(db, user, role, loc, manual_id)
    cur = versions(db, m.id).get("current")
    if m.status != "live" or not cur:
        raise HTTPException(409, "This manual is not live yet")
    if not m.print_allowed:
        raise HTTPException(403, "This manual is Read only. Ask Corporate if it should be "
                                 "printable.")
    p = MlPrint(manual_id=m.id, brand_id=m.brand_id, location_id=loc.id, title=m.title,
                version=cur.number, what=body.what or "Whole manual", user_id=user.id,
                user_name=user.name)
    db.add(p)
    db.commit()
    return {"id": p.id, "title": m.title, "version": cur.number}


def _prints(db: Session, loc: Location, manual_id: str = ""):
    q = select(MlPrint).where(MlPrint.location_id == loc.id)
    if manual_id:
        q = q.where(MlPrint.manual_id == manual_id)
    return db.scalars(q.order_by(MlPrint.printed_at.desc()).limit(1000))


@router.get("/prints")
def prints(location_id: str, manual_id: str = "", user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    role, loc = _ctx(db, user, location_id)
    _need(sees_log(role), "The print log is for managers, owners and Corporate")
    return [{"id": p.id, "manual_id": p.manual_id, "title": p.title, "version": p.version,
             "what": p.what, "user_name": p.user_name, "printed_at": _iso(p.printed_at)}
            for p in _prints(db, loc, manual_id)]


def _csv_cell(v) -> str:
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


@router.get("/export/prints.csv")
def export_prints(location_id: str, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    role, loc = _ctx(db, user, location_id)
    _need(sees_log(role), "The print log is for managers, owners and Corporate")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Location", "Printed (UTC)", "Printed by", "Manual", "Version", "What"])
    for p in _prints(db, loc):
        w.writerow([_csv_cell(x) for x in (loc.name, f"{p.printed_at:%Y-%m-%d %H:%M}",
                                           p.user_name, p.title, p.version, p.what)])
    slug = "".join(c if c.isalnum() else "-" for c in loc.name.lower()).strip("-")
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="print-log-{slug}.csv"',
                             "Cache-Control": "no-store"})


@router.get("/m/{manual_id}/qr.svg")
def qr(manual_id: str, location_id: str, origin: str, user: User = Depends(current_user),
       db: Session = Depends(get_db)):
    """The QR code for a printed poster: it opens the latest version of the manual in the app."""
    role, loc = _ctx(db, user, location_id)
    m = _manual(db, user, role, loc, manual_id)
    if not re.match(r"^https?://[A-Za-z0-9.-]+(:\d{1,5})?$", origin):
        raise HTTPException(422, "Unknown address")
    svg = segno.make(f"{origin}/#manuals/{loc.id}/m/{m.id}", error="m").svg_inline(
        scale=6, border=2, dark="#000000", light="#ffffff")
    return Response(svg, media_type="image/svg+xml", headers={"Cache-Control": "private, no-store"})


# ----------------------------------------------------------------------------- folders

class FolderIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    location_id: str
    parent: str = ""
    name: str = Field("", max_length=80)


def _name_taken(db: Session, loc: Location, parent: str, name: str, skip: str = "") -> bool:
    low = name.lower()
    if not parent and any(f["name"].lower() == low for f in FOLDERS):
        return True
    return any(f.parent == parent and f.name.lower() == low and f.id != skip
               for f in custom_folders(db, loc.brand_id, loc.id))


@router.post("/folders")
def add_folder(body: FolderIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    role, loc = _ctx(db, user, body.location_id)
    _need(adds_folders(role), "Only the owner or Corporate can add folders")
    if not body.name:
        raise HTTPException(422, "Enter the folder's name")
    parent = folder_at(db, body.parent, loc.brand_id, loc.id) if body.parent else None
    if body.parent and not parent:
        raise HTTPException(422, "Folder not found")
    if body.parent and folder_depth(db, body.parent) >= MAX_FOLDER_DEPTH:
        raise HTTPException(422, f"Folders can go {MAX_FOLDER_DEPTH} levels deep. Add this one "
                                 "higher up.")
    if _name_taken(db, loc, body.parent, body.name):
        raise HTTPException(409, f"There is already a folder called {body.name} here")
    scope = parent["location_ids"] if parent else None
    if role != "admin":
        mine = [i for i in location_ids(db, user) if i in {l.id for l in
                                                           _brand_locations(db, loc.brand_id)}]
        scope = [i for i in mine if scope is None or i in scope]
    f = MlFolder(brand_id=loc.brand_id, parent=body.parent, name=body.name, location_ids=scope,
                 created_by=user.id, created_by_name=user.name)
    db.add(f)
    db.flush()
    audit(db, user, "add", "manual_folder", f.id,
          f"Added the folder {f.name}" + (f" in {parent['name']}" if parent else "") +
          (" for every location" if scope is None else ""), location_id=loc.id)
    db.commit()
    return {"key": f.id, "name": f.name}


def _changeable_folder(db: Session, user: User, role: str, loc: Location, folder_id: str):
    f = db.get(MlFolder, folder_id)
    if not f or not folder_at(db, folder_id, loc.brand_id, loc.id):
        raise HTTPException(404, "Folder not found")
    _need(_folder_changeable(db, user, role, f),
          "Only Corporate can change this folder" if f.location_ids is None
          else "Only the owner of every location this folder is for (or Corporate) can change it")
    return f


@router.put("/folders/{folder_id}")
def rename_folder(folder_id: str, body: FolderIn, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    role, loc = _ctx(db, user, body.location_id)
    f = _changeable_folder(db, user, role, loc, folder_id)
    if not body.name:
        raise HTTPException(422, "Enter the folder's name")
    if _name_taken(db, loc, f.parent, body.name, f.id):
        raise HTTPException(409, f"There is already a folder called {body.name} here")
    old = f.name
    f.name = body.name
    audit(db, user, "update", "manual_folder", f.id, f"Renamed the folder {old} to {f.name}",
          location_id=loc.id)
    db.commit()
    return {"key": f.id, "name": f.name}


@router.delete("/folders/{folder_id}")
def remove_folder(folder_id: str, location_id: str, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    role, loc = _ctx(db, user, location_id)
    f = _changeable_folder(db, user, role, loc, folder_id)
    if db.scalar(select(func.count(MlFolder.id)).where(MlFolder.parent == f.id)):
        raise HTTPException(409, "Remove or move the folders inside it first")
    if db.scalar(select(func.count(MlManual.id)).where(MlManual.folder == f.id)):
        raise HTTPException(409, "Move or remove the manuals in this folder first")
    audit(db, user, "delete", "manual_folder", f.id, f"Removed the folder {f.name}",
          location_id=loc.id)
    db.delete(f)
    db.commit()
    return {"removed": True}


# ----------------------------------------------------------------------------- managing

@router.get("/manage")
def manage(location_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Corporate: what waits for approval and every manual of the brand. A manager or owner:
    the manuals they look after."""
    role, loc = _ctx(db, user, location_id)
    _need(adds(role), "This page is for managers, owners and Corporate")
    mine = set(location_ids(db, user))
    open_locs = [l.id for l in _brand_locations(db, loc.brand_id) if l.id in mine]
    rows = []
    for m in db.scalars(select(MlManual).where(MlManual.brand_id == loc.brand_id)
                        .order_by(MlManual.title)):
        if not edits(user, role, m):
            continue
        at = loc.id if applies_at(m, loc.id, loc.brand_id) else next(
            (i for i in open_locs if applies_at(m, i, loc.brand_id)), None)
        if role != "admin" and not at:
            continue
        rows.append((m, at))
    vers = _versions_of(db, [m.id for m, _ in rows])
    paths: dict[str, str] = {}

    def path(key: str) -> str:
        if key not in paths:
            paths[key] = " › ".join(p["name"] for p in folder_path(db, key)) or "—"
        return paths[key]

    out = []
    for m, at in rows:
        vs = vers.get(m.id, {})
        v = _shown(vs, m)
        out.append({"id": m.id, "title": m.title, "folder": path(m.folder), "status": m.status,
                    "corporate": m.corporate, "print_allowed": m.print_allowed,
                    "number": v.number if v else "", "waiting": _waiting(m, vs),
                    "who": _who(db, m), "at": at, "updated_at": _iso(m.updated_at),
                    "updated_by_name": m.updated_by_name, "created_by_name": m.created_by_name,
                    "has_previous": "previous" in vs})
    waiting = [r for r in out if r["waiting"] and r["waiting"]["state"] == "pending"]
    return {"role": role, "approvals": waiting if role == "admin" else [],
            "manuals": out, "folder_keys": sorted(FOLDER_KEYS)}


# ----------------------------------------------------------------------------- for other modules

def manual_link(db: Session, user: User, location_id: str, manual_id: str) -> dict | None:
    """A manual this person may open at a location, with its link, for the Checklist and
    Training modules (SOP 10 and 13.5) once they are built. Each manual is stored once."""
    role = role_at(db, user, location_id)
    loc = db.get(Location, location_id) if role else None
    m = db.get(MlManual, manual_id) if loc else None
    if not m or not sees(user, role, m, loc.id, loc.brand_id) or m.status != "live":
        return None
    return {"id": m.id, "title": m.title, "link": f"#manuals/{loc.id}/m/{m.id}"}

