"""Settings, read from environment variables (Vercel: Project > Settings > Environment Variables)."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
# The platform's name, shown to admins and on the sign-in page. Each brand's own name and logo
# are shown to that brand's people after they sign in.
# Old names (from before the platform was called OneNetSolution) count as not set.
PLATFORM_NAME = os.getenv("PLATFORM_NAME", "").strip()
if not PLATFORM_NAME or PLATFORM_NAME.lower() in ("digital system", "restaurant digital system"):
    PLATFORM_NAME = "OneNetSolution"
# The database plan's size, to warn admins before it is full (Neon's free plan: 1 GB a project).
STORAGE_LIMIT_MB = int(os.getenv("STORAGE_LIMIT_MB", "1024"))
# Locations made before brands existed are put in this brand when the app is upgraded.
FIRST_BRAND = "Between the Buns"

# Vercel sets VERCEL=1 during builds and at run time.
ON_VERCEL = os.getenv("VERCEL") == "1"


def _database_url() -> str:
    # POSTGRES_URL is the name the Vercel/Neon integration may use.
    url = (os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL")
           or f"sqlite:///{BASE_DIR / 'data.db'}")
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


DATABASE_URL = _database_url()
SESSION_HOURS = int(os.getenv("SESSION_HOURS", "12"))
# Sign out after this many minutes with no activity (shared tablets; Login Vault SOP 8.4).
IDLE_MINUTES = int(os.getenv("IDLE_MINUTES", "30"))

# The first admin account. Used only while there is no admin at all; after that, add
# admins in the portal. Changing these later does not change existing accounts.
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "").strip().lower()
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
ADMIN_NAME = os.getenv("ADMIN_NAME", "Admin").strip() or "Admin"
# Forgot the password? Set ADMIN_RESET_PASSWORD=1 (with ADMIN_EMAIL and a new ADMIN_PASSWORD),
# redeploy, sign in, then delete ADMIN_RESET_PASSWORD and redeploy again.
ADMIN_RESET_PASSWORD = os.getenv("ADMIN_RESET_PASSWORD") == "1"

# Sign-in protection: this many wrong passwords locks the account for LOCK_MINUTES.
MAX_FAILED_LOGINS = 5
LOCK_MINUTES = 15

# Cash Out: over or short by more than this many dollars is red and needs a comment.
CASH_VARIANCE_ALERT = float(os.getenv("CASH_VARIANCE_ALERT", "2.00"))
