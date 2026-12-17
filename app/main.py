"""Between the Buns: admin portal. Modules (checklists, temperature log, ...) are added later.

Run locally:  uvicorn app.main:app --reload
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from .audit import audit
from .config import (ADMIN_EMAIL, ADMIN_NAME, ADMIN_PASSWORD, ADMIN_RESET_PASSWORD, BASE_DIR,
                     BRAND)
from .db import SessionLocal, init_db
from .models import Admin
from .routers import admins, auth, locations
from .security import hash_password, verify_password

STATIC = BASE_DIR / "static"
log = logging.getLogger("app")


def create_first_admin() -> str:
    """Make the first admin from ADMIN_EMAIL and ADMIN_PASSWORD, only when there is no admin."""
    with SessionLocal() as db:
        if db.scalar(select(func.count()).select_from(Admin)):
            if ADMIN_RESET_PASSWORD and ADMIN_EMAIL and ADMIN_PASSWORD:
                return reset_admin_password(db)
            return "exists"
        if not ADMIN_EMAIL or not ADMIN_PASSWORD:
            log.warning("No admin yet: set ADMIN_EMAIL and ADMIN_PASSWORD, then restart/redeploy")
            return "missing_settings"
        a = Admin(email=ADMIN_EMAIL, name=ADMIN_NAME, password_hash=hash_password(ADMIN_PASSWORD))
        db.add(a)
        db.flush()
        audit(db, None, "create", "admin", a.id, f"First admin {a.name} created from settings")
        try:
            db.commit()
        except IntegrityError:  # another server instance did it at the same moment
            db.rollback()
            return "exists"
        return "created"


def reset_admin_password(db) -> str:
    """Way back in when the password is forgotten (needs access to the Vercel settings)."""
    a = db.scalar(select(Admin).where(func.lower(Admin.email) == ADMIN_EMAIL))
    if not a:
        log.warning("ADMIN_RESET_PASSWORD is set but no admin has the email in ADMIN_EMAIL")
        return "no_such_admin"
    if a.active and not a.locked_until and verify_password(ADMIN_PASSWORD, a.password_hash):
        return "exists"  # already done (this runs each time the server starts)
    a.password_hash = hash_password(ADMIN_PASSWORD)
    a.active, a.failed_logins, a.locked_until = True, 0, None
    audit(db, None, "update", "admin", a.id, f"Admin {a.name}: password reset from the settings")
    db.commit()
    return "reset"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    create_first_admin()
    yield


app = FastAPI(title=f"{BRAND} admin portal", version="1.0.0", lifespan=lifespan)
for r in (auth.router, locations.router, admins.router):
    app.include_router(r)


@app.exception_handler(ValueError)
async def value_error(_req: Request, exc: ValueError):
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(RequestValidationError)
async def validation_error(_req: Request, exc: RequestValidationError):
    """Plain-language message for the screen, e.g. "Enter a valid email address"."""
    msgs = []
    for e in exc.errors():
        msg = str(e.get("msg", "")).removeprefix("Value error, ")
        if e.get("type") == "missing":
            msg = f"{str(e['loc'][-1]).replace('_', ' ').capitalize()} is required"
        msgs.append(msg)
    return JSONResponse(status_code=422, content={"detail": "; ".join(dict.fromkeys(msgs))})


@app.get("/api/health")
def health():
    with SessionLocal() as db:
        has_admin = bool(db.scalar(select(func.count()).select_from(Admin)))
    return {"ok": True, "brand": BRAND, "admin_ready": has_admin}


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
