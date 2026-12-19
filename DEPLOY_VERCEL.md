# Put OneNetSolution (Between the Buns) on Vercel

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
2. **Task Management** tab: on the **Cash Out** card, tick the locations that should use it.
3. **People** tab: click **+ Add person**. Fill in their name and email, choose a role
   (**Owner**, **Manager**, **Supervisor** or **Staff**), tick their locations, give them a
   temporary password, and click **Add person**. (**Admin** is only for people who run the
   whole platform; it is not linked to a brand.)
4. Give them the web address and their password in person or by phone. They can change the
   password under **My account**. When they sign in, they see their brand's name, logo and
   colour, and only **My modules → Cash Out** for their locations.
5. A manager opens **Cash Out → Set-up** for each location and sets the float, the over/short
   limit, the tills, the drivers, the items to count and who does each cash out. Until then,
   there is one till ("Till 1") and a $2 limit.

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
1. Open **Industries → Restaurants → the brand → Task Management** tab. On the **Login Vault** card, tick the locations that
   should use it.
2. On the same tab, click **Open Login Vault**. The first time, you see
   **Set up the vault** with a new secret key. The key is made on your own device and is not sent
   anywhere.
3. Click **Copy**, and keep a copy of the key somewhere safe, such as a password manager.
4. In Vercel, open the project, then **Settings → Environment Variables**. Add `VAULT_KEY` with
   the key as the value, tick all environments, and click **Save**.
5. **Redeploy** (step 4), then open the Login Vault again.
6. **Owners** can click **Add the starter list** to get the 16 blank logins from the SOP, then
   fill them in with **Edit**.
7. **Owners** open **Who has access**, tick the people who may open the vault, and click
   **Save access**. Until then only the owners (and admins) can open it.

> **Never change or delete `VAULT_KEY`** once passwords are saved. Without the same key, the saved
> passwords cannot be opened by anyone. Never send the key in a chat or an email.

**Who sees what:** every location has its own vault. The location's **Owner** always has access,
manages the logins, and chooses who else may open it under **Who has access**. The people they
tick see every login of that location and can reveal and copy passwords, but cannot change
anything. Nobody else sees that location's vault. **Admins** see and manage every location's
vault. There is no authenticator: signing in to the app opens the vault.

**Someone leaves:** turn their account off (or take the location away) in **People**. Their vault
access ends at once, and the vault's **Someone left** tab lists every login they could see, so the
owner can change each password within 24 hours. The same happens when the owner takes someone's
access away (the vault asks first).

## 9. Turn on the Compliance Folder
1. Open **Industries → Restaurants → the brand → Task Management** tab. On the **Compliance Folder** card, tick the locations.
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

## 10. Turn on Emergency Contacts
1. Open **Industries → Restaurants → the brand → Task Management** tab. On the **Emergency Contact List** card, tick the
   locations. Open **Task Management → Emergency Contact List**.
2. As the admin (Corporate), add the contacts every location shares, such as the linen provider
   or the internet provider: **+ Add contact**, then **For: Every location of the brand**.
3. As the owner or manager, add each location's own contacts: 2 to 3 for each category. Tap a
   category under **No contacts yet** to add its Primary contact.
4. As the owner, open **Settings**: write what the landlord looks after and the after-hours
   "who to call first" list. The manager ticks the staff who may see the contact list.
5. Under **Locations**, add rows such as the gas shut-off location or the meeting point, and tick
   **All staff see it** where staff need it in an emergency.
6. To use it without internet, open Emergency Contacts once on each phone or tablet while signed
   in. It stays on that device until someone signs out.

Use only made-up companies and numbers while you try it out.

## 11. Turn on the Manuals Library
1. Open **Industries → Restaurants → the brand → Task Management** tab. On the **Manuals Library** card, tick the locations.
   Open **Task Management → Manuals Library**.
2. As the admin (Corporate), add the manuals every location uses: **+ Add manual**, choose the
   folder, upload the PDF, Word file, picture or short video (or add a link), and choose
   **Every location of the brand**, the roles, and **Print allowed** or **Read only**.
3. Managers and owners add their own location's manuals the same way. They wait under
   **Manage → Waiting for your approval** until the admin approves them.
4. To change a manual, open it and click **Upload new version**. Write a **Notice to staff** if
   everyone should read it.
5. To read a manual without internet, open it while signed in and click **Save for offline**.
   It stays on that device until someone signs out.

Each file can be up to 4 MB. For a long video, put it on YouTube or Google Drive and add the link.
Use only made-up manuals while you try it out.

## 12. Turn on the Checklist
1. Open **Industries → Restaurants → the brand → Task Management** tab. On the **Checklist** card, tick the locations. Open
   **Task Management → Checklist**.
2. As the admin (Corporate), make the franchise templates every location uses: **Checklists →
   + New franchise template**. Tick **Critical** on the items no one may skip; they are locked.
   Click **Publish**.
3. As the owner or manager, pick the location, open **Checklists** and click **Copy to this
   location** on a template, or **+ New checklist**, or **Import a checklist** from Excel, CSV or
   PDF (download the blank Excel template from the same page). Add your own tasks, then
   **Publish**.
4. Open the checklist and click **+ Give it to someone**: the person, the days, the start time and
   the due time. They see it under **My checklists** on those days.
5. Staff complete it on their phone, task by task, and submit with their initials or a
   signature. The manager checks it under **Today**, then **Sign off** or **Send back**.
6. Everyone adds their mobile number under **Alerts → How I am told** if they want text messages.

Alerts always show in the app. Email and text messages are optional extras:

**Email (optional).** Use an email service that offers SMTP (for example your email provider, or
a sending service such as Brevo or SendGrid). In Vercel, open **Settings → Environment
Variables** and add:

| Name | Value |
|---|---|
| `SMTP_HOST` | The service's SMTP server, for example `smtp-relay.brevo.com` |
| `SMTP_PORT` | `587` (unless the service says otherwise) |
| `SMTP_USER` | The SMTP user name the service gives you |
| `SMTP_PASSWORD` | The SMTP password or key the service gives you |
| `EMAIL_FROM` | The address emails come from, for example `checklists@yourdomain.ca` |

The same settings turn on the website's **Book a demo** emails: each request is emailed to
info@onenetsolution.com (change it on **Enquiries** in the menu). That address must be able to
receive email: set up email for onenetsolution.com with your email provider first.

**Text messages (optional, each text costs a little).** Make a Twilio account, buy a Canadian
phone number, and add:

| Name | Value |
|---|---|
| `TWILIO_ACCOUNT_SID` | The Account SID on Twilio's console page |
| `TWILIO_AUTH_TOKEN` | The Auth Token on the same page |
| `TWILIO_FROM` | The Twilio number, for example `+14035550123` |

Add `APP_URL` too, with your app's address (for example `https://between-the-buns-ruddy.vercel.app`),
so emails and texts link to it. Then **Redeploy** (step 4). The Checklist's **Settings** page
shows whether email and text are ready.

These are passwords: type them only into Vercel, never into a chat, an email or GitHub.

**Reminders when nobody has the app open (optional).** Reminders, overdue alerts and "Missed" are
checked whenever someone uses the app. To check them every few minutes even at quiet times, use a
free scheduler such as **cron-job.org**:
1. In Vercel, add `CRON_SECRET` with a long password you make up, and redeploy.
2. In cron-job.org, make a job for `https://your-app-address/api/checklists/tick?key=` followed
   by that password, every **5 minutes**.

Use only made-up names and tasks while you try it out. Checklist records, photos and comments are
kept for 30 days, then removed by themselves.

## 13. Turn on the Shift Log & Team Chat
1. Open **Industries → Restaurants → the brand → Task Management** tab. On the **Shift Log & Team Chat** card, tick the
   locations. Open **Task Management → Shift Log & Team Chat**.
2. As the manager, open **Settings** and check the location's shifts (Opening, Mid and Closing to
   start with) and the time each one ends. The manager is told when a shift is not signed off by
   then.
3. Open **Team chat**. Every location starts with **All Staff**, **Managers**, **Shift Handover**
   and **Announcements**. Click **+ Channel** to add others (Kitchen, Front Counter, ...) and tick
   who is in them.
4. Supervisors and managers write in the **Shift log** during the shift (**+ Note**), and click
   **Sign off** at the end with the handover note. The next shift acknowledges it.
5. Owners and Corporate send announcements under **Announcements**, and see who has not
   acknowledged them yet.
6. Everyone can add their mobile number, quiet hours and language under **Settings**.

Alerts always show in the app (the **Alerts** tab). Email and text messages use the same
settings as the Checklist (step 12): once they are added, Urgent and Safety messages go out by
text and announcements by email. The scheduler in step 12 also sends the late-shift alerts; you
can use `https://your-app-address/api/tick?key=` followed by the `CRON_SECRET` password.

**Translation (optional).** To let people show a message in their own language:
1. Sign in to **console.cloud.google.com** with a Google account, and make a project (for example
   "Between the Buns").
2. Search for **Cloud Translation API** and click **Enable**. Google asks for a billing account;
   check Google's price page for the free monthly amount and the cost after it.
3. Open **APIs & Services → Credentials → Create credentials → API key**. Click the new key,
   under **API restrictions** choose **Restrict key → Cloud Translation API**, and save.
4. In Vercel, add `GOOGLE_TRANSLATE_KEY` with that key, and **Redeploy** (step 4).

The Shift Log's **Settings** page says whether email, text and translation are ready. The key is
a password: type it only into Vercel, never into a chat, an email or GitHub.

Use only made-up names and messages while you try it out. The shift log, chat, photos and files
are kept for 1 year, then removed by themselves.

## 14. Turn on Branding Orders
1. Open **Industries → Restaurants → the brand → Task Management** tab. On the **Branding and Corporate Supply Orders** card,
   tick the locations. As the admin, open **Task Management → Branding Orders**: you see the
   **Corporate** side (all orders of the brand).
2. **Settings:** add the Corporate email addresses that receive every new order (one per line),
   the head office **pickup address**, and the number of days before a location is reminded to
   confirm a delivery (3 to start with). Check the **GST and PST** of each province against the
   Canada Revenue Agency and the province (they are a starting point: for example Nova Scotia HST
   is set to 14%), and untick **on delivery** for a tax that is not charged on delivery. Save.
3. **Catalog → + New item:** add each item with its photo, code, how it is sold, price, lead time
   and stock. For uniforms tick the sizes and type the colours; for a custom flyer type what the
   location fills in (for example "Location name, Offer, Dates").
4. **Stock:** for items you count, choose **Count it** on the item and type the counts here.
5. Back in **Settings**, add the **new location starter kit**, then add any spending limits
   under **Budgets**.
6. The location's manager opens **Setup**, ticks the staff who may order and adds size lists
   for uniforms. Owners can tick **Copy me**.

New orders are emailed once the email settings are added (step 12); until then they show under
**Orders** and **Alerts**. The scheduler from step 12 (or `/api/tick`) also places repeat orders
and sends the receipt reminders. There are no payments in the app: Corporate bills through its own
system, and **Reports → Export orders (CSV)** gives every order line for it.

Use only made-up items and orders while you try it out. Orders are kept for 7 years.

## 15. Turn on Marketing and Social Media
1. Open **Industries → Restaurants → the brand → Task Management** tab. On the **Marketing and Social Media** card, tick the
   locations. As the admin, open **Task Management → Marketing**: you see the **Corporate** side
   (every location of the brand).
2. **Settings:** add the Corporate email addresses that receive promotion requests and quote
   requests (one per line), the days the locations post their own content (Tuesday and Thursday
   to start), how many months ahead a request must be sent (1), how many business days Corporate
   has to answer (2), the promotion types and the **brand check** lines you tick before approving
   a post or a proof. Save. Add **caption templates** below if you like.
3. **People → + Add person** with the role **Social media team** for the agency or person who
   makes the posts. Choose the brand only: they work for every location, in Marketing only.
4. **Print & signage:** the print items from the SOP are there already. Click each one to add its
   price, lead time, rules, photo and template. For the items ordered in Branding Orders, choose
   the matching **Branding Orders item** (add it there first, step 14).
5. **Promotions → + Add to the calendar:** add the promotions, local events and blackout dates for
   the next 3 months, then open each promotion and **Publish** it so the locations see it.
6. Each location's **owner** opens **Marketing → Logins** and ticks the Facebook, Instagram and
   Google logins (saved in the Login Vault, step 8) that the social media team may use.

Requests and quote requests are emailed once the email settings are added (step 12); until then
they show under **Requests**, **Print & signage** and **Alerts**. The scheduler from step 12 (or
`/api/tick`) also sends the promotion reminders and the late-answer reminders. Nothing is posted to
Facebook, Instagram or Google by the app: the team posts there and marks the post **Posted**.

Use only made-up promotions, posts and pictures while you try it out (no real customers' or staff
photos). Marketing records are kept for 1 year.

## 16. Turn on Inspections
1. Open **Industries → Restaurants → the brand → Task Management** tab. On the **Inspection** card, tick the locations. As the
   admin, open **Task Management → Inspection**: you see the **Corporate** side (every location
   of the brand).
2. **Settings:** add the Corporate email addresses for alerts (one per line), the day the
   monthly in-house inspection is due (0 = the last day of the month) and the reminder days, the
   grade bands, the score under which an action plan is needed (70), and whether owners may add
   their own templates. **Ranking** is off to start: turn it on when you want it, and choose what
   each location sees. Save.
3. **Templates:** the 9 ready-made templates from the SOP are there. *Full restaurant inspection*
   is used for surprise inspections; *Food safety and cleanliness* is the monthly in-house one,
   for managers or supervisors. Open a template and click **Change** to edit its points, add
   example photos and manual links, or change what it is **Used for**. To bring in your own, click
   **Import Excel or CSV** (download the blank Excel file first and fill it in).
4. **People → + Add person** with the role **Corporate inspector** for each person who does
   surprise inspections. Choose the brand only: they work for every location, in Inspection only.
5. On the **Home** tab, **Plan one for later** (the inspector is told; the location never sees
   it) or **Start a surprise inspection now**.
6. Managers and supervisors open **Inspection** on their phone and tap **Start** on the monthly
   inspection. The scheduler from step 12 (or `/api/tick`) sends the monthly reminders, the
   overdue action alerts and expires unfinished inspections.

Alerts are emailed once the email settings are added (step 12); until then they show under
**Alerts**. Use only made-up inspections and photos while you try it out (no real staff or
guests in the pictures). Inspection records are kept for 2 years.

## 17. Turn on the Cleaning Schedule
1. Open **Industries → Restaurants → the brand → Task Management** tab. On the **Cleaning Schedule** card, tick the locations.
2. The manager opens **Task Management → Cleaning Schedule → Equipment and tasks**:
   - **+ Add equipment or area** for each one to clean (give each its own name, like
     "Walk-in cooler 1"). A photo of the data plate is optional.
   - **+ Add a task**: how often, the time it is due, who does it, the steps and product, and the
     photo rules. Tick **Critical** for tasks that must never be skipped. Or use **From a Corporate
     template** or **Import from Excel or CSV** (download the blank file first).
3. **Settings:** the reminder times, when the owner is told about an overdue task, after how many
   days an open repair is sent to the manager and owner, and AI help on or off (or with manager
   approval). Save.
4. The owner adds the companies to call under **Login Vault → Service contacts** (for
   example a refrigeration company), so the right number shows on each problem.
5. To link a cleaning task to a checklist: in the checklist editor open a task's details and choose
   the **Cleaning task**.
6. **AI help (optional).** Only if you want it, and it costs a little each time it is used:
   1. Sign in at **console.anthropic.com** (the Claude Console), add a payment method, and open
      **API keys → Create key**. Copy it.
   2. In Vercel open the project → **Settings → Environment Variables** → add
      `ANTHROPIC_API_KEY` with that key → **Save**, then **Deployments → ⋯ → Redeploy**.
   3. Never paste the key in a chat, an email or the app. If it is ever shared, delete it in the
      Claude Console and make a new one.

   Without the key, **Try to fix it with AI** is hidden and problems go straight to the Repair List.

Reminders and overdue alerts go out when the scheduler from step 12 calls `/api/tick`. Use only
made-up tasks and photos while you try it out. Cleaning records are kept for 30 days.

## 18. Industries, and admins for each industry and brand

The platform is set out as **Industry → Brand → Location**. Your own admin account is the
**Master admin**: it runs everything.

1. Sign in. The first page is **Industries**: 52 of them, from Restaurants, Hotels and Gas Stations
   to Printing & Packaging Companies. Type in the search box to find one. Your existing brands, such as Between the Buns, are under **Restaurants**.
   To add another industry, click **+ Add industry**.
2. To add a brand, open **Brands**, click **+ Add brand**, and choose its **Industry**.
3. An industry admin is optional: an industry with none is run by you. To give someone an
   industry to run, open **People → + Add person**, choose the role
   **Industry admin**, and choose the industry. They can then add that industry's brands,
   locations, people and brand admins, and see nothing else.
4. To give someone one brand to run, choose the role **Brand admin** and the brand. They see only
   that brand: its locations, people and modules.
5. Give each person their password in person or by phone, never by email or chat.
6. **Task Management** (the 14 modules) is for **Restaurants** brands only, and all its data stays
   under Restaurants. Brands in the other industries show a note in place of the modules for now.

Test this with made-up names and emails first.

## 19. Turn on the Temperature Log

Readings are typed in by hand. There is nothing to connect: no Bluetooth thermometers, sensors or
label printers.

1. Open **Industries → Restaurants → the brand → Task Management** tab. On the **Temperature Log** card, tick the locations.
2. The manager opens **Task Management → Temperature Log → Set-up**:
   - **+ Add a unit** for each cooler and freezer, with a name staff will recognise (like
     "Line Cooler 1"), its type, and whether it is a cooler or a freezer. Names already entered in
     the Cleaning Schedule are suggested.
   - **+ Add a station** for each sanitizer sink, bucket or dish machine, with the sanitizer used.
   - **Reading times:** check the three times and the window to finish, then **Save the times**.
   - **Duties:** click a day under each reading time and choose who takes it and which units and
     stations they check.
3. The owner checks the **Temperature ranges** (Set-up page, **Change**). The cooler range comes
   from the SOP; the freezer range and the sanitizer levels are suggested starting points.
4. The owner adds the refrigeration company under **Login Vault → Service contacts**, so the right
   number shows on each repair.

Missed readings, re-check reminders and repair alerts go out when the scheduler from step 12 calls
`/api/tick`. Use only made-up units and readings while you try it out. Records are kept for 90 days.

## 20. Turn on the Prep Count Sheet

There is nothing to connect (no POS).

1. Open **Industries → Restaurants → the brand → Task Management** tab. On the **Prep Count Sheet** card, tick the locations.
2. The kitchen manager opens **Task Management → Prep Count Sheet → Items and pars** and adds the
   prep items and freezer pulls, or clicks **Upload a list** and chooses a CSV, Excel or PDF file
   (download the template first to see the columns). Check the rows on the preview, then
   **Save the ticked rows**. Every prep item needs a shelf life.
3. Under **Duties**, give each category to a cook, and tick who may change On hand counts.
4. Under **Settings**, choose how often status updates go out, the prep hours of each day, and who
   receives them.

The sheet is made each morning and the status updates and expiry alerts go out when the scheduler
from step 12 calls `/api/tick`. Use only made-up items while you try it out. Sheets are kept 60 days.

## 21. Turn on the Digital Order Sheet

**No supplier website is connected** (GFS or any other). Orders are placed by hand with the
supplier, and their order number is typed in afterwards.

1. Open **Industries → Restaurants → the brand → Task Management** tab. On the **Digital Order Sheet** card, tick the locations.
2. The owner opens **Task Management → Digital Order Sheet → Products** and adds the products, or
   clicks **Upload a list (CSV, Excel or PDF)**, checks the rows and saves them. Enter each
   product's item code, case size and par.
3. The manager opens **Settings** and ticks who counts each category. The owner sets the price alert
   threshold (5% to start).
4. To order: **Start an order**, count, check the quantities, **Send the order**, place it with the
   supplier yourself, then **Enter the supplier order number**. When it arrives, **Receive** each
   product that was wrong, then **Delivery received**, then **Upload the invoice**.

Reminders (invoice not uploaded after 48 hours, special orders not received) go out when the
scheduler from step 12 calls `/api/tick`. Use only made-up products and prices while you try it out.
Orders are archived after 3 months, never deleted.

## 22. Choose modules for a brand or a location
Task Management is no longer in the top menu: it lives inside the Restaurants industry.
1. Open **Industries → Restaurants** (it is first, with a green **Task Management** badge), then
   a brand, then its **Task Management** tab.
2. **By location**: click **Choose modules** next to a location, tick its modules (or **Tick all**)
   and click **Save**.
3. **By module**: on a module's card, click **On at every location** to turn it on for the whole
   brand, or **Off everywhere**. You can still tick single locations.
4. Add a location on the **Locations** tab: the module list opens straight away. Tick its modules,
   or click **Later** and use the **Modules** button on its row.
5. Staff, managers and owners see **My modules** in the top menu, with only what is on at their
   locations. Brands in other industries have no Task Management tab.

## 23. Turn on Inventory Management (Phase 2)
Inventory Management sits next to Task Management, under Restaurants only.

**Not connected yet:** vendor platforms (GFS or any other), emailed invoices, POS systems, reading
invoice photos, and phone push notifications. Invoices and sales are typed in or uploaded (CSV,
Excel or a PDF with text). Nothing needs to be set up on Vercel for this step: the new tables are
made by themselves when the app starts.

1. Open **Industries → Restaurants → the brand → Inventory Management** tab and tick the locations.
2. Corporate opens **Inventory Management → Products** at a location and adds the brand's vendors and
   products (or **Upload a list**, or copies the Digital Order Sheet's products), then **Recipes**
   (typed in, or **Upload prep recipes** / **Upload menu recipes** from a PDF, Excel or CSV file).
3. Corporate sets the food cost target and the alert limits under **Settings**.
4. At each location: do a first count (the opening stock), enter invoices under **Deliveries**, and
   sales under **Sales** each day. After the next count, **Food cost** shows the period.

Reminders (local purchases not assigned, invoices not checked, counts due) go out when the
scheduler from step 12 calls `/api/tick`. Use only made-up products, prices and sales while you
try it out.

## 24. Choose each brand's plan, and use the Duty Board
Nothing needs to be set up on Vercel: the new tables are made when the app starts, and brands that
already had modules on keep them.
1. Sign in as the **main admin**. Open **Industries → Restaurants → the brand → Task Management**.
2. Under **What the brand has taken**, pick **The whole phase**, **Only some modules** (tick them) or
   **Not taken**, and click **Save the plan**. Do the same on the **Inventory Management** tab.
3. Turn the taken modules on at the locations (step 22).
4. A manager signs in, opens **My modules → Duty Board**, ticks **Who is working**, and drags each
   duty onto a person before the shift. Try it with made-up people and duties first.

## Troubleshooting
| What you see | What to do |
|---|---|
| "404: NOT_FOUND" on every page | Vercel is not running the app. In **Settings → Build and Deployment**, set **Framework Preset** to **FastAPI**, save, and redeploy (step 4). |
| A white page or `500` error, and the logs say "No database connected" | Do step 2, then step 4. |
| The sign-in page says "No admin account yet" | Do step 3, then step 4. |
| "Wrong email or password" | Check the email. After 5 wrong tries, wait 15 minutes. |
| A manager or staff member sees "No modules are turned on" | In **Industries → Restaurants → the brand → Task Management** tab, tick their location on the module card. |
| Someone sees "Your brand's account is turned off" | Their brand is archived. Open **Brands**, tick **Show archived**, open the brand and click **Restore**. |
| The admin pages show "OneNetSolution" and not the brand | That is right. The brand's name and logo show only to that brand's people (and its brand admins). |
| The pages still say "Digital System" or another old name | In **Settings → Environment Variables**, change or delete `PLATFORM_NAME`, then redeploy (step 4). |
| An industry admin, or the people of a brand in that industry, get "Wrong email or password" with the right password | Their industry may be archived. Open **Industries**, tick **Show archived**, and click **Restore**. |
| You changed a setting but nothing happened | Settings only take effect after a **Redeploy** (step 4). |
| The Login Vault says "the VAULT_KEY setting is missing" | Do step 8. |
| The Login Vault says "VAULT_KEY is not the key the vault was locked with" | Put back the key you saved first (step 8) and redeploy. Never make a new one once passwords are saved. |
| Someone sees "You do not have access to the Login Vault" | The owner of that location ticks them in **Who has access** (step 8). |
| "The file is larger than 4 MB" in the Compliance Folder | Save the PDF smaller (for example "Reduce file size" in Preview on a Mac), or upload a photo of each page. |
| "First link this location to its company" | Add the company under **Corporate registry** and tick the location (step 9). |
| The policy was not read | Only PDFs with text can be read. For a photo or a scan, type in the figures. |
| An accountant cannot be added | Tick **Full package** on the brand first (step 9). |
| A staff member sees only the Emergency steps | That is the SOP. The manager ticks them under **Emergency Contacts → Settings → Assigned supervisors** to let them see the contact list (step 10). |
| "already has 3 contacts" | Each category holds 3. Mark one **No longer works**, or **Hide here** a franchise-wide one, first. |
| The offline copy is not there | Open Emergency Contacts once while online and signed in on that device. Signing out removes it (step 10). |
| Staff cannot see a manual | It waits for the admin's approval (**Manage** tab), or it is not for their location or role: open it and check **Who can see it** (step 11). |
| There is no **Print** button on a manual | The manual is **Read only**. The admin can change it under **Edit details → Printing**. |
| "The file is larger than 4 MB" in the Manuals Library | Save the PDF smaller, or put a video on YouTube or Google Drive and add the link (step 11). |
| A Word file is not accepted | Only Word files saved as **.docx** can be read. Open the old `.doc` file in Word and save it as `.docx`, or save it as PDF. |
| A saved manual is not there offline | Open it while online and signed in, and click **Save for offline**. Signing out removes it (step 11). |
| Staff do not see a checklist | It must be **published** and given to them (**+ Give it to someone**) for that day of the week, and the module must be on at their location (step 12). |
| A checklist will not submit | Every task needs **Done** or **Not done**. Not done, and a number outside its range, need a comment; some tasks need a photo. The message at the bottom says which. |
| "Write a reason" when saving a checklist | A locked item from Corporate was changed or removed. Write why; the admin sees it under **Locked items**. |
| Alerts are not arriving by email or text | They show in the app until the settings are added (step 12). Check the Checklist's **Settings** page: it says what is ready. For texts, the person needs a mobile number under **Alerts → How I am told**. |
| A checklist done without internet is not in the records | Open the app on that phone once it has internet. The checklist page shows what is still waiting to be sent. |
| A checklist shows **Missed** | It was not submitted by 4 AM after its day. Records are kept for 30 days. |
| Staff cannot add a note to the shift log | That is the SOP: staff read the log and post in the team chat. Supervisors, managers and owners write in the log (step 13). |
| "The shift is signed off" when adding a note | A manager clicks **Open again** on the shift, with a reason, and then it can be changed. |
| Someone cannot see the shift log of 2 weeks ago | Staff and supervisors see the last 7 days. Managers and owners see all of it. |
| There is no **+ Private chat** with a colleague | Private chats are between managers and owners, or with a manager or owner. Staff cannot chat privately with other staff. |
| A message cannot be changed | People can change their own message for 15 minutes. After that, a manager changes it with a reason. |
| A message written with no internet is not there | Open the Shift Log on that phone once it has internet: the page shows what is still waiting and sends it. Photos need the internet. |
| A staff member cannot order supplies | The manager ticks them under **Branding Orders → Setup** (step 14). Managers and owners can always order. |
| "Add the Corporate email addresses" on the Branding Orders page | Add them under **Settings** (step 14). New orders show under **Orders** either way. |
| An item is not in the catalog | Only items Corporate adds can be ordered. Ask Corporate to add it, or to tick **Shown to locations** on it. |
| "Send it anyway" when submitting an order | The order goes over a spending limit. Tick the box to send it; Corporate sees it marked **Over budget**. |
| A flyer order does not ship | The flyer needs its proof checked by the location and approved by Corporate first. |
| "Set the delivery price" | Corporate sets the delivery price on a delivery order before it ships; the location sees it on the order. |
| "After approval only Corporate can cancel" | Click **Request cancellation** on the order. Corporate accepts it if nothing was packed or shipped. |
| A repeat order was paused | The person who set it up can no longer order. Someone who can order starts it again under **Repeat orders**. |
| Staff do not see the posts, requests or print | That is the SOP: staff and supervisors see the promotion calendar only. Managers and owners see the rest (step 15). |
| A promotion is not on the locations' calendar | It is still a draft: open it and click **Publish to the locations**. Or it is only for other locations: click **Change** and check the ticked locations. |
| "Locations post their own content on the location days only" | Choose one of the location days. Corporate changes them under **Marketing → Settings** (step 15). |
| "Tick every line of the brand check" | Corporate ticks each line before approving a post or a proof. The lines are changed under **Settings**. |
| "People are in the picture: record their consent first" | Open the post, click **Photo consent**, write who is in it and how they agreed (attach the signed form if there is one). |
| "Ask at least 1 month ahead" on a request | Choose a later start date, or tick that Corporate decides if it can still run. |
| "Waiting for the owner to approve the cost" | The request has a budget: the location's owner opens it and clicks **Approve the cost** first. |
| "This item is ordered through Branding Orders" | Standard print items are ordered in Branding Orders. Quotes are for large formats and signage. |
| "The file is larger than 4 MB. For a video, add a link instead" | Put the video on Google Drive, Dropbox or YouTube and add its link to the post. |
| The social media team sees no logins | The location's owner ticks them under **Marketing → Logins**, and the Login Vault must be on at that location (step 15). |
| There is no **Show in my language** | Translation is not set up yet (step 13), or no language is chosen under **Settings**. |
| A manager or supervisor has no **Start** button in Inspection | The template's **Who may do it** does not include their role, or it is not for their location, or it is not used for in-house inspections. Corporate opens the template and clicks **Change** (step 16). |
| The location does not see a surprise inspection | That is the SOP: planned and unfinished surprise inspections are never shown. The location sees it once it is submitted. |
| "1 point still needs something" (or more points) when submitting an inspection | Tap **Next to answer**: a point has no answer, or needs a photo or a comment. |
| An inspection shows **Expired** | It was not finished within 24 hours of starting. Start it again. Corporate changes the time under **Inspection → Settings**. |
| An inspection done without internet is not there | Open Inspection on that phone once it has internet: the answers and photos are sent, then submit it. Signing out on that phone removes what was not sent. |
| "Use an Excel (.xlsx) or CSV file" when importing a template | PDF and Word files cannot be imported. Download the blank Excel file under **Templates**, copy the points into it, and import that. For an old **.xls** file, save it as .xlsx first. |
| Nothing under **Ranking** at a location | Ranking is off, nothing is published yet, or Corporate chose that locations see nothing (step 16). |
| An owner cannot add a template | Corporate ticks **Owners may add their own in-house templates** under **Inspection → Settings**. |
| You are signed out after a while | The app signs out after 30 minutes without use. To change it, add `IDLE_MINUTES` (for example `60`) and redeploy. |

## Keep Cash Out for 2 years
- The system never erases Cash Out entries or bill photos. "Remove" only hides an entry, and
  a manager can put it back under **Show removed**.
- **Room:** the free Neon plan holds 1 GB. Bill photos take most of it (about 0.2–0.3 MB each,
  so roughly 4,000 photos). The **Saved data** card at the bottom of **Brands** shows how much is
  used and, after a week of use, how many months the room will last. If it warns you, open
  **Storage** in Vercel, then the database, and move to a paid plan. Then set
  `STORAGE_LIMIT_MB` to the new size (for example `10240` for 10 GB) and redeploy.
- Compliance documents and Emergency Contacts invoice photos count toward the same room, and are
  never erased either. Checklist photos count too, but are removed after 30 days.
- **Never delete the Neon database or the Vercel project.** On the free plan, Neon can only undo
  mistakes from the last 6 hours.

## Keep it safe
- Keep the GitHub repository **private**.
- Keep a safe copy of `VAULT_KEY`, and never change it. Never put it in a chat, an email or GitHub.
- Only give the **Admin** role to people who should see every brand and location. Restaurant
  teams get **Owner**, **Manager**, **Supervisor** or **Staff** in their own brand.
- Turn off an admin's account as soon as they leave. They are signed out right away.
