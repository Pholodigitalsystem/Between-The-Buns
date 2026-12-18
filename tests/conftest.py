import os
import sys
import tempfile
from pathlib import Path

import pytest

_tmp = tempfile.mkdtemp()
# Set TEST_DATABASE_URL to run the tests on PostgreSQL (the database is wiped).
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL", f"sqlite:///{_tmp}/test.db")
os.environ.pop("POSTGRES_URL", None)
os.environ.pop("VERCEL", None)
os.environ.pop("VAULT_KEY", None)
os.environ["VAULT_KEY_FILE"] = f"{_tmp}/vault_key"  # Login Vault test key
os.environ["CK_AUTO_SWEEP"] = "0"  # Checklist tests run the reminders with their own clock
os.environ["SL_AUTO_SWEEP"] = "0"  # and so do the Shift Log tests
os.environ["BO_AUTO_SWEEP"] = "0"  # and the Branding Orders tests
os.environ["MK_AUTO_SWEEP"] = "0"  # and the Marketing tests
os.environ["IN_AUTO_SWEEP"] = "0"  # and the Inspection tests
os.environ["CL_AUTO_SWEEP"] = "0"  # and the Cleaning Schedule tests
os.environ["TL_AUTO_SWEEP"] = "0"  # and the Temperature Log tests
os.environ["PC_AUTO_SWEEP"] = "0"  # and the Prep Count Sheet tests
os.environ["OS_AUTO_SWEEP"] = "0"  # and the Digital Order Sheet tests
os.environ["IV_AUTO_SWEEP"] = "0"  # and the Inventory Management tests
os.environ.pop("ANTHROPIC_API_KEY", None)  # AI help is tested with a stand-in
os.environ["ADMIN_EMAIL"] = "Owner@Example.com"
os.environ["ADMIN_PASSWORD"] = "first-password-123"
os.environ["ADMIN_NAME"] = "Owner"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402

OWNER = ("owner@example.com", "first-password-123")


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    with TestClient(app) as c:  # starting the app makes the tables and the first admin
        yield c


def login(client, email=OWNER[0], password=OWNER[1]):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


@pytest.fixture()
def auth(client):
    return login(client)
