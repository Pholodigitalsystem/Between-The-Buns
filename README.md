# Restaurant Digital System: brands, locations, people and Task Management

One system for several restaurant **brands**. **Between the Buns** is the first brand. It is
built the same way as the Restaurant System (Python with FastAPI, and a PostgreSQL database on
Vercel), but it is a separate app with its own data.

The sign-in page and the admin pages show the platform (**Restaurant Digital System**, in blue).
A brand's name, logo and colour only appear **after one of that brand's people signs in**, and
they only see their own brand's locations.

## What it does now

| Page | Who | What you can do |
|---|---|---|
| **Brands** | Admins | Add each brand: name, logo, colour and notes. Open a brand to manage its **Locations**, **People** and **Modules**. Archive a brand to turn it off. |
| **Brand → Locations** | Admins | Add the brand's restaurants: name, city or town, province, address, postal code, phone, contact name and email, status and notes. Search, edit, archive or restore, and export to CSV. |
| **Brand → People** | Admins | Add the brand's owners, managers, supervisors and staff, give them a password, and choose the locations each one works at. Reset passwords and turn accounts off. |
| **Brand → Modules** | Admins | Choose which of the **14 Phase 1 modules** is turned on at which location of the brand. |
| **People** | Admins | Everyone on the platform, with a brand filter. Platform admins are added here. |
| **Task Management** | Everyone | Phase 1. Admins pick a brand and switch modules on or off per location. Everyone else sees only the modules turned on at their locations. |
| **Cash Out** (module 5) | People at locations where it is on | Cash outs, local purchases, wastage and staff meals. See below. |
| **Activity** | Admins | Every sign-in and every change: who made it, when, and the value before and after. |
| **My account** | Everyone | Change your own password. |

**Only Cash Out is built so far.** The other 13 modules show *Waiting for SOP* and cannot be
turned on. Each one will be built from the brand's SOP.

### Roles
| Role | Belongs to | Sees | Can |
|---|---|---|---|
| **Admin** | The platform | Every brand and location | Everything: brands, locations, people, which modules are on where, the activity log, and every module |
| **Owner** | One brand | Their locations | The same as a manager at their locations |
| **Manager** | One brand | Their locations | Use the modules there, approve or send back cash outs, give the reason for a missing bill, change or delete entries |
| **Supervisor** | One brand | Their locations | Runs shifts. In Cash Out, the same as staff until the brand's SOP says otherwise |
| **Staff** | One brand | Their locations | Use the modules there: do cash outs, confirm handovers, and add purchases, wastage and staff meals |

If a brand is **archived**, its people cannot sign in until it is restored. Nothing is deleted.

### Cash Out
This currently follows the Restaurant System's Cash Out SOP. It will be changed when the
Between the Buns Cash Out SOP is ready.
In Cash Out, **owners and managers** approve and delete; **supervisors and staff** enter.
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
  manager can. Every change is in the Activity log.
- **Kept for at least 2 years.** Cash outs, purchases, wastage, staff meals and bill photos are
  never erased by the system. A manager can **remove** an entry (with a reason), which only hides
  it from the lists and totals; under **Show removed** a manager sees who removed it, when and
  why, and can **put it back**. An approved cash out can only be removed by an admin. The rule is
  `KEEP_YEARS` in `app/cash.py`. Nothing is cleared after 2 years either.
- The lists show anything waiting for a manager, anything red, and anything waiting more than 24 hours.

### Rules for locations and sign-in
- **Location names** must be unique within a brand. Two brands can both have a "Downtown".
- **Logos** can be PNG, JPEG or WebP. They are made smaller (512 pixels at most) before saving.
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
| `STORAGE_LIMIT_MB` | The size of the database plan, used to warn admins before it is full. The default is 1024 (Neon's free plan: 1 GB). Change it if you move to a bigger plan. |
| `PLATFORM_NAME` | The name on the sign-in page and admin pages. The default is "Restaurant Digital System". Optional. |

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

**Upgrading:** when this version starts on a database made before brands existed, it creates the
brand **Between the Buns** and puts every existing location, manager and staff member in it.
Admins stay platform admins. This happens once, by itself, and is shown in the Activity log.

### Code layout
```
app/main.py                    starts the app, creates the first admin
app/upgrade.py                 puts data from before brands existed into "Between the Buns"
app/models.py                  tables: brands, people, sign-ins, locations, module switches, records, photos, activity
app/deps.py                    who is signed in, roles, and which locations each person can see
app/routers/brands.py          brands and their logos
app/phase1.py                  the 14 Task Management modules, and which are built
app/cash.py                    Cash Out sums (one place to change when the SOP changes)
app/routers/locations.py       locations
app/routers/people.py          people, roles, their locations, and the activity log
app/routers/task_management.py which module is on at which location (admins)
app/routers/cash_out.py        the Cash Out module
app/routers/storage.py         how much room the saved data takes (the Saved data card)
app/routers/auth.py            sign in, sign out, change password
static/                        the screens (app.js, and cash-out.js for the module)
tests/                         automatic tests
```
A new module gets its own `app/routers/<module>.py` and `static/<module>.js`. It stores its
entries in the shared `records` table, linked to a location, and is marked `ready` in
`app/phase1.py`.
