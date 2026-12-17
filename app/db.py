from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import NullPool

from .config import DATABASE_URL, ON_VERCEL

_is_sqlite = DATABASE_URL.startswith("sqlite")
_engine_args: dict = {"connect_args": {"check_same_thread": False}} if _is_sqlite \
    else {"pool_pre_ping": True}
if ON_VERCEL and not _is_sqlite:
    # Serverless: a connection per request instead of a pool that may go stale.
    _engine_args["poolclass"] = NullPool
engine = create_engine(DATABASE_URL, **_engine_args)

if _is_sqlite:
    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(conn, _record):
        cur = conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA journal_mode=WAL")
        cur.close()

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class SetupError(RuntimeError):
    """A setting is missing; the message says what to do."""


def init_db():
    if ON_VERCEL and _is_sqlite:
        raise SetupError("No database connected. In Vercel: Project > Storage > add a Postgres "
                           "database (Neon) and connect it to this project, then redeploy.")
    from . import models  # noqa: F401  (registers tables)
    Base.metadata.create_all(engine)
    _add_missing_columns()


def _add_missing_columns():
    """Tables made by an older version get new (empty) columns. Only adds; never drops."""
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name not in have and col.nullable:
                    kind = col.type.compile(dialect=engine.dialect)
                    conn.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {col.name} {kind}"))
        # Accounts made before roles existed were all admins.
        conn.execute(text("UPDATE admins SET role = 'admin' WHERE role IS NULL"))
