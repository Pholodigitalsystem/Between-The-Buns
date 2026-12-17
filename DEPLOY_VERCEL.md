# Put the Restaurant Digital System (Between the Buns) on Vercel

These are the same steps you followed for the Restaurant System, done as a **new, separate
Vercel project** with **its own database**. The two systems never share data.

You need:
- your Vercel account, which you can sign in to with GitHub
- this GitHub repository: `Pholodigitalsystem/between-the-buns`

---

## 1. Create the project
1. Go to **vercel.com**, sign in, and click **Add New… → Project**.
2. Find **between-the-buns** in the list and click **Import**.
   - If you don't see it, click **Adjust GitHub App Permissions** and give Vercel access to the repository.
3. **Framework Preset:** this should say **FastAPI**. The `vercel.json` file in this repository
   tells Vercel to use FastAPI even if the box says "Other". Don't change any other build settings.
4. Click **Deploy**. This first deploy **will show an error page**. That is normal, because there
   is no database yet. Continue with step 2.

## 2. Add a database (Neon Postgres, free plan)
1. Open the project, then go to the **Storage** tab and click **Create Database**.
2. Choose **Neon** (Serverless Postgres) and click **Continue**.
3. Choose the free plan and a region close to you (for example **US West** or **US East**),
   name it `between-the-buns-db`, and click **Create**.
4. When asked, **connect it to this project**, with all environments ticked, and click **Connect**.
   This adds `DATABASE_URL` and the related settings for you.

## 3. Add the first admin
Go to **Settings → Environment Variables** and add these:

| Key | Value |
|---|---|
| `ADMIN_EMAIL` | the email you will sign in with |
| `ADMIN_PASSWORD` | a password **you choose**, at least 10 characters |
| `ADMIN_NAME` | your name (optional; it is shown in the Activity log) |

Click **Save** after each one.
> Never send this password in a chat or an email. Keep it in a password manager.

## 4. Redeploy
Go to **Deployments**, click **⋯** next to the newest deployment, choose **Redeploy**, and
click **Redeploy** again to confirm. Wait until it says **Ready**.

## 5. Sign in
1. Click **Visit**, or open the web address shown on the project page.
2. Sign in with your `ADMIN_EMAIL` and `ADMIN_PASSWORD`.
3. You start on **Brands**. Click **+ Add brand**, type the name (for example **Between the Buns**),
   choose its colour, upload its logo, and click **Add brand**.
4. On the brand's page, click **+ Add location** and add its first restaurant.

To check that everything is working, add `/api/health` to the end of the web address. You
should see `"admin_ready": true`.

**On iPhone:** open the address in Safari, tap **Share**, then tap **Add to Home Screen**.

## 6. Add your team and turn on Cash Out
1. Open **Brands**, then the brand.
2. **Modules** tab: on the **Cash Out** card, tick the locations that should use it.
3. **People** tab: click **+ Add person**. Fill in their name and email, choose a role
   (**Owner**, **Manager**, **Supervisor** or **Staff**), tick their locations, give them a
   temporary password, and click **Add person**. (**Admin** is only for people who run the
   whole platform; it is not linked to a brand.)
4. Give them the web address and their password in person or by phone. They can change the
   password under **My account**. When they sign in, they see their brand's name, logo and
   colour, and only **Task Management → Cash Out** for their locations.

Changing `ADMIN_EMAIL` or `ADMIN_PASSWORD` in Vercel later does **not** change accounts that
already exist. Those settings only create the first admin.

## 7. If you forget your password
- **If another admin can sign in:** they open **People**, click **Edit** next to your name, and
  type a new password.
- **If no admin can sign in:**
  1. In Vercel, set `ADMIN_EMAIL` to your admin email and `ADMIN_PASSWORD` to a **new**
     password, and add `ADMIN_RESET_PASSWORD` with the value `1`.
  2. Redeploy, then sign in with the new password.
  3. **Delete `ADMIN_RESET_PASSWORD`** and redeploy again.

## 8. Turn on the Login Vault
Do this once, before anyone saves a password.
1. Open **Brands → the brand → Modules**. On the **Login Vault** card, tick the locations that
   should use it.
2. Open **Task Management** and click **Open Login Vault**. The first time, you see
   **Set up the vault** with a new secret key. The key is made on your own device and is not sent
   anywhere.
3. Click **Copy**, and keep a copy of the key somewhere safe, such as a password manager.
4. In Vercel, open the project, then **Settings → Environment Variables**. Add `VAULT_KEY` with
   the key as the value, tick all environments, and click **Save**.
5. **Redeploy** (step 4), then open the Login Vault again.
6. **Two-step sign-in:** install an authenticator app on your phone (Google Authenticator,
   Microsoft Authenticator, or the **Passwords** app on iPhone). In the vault, click **Start**,
   scan the QR code with the app, and type the 6-digit code it shows. Everyone does this
   once, the first time they open the vault.
7. **Owners** can click **Add the starter list** to get the 16 blank logins from the SOP, then
   fill them in with **Edit**.

> **Never change or delete `VAULT_KEY`** once passwords are saved. Without the same key, the saved
> passwords cannot be opened by anyone. Never send the key in a chat or an email.

**Who sees what:** the location's **Owner** sees every login and sets who sees each one under
**Access control**. Managers see the *Manager* and *Assigned staff* logins, and staff and
supervisors see only the logins given to them. **Admins are "Corporate"** in the vault: they only
see logins an owner has shared with Corporate. If you own locations yourself, make yourself a
second account with the **Owner** role in the brand (with a different email).

**Lost phone:** an admin opens **People**, clicks **Edit** next to the person, and clicks
**Reset (lost phone)**. The next time they open the vault, they scan a new QR code.

**Someone leaves:** turn their account off (or take the location away) in **People**. Their vault
access ends at once, and the vault's **Someone left** tab lists every login they could see, so a
manager can change each password within 24 hours.

## 9. Turn on the Compliance Folder
1. Open **Brands → the brand → Modules**. On the **Compliance Folder** card, tick the locations.
2. Sign in as the **owner** (an admin is "Corporate" here and can only look and download
   reports). Open **Task Management → Compliance Folder**.
3. Open **Corporate registry → Add company**. Enter the company's legal name, numbers, fiscal
   year-end and accountant, and tick the locations it holds.
4. Open **Tax filings** and click **Set up GST** (and **Set up PST** for Saskatchewan locations).
   Check each due date against the CRA or Saskatchewan schedule with your accountant.
5. Upload the licenses, the insurance policy (a PDF is read for you; confirm each coverage line),
   and each person's certificates. Add the safety service providers.
6. Under **Settings**, choose who else may see insurance, tax and the registry, and the lead times.

**An accountant:** in **Brands → the brand → Edit**, tick **Full package**. Then add the person in
**People** with the role **Accountant** and their location, and the owner ticks them under
**Compliance Folder → Settings → Tax filings**. They see only Tax filings.

Files can be **4 MB** at most (Vercel's limit). A big PDF can be saved smaller, or photographed
page by page. Use only made-up details while you try it out.

## Troubleshooting
| What you see | What to do |
|---|---|
| "404: NOT_FOUND" on every page | Vercel is not running the app. In **Settings → Build and Deployment**, set **Framework Preset** to **FastAPI**, save, and redeploy (step 4). |
| A white page or `500` error, and the logs say "No database connected" | Do step 2, then step 4. |
| The sign-in page says "No admin account yet" | Do step 3, then step 4. |
| "Wrong email or password" | Check the email. After 5 wrong tries, wait 15 minutes. |
| A manager or staff member sees "No modules are turned on" | In **Brands → the brand → Modules**, tick their location on the module card. |
| Someone sees "Your brand's account is turned off" | Their brand is archived. Open **Brands**, tick **Show archived**, open the brand and click **Restore**. |
| The admin pages show "Restaurant Digital System" and not the brand | That is right. The brand's name and logo show only to that brand's people. |
| You changed a setting but nothing happened | Settings only take effect after a **Redeploy** (step 4). |
| The Login Vault says "the VAULT_KEY setting is missing" | Do step 8. |
| The Login Vault says "VAULT_KEY is not the key the vault was locked with" | Put back the key you saved first (step 8) and redeploy. Never make a new one once passwords are saved. |
| Someone's authenticator code is always wrong | Check that the phone's time is set automatically. If that is not it, an admin resets their two-step sign-in (step 8, **Lost phone**). |
| "The vault is locked for 15 minutes" | 5 wrong codes were typed. Wait 15 minutes. The owner was alerted. |
| "The file is larger than 4 MB" in the Compliance Folder | Save the PDF smaller (for example "Reduce file size" in Preview on a Mac), or upload a photo of each page. |
| "First link this location to its company" | Add the company under **Corporate registry** and tick the location (step 9). |
| The policy was not read | Only PDFs with text can be read. For a photo or a scan, type in the figures. |
| An accountant cannot be added | Tick **Full package** on the brand first (step 9). |
| You are signed out after a while | The app signs out after 30 minutes without use. To change it, add `IDLE_MINUTES` (for example `60`) and redeploy. |

## Keep Cash Out for 2 years
- The system never erases Cash Out entries or bill photos. "Remove" only hides an entry, and
  a manager can put it back under **Show removed**.
- **Room:** the free Neon plan holds 1 GB. Bill photos take most of it (about 0.2–0.3 MB each,
  so roughly 4,000 photos). The **Saved data** card at the bottom of **Brands** shows how much is
  used and, after a week of use, how many months the room will last. If it warns you, open
  **Storage** in Vercel, then the database, and move to a paid plan. Then set
  `STORAGE_LIMIT_MB` to the new size (for example `10240` for 10 GB) and redeploy.
- Compliance documents count toward the same room, and are never erased either.
- **Never delete the Neon database or the Vercel project.** On the free plan, Neon can only undo
  mistakes from the last 6 hours.

## Keep it safe
- Keep the GitHub repository **private**.
- Keep a safe copy of `VAULT_KEY`, and never change it. Never put it in a chat, an email or GitHub.
- Only give the **Admin** role to people who should see every brand and location. Restaurant
  teams get **Owner**, **Manager**, **Supervisor** or **Staff** in their own brand.
- Turn off an admin's account as soon as they leave. They are signed out right away.
