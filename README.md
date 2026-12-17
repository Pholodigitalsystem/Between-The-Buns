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
| **Compliance Folder** (module 8) | People at locations where it is on | Certificates, licenses, safety services, insurance, GST/PST and year-end filings, and the corporate registry, each with its expiry or due date, status and reminders. See below. |
| **Login Vault** (module 10) | People at locations where it is on | The location's logins and passwords, encrypted, with two-step sign-in. See below. |
| **Activity** | Admins | Every sign-in and every change: who made it, when, and the value before and after. |
| **My account** | Everyone | Change your own password. |

**Cash Out, Compliance Folder and Login Vault are built so far.** The other 11 modules show *Waiting for SOP* and
cannot be turned on. Each one will be built from the brand's SOP.

### Roles
| Role | Belongs to | Sees | Can |
|---|---|---|---|
| **Admin** | The platform | Every brand and location | Everything: brands, locations, people, which modules are on where, the activity log, and every module |
| **Owner** | One brand | Their locations | The same as a manager at their locations |
| **Manager** | One brand | Their locations | Use the modules there, approve or send back cash outs, give the reason for a missing bill, change or delete entries |
| **Supervisor** | One brand | Their locations | Runs shifts. In Cash Out, the same as staff until the brand's SOP says otherwise |
| **Staff** | One brand | Their locations | Use the modules there: do cash outs, confirm handovers, and add purchases, wastage and staff meals |
| **Accountant** | One brand with the **full package** | The locations they are given | The Compliance Folder's **Tax filings** only, once the owner allows it: view and upload. No other module. |

The **full package** is a tick box on the brand (**Brands → the brand → Edit**). Without it, the
Accountant role cannot be given.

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

### Login Vault
This follows the Between the Buns **Login Vault SOP**. Every password is encrypted before it is
saved (AES-256-GCM, with the `VAULT_KEY` setting), and nobody can read it from the database.

**Who is who in the vault**
| Platform role | In the vault | Sees |
|---|---|---|
| **Owner** | Location owner | Every login at their locations. Sets who sees what (**Access control**), the emergency person, the location's service contacts, and the vault's activity. Can delete a login for good. |
| **Manager** | Manager | Logins at the *Manager* and *Assigned staff* levels, unless the owner turned managers off for that login or named only some managers. Adds and changes logins, gives *Assigned staff* logins to staff, keeps the device list, and works through the leaving checklists. |
| **Supervisor, Staff** | Staff | Only the *Assigned staff* logins they were given. Never the history, the alerts or the device list. |
| **Admin** | Corporate | Only logins an owner has **shared with Corporate**. Sets the brand-wide service contacts, and can add the starter list. |

People who cannot see a login do not see that it exists.

- **Three levels:** *Owner only*, *Manager* and *Assigned staff*. The owner can change any of
  them, one login at a time or a whole category at once.
- **Two-step sign-in:** the first time, everyone scans a QR code with an authenticator app
  (Google Authenticator, Microsoft Authenticator, or the Passwords app on iPhone). The vault asks
  for the 6-digit code when it is opened, and **locks again after 10 minutes without use**.
  5 wrong codes lock it for 15 minutes and alert the owner. A lost phone: an admin opens
  **People → Edit** and clicks **Reset (lost phone)**.
- **Reveal and copy:** every reveal and copy is in the activity log (never the password itself).
  A copied password is cleared from the clipboard after 30 seconds. The owner can make a login
  ask for a new code **every time** (for example online banking).
- **Each login holds** the username, password, website or app, link, the account's email and
  phone, where sign-in codes go and who has that phone, the provider's support number, the
  account number, an authenticator key for the account (the vault then shows its codes), notes
  and a photo (for example the back of a card).
- **Password history:** old passwords are kept, encrypted, and managers and owners can open them.
- **Reminders:** "Change password" after the number of months chosen per login, and
  "Renewal soon" 30 days before a renewal date. Both also show under **Alerts**.
- **Someone left:** when an admin turns off an account, takes away a location, moves someone to
  another brand or lowers their role, their access ends at once and a **leaving checklist** lists
  every login they could see, to be changed within 24 hours (the owner can change this). A
  manager can also start one by hand. The owner is alerted when it starts, when each password is
  changed, and if it is late.
- **Emergency access:** the owner names one person who can open *Owner only* logins if the owner
  cannot be reached. They must give a reason, and the owner is alerted at once.
- **Service contacts:** who to call for each kind of problem (internet, POS, alarm and so on),
  brand-wide (set by Corporate) and per location (set by the owner). Staff see them only if the
  owner allows it.
- **Device list:** tablets, phones, computers and terminals at the location, and who has them.
- **Turn off, not delete:** a login that is no longer used is turned off and stays on record. Only
  the owner can delete one for good, by typing its name. Nothing in the vault is ever erased by
  the system.
- **Download list** (CSV) has every login's details **without any passwords**.
- **Starter list:** 16 blank logins from the SOP (banking, delivery platforms, POS, internet and
  so on), for a new location.
- **Sign-out when idle:** the whole app signs out after 30 minutes without use (`IDLE_MINUTES`).

**Not included yet:** text-message codes (they need a paid SMS service; the authenticator app is
used instead), alerts by email or text (alerts are shown in the app, under **Alerts**), and
links from emergency procedures and the cleaning schedule, which will come with those modules.

### Compliance Folder
This follows the Between the Buns **Compliance Folder SOP**. Each location has six folders:
**Staff certificates, Licenses, Safety services, Insurance, Tax filings** and **Corporate
registry**. Tax filings and the registry belong to the **company** (the corporation that holds the
location), so the owner first adds the company under **Corporate registry** and ticks its
locations.

- **Every document has a date.** A PDF or a photo is uploaded with its expiry or due date. Photos
  are made smaller on the phone first; a file can be 4 MB at most.
- **Status:** *Valid*, *Expiring soon*, *Expired* or *Missing* (for filings: *Upcoming*, *Due
  soon*, *Filed*, *Overdue*). Each tab and the **Dashboard** show them.
- **Renewing never deletes.** A renewed certificate, license or policy moves the old one to the
  archive. Only the owner can move a document to the archive by hand, with a reason. Managers and
  staff cannot remove anything. Every upload, change and opening of a document is in its
  **History**, with the value before.
- **Reminders** come at the lead time (2 months for certificates and licenses, 30 days for fire
  safety and hood cleaning, 14 days for the grease trap, 3 months for insurance, 14 days for
  GST/PST, 60 days before the year-end, 2 months for the registry), again at 30, 14, 7 and 0 days
  (GST/PST: 14, 7, 3 and 0), then every day while it is late. The owner can change the lead times
  under **Settings** (company ones under **Corporate registry → Edit details**). Reminders are shown
  in the app, under **Reminders**.
- **Staff certificates:** Food Safe, First Aid and WHMIS for each manager, supervisor and staff
  member. Staff upload their own. When someone leaves, their certificates are archived. The owner
  chooses which certificates are required.
- **Licenses:** business license, health and safety license, and any other (liquor and so on),
  one per location, with number, authority, dates and renewal cost.
- **Safety services:** fire safety and hood cleaning every 6 months, grease trap every 3 months.
  *Record a service* needs the report or receipt and the date; the next due date is set from it.
  The provider's details show in every reminder, and old providers stay in the history.
- **Insurance:** upload the policy PDF and the system **reads it** and suggests the insurer, policy
  number, dates, premium and coverage lines (limit, deductible, notes). They are saved as
  **Unconfirmed** until the owner checks each line against the policy. Each line also has who to
  call and the claim steps, and documents can be attached to it. The reader only works on PDFs with
  text in them; for a photo or a scan, type the figures in.
- **GST and PST:** set up per location (PST is offered for Saskatchewan locations), monthly,
  quarterly or annual. The periods and due dates for the next 12 months are made by themselves.
  *Mark filed* needs the confirmation upload, the filed date and the confirmation number. Changing
  the set-up rebuilds future periods; past and filed ones are kept.
- **Year-end:** for each company with a fiscal year-end: T2 (due 6 months after, balance due 3
  months after), financial statements (prepared and approved dates), payroll slips (T4, end of
  February) and any other filing. **The due dates are suggestions: change them to what the
  accountant confirms.**
- **Corporate registry:** legal name, numbers, registry, registered office, directors, officers,
  annual filing due date and the company's records.
- **Who sees what:** staff see their own certificates; managers see certificates, licenses, safety
  services and (unless the owner turns it off) insurance; the owner sees everything. Tax filings
  and the registry are for the owner and Corporate only, unless the owner gives a manager (or, for
  tax, an accountant) access under **Settings**. **Admins are "Corporate"**: they see everything
  and download reports, but do not change anything.
- **Dashboard and monthly check:** every location and company side by side, with counts of
  expired, due soon and missing items. Each month the manager marks the check done, the owner
  reviews, and any open item is **given to a named person with a date**.
- **Records:** every version of every document, filtered by location, company, folder and date,
  and downloaded as CSV. The **compliance report** (CSV) lists every item and its status.

**Not included yet:** reminders by email or text (they are shown in the app), and reading photos
or scanned policies (that would need a paid reading service).

### Rules for locations and sign-in
- **Location names** must be unique within a brand. Two brands can both have a "Downtown".
- **Logos** can be PNG, JPEG or WebP. They are made smaller (512 pixels at most) before saving.
- **Required fields:** location name, city or town, address, phone, contact name and contact email.
- **Phone numbers** must have 10 digits and are always shown as `(403) 555-0123`.
- **Postal codes** are optional and shown as `T2P 1J9`. **Emails** are checked.
- **Archiving** hides a location without deleting it.
- **Sign-in protection:** 5 wrong passwords lock the account for 15 minutes. A sign-in lasts 12 hours.
  Passwords must be at least 10 characters and are stored scrambled (scrypt).
- **Idle sign-out:** the app signs out by itself after 30 minutes without use.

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
| `VAULT_KEY` | The Login Vault's secret key: 32 random bytes in base64. The vault shows the admin a new key to copy the first time it is opened. **Never change or delete it** once passwords are saved, or they cannot be opened. On a computer, a `.vault_key` file is made instead. |
| `IDLE_MINUTES` | Sign everyone out after this many minutes without use. The default is 30. |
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
Without a database setting, it uses a local file, `data.db`. Without `VAULT_KEY`, the vault makes
a key file, `.vault_key`. Neither file is ever uploaded to GitHub.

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
app/vault.py                   Login Vault: encryption, authenticator codes, who sees what, alerts, leaving checklists
app/routers/vault.py           the Login Vault module
app/compliance.py              Compliance Folder: folders, who sees what, statuses, reminders, filing periods
app/policy_reader.py           reads insurance policy PDFs and suggests coverage lines
app/routers/compliance.py      the Compliance Folder module
app/routers/auth.py            sign in, sign out, change password
static/                        the screens (app.js, and cash-out.js, compliance.js and login-vault.js for the modules)
tests/                         automatic tests
```
A new module gets its own `app/routers/<module>.py` and `static/<module>.js`. It stores its
entries in the shared `records` table, linked to a location (or in its own tables, as the Login
Vault does), and is marked `ready` in `app/phase1.py`.
