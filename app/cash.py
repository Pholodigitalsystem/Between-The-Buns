"""Cash Out sums. Same rules as the Restaurant System Cash Out SOP; change here when the
Between the Buns Cash Out SOP is in."""
from datetime import date, datetime

from .config import CASH_VARIANCE_ALERT

# Every cash out, purchase, wastage entry, staff meal and bill photo is kept for at least this
# long. The app never erases them: "Remove" only hides an entry, and a manager can put it back.
KEEP_YEARS = 2


def kept_until(day: str, created_at: datetime | None = None) -> str:
    """The earliest date an entry may ever be cleared: KEEP_YEARS after its date or entry."""
    start = max(date.fromisoformat(day), created_at.date() if created_at else date.min)
    try:
        return start.replace(year=start.year + KEEP_YEARS).isoformat()
    except ValueError:  # 29 February
        return start.replace(year=start.year + KEEP_YEARS, day=28).isoformat()

# Bills and coins in a Canadian till (no $1/$2 bills; pennies are no longer used).
DENOMINATIONS = [("d100", 100), ("d50", 50), ("d20", 20), ("d10", 10), ("d5", 5), ("d2", 2),
                 ("d1", 1), ("d025", 0.25), ("d010", 0.10), ("d005", 0.05)]
CENTS = {k: round(v * 100) for k, v in DENOMINATIONS}

TYPES = {"shift_changeover": "Shift changeover", "end_of_day": "End of day"}
STATUSES = {"draft": "Draft", "submitted": "Submitted", "approved": "Approved",
            "sent_back": "Sent back"}
PAYMENTS = {"cash": "Cash from the till", "business_card": "Business card"}
WASTE_REASONS = {"expired": "Expired", "spoiled": "Spoiled", "dropped": "Dropped",
                 "overproduced": "Made too much", "returned": "Customer return", "other": "Other"}


def _c(x) -> int:
    """Dollars to cents, so sums never drift."""
    return round(float(x or 0) * 100)


def colour(over_short: float) -> str:
    a = abs(over_short)
    if a < 0.005:
        return "green"
    return "yellow" if a <= CASH_VARIANCE_ALERT + 1e-9 else "red"


def compute(d: dict, cash_purchases: float) -> dict:
    """Fill in the worked-out fields of a cash out (d is changed and returned)."""
    counted = sum(int(d.get("counts", {}).get(k) or 0) * c for k, c in CENTS.items())
    fees = sum(_c(r.get("fees")) for r in d.get("drivers") or [])
    tips = sum(_c(r.get("tips")) for r in d.get("drivers") or [])
    purchases = _c(cash_purchases)
    to_safe = _c(d.get("cash_sales")) - fees - tips - purchases
    expected = _c(d.get("opening_float")) + to_safe
    over_short = counted - expected
    d.update(counted_cash=counted / 100, driver_fees=fees / 100, driver_tips=tips / 100,
             cash_purchases=purchases / 100, cash_to_safe=to_safe / 100,
             expected_cash=expected / 100, over_short=over_short / 100,
             colour=colour(over_short / 100),
             other_counts_ok=all(_c(r.get("expected")) == _c(r.get("counted"))
                                 for r in d.get("other_counts") or []))
    return d
