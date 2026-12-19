"""Marketing and Social Media rules (Phase 1 Task Management), following SOP - Marketing and
Social Media Module.

Who can do what (SOP 3):
- staff and supervisors: see the current and coming promotions of their location (read only);
- managers: the calendars, approved artwork, their location's own posts on the location days,
  print and signage requests, special promotion requests, display photos and results;
- owners: everything a manager does at their locations, plus approving costs (special
  promotions, quotes), the budget tracker, results and the monthly report, and sharing Login
  Vault logins with the social media team;
- the social media team (role "social_media", an outside agency): only this module, for every
  location of its brand: the calendars, approved requests, the posts (captions, pictures,
  videos, statuses, results) and the asset library. Never costs, budgets or anything else;
- admins (Corporate): build the promotion and post calendars, approve every post and request,
  the asset library, the print catalog, quotes and proofs, settings and reports.
Accountants have no access. A location never sees another location's special promotions.
Promotions, requests, posts and results are kept for 1 year (SOP 16).
"""
import logging
import os
import time as _time
from datetime import date, datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from . import notices
from .branding import add_months, money, prefix
from .checklist import local_now
from . import corporate as corp
from .deps import admin_brand_ids, is_admin, my_location_ids
from .models import (Brand, Location, LocationModule, MkAsset, MkCost, MkDisplay, MkFile,
                     MkPost, MkPrintItem, MkPrintJob, MkPromotion, MkRequest,
                     MkResult, MkSettings, User, UserLocation, utcnow)
from .phase1 import is_on, role_may_use

log = logging.getLogger("app.marketing")

MODULE = "marketing"
KEEP_DAYS = 366
MAX_FILE_BYTES = 4 * 1024 * 1024
ROLE_NAMES = {"admin": "Corporate", "social": "Social media team", "owner": "Owner",
              "manager": "Manager", "supervisor": "Supervisor", "staff": "Staff"}
LEADERS = ("owner", "manager")
KINDS = {"promotion": "Promotion", "holiday": "Holiday", "event": "Local event",
         "blackout": "Blackout dates"}
PLATFORMS = {"facebook": "Facebook", "instagram": "Instagram", "google": "Google Business"}
POST_STATUSES = {"draft": "Draft", "review": "In review", "approved": "Approved",
                 "scheduled": "Scheduled", "posted": "Posted"}
REQUEST_STATUSES = {"submitted": "Submitted", "review": "Under review", "approved": "Approved",
                    "changed": "Approved with changes", "declined": "Declined",
                    "scheduled": "Scheduled", "live": "Live", "completed": "Completed",
                    "withdrawn": "Withdrawn"}
REQUEST_OPEN = ("submitted", "review")
REQUEST_APPROVED = ("approved", "changed", "scheduled", "live", "completed")
JOB_STATUSES = {"requested": "Quote requested", "quoted": "Quote sent", "cost_ok": "Cost approved",
                "production": "In production", "ready": "Ready for pickup", "shipped": "Shipped",
                "installed": "Installed", "delivered": "Delivered", "received": "Received",
                "declined": "Declined", "cancelled": "Cancelled"}
JOB_DONE = ("received", "declined", "cancelled")
JOB_STEPS = {"pickup": ["production", "ready"], "delivery": ["production", "shipped", "delivered"],
             "install": ["production", "installed"]}
PERMITS = {"": "—", "none": "Not needed", "needed": "Needed", "applied": "Applied for",
           "approved": "Approved"}
ASSET_KINDS = {"logo": "Logos", "brand_rules": "Brand rules", "menu_photo": "Menu photos",
               "food_photo": "Food photos", "caption": "Approved captions",
               "template": "Print templates", "video": "Videos", "social": "Social media creative",
               "display": "In-store displays", "other": "Other"}
DEFAULT_TYPES = ["Limited-time offer", "Discount", "New item", "Seasonal", "Combo deal",
                 "Contest or giveaway", "Local"]
DEFAULT_CHECK = ["Logo, colours and fonts follow the brand rules",
                 "Offer, prices and dates match the promotion",
                 "Spelling and grammar are right",
                 "People in photos have given consent",
                 "Required wording is there (terms, taxes extra, while supplies last)",
                 "Hashtags, links and tags are right"]
# The print and signage options of SOP 6. Corporate adds the price, lead time, artwork rules,
# photo and template of each, and can add more.
DEFAULT_PRINT = [
    ("Flyers", "Standard flyer size", "Handouts, bag stuffers, local drops", "order"),
    ("Poster", "8.5 by 11 inches (letter size)", "Counter, door, wall", "order"),
    ("Poster", "24 by 36 inches", "Inside wall or stand", "quote"),
    ("Large poster or banner", "8 feet by 4 feet", "Building front, fence, inside wall", "quote"),
    ("Large poster or banner", "5 feet by 10 feet", "Building front, wall, event", "quote"),
    ("Window poster", "Set by the window", "Storefront promotions", "quote"),
    ("Channel letter signage", "Made to order", "Exterior brand sign, with install", "quote"),
    ("Banners", "Set by Corporate", "Outdoor and indoor promotions", "quote"),
    ("Table tents", "Set by Corporate", "Dining tables and counters", "order"),
    ("Door hangers", "Set by Corporate", "Local door-to-door drops", "order"),
    ("Other", "Set by Corporate", "Anything else Corporate adds", "quote"),
]
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


class MkError(ValueError):
    """Something the person can fix (shown as it is)."""


# ----------------------------------------------------------------------------- who

def is_team(user: User) -> bool:
    return user.role == "social_media"


def is_corp(user: User) -> bool:
    """Corporate here: an admin, or a Corporate team member given Full on marketing."""
    return is_admin(user) or corp.module_role(user, MODULE) == "admin"


def location_ids(db: Session, user: User) -> list[str]:
    """The person's locations where the module is on (none for the social media team, who work
    for the whole brand, and for admins, who work by brand)."""
    if is_corp(user) or is_team(user) or not role_may_use(user, MODULE) or user.role in ("accountant", "corporate"):
        return []
    return [i for i in my_location_ids(db, user) if is_on(db, i, MODULE)]


def brand_locations(db: Session, brand_id: str) -> list[Location]:
    """The brand's open locations where Marketing is on."""
    on = set(db.scalars(select(LocationModule.location_id).where(
        LocationModule.module == MODULE, LocationModule.enabled.is_(True))))
    return [loc for loc in db.scalars(select(Location).where(
        Location.brand_id == brand_id, Location.archived.is_(False)).order_by(Location.name))
        if loc.id in on]


def brand_ids(db: Session, user: User) -> list[str]:
    """Brands this person works on as Corporate (admins) or as the social media team, where
    Marketing is on at a location at least."""
    if is_team(user) or (is_corp(user) and not is_admin(user)):
        b = db.get(Brand, user.brand_id) if user.brand_id else None
        return [b.id] if b and not b.archived and brand_locations(db, b.id) else []
    if not is_admin(user):
        return []
    scope = admin_brand_ids(db, user)
    return [b.id for b in db.scalars(select(Brand).where(Brand.archived.is_(False))
                                     .order_by(Brand.name)) if (scope is None or b.id in scope) and brand_locations(db, b.id)]


def brand_role(db: Session, user: User, brand_id: str) -> str | None:
    if brand_id not in brand_ids(db, user):
        return None
    return "admin" if is_corp(user) else "social"


def role_at(db: Session, user: User, location_id: str, ids: list[str] | None = None) -> str | None:
    if not location_id or location_id not in (ids if ids is not None else location_ids(db, user)):
        return None
    return user.role if user.role in ("owner", "manager", "supervisor", "staff") else None


def leads(role: str | None) -> bool:
    return role in LEADERS


def people_at(db: Session, location_id: str, roles: tuple | None = None) -> list[User]:
    q = (select(User).join(UserLocation, UserLocation.user_id == User.id)
         .where(UserLocation.location_id == location_id, User.active.is_(True)))
    if roles:
        q = q.where(User.role.in_(roles))
    return list(db.scalars(q.order_by(User.name)))


def managers_of(db: Session, location_id: str) -> list[User]:
    return people_at(db, location_id, ("manager",))


def owners_of(db: Session, location_id: str) -> list[User]:
    return people_at(db, location_id, ("owner",))


def cost_approvers(db: Session, location_id: str) -> list[User]:
    """The owners approve costs for their locations; a location with no owner account: its
    managers."""
    return owners_of(db, location_id) or managers_of(db, location_id)


def team_of(db: Session, brand_id: str) -> list[User]:
    return list(db.scalars(select(User).where(User.brand_id == brand_id, User.active.is_(True),
                                              User.role == "social_media").order_by(User.name)))


def who(user: User | None) -> str:
    return (user.name or user.email) if user else "Corporate"


# ----------------------------------------------------------------------------- settings

def settings(db: Session, brand_id: str) -> MkSettings:
    st = db.get(MkSettings, brand_id)
    if not st:
        st = MkSettings(brand_id=brand_id, emails=[], local_days=[1, 3], lead_months=1,
                        answer_days=2, start_days=3, types=list(DEFAULT_TYPES),
                        brand_check=list(DEFAULT_CHECK), next_request=1, next_print=1)
        db.add(st)
        if not db.scalar(select(MkPrintItem.id).where(MkPrintItem.brand_id == brand_id).limit(1)):
            for n, (name, size, use, how) in enumerate(DEFAULT_PRINT):
                db.add(MkPrintItem(brand_id=brand_id, name=name, size=size, use=use, how=how,
                                   price="Quote" if how == "quote" else "", sort=n * 10,
                                   site_check=name.startswith("Channel letter"),
                                   fields=["Location name", "Address", "Dates", "Offer"]
                                   if how == "order" else []))
        db.flush()
    return st


def _number(db: Session, brand_id: str, column, letter: str) -> str:
    settings(db, brand_id)
    n = db.execute(update(MkSettings).where(MkSettings.brand_id == brand_id)
                   .values({column: column + 1}).returning(column)).scalar_one() - 1
    return f"{prefix(db, brand_id)}-{letter}{n:04d}"


def next_request_number(db: Session, brand_id: str) -> str:
    return _number(db, brand_id, MkSettings.next_request, "P")


def next_print_number(db: Session, brand_id: str) -> str:
    return _number(db, brand_id, MkSettings.next_print, "S")


def parse_money(value, what: str = "amount", allow_empty: bool = False) -> int | None:
    text = str(value if value is not None else "").replace("$", "").replace(",", "").strip()
    if not text:
        if allow_empty:
            return None
        raise MkError(f"Enter the {what}")
    try:
        cents = round(float(text) * 100)
    except ValueError:
        raise MkError(f"The {what} must be a number, for example 45.00") from None
    if cents < 0 or cents > 100_000_000:
        raise MkError(f"The {what} must be between $0 and $1,000,000")
    return cents


# ----------------------------------------------------------------------------- dates

def brand_today(db: Session, brand_id: str, now: datetime | None = None) -> date:
    """Today where the brand's locations are (the first one's time zone)."""
    loc = db.scalar(select(Location).where(Location.brand_id == brand_id,
                                           Location.archived.is_(False)).order_by(Location.name))
    return local_now(loc, now).date() if loc else (now or utcnow()).date()


def loc_today(db: Session, location_id: str, now: datetime | None = None) -> date:
    loc = db.get(Location, location_id)
    return local_now(loc, now).date() if loc else (now or utcnow()).date()


def nice(d: date | None, year: bool = False) -> str:
    """Mon Mar 3 (2026): the same on every computer."""
    if not d:
        return ""
    return f"{d:%a %b} {d.day}" + (f", {d.year}" if year else "")


def business_days_after(d: date, n: int) -> date:
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def _nth_weekday(y: int, m: int, weekday: int, n: int) -> date:
    d = date(y, m, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _easter(y: int) -> date:
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    lc = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * lc) // 451
    month = (h + lc - 7 * m + 114) // 31
    day = (h + lc - 7 * m + 114) % 31 + 1
    return date(y, month, day)


def holidays(year: int) -> list[dict]:
    """Pre-loaded holidays and food days, so promotions can be planned early (SOP 14.1).
    Statutory holidays differ by province; the name says when it is not everywhere."""
    easter = _easter(year)
    may25 = date(year, 5, 25)
    victoria = may25 - timedelta(days=(may25.weekday() or 7))
    us_thanks = _nth_weekday(year, 11, 3, 4)
    rows = [
        (date(year, 1, 1), "New Year's Day"),
        (_nth_weekday(year, 2, 0, 3), "Family Day (most provinces)"),
        (date(year, 2, 14), "Valentine's Day"),
        (date(year, 3, 17), "St. Patrick's Day"),
        (easter - timedelta(days=2), "Good Friday"),
        (easter, "Easter Sunday"),
        (_nth_weekday(year, 5, 6, 2), "Mother's Day"),
        (victoria, "Victoria Day"),
        (date(year, 5, 28), "National Burger Day"),
        (_nth_weekday(year, 6, 6, 3), "Father's Day"),
        (date(year, 7, 1), "Canada Day"),
        (_nth_weekday(year, 8, 0, 1), "Civic Holiday (most provinces)"),
        (_nth_weekday(year, 9, 0, 1), "Labour Day"),
        (date(year, 9, 18), "National Cheeseburger Day"),
        (date(year, 9, 30), "National Day for Truth and Reconciliation"),
        (_nth_weekday(year, 10, 0, 2), "Thanksgiving"),
        (date(year, 10, 31), "Halloween"),
        (date(year, 11, 11), "Remembrance Day"),
        (us_thanks + timedelta(days=1), "Black Friday"),
        (date(year, 12, 24), "Christmas Eve"),
        (date(year, 12, 25), "Christmas Day"),
        (date(year, 12, 26), "Boxing Day"),
        (date(year, 12, 31), "New Year's Eve"),
    ]
    return [{"date": d.isoformat(), "name": n} for d, n in rows]


def holidays_between(start: date, end: date) -> list[dict]:
    out = []
    for y in range(start.year, end.year + 1):
        out += [h for h in holidays(y) if start.isoformat() <= h["date"] <= end.isoformat()]
    return out


# ----------------------------------------------------------------------------- what each one sees

def for_location(p: MkPromotion, location_id: str) -> bool:
    return not p.location_ids or location_id in p.location_ids


def promotion_visible(p: MkPromotion, role: str | None, location_id: str | None = None) -> bool:
    """Corporate sees everything; the social media team what is published; a location what is
    published for it (SOP 4.5)."""
    if role == "admin":
        return True
    if not p.published:
        return False
    if role == "social":
        return True
    return bool(location_id) and for_location(p, location_id)


def post_visible(post: MkPost, role: str | None, location_id: str | None = None) -> bool:
    """Corporate and the team see every post. Managers and owners see the posts for all
    locations or theirs once they are past Draft, and their own location posts. Staff see none."""
    if role in ("admin", "social"):
        return True
    if not leads(role) or not location_id:
        return False
    if post.kind == "local":
        return post.location_id == location_id
    return post.status != "draft" and post.location_id in (None, location_id)


def request_visible(r: MkRequest, role: str | None, location_id: str | None = None) -> bool:
    """Only the requesting location (managers and owners), Corporate and, once it is approved,
    the social media team (SOP 7 and 17)."""
    if role == "admin":
        return True
    if role == "social":
        return r.status in REQUEST_APPROVED
    return leads(role) and r.location_id == location_id


def clashes(db: Session, brand_id: str, start: date, end: date, loc_ids: list[str],
            exclude: str | None = None) -> list[str]:
    """Blackout dates and other promotions on the same dates for the same locations (SOP 4.6)."""
    out = []
    rows = db.scalars(select(MkPromotion).where(
        MkPromotion.brand_id == brand_id, MkPromotion.start_date <= end,
        MkPromotion.end_date >= start, MkPromotion.kind.in_(("promotion", "blackout"))))
    for p in rows:
        if p.id == exclude:
            continue
        if p.location_ids and loc_ids and not set(p.location_ids) & set(loc_ids):
            continue
        when = f"{nice(p.start_date)} to {nice(p.end_date)}"
        if p.kind == "blackout":
            out.append(f"Blackout dates: {p.name} ({when})")
        elif p.published or p.request_id is None:
            out.append(f"Another promotion: {p.name} ({when})")
    return out


# ----------------------------------------------------------------------------- links and alerts

def link_loc(location_id: str, *parts: str) -> str:
    return "/".join(["marketing", location_id, *parts])


def link_brand(brand_id: str, *parts: str) -> str:
    return "/".join(["marketing", "c", brand_id, *parts])


def tell_corporate(db: Session, brand_id: str, location_id: str | None, kind: str, message: str,
                   link: str = "", key: str | None = None, email: bool = False,
                   subject: str = "", body: str = "") -> None:
    st = settings(db, brand_id)
    notices.notify_corporate(db, MODULE, brand_id, location_id, kind, message, link=link, key=key,
                             email_to=(st.emails or []) if email else None, subject=subject,
                             body=body)


def tell(db: Session, brand_id: str, location_id: str | None, users: list, kind: str,
         message: str, link: str = "", key: str | None = None, email: bool = False,
         skip: str | None = None, subject: str = "", body: str = "") -> None:
    notices.notify(db, MODULE, brand_id, location_id, users, kind, message, link=link, key=key,
                   email=email, skip=skip, subject=subject, body=body)


def step(row, status: str, user: User | None, note: str = "") -> None:
    row.timeline = list(row.timeline or []) + [{"status": status, "at": utcnow().isoformat(),
                                                "by": who(user) if user else "", "note": note[:1000]}]


def request_text(db: Session, r: MkRequest) -> str:
    loc = db.get(Location, r.location_id)
    lines = [f"Special promotion request {r.number}", f"Location: {loc.name if loc else ''}",
             f"Requested by: {r.created_by_name}", f"Name: {r.name}",
             f"Dates: {nice(r.start_date, True)} to {nice(r.end_date, True)}"
             + (" (less than the lead time ahead)" if r.late else ""),
             f"Offer: {r.offer}", f"Products and prices: {r.products}",
             f"Reason or goal: {r.reason}", f"Who it is for: {r.audience}",
             f"Budget (the location pays): {money(r.budget_cents)}"]
    if r.posts:
        lines.append("Posts: " + "; ".join(f"{p.get('count', 1)} × {PLATFORMS.get(p.get('platform'), '')}"
                                           f"{' (' + p['note'] + ')' if p.get('note') else ''}" for p in r.posts))
    if r.prints:
        lines.append("Print: " + "; ".join(f"{p.get('qty', 1)} × {p.get('name', '')} {p.get('size', '')}".strip()
                                           for p in r.prints))
    if r.file_ids:
        lines.append(f"{len(r.file_ids)} file(s) attached in the app.")
    lines.append(f"Corporate answers by: {nice(r.answer_by)}" if r.answer_by else "")
    return "\n".join(x for x in lines if x)


# ----------------------------------------------------------------------------- the sweep

def _requests(db: Session, today_of, now: datetime) -> None:
    """Approved requests go live and complete with their dates; Corporate is reminded of
    requests not answered in time (SOP 8.3)."""
    for r in db.scalars(select(MkRequest).where(MkRequest.status.in_(
            ("approved", "changed", "scheduled", "live", "submitted", "review")))):
        today = today_of(r.location_id)
        if r.status in REQUEST_OPEN:
            if r.answer_by and today > r.answer_by:
                loc = db.get(Location, r.location_id)
                tell_corporate(db, r.brand_id, r.location_id, "overdue",
                               f"Request {r.number} from {loc.name if loc else ''} has waited more "
                               f"than {settings(db, r.brand_id).answer_days} business days for an answer.",
                               link_brand(r.brand_id, "request", r.id), key=f"mk-late:{r.id}")
            continue
        new = r.status
        if today > r.end_date:
            new = "completed"
        elif today >= r.start_date:
            new = "live"
        if new != r.status:
            r.status = new
            step(r, new, None, "By its dates")


def _promotions(db: Session, now: datetime) -> None:
    """About to start, started and ended: the managers are told, with the materials to put up
    or take down and the items to order enough of (SOP 12, 14.4 and 14.10)."""
    soon = now.date() + timedelta(days=31)
    rows = db.scalars(select(MkPromotion).where(
        MkPromotion.kind == "promotion", MkPromotion.published.is_(True),
        MkPromotion.start_date <= soon, MkPromotion.end_date >= now.date() - timedelta(days=4)))
    for p in rows:
        st = settings(db, p.brand_id)
        locs = [loc for loc in brand_locations(db, p.brand_id) if for_location(p, loc.id)]
        for loc in locs:
            today = local_now(loc, now).date()
            users = managers_of(db, loc.id) or owners_of(db, loc.id)
            link = link_loc(loc.id, "promotion", p.id)
            days = (p.start_date - today).days
            if 0 < days <= (st.start_days or 3):
                stock = f" Order enough stock: {p.stock_items}." if p.stock_items else ""
                tell(db, p.brand_id, loc.id, users, "starting",
                     f"{p.name} starts {nice(p.start_date)}. Get the materials ready to put up "
                     f"on the start date.{stock}", link, key=f"mk-soon:{p.id}:{loc.id}",
                     email=True)
            if p.start_date <= today <= p.end_date:
                tell(db, p.brand_id, loc.id, users, "started",
                     f"{p.name} starts today. Put up the materials and tick it on the promotion.",
                     link, key=f"mk-start:{p.id}:{loc.id}")
            if today > p.end_date and (today - p.end_date).days <= 3:
                tell(db, p.brand_id, loc.id, users, "ended",
                     f"{p.name} has ended. Take down the materials, and enter how it went.",
                     link, key=f"mk-end:{p.id}:{loc.id}", email=True)


def _posts(db: Session, now: datetime) -> None:
    """A post due within 2 days and not approved yet: Corporate and the team are told (SOP 12)."""
    today = now.date()
    rows = db.scalars(select(MkPost).where(MkPost.status.in_(("draft", "review")),
                                           MkPost.post_date >= today - timedelta(days=1),
                                           MkPost.post_date <= today + timedelta(days=2)))
    for post in rows:
        what = f"{PLATFORMS.get(post.platform, '')} post for {nice(post.post_date)}"
        msg = f"The {what} is not approved yet ({POST_STATUSES[post.status].lower()})."
        tell_corporate(db, post.brand_id, post.location_id, "post_due", msg,
                       link_brand(post.brand_id, "post", post.id), key=f"mk-due:{post.id}")
        if post.kind == "brand":
            tell(db, post.brand_id, post.location_id, team_of(db, post.brand_id), "post_due", msg,
                 link_brand(post.brand_id, "post", post.id), key=f"mk-due:{post.id}")
        elif post.location_id:
            tell(db, post.brand_id, post.location_id, managers_of(db, post.location_id),
                 "post_due", msg, link_loc(post.location_id, "post", post.id),
                 key=f"mk-due:{post.id}")


def sweep(db: Session, now: datetime | None = None) -> None:
    now = now or utcnow()
    cache: dict[str, date] = {}

    def today_of(location_id: str) -> date:
        if location_id not in cache:
            cache[location_id] = loc_today(db, location_id, now)
        return cache[location_id]

    for part in (lambda: _requests(db, today_of, now), lambda: _promotions(db, now),
                 lambda: _posts(db, now)):
        try:
            part()
            db.commit()
        except Exception:  # noqa: BLE001 (one part must not stop the others)
            db.rollback()
            log.exception("Marketing sweep part failed")
    notices.deliver(db)


def purge(db: Session, now: datetime | None = None) -> int:
    """Promotions, requests, approvals, posts and results are kept for 1 year (SOP 16): a year
    after a promotion ends, a request is finished or a post's date has passed, they go, with
    their files. The asset library and the print catalog stay."""
    now = now or utcnow()
    cutoff = (now - timedelta(days=KEEP_DAYS)).date()
    n = 0
    old_promos = list(db.scalars(select(MkPromotion.id).where(MkPromotion.end_date < cutoff)))
    files: list[str] = []
    if old_promos:
        for d in db.scalars(select(MkDisplay).where(MkDisplay.promotion_id.in_(old_promos))):
            files += d.photo_ids or []
        db.execute(delete(MkDisplay).where(MkDisplay.promotion_id.in_(old_promos)))
        db.execute(delete(MkResult).where(MkResult.promotion_id.in_(old_promos)))
        db.execute(delete(MkCost).where(MkCost.promotion_id.in_(old_promos)))
        db.execute(delete(MkPromotion).where(MkPromotion.id.in_(old_promos)))
        n += len(old_promos)
    for post in list(db.scalars(select(MkPost).where(MkPost.post_date < cutoff))):
        files += [m["file_id"] for m in post.media or [] if m.get("file_id")]
        if post.consent and post.consent.get("file_id"):
            files.append(post.consent["file_id"])
        db.delete(post)
        n += 1
    for r in list(db.scalars(select(MkRequest).where(MkRequest.end_date < cutoff))):
        files += r.file_ids or []
        db.delete(r)
        n += 1
    for j in list(db.scalars(select(MkPrintJob).where(MkPrintJob.updated_at < now - timedelta(days=KEEP_DAYS),
                                                       MkPrintJob.status.in_(JOB_DONE)))):
        files += [f for f in (j.quote_file_id, j.proof_id) if f]
        db.delete(j)
        n += 1
    db.execute(delete(MkCost).where(MkCost.spent_on < cutoff))
    if files:
        db.flush()
        # a file still used by the asset library, the print catalog or a newer post stays
        keep = set(db.scalars(select(MkAsset.file_id).where(MkAsset.file_id.is_not(None))))
        for i in db.scalars(select(MkPrintItem)):
            keep |= {i.photo_id, i.template_id}
        for post in db.scalars(select(MkPost)):
            keep |= {m.get("file_id") for m in post.media or []}
        files = [f for f in set(files) if f not in keep]
    if files:
        db.execute(delete(MkFile).where(MkFile.id.in_(files)))
    # uploads that were never used
    db.execute(delete(MkFile).where(MkFile.used.is_(False), MkFile.created_at < now - timedelta(days=2)))
    notices.purge(db, MODULE, KEEP_DAYS)
    db.commit()
    return n


_last = {"sweep": 0.0, "purge": 0.0}


def maybe_sweep(now: datetime | None = None) -> None:
    """Called on API requests: at most once a minute per server, purge at most once an hour."""
    if os.getenv("MK_AUTO_SWEEP", "1") == "0":
        return
    t = _time.monotonic()
    if t - _last["sweep"] < 60:
        return
    _last["sweep"] = t
    from .db import SessionLocal
    try:
        with SessionLocal() as db:
            sweep(db, now)
            if t - _last["purge"] > 3600:
                _last["purge"] = t
                purge(db, now)
    except Exception:  # noqa: BLE001 (a sweep problem must never stop the request)
        log.exception("Marketing sweep failed")


__all__ = ["add_months", "money"]
