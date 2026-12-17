# Between the Buns: admin portal

The admin portal for the **Between the Buns** restaurants. It is the first part of the
Between the Buns digital system. It is built the same way as the Restaurant System
(Python with FastAPI, and a PostgreSQL database on Vercel), but it is a separate app with its
own data. **Modules** such as checklists, temperature logs and shift logs **are added later.**

## What it does now

| Page | What you can do |
|---|---|
| **Locations** | Add each restaurant with its **name, city or town, province, street address, postal code, restaurant phone, contact name and contact email**. You can also set a status (Open, Coming soon, Temporarily closed or Closed) and add notes. You can search, filter by status, edit, archive, restore and export to Excel (CSV). |
| **Admins** | Add the people who may use the portal, reset their password, and turn them off or on. |
| **Activity** | See every sign-in and every change: who made it, when, and the value before and after. |
| **My account** | Change your own password. |

It works on a computer, an iPhone or an iPad: open the web address in Safari or Chrome.

### Rules the portal follows
- **Required fields:** location name, city or town, address, phone, contact name and contact email.
- **Phone numbers** must have 10 digits and are always shown as `(403) 555-0123`.
  You can add an extension, such as `403-555-0123 ext 12`.
- **Postal codes** are optional and are shown as `T2P 1J9`.
- **Emails** are checked, and saved in small letters.
- **Names:** two active locations cannot have the same name.
- **Archiving** hides a location but never deletes it, so you can restore it at any time.
- **Sign-in protection:** 5 wrong passwords lock the account for 15 minutes.
  A sign-in lasts 12 hours. Passwords must be at least 10 characters and are stored scrambled (scrypt).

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
app/main.py              starts the app, creates the first admin
app/models.py            database tables: admins, sign-ins, locations, activity log
app/routers/locations.py the locations pages' data and checks
app/routers/admins.py    admins and the activity log
app/routers/auth.py      sign in, sign out, change password
static/                  the screens (HTML, CSS, JavaScript)
tests/                   automatic tests
```
When modules are added later, each one will link its records to a location through
`locations.id`.
