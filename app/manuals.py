"""Manuals Library rules (Phase 1 Task Management, module 11), following SOP - Manuals and
Training Library Module: the folders, who sees and changes which manual, the approval of manuals
added at a location, the versions and reading uploaded files for search.

Who can do what at a location where the module is on:
- staff and supervisors: read the manuals that apply to their location and role, search, pin
  favourites and print a manual that is Print allowed;
- managers: also add manuals for their location (Corporate approves them before staff see them)
  and update the manuals they added;
- owners: everything a manager can do, for all their locations; also add folders, and update
  any manual added at their locations;
- admins (Corporate): franchise-wide manuals, approve or decline the ones added at a location,
  choose the locations and roles of any manual and set it Print allowed or Read only.
Accountants have no access. Corporate manuals cannot be changed by a location.
"""
import io
import re
import zipfile
from datetime import timedelta
from xml.etree import ElementTree

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import corporate as corp
from .deps import is_admin, my_location_ids
from .models import (MlBlob, MlFile, MlFolder, MlManual, MlVersion, User, utcnow)
from .phase1 import is_on, role_may_use

MODULE = "manuals"
NEW_DAYS = 30          # the New and Updated tags (SOP 8.3)
NOTICE_DAYS = 30       # notices show this long, unless dismissed
RECENT = 6             # recently opened manuals at the top (SOP 6.4)
MAX_FILE_BYTES = 4_000_000  # Vercel takes requests up to 4.5 MB
MAX_TEXT = 400_000     # words kept for search, per file
MAX_FOLDER_DEPTH = 4   # a folder, its sub-folder and two more levels

# Who a manual can be shown to. Admins (Corporate) see every manual.
ROLES = {"staff": "Staff", "supervisor": "Supervisor", "manager": "Manager", "owner": "Owner"}
ROLE_NAMES = {**ROLES, "admin": "Admin (Corporate)"}

# SOP section 4. Corporate and owners can add more folders and sub-folders.
FOLDERS = [
    {"key": "prep", "name": "Prep", "about": "Prep manual, prep guides"},
    {"key": "plating", "name": "Plating", "about": "Plating manuals, photos of each finished item"},
    {"key": "recipes", "name": "Recipes", "about": "Recipe cheat sheets"},
    {"key": "menu", "name": "Menu information",
     "about": "Gluten free menu, allergy charts, nutritional charts"},
    {"key": "customer", "name": "Customer programs",
     "about": "Loyalty rewards: how customers redeem, how employees redeem"},
    {"key": "gift_cards", "name": "Gift cards", "about": "Gift card activation process"},
    {"key": "employee", "name": "Employee", "about": "Employee handbook, policies, forms"},
    {"key": "other", "name": "Other",
     "about": "Anything else, for example equipment guides and safety guides"},
]
FOLDER_KEYS = {f["key"] for f in FOLDERS}

LANGUAGES = ["English", "French", "Spanish", "Punjabi", "Hindi", "Gujarati", "Tagalog",
             "Chinese", "Vietnamese", "Arabic", "Portuguese", "Korean"]
KINDS = {"pdf": "PDF", "image": "Picture", "word": "Word", "video": "Video", "link": "Link"}
WORD_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


# ----------------------------------------------------------------------------- who

def is_corp(user: User) -> bool:
    """Corporate here: an admin, or a Corporate team member given Full in the Corporate Panel."""
    return is_admin(user) or corp.module_role(user, MODULE) == "admin"


def location_ids(db: Session, user: User) -> list[str]:
    """The person's locations where the module is on."""
    if corp.module_role(user, MODULE) == "admin":
        return [i for i in corp.member_locations(db, user) if is_on(db, i, MODULE)]
    if not role_may_use(user, MODULE) or user.role in ("accountant", "corporate"):
        return []
    return [i for i in my_location_ids(db, user) if is_on(db, i, MODULE)]


def role_at(db: Session, user: User, location_id: str, ids: list[str] | None = None) -> str | None:
    if location_id not in (ids if ids is not None else location_ids(db, user)):
        return None
    if is_corp(user):
        return "admin"
    return user.role if user.role in ROLES else None


def adds(role: str | None) -> bool:
    """Add manuals (managers and up; a location's manuals wait for Corporate)."""
    return role in ("admin", "owner", "manager")


def adds_folders(role: str | None) -> bool:
    return role in ("admin", "owner")


def sees_log(role: str | None) -> bool:
    return role in ("admin", "owner", "manager")


def applies_at(m: MlManual, location_id: str, brand_id: str) -> bool:
    return m.brand_id == brand_id and (m.all_locations or location_id in (m.location_ids or []))


def edits(user: User, role: str | None, m: MlManual) -> bool:
    """Change, update or remove this manual. Corporate manuals: admins only. A location's
    manual: the person who added it, an owner of a location it is for, or an admin."""
    if role == "admin":
        return True
    if m.corporate or role not in ("owner", "manager"):
        return False
    return m.created_by == user.id or role == "owner"


def sees(user: User, role: str | None, m: MlManual, location_id: str, brand_id: str) -> bool:
    """Staff see a live manual for their location and role (SOP 9.1). The people who look
    after a manual also see it while it waits for Corporate."""
    if not role or not applies_at(m, location_id, brand_id):
        return False
    if role == "admin" or edits(user, role, m):
        return True
    return m.status == "live" and role in (m.roles or [])


def tags(m: MlManual) -> list[str]:
    now = utcnow()
    out = []
    if m.status == "live" and m.live_at and now - m.live_at < timedelta(days=NEW_DAYS):
        out.append("new")
    elif (m.status == "live" and m.version_at and m.live_at and m.version_at > m.live_at
          and now - m.version_at < timedelta(days=NEW_DAYS)):
        out.append("updated")
    return out


# ----------------------------------------------------------------------------- folders

def custom_folders(db: Session, brand_id: str, location_id: str | None = None) -> list[MlFolder]:
    rows = db.scalars(select(MlFolder).where(MlFolder.brand_id == brand_id)
                      .order_by(MlFolder.name))
    return [f for f in rows if location_id is None or f.location_ids is None
            or location_id in (f.location_ids or [])]


def folder_at(db: Session, key: str, brand_id: str, location_id: str) -> dict | None:
    """A folder seen at a location: built in, or added for the brand or this location."""
    for f in FOLDERS:
        if f["key"] == key:
            return {**f, "parent": "", "location_ids": None}
    f = db.get(MlFolder, key) if key else None
    if not f or f.brand_id != brand_id or (f.location_ids is not None
                                           and location_id not in f.location_ids):
        return None
    return {"key": f.id, "name": f.name, "parent": f.parent, "location_ids": f.location_ids}


def folder_depth(db: Session, key: str) -> int:
    depth = 1
    while key and key not in FOLDER_KEYS and depth <= MAX_FOLDER_DEPTH + 1:
        f = db.get(MlFolder, key)
        if not f:
            break
        key, depth = f.parent, depth + 1
    return depth


def folder_fits(db: Session, key: str, m_all: bool, m_locs: list[str]) -> str | None:
    """A manual must be in a folder every one of its locations has. Returns a problem."""
    if key in FOLDER_KEYS:
        return None
    f = db.get(MlFolder, key)
    if not f:
        return "Choose a folder"
    if f.location_ids is None:
        return None
    if m_all or not set(m_locs) <= set(f.location_ids):
        return (f"The folder \"{f.name}\" is only used at some locations. Choose another folder, "
                "or only those locations.")
    return None


def folder_path(db: Session, key: str) -> list[dict]:
    out = []
    while key:
        b = next((f for f in FOLDERS if f["key"] == key), None)
        if b:
            out.append({"key": b["key"], "name": b["name"]})
            break
        f = db.get(MlFolder, key)
        if not f or len(out) > MAX_FOLDER_DEPTH + 1:
            break
        out.append({"key": f.id, "name": f.name})
        key = f.parent
    return list(reversed(out))


# ----------------------------------------------------------------------------- versions and files

def versions(db: Session, manual_id: str) -> dict[str, MlVersion]:
    """state -> version (one of each at most)."""
    out: dict[str, MlVersion] = {}
    for v in db.scalars(select(MlVersion).where(MlVersion.manual_id == manual_id)
                        .order_by(MlVersion.created_at)):
        out[v.state] = v
    return out


def files_of(db: Session, version_id: str | None) -> list[MlFile]:
    if not version_id:
        return []
    return list(db.scalars(select(MlFile).where(MlFile.version_id == version_id)
                           .order_by(MlFile.position)))


def drop_files(db: Session, file_ids: list[str]) -> None:
    """Delete files, and their bytes when no other version still uses them."""
    if not file_ids:
        return
    blob_ids = set(db.scalars(select(MlFile.blob_id).where(MlFile.id.in_(file_ids))))
    db.execute(delete(MlFile).where(MlFile.id.in_(file_ids)))
    db.flush()
    blob_ids.discard(None)
    if blob_ids:
        used = set(db.scalars(select(MlFile.blob_id).where(MlFile.blob_id.in_(blob_ids))))
        gone = blob_ids - used
        if gone:
            db.execute(delete(MlBlob).where(MlBlob.id.in_(gone)))


def drop_version(db: Session, v: MlVersion | None) -> None:
    if not v:
        return
    drop_files(db, list(db.scalars(select(MlFile.id).where(MlFile.version_id == v.id))))
    db.delete(v)
    db.flush()


def clear_unsaved_uploads(db: Session) -> None:
    """Uploads never saved with a manual are cleared after a day."""
    old = list(db.scalars(select(MlFile.id).where(MlFile.version_id.is_(None),
                                                  MlFile.created_at < utcnow() - timedelta(days=1))))
    drop_files(db, old)


def make_current(db: Session, m: MlManual, v: MlVersion) -> None:
    """v goes live: the current version becomes the previous one, and the one before that is
    deleted (only the previous version is kept, SOP 8.1). A waiting version is replaced."""
    now = utcnow()
    have = versions(db, m.id)
    for state in ("previous", "pending", "declined"):
        if have.get(state) and have[state].id != v.id:
            drop_version(db, have[state])
    cur = have.get("current")
    if cur and cur.id != v.id:
        cur.state = "previous"
    v.state, v.live_at, v.decline_reason = "current", now, ""
    m.version_at = now
    if not m.live_at:
        m.live_at = now
    m.status = "live"


# ----------------------------------------------------------------------------- reading files

class FileProblem(ValueError):
    pass


def sniff(raw: bytes) -> tuple[str, str]:
    """(kind, content type) from the file's first bytes, not from its name."""
    if raw.startswith(b"%PDF-"):
        return "pdf", "application/pdf"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image", "image/jpeg"
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image", "image/png"
    if raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        return "image", "image/webp"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return "image", "image/gif"
    if raw.startswith(b"PK\x03\x04"):
        try:
            names = zipfile.ZipFile(io.BytesIO(raw)).namelist()
        except zipfile.BadZipFile:
            names = []
        if "word/document.xml" in names:
            return "word", WORD_TYPE
        raise FileProblem("This file is not a Word document. Upload a PDF, a Word file (.docx), "
                          "a picture or a video.")
    if raw.startswith(b"\xd0\xcf\x11\xe0"):
        raise FileProblem("This is an older Word file (.doc). In Word choose File, Save As, "
                          "Word Document (.docx), then upload that file. Or save it as a PDF.")
    if raw[4:8] == b"ftyp":
        brand = raw[8:12]
        if brand in (b"heic", b"heix", b"mif1", b"msf1", b"hevc", b"avif"):
            raise FileProblem("This picture format cannot be shown. Save it as a JPEG and "
                              "upload it again.")
        return "video", "video/quicktime" if brand == b"qt  " else "video/mp4"
    if raw.startswith(b"\x1a\x45\xdf\xa3"):
        return "video", "video/webm"
    raise FileProblem("Upload a PDF, a Word file (.docx), a picture (JPEG, PNG, WebP or GIF) or "
                      "a video (MP4 or MOV), or add a link.")


def pdf_text(raw: bytes) -> tuple[str, int]:
    """The words of every page (pages separated by a form feed) and the number of pages."""
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted and not reader.decrypt(""):
            raise FileProblem("This PDF has a password. Save a copy without the password and "
                              "upload that.")
        count = len(reader.pages)
    except FileProblem:
        raise
    except Exception:
        raise FileProblem("This PDF cannot be opened. It may be damaged: save it again and "
                          "upload the new copy.")
    parts, size = [], 0
    for page in reader.pages:
        try:
            t = page.extract_text() or ""
        except Exception:
            t = ""
        t = re.sub(r"[ \t]+", " ", t.replace("\f", " ")).strip()
        parts.append(t)
        size += len(t)
        if size > MAX_TEXT:
            break
    return "\f".join(parts)[:MAX_TEXT], count


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _para_text(p) -> str:
    out = []
    for el in p.iter():
        if el.tag == W + "t" and el.text:
            out.append(el.text)
        elif el.tag == W + "tab":
            out.append("\t")
        elif el.tag in (W + "br", W + "cr"):
            out.append("\n")
    return "".join(out).strip()


def word_doc(raw: bytes) -> tuple[list[dict], str]:
    """A Word file's headings, paragraphs and table rows, to read on screen and print by
    section. Pictures and layout are not kept."""
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
        info = z.getinfo("word/document.xml")
        if info.file_size > 30_000_000:
            raise FileProblem("This Word file is too large to read. Save it as a PDF and upload "
                              "that.")
        root = ElementTree.fromstring(z.read(info))
    except FileProblem:
        raise
    except Exception:
        raise FileProblem("This Word file cannot be opened. Save it again (or as a PDF) and "
                          "upload the new copy.")
    body = root.find(W + "body")
    blocks: list[dict] = []
    size = 0
    for el in (list(body) if body is not None else []):
        if size > MAX_TEXT or len(blocks) > 8000:
            break
        if el.tag == W + "p":
            t = _para_text(el)
            if not t:
                continue
            style = el.find(f"{W}pPr/{W}pStyle")
            name = (style.get(W + "val") if style is not None else "") or ""
            b: dict = {"t": t}
            m = re.match(r"(?i)heading\s*([1-6])$", name)
            if m:
                b["h"] = min(3, int(m.group(1)))
            elif name.lower() in ("title", "subtitle"):
                b["h"] = 1
            elif el.find(f"{W}pPr/{W}numPr") is not None or name.lower().startswith("list"):
                b["li"] = True
            blocks.append(b)
            size += len(t)
        elif el.tag == W + "tbl":
            for row in el.iter(W + "tr"):
                cells = [" ".join(filter(None, (_para_text(p) for p in c.iter(W + "p"))))
                         for c in row.iter(W + "tc")]
                if any(cells):
                    blocks.append({"t": " | ".join(cells), "row": cells})
                    size += len(blocks[-1]["t"])
    text = "\n".join(b["t"] for b in blocks)[:MAX_TEXT]
    return blocks, text


def read_upload(raw: bytes) -> dict:
    """Checks an upload and reads it. Raises FileProblem with a plain-language reason."""
    if not raw:
        raise FileProblem("The file is empty")
    if len(raw) > MAX_FILE_BYTES:
        raise FileProblem(f"The file is larger than {MAX_FILE_BYTES // 1_000_000} MB. Make the "
                          "PDF smaller or split it into parts (a manual can have several files). "
                          "For a long video, put it on YouTube or Google Drive and add the link.")
    kind, ctype = sniff(raw)
    out = {"kind": kind, "content_type": ctype, "pages": 0, "text": "", "doc": None}
    if kind == "pdf":
        out["text"], out["pages"] = pdf_text(raw)
    elif kind == "word":
        out["doc"], out["text"] = word_doc(raw)
    elif kind == "image":
        out["pages"] = 1
    return out


def snippet(text: str, word: str, kind: str) -> tuple[str, int]:
    """A few words around the first match, and its page (PDFs)."""
    i = text.lower().find(word.lower())
    if i < 0:
        return "", 0
    page = text.count("\f", 0, i) + 1 if kind == "pdf" else 0
    a, b = max(0, i - 70), min(len(text), i + len(word) + 90)
    s = re.sub(r"\s+", " ", text[a:b].replace("\f", " ")).strip()
    return ("…" if a else "") + s + ("…" if b < len(text) else ""), page
