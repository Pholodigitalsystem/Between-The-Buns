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

## Keep it safe
- Keep the GitHub repository **private**.
- Only give the **Admin** role to people who should see every brand and location. Restaurant
  teams get **Owner**, **Manager**, **Supervisor** or **Staff** in their own brand.
- Turn off an admin's account as soon as they leave. They are signed out right away.
