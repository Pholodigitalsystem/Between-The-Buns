# Put the Between the Buns portal on Vercel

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
3. Click **+ Add location** and add your first restaurant.

To check that everything is working, add `/api/health` to the end of the web address. You
should see `"admin_ready": true`.

**On iPhone:** open the address in Safari, tap **Share**, then tap **Add to Home Screen**.

## 6. Add your team and turn on Cash Out
1. Open **Task Management**. On the **Cash Out** card, tick the locations that should use it.
2. Open **People** and click **+ Add person**. Fill in their name and email, choose a role
   (**Manager** or **Staff**; Admin is for head office), tick their location, give them a
   temporary password, and click **Add person**.
3. Give them the web address and their password in person or by phone. They can change the
   password under **My account**. They will only see **Task Management → Cash Out** for their location.

Changing `ADMIN_EMAIL` or `ADMIN_PASSWORD` in Vercel later does **not** change accounts that
already exist. Those settings only create the first admin.

## 7. If you forget your password
- **If another admin can sign in:** they open **Admins** and click **Reset password**.
- **If no admin can sign in:**
  1. In Vercel, set `ADMIN_EMAIL` to your admin email and `ADMIN_PASSWORD` to a **new**
     password, and add `ADMIN_RESET_PASSWORD` with the value `1`.
  2. Redeploy, then sign in with the new password.
  3. **Delete `ADMIN_RESET_PASSWORD`** and redeploy again.

## Troubleshooting
| What you see | What to do |
|---|---|
| "404: NOT_FOUND" on every page | Vercel is not running the app. In **Settings → Build and Deployment**, set **Framework Preset** to **FastAPI**, save, and redeploy (step 4). |
| A white page or `500` error, and the logs say "No database connected" | Do step 2, then step 4. |
| The sign-in page says "No admin account yet" | Do step 3, then step 4. |
| "Wrong email or password" | Check the email. After 5 wrong tries, wait 15 minutes. |
| A manager or staff member sees "No modules are turned on" | In **Task Management**, tick their location on the module card. |
| You changed a setting but nothing happened | Settings only take effect after a **Redeploy** (step 4). |

## Keep it safe
- Keep the GitHub repository **private**.
- Only give the **Admin** role to people who should see every location. Store teams get
  **Manager** or **Staff**.
- Turn off an admin's account as soon as they leave. They are signed out right away.
