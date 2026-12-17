# Between the Buns: admin portal and Task Management

The digital system for the **Between the Buns** restaurants. It is built the same way as the
Restaurant System (Python with FastAPI, and a PostgreSQL database on Vercel), but it is a
separate app with its own data.

## What it does now

| Page | Who | What you can do |
|---|---|---|
| **Locations** | Admins | Add each restaurant: name, city or town, province, address, postal code, phone, contact name and email, status and notes. Search, edit, archive or restore, and export to CSV. |
| **People** | Admins | Add admins, managers and staff, choose the locations each manager or staff member works at, reset passwords, and turn accounts off. |
| **Task Management** | Everyone | Phase 1, with the same **14 modules** as the Restaurant System. **Only admins** choose which module is turned on at which location. Managers and staff see only the modules turned on at their locations. |
| **Cash Out** (module 5) | People at locations where it is on | Cash outs, local purchases, wastage and staff meals. See below. |
| **Activity** | Admins | Every sign-in and every change: who made it, when, and the value before and after. |
| **My account** | Everyone | Change your own password. |

**Only Cash Out is built so far.** The other 13 modules show *Waiting for SOP* and cannot be
turned on. Each one will be built from its Between the Buns SOP.

### Roles
| Role | Sees | Can |
|---|---|---|
| **Admin** | Every location | Everything: locations, people, which modules are on where, the activity log, and every module |
| **Manager** | Their locations | Use the modules there, approve or send back cash outs, give the reason for a missing bill, change or delete entries |
| **Staff** | Their locations | Use the modules there: do cash outs, confirm handovers, and add purchases, wastage and staff meals |

### Cash Out
This currently follows the Restaurant System's Cash Out SOP. It will be changed when the
Between the Buns Cash Out SOP is ready.
- **Count the till** by bill and coin ($100 down to 5¢). The totals add up by themselves.
- **Expected cash** = float + cash sales − driver fees and tips − cash purchases from that till that day.
  **Over/short** = counted − expected. It shows **green** when exact, **yellow** up to $2, and
  **red** over $2. A red one needs a comment before it can be submitted.
- **Flow:** draft → **submitted**, which locks it → the manager **approves** it, or **sends it
  back** with a note saying what to fix.
- **Handover:** the incoming person (not the one who counted) accepts the cash out or questions it, with a reason.
- **One end-of-day cash out** per till per day. Shift changeovers can be as many as needed.
- **Local purchases:** a photo of the bill is required. The photo is taken on the phone and made
  smaller before it is saved. If there is no bill, only a manager can save it, with a reason.
  Cash purchases are taken off the expected cash automatically.
- **Wastage** (item, quantity, reason and cost) and **staff meals.**
- Staff can change their own purchases, wastage and meals for 24 hours. After that, only a
  manager can. Only managers can delete, and every change is in the Activity log.
- The lists show anything waiting for a manager, anything red, and anything waiting more than 24 hours.

### Rules for locations and sign-in
- **Required fields:** location name, city or town, address, phone, contact name and contact email.
- **Phone numbers** must have 10 digits and are always shown as `(403) 555-0123`.
- **Postal codes** are optional and shown as `T2P 1J9`. **Emails** are checked.
- **Archiving** hides a location without deleting it.
- **Sign-in protection:** 5 wrong passwords lock the account for 15 minutes. A sign-in lasts 12 hours.
  Passwords must be at least 10 characters and are stored scrambled (scrypt).

## Put it online (Vercel)
See **[DEPLOY_VERCEL.md](DEPLOY_VERCEL.md)** for step-by-step instructions.

## Settings (environment variables)

| Name | What it is |
|---|---|
| `DATABASE_URL` or `POSTGRES_URL` | The database. Vercel fills this in when you connect a Neon Postgres database. |
| `ADMIN_EMAIL` | The email of the first admin. |
| `ADMIN_PASSWORD` | The first admin's password, at least 10 characters. It is used only to create the first admin. |
| `ADMIN_NAME` | The first admin's name, shown in the Activity log. This is optional. |
| `ADMIN_RESET_PASSWORD` | Use this only when the password is forgotten: set it to `1`. See DEPLOY_VERCEL.md, step 7. |
| `SESSION_HOURS` | How long a sign-in lasts. The default is 12. |
| `CASH_VARIANCE_ALERT` | The over/short amount that turns a cash out red. The default is 2.00. |

## For a developer: run it on a computer
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
ADMIN_EMAIL=you@example.com ADMIN_PASSWORD='choose-a-password' uvicorn app.main:app --reload
# open http://localhost:8000
python -m pytest -q            # tests on SQLite
TEST_DATABASE_URL=postgresql://user:pass@localhost/test_db python -m pytest -q   # on PostgreSQL
```
Without a database setting, it uses a local file, `data.db`. That file is never uploaded to GitHub.

### Code layout
```
app/main.py                    starts the app, creates the first admin
app/models.py                  tables: people, sign-ins, locations, module switches, records, photos, activity
app/phase1.py                  the 14 Task Management modules, and which are built
app/cash.py                    Cash Out sums (one place to change when the SOP changes)
app/routers/locations.py       locations
app/routers/people.py          people, roles, their locations, and the activity log
app/routers/task_management.py which module is on at which location (admins)
app/routers/cash_out.py        the Cash Out module
app/routers/auth.py            sign in, sign out, change password
static/                        the screens (app.js, and cash-out.js for the module)
tests/                         automatic tests
```
A new module gets its own `app/routers/<module>.py` and `static/<module>.js`. It stores its
entries in the shared `records` table, linked to a location, and is marked `ready` in
`app/phase1.py`.
