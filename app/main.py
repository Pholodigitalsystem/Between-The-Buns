"""OneNetSolution: brands, their locations and people, and Phase 1 Task Management.

Run locally:  uvicorn app.main:app --reload
"""
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, ProgrammingError

from .audit import audit
from .config import (ADMIN_EMAIL, ADMIN_NAME, ADMIN_PASSWORD, ADMIN_RESET_PASSWORD, BASE_DIR,
                     PLATFORM_NAME)
from .db import SessionLocal, SetupError, init_db
from .errors import friendly
from .models import User as Admin
from . import branding as branding_rules
from . import checklist as checklist_rules
from . import cleaning as cleaning_rules
from . import temperature as temperature_rules
from . import prep_count as prep_rules
from . import order_sheet as order_rules
from . import inventory as inventory_rules
from . import inspection as inspection_rules
from . import marketing as marketing_rules
from . import shiftlog as shiftlog_rules
from .routers import temperature as temperature_router
from .routers import prep_count as prep_router
from .routers import order_sheet as order_router
from .routers import inventory as inventory_router
from .routers import duties as duties_router
from .routers import corporate as corporate_router
from .routers import enquiries
from .routers import (auth, branding, brands, cash_out, checklist, cleaning, compliance, emergency, industries,
                      inspection,
                      locations, manuals, marketing, people, shift_log, storage, task_management,
                      vault)
from .vault import VaultKeyError
from .upgrade import backfill_brand_plans, upgrade_data
from .routers.industries import ensure_industries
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
        a = Admin(email=ADMIN_EMAIL, name=ADMIN_NAME, role="admin",
                  password_hash=hash_password(ADMIN_PASSWORD))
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


# Start-up state. A missing setting must not crash the whole site: the sign-in page and
# /api/health then say what is missing, and start-up is tried again on the next request.
_startup = {"ready": False, "problem": "", "setup_problem": "", "tried": 0.0}


def _describe(e: Exception) -> str:
    if isinstance(e, SetupError):
        return str(e)
    # Only the kind of error is shown on the page; the details (which may name the database
    # server) go to the logs, in Vercel > Logs.
    return (f"The database did not answer ({type(e).__name__}). In Vercel, check that the Neon "
            "database is connected to this project (Storage tab), then redeploy. "
            "The details are in Vercel > Logs.")


def ensure_ready() -> bool:
    """Create the tables and the first admin once. Returns False while the database is missing."""
    if _startup["ready"]:
        return True
    now = time.monotonic()
    if _startup["tried"] and now - _startup["tried"] < 5:  # don't retry on every request
        return False
    _startup["tried"] = now
    try:
        for attempt in range(3):
            try:
                init_db()
                break
            except (IntegrityError, ProgrammingError):
                # Several server copies start at once after an update and add the new tables
                # at the same moment: one of them finds a table already made. Try again.
                if attempt == 2:
                    raise
                time.sleep(1 + attempt)
        with SessionLocal() as db:
            upgrade_data(db)
            backfill_brand_plans(db)
        for attempt in range(3):
            try:
                with SessionLocal() as db:
                    ensure_industries(db)
                break
            except IntegrityError:  # another server copy added them at the same moment
                if attempt == 2:
                    raise
        try:
            create_first_admin()
            _startup["setup_problem"] = ""
        except ValueError as e:  # e.g. ADMIN_PASSWORD shorter than 10 characters
            _startup["setup_problem"] = f"ADMIN_PASSWORD: {e}. Change it in Vercel, then redeploy."
    except Exception as e:  # noqa: BLE001
        log.exception("Start-up failed")
        _startup["problem"] = _describe(e)
        return False
    _startup.update(ready=True, problem="")
    return True


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _startup.update(ready=False, tried=0.0)
    await run_in_threadpool(ensure_ready)
    yield


app = FastAPI(title=PLATFORM_NAME, version="2.0.0", lifespan=lifespan)
app.add_api_route("/api/tick", checklist.tick, methods=["GET", "POST"], include_in_schema=False)
for r in (auth.router, industries.router, brands.router, brands.look_router, locations.router, people.router, task_management.router,
          cash_out.router, storage.router, vault.router, compliance.router, emergency.router,
          manuals.router, checklist.router, shift_log.router, branding.router, marketing.router,
          inspection.router, cleaning.router, temperature_router.router,
          prep_router.router, order_router.router, inventory_router.router, duties_router.router,
          enquiries.router, corporate_router.router):
    app.include_router(r)


@app.exception_handler(VaultKeyError)
async def vault_key_error(_req: Request, exc: VaultKeyError):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(ValueError)
async def value_error(_req: Request, exc: ValueError):
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(RequestValidationError)
async def validation_error(_req: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": friendly(exc.errors())})


@app.exception_handler(ValidationError)
async def model_validation_error(_req: Request, exc: ValidationError):
    return JSONResponse(status_code=422, content={"detail": friendly(exc.errors())})


@app.middleware("http")
async def need_database(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and path != "/api/health" and \
            not await run_in_threadpool(ensure_ready):
        return JSONResponse(status_code=503, content={"detail": _startup["problem"]})
    if path.startswith("/api/") and path not in ("/api/health", "/api/checklists/tick", "/api/tick"):
        # Checklist reminders, overdue alerts and Missed; Shift Log alerts (at most once a minute).
        await run_in_threadpool(checklist_rules.maybe_sweep)
        await run_in_threadpool(shiftlog_rules.maybe_sweep)
        await run_in_threadpool(branding_rules.maybe_sweep)
        await run_in_threadpool(marketing_rules.maybe_sweep)
        await run_in_threadpool(inspection_rules.maybe_sweep)
        await run_in_threadpool(cleaning_rules.maybe_sweep)
        await run_in_threadpool(temperature_rules.maybe_sweep)
        await run_in_threadpool(prep_rules.maybe_sweep)
        await run_in_threadpool(order_rules.maybe_sweep)
        await run_in_threadpool(inventory_rules.maybe_sweep)
    response = await call_next(request)
    if path.endswith((".js", ".css", ".html")) or path == "/":
        response.headers["Cache-Control"] = "no-cache"  # phones pick up new screens after an update
    return response


@app.get("/api/health")
def health(response: Response):
    if not ensure_ready():
        response.status_code = 503
        return {"ok": False, "platform": PLATFORM_NAME, "admin_ready": False,
                "problem": _startup["problem"]}
    with SessionLocal() as db:
        has_admin = bool(db.scalar(select(func.count()).select_from(Admin)
                                   .where(Admin.role == "admin", Admin.active.is_(True))))
    return {"ok": True, "platform": PLATFORM_NAME, "admin_ready": has_admin,
            "setup_problem": _startup["setup_problem"]}


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
