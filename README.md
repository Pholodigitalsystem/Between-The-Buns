# OneNetSolution: industries, brands, locations, people and Task Management

One system for many **industries** (52 to start: Restaurants, Hotels, Gas Stations, Clinics,
Retail Stores and more, and any you add), each with its own **brands**, and each brand with its own
**locations**. **Between the Buns** is the first brand, under Restaurants. It is
built the same way as the Restaurant System (Python with FastAPI, and a PostgreSQL database on
Vercel), but it is a separate app with its own data.

The admin pages show the platform (**OneNetSolution**, in blue). A brand's name, logo, colour and
theme appear **after one of that brand's people signs in** (and on that device's sign-in page
afterwards), and they only see their own brand's locations.

## What it does now

| Page | Who | What you can do |
|---|---|---|
| **Industries** | Master admin (industry admins see their own) | Add, rename, archive or restore industries. Open one to see its brands. |
| **Brands** | Master and industry admins | Add each brand under its industry: name, logo, colour and notes. Open a brand to manage its **Locations**, **People** and (Restaurants only) **Task Management**. Archive a brand to turn it off. |
| **Brand → Locations** | Admins | Add the brand's restaurants: name, city or town, province, address, postal code, phone, contact name and email, status and notes. Search, edit, archive or restore, and export to CSV. |
| **Brand → People** | Admins | Add the brand's owners, managers, supervisors and staff, give them a password, and choose the locations each one works at. Reset passwords and turn accounts off. |
| **Brand → Task Management** and **Brand → Inventory Management** | Main admin chooses the plan; admins turn modules on | The **main admin** first chooses what the brand has **taken** in each phase (the whole phase, only some modules, or not taken). Admins then turn the taken modules on at the brand's locations. A module the brand has not taken cannot be turned on anywhere. |
| **Brand → Corporate Panel** | Main admin adds it to the brand's plan; brand admins and the Corporate team use it | The third phase, next to Task Management and Inventory Management: head office's workspace for the brand. Scored corporate inspections with the brand's own checklist, corporate inventory and brand orders, marketing approvals, new location openings with the 153-task opening checklist, agreements and manuals, locations, and the **Corporate team** (area managers, directors...) with the access each person has. See below. |
| **Duty Board** | Managers (and supervisors who manage) | In **My modules → Duty Board**: every person at the location in a row, and the day's duties (checklists, cleaning tasks, temperature rounds, prep categories and duties written on the board) dragged onto the person who does them, for today or any of the next 6 days. Staff see **My duties today**. See below. |
| **People** | Admins | Everyone the admin runs, with industry and brand filters. Industry admins and brand admins are added here. |
| **Task Management** | Everyone | Phase 1, part of the Restaurants industry (not in the top menu). Admins open **Industries → Restaurants → a brand → Task Management** and turn modules on for the whole brand or location by location. Staff see **My modules**: only the modules turned on at their locations. |
| **Checklist** (module 1) | People at locations where it is on | Opening, closing, mid-shift and inspection checklists given to people by name, with times, photos, comments, initials or a signature, reminders and alerts, manager sign-off, a repair list and 30 days of records. Works without internet. See below. |
| **Prep Count Sheet** (module 3) | Kitchen managers, cooks given prep categories, owners and Corporate | Today's prep sheet with the par for that day of the week: On hand counts, Make and Pull worked out, urgent items first, cooks' and manager's sign-off, waste, shelf life and expiry alerts, recipes, status updates, 60 days of history and reports. Prep items can be uploaded from CSV, Excel or PDF. See below. |
| **Temperature Log** (module 4) | People at locations where it is on | Cooler, freezer, hot holding and sanitizer readings typed in by hand at set times, colours (Safe, Warning, Danger), re-checks, missed and late readings, manager corrections, the Repair List, 90 days of records and a PDF for the inspector. See below. |
| **Cash Out** (module 5) | People at locations where it is on | Cash outs, local purchases, wastage and staff meals. See below. |
| **Digital Order Sheet** (module 6) | Managers, staff given categories to count, owners and Corporate | Count on hand, order quantities from the pars in full cases, split cases and special orders, send, then place the order by hand with the supplier and enter their order number. Receiving with corrections, shortages and claims, invoice upload and checking, price alerts. Products and invoice lines can be uploaded from CSV, Excel or PDF. No supplier website is connected. See below. |
| **Inspection** (module 7) | Managers and supervisors (in-house), owners, Corporate and its inspectors (staff see the actions given to them) | Monthly in-house inspections on a phone (Pass, Needs attention or Fail, photos, no score), Corporate's unannounced surprise inspections scored by area with grade bands, ready-made templates, corrective actions with before and after photos, rankings, trend charts and reports. Works without internet. See below. |
| **Compliance Folder** (module 8) | People at locations where it is on | Certificates, licenses, safety services, insurance, GST/PST and year-end filings, and the corporate registry, each with its expiry or due date, status and reminders. See below. |
| **Emergency Contact List** (module 9) | People at locations where it is on | 2 to 3 ranked contacts for every service, one-tap Call, Text and Email, the service call log, and step-by-step emergency instructions for all staff, also offline. See below. |
| **Manuals Library** (module 11) | People at locations where it is on | Every manual, chart and guide in folders: read on phones and location devices, search the words inside, pin favourites, print (when allowed) with a footer and a poster QR code, and save manuals for offline reading. See below. |
| **Branding Orders** (module 12) | People at locations where it is on, and Corporate | Order branded and corporate-only supplies (packaging, equipment, gift cards, uniforms, printed marketing) from head office: sizes and colours, GST and PST, pickup or delivery, Corporate's approval, every step to the door, receipt with a signature, problems with photos, repeat orders and spending reports. See below. |
| **Marketing and Social Media** (module 13) | Managers and owners where it is on, Corporate and the social media team (staff see the promotions) | The 3-month promotion calendar with holidays and blackout dates, the post calendar with Corporate's brand check before anything is posted, the asset library, print and signage with quotes and proofs, special promotion requests, in-store displays with photos, results, the marketing budget and reports. See below. |
| **Shift Log & Team Chat** (module 14) | People at locations where it is on | Each shift's log with handover notes and manager sign-off, team chat channels, private chats, announcements with acknowledgement, tasks, flags, search and alerts. Messages can be written without internet. See below. |
| **Login Vault** (module 10) | People at locations where it is on | The location's logins and passwords, encrypted. Each location has its own vault; its owner chooses who can open it. See below. |
| **Inventory Management** (Phase 2, one module) | Staff count; supervisors also check deliveries and transfers; managers and owners run their location; Corporate sets brand products, recipes, targets and settings | Counts (weekly, monthly, quarterly), products with units and prices, prep and menu recipes with their cost, invoices typed in or uploaded, sales typed in or uploaded, Cash Out local purchases and wastage, transfers between locations, and actual against theoretical food cost with alerts and reports. No vendor platform or POS is connected yet. See below. |
| **Activity** | Admins | Every sign-in and every change: who made it, when, and the value before and after. |
| **My account** | Everyone | Change your own password. |

**All 14 modules are built (14 of 14):** Checklist, Cleaning Schedule, Prep Count Sheet, Temperature Log, Cash Out, Digital Order Sheet, Inspection, Compliance Folder, Emergency Contact List, Login Vault, Manuals Library, Branding Orders, Marketing and Social Media, and Shift Log & Team Chat.

### Industries and the three admin levels

The platform is set out as **Industry → Brand → Location**. The 52 industries to start with are
Restaurants, Realtors, Convenience Stores, Barber Shops, Tradespeople, Hotels, Gas Stations, Banks, Motels, Grocery Stores, Retail Stores, Cannabis Stores, Liquor Stores, Coffee Shops, Clinics, Daycare Centres, Pharmacy, Car Wash, Gyms and Fitness Centres, Dealerships, Warehouses, Property Management, Cleaning Companies, Logistics & Transportation, Senior Care Facilities, Schools and Colleges, Casinos, Auto Repair & Service Centres, Dental Clinics, Veterinary Clinics, Construction Companies, Manufacturing Plants, Agriculture & Farms, Laundromats, Self-Storage Facilities, Salons & Spas, Event Venues & Banquet Halls, Catering Companies, Security Guard Companies, Golf Courses & Country Clubs, Sports Complexes & Recreation Centres, Parking Management Companies, Marinas & Boat Storage Facilities, Funeral Homes, Home Care Agencies, Churches & Religious Facilities, Municipal Facilities & Recreation Departments, Public Transportation Companies, Waste Management & Recycling Companies, Child Activity & Learning Centres, Distribution Centres, and Printing & Packaging Companies. The master admin can add more, rename them, or archive the ones not used. A new
server version adds any industry missing from this list once; an industry renamed later is not
added back. The **Industries** page has a search box. Brands that were added before industries existed are put under **Restaurants**.

There are three levels of admin, so each industry and each brand can be run by its own people:

| Admin | Runs | Can |
|---|---|---|
| **Master admin** | The whole platform | Everything: industries, every brand and location, every person, the activity log and the saved data. The admin account from the Vercel settings is the master admin. Only a master admin can add another master admin or an industry admin for any industry. |
| **Industry admin** | One industry (optional: only if the master admin makes one) | Add and archive that industry's brands, their locations and people, turn modules on, add brand admins and more industry admins for the same industry. Sees nothing of other industries. |
| **Brand admin** | One brand | Edit the brand (name, logo, colour), add its locations and people, turn modules on, and add more brand admins for the same brand. Cannot add or archive brands. Signs in to the brand's own name, logo and colour. |

In the modules, all three act as **Corporate** for the brands they run. If an industry is
archived, its industry admins, brands and their people cannot sign in until it is restored.
Nothing is deleted.

**Task Management stays with Restaurants.** The 14 Phase 1 modules were built from restaurant
SOPs, so they can only be turned on for brands in **Restaurants**, and all Task Management data
stays there. A brand that has ever used a module cannot be moved out of Restaurants. Other
industries get modules of their own later, built from their own SOPs.

Task Management is not in the top menu. It sits inside **Industries → Restaurants** (shown first,
with a green **Task Management** badge). Each Restaurants brand has a **Task Management** tab:
- **By location**: each location shows how many of the 14 modules are on; **Choose modules** ticks
  them for that location.
- **By module**: each module card has **On at every location** / **Off everywhere** for the whole
  brand, plus a tick box per location.
- New brands and new locations start with every module off. When you add a location to a
  Restaurants brand, the module list opens straight away so you can tick its modules (or choose
  **Later**). The **Locations** tab also has a **Modules** button on each row.
- Turning a module off only hides it from that location's team. Nothing is deleted.

Brands in other industries have no Task Management tab. Staff, managers and owners see
**My modules** in the top menu: only the modules turned on at their own locations.

### Brand look and the portal's design
- **Themes:** every brand's portal has its colour and one of five themes: **Classic** (deep header in
  the brand colour), **Fresh** (white header with a colour line), **Bold** (dark header), **Soft**
  (gentle tints, round shapes) and **Sharp** (header in the brand colour, square corners).
- **The brand's owner or brand admin** opens **Brand look** (in the menu, on the home page and under My account) to
  upload the logo (PNG, JPEG or WebP; drag and drop works), pick a colour (colours taken from the
  logo are suggested, plus a palette and any colour of their own) and pick a theme. They can also
  add a **cover photo** (shown behind the greeting on the home page and on the sign-in page), a
  **tagline**, a **second colour** for highlights, and a **font**: Standard (Inter text with Plus
  Jakarta Sans titles, also the platform's own), Modern, Clean, Friendly, Strong, Elegant, Classic or Fresh (the fonts are kept with the app, under open font licences). The whole page
  shows the choice at once; the team sees it only after **Save the look**. Leaving without saving
  puts the saved look back. Every change is in the Activity log. Managers and staff cannot change it.
- Admins set the logo, colour and theme when they add or edit a brand.
- **Home page:** a greeting with the date, the brand and the person's locations, and each module as
  a big tile with its own icon.
- **On a computer** the menu is down the left side, with the logo at the top and the person's name
  and Sign out at the bottom. **On a phone** the menu is a bar at the bottom of the screen.
- **Browser tab:** shows the brand's logo (or its initials in the brand colour).
- **Every page** has the same kind of title: the module's icon, its name, then its location picker.
  Empty lists and modules that are not turned on show a short message with an icon.
- **Forms and pop-up windows:** each field's "(optional)" or example note sits on the same line as its
  name, so fields side by side line up. Pop-ups have a title bar in the brand colour, and their
  Save / Cancel buttons stay in view on long forms. On a phone a pop-up rises from the bottom of the
  screen.
- **Tables and lists:** people show with their initials; on a phone each row is a card with its name
  on top, the details in two columns and its buttons at the bottom. **Activity** is grouped by day
  (Today, Yesterday, ...) with an icon for each kind of change.
- **Admin pages:** the admin's home page opens with a welcome banner (what they look after). Each brand
  on the Brands page, and the top of each brand's page, shows that brand's own photo, colours, logo,
  font and tagline.
- **Sign-in page:** a device shows the logo, name, colour, cover photo and tagline of the brand last
  signed in on it (on a computer the photo fills the left half),
  with "Another brand?" to go back to the plain sign-in.

### The public website (/site)
A marketing page for anyone to see: `/site/` (for example https://between-the-buns-ruddy.vercel.app/site/).
It shows what the platform does for any kind of business (Task Management and Inventory
Management, worded for every industry), what we offer each group of industries (hotels, retail,
clinics, gyms and salons, warehouses, property, care and education, automotive, food), how it works
(industry, brand, location), the names of every industry on the platform with a search box (read
live, so an industry the master admin adds shows up; no count is shown), the price plans, questions
and answers, and a **Book a demo** form.

- **Prices** are in one place at the top of `static/site/site.js` (`PLANS` and `PLAN_NOTE`): per
  location per month in Canadian dollars, with a yearly price. They are example prices to change.
- **Book a demo** requests are kept and shown only to the master admin, on **Enquiries** in the
  menu, with a status (New, Contacted, Signed up, Closed). Each request is also **emailed** to
  info@onenetsolution.com (change it on the Enquiries page), with Reply-To set to the person, once
  the email settings are in Vercel (SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, EMAIL_FROM).
  Each request shows whether its email was sent. The request is kept even if the email fails. A hidden box catches robots, and one
  internet address can send 5 requests an hour.
- When www.onenetsolution.com is connected, the website can be made the domain's home page and the
  sign-in moved to its own address (for example app.onenetsolution.com).

### Example files for every upload
Every screen that takes an upload offers an **Example file** to download, with made-up rows to
replace: **Excel and CSV** everywhere, and **PDF** wherever a PDF can be uploaded. Keep the column
titles and the file reads back with no errors; an automatic test uploads every example, in every
format, and fails if any row needs a fix.

| Where | Excel | CSV | PDF |
| --- | --- | --- | --- |
| Prep Count Sheet: items and pars (the PDF is a printed sheet, items under their category) | yes | yes | yes |
| Checklist: an opening and a closing checklist (the PDF is a printed list) | yes | yes | yes |
| Cleaning Schedule: tasks (daily, chosen days, weekly, monthly, every few days) | yes | yes | yes |
| Temperature Log: coolers, freezers and hot holding units (new upload) | yes | yes | yes |
| Digital Order Sheet: products | yes | yes | yes |
| Inspection: template points | yes | yes | yes |
| Inventory: products, recipes, sales | yes | yes | yes |

When a location already has items (Prep Count, Order Sheet), the example is its own current list,
ready to change and upload again. Equipment named in a cleaning file that is not on the list yet is
added with the tasks. Units in a temperature file get their type and cooler / freezer / hot holding
from what is written (Walk in freezer, Bar fridge, Soup warmer); a unit already there is left as it
is. A value under an empty cell of a PDF table stays in its own column.

### Roles
| Role | Belongs to | Sees | Can |
|---|---|---|---|
| **Master admin, Industry admin, Brand admin** | The platform, one industry, or one brand | See above | See above |
| **Owner** | One brand | Their locations | The same as a manager at their locations |
| **Manager** | One brand | Their locations | Use the modules there, approve or send back cash outs, give the reason for a missing bill, change or delete entries |
| **Supervisor** | One brand | Their locations | Runs shifts. In Cash Out, the same as staff until the brand's SOP says otherwise |
| **Staff** | One brand | Their locations | Use the modules there: do cash outs, confirm handovers, and add purchases, wastage and staff meals |
| **Accountant** | One brand with the **full package** | The locations they are given | The Compliance Folder's **Tax filings** only, once the owner allows it: view and upload. No other module. |
| **Corporate inspector** | One brand | Every location of the brand, in Inspection only | Plans and does Corporate's surprise inspections, sees the brand's surprise inspections (never the in-house ones) and the planned ones for them or for any inspector, and is told when one is planned for them. Cannot change templates, settings or rankings, and sees no other module. |
| **Social media team** | One brand | Every location of the brand, in Marketing only | Makes the brand's posts and sends them to Corporate for approval, marks them scheduled and posted, enters their results, adds files to the asset library (Corporate approves them), and uses the platform logins an owner shares. No other module, and never a location's budget or quotes. |

The **full package** is a tick box on the brand (**Brands → the brand → Edit**). Without it, the
Accountant role cannot be given.

If a brand is **archived**, its people cannot sign in until it is restored. Nothing is deleted.

### Checklist
This follows the Between the Buns **Checklist Module SOP** (Opening, Closing and Mid-Shift).

- **Who does what.** Staff and supervisors see the checklists given to them and complete them.
  Managers also build, import, export and publish their location's checklists, give them to
  people, review and sign them off, and correct an entry (with a reason). Owners do everything a
  manager does at all their locations, and see the **Dashboard**. Admins are **Corporate**: they
  make **franchise templates** with **locked** critical items, which each location copies.
  Accountants have no access.
- **Checklists:** Opening, Closing, Mid-shift, Inspection or Other, in sections (Kitchen, Front
  counter, ...). Each task is a tick, a number (for example a temperature with a lowest and
  highest value), Yes or No, or a choice from a list. A task can be **critical**, need a
  **photo** or a **comment**, have instructions, open a manual from the Manuals Library, or open
  Cash Out or the Wastage Sheet. Build it on the screen, or **import** it from Excel, CSV or a PDF
  (a preview comes first; the blank Excel and CSV templates are on the import page). Drag tasks
  to change the order. Checklists are saved as a **draft** and **published**; each publish is a
  new version, with the list of what changed.
- **Franchise templates:** a location copies a template with **Copy to this location**, then adds
  its own tasks. A manager can change or remove a locked item only by writing a reason; the admin
  sees every one under **Locked items**. When Corporate updates a template, the location's copy
  shows **Bring in the changes** (its own tasks stay).
- **Giving it to people:** **+ Give it to someone**: the whole checklist or some sections, the
  days it repeats, the start time and the due time. Times are the location's own (from its
  province), and a **business day ends at 4 AM**, so a closing checklist finished after midnight
  counts for its night. **Cover a day** gives one day's checklist to someone else.
- **Completing it:** each task is **Done** or **Not done** (there is no "not applicable").
  Not done needs a comment, and so does a number out of range. Photos (up to 6 a task) are made
  smaller on the phone first. **Repair needed** puts the task on the **Repairs** list and tells
  the managers. Critical items are at the top. To submit, the person adds their **initials or a
  signature**. Every change keeps the time and the name.
- **Without internet:** a checklist opened on the phone keeps working with no internet: answers,
  photos and the submit are kept on the device and sent, in order, when the internet comes back.
  The page says what is still waiting. Signing out with unsent work asks first, and removes it.
- **Statuses:** Not started, In progress, Complete, Complete with issues, Overdue, Missed (not
  submitted by 4 AM) and Sent back. Managers see **Today** for the location, then **Sign off** or
  **Send back** (with a reason) each submitted checklist. Not done, out-of-range and repair items
  are shown at the top.
- **Reminders and alerts:** a reminder before the due time (30 minutes unless changed) and, if
  chosen, again while it is not started; **Overdue** to the person and the managers; to the
  owner if it is still not done an hour after the due time (both can be changed per checklist);
  and **Missed**, **Not done critical item**, **Complete with issues** and **Repair needed** to the
  managers. People are also told when a checklist is given to them or taken off them, or sent
  back; locations when a template they copied is updated; and Corporate when a locked item is
  changed. Alerts always show in the app under **Alerts**. They go by **email** and **text
  message** too once those are set up (DEPLOY_VERCEL.md, step 12). Each person can choose how
  they are told; a manager sets the location's choice under **Settings**.
- **Inspections:** an inspection task can have **points**; Done earns them, and the record and
  the Dashboard show the score.
- **Records:** kept for **30 days**, with photos and comments, then removed by themselves (a photo
  on a repair that is still open stays until it is fixed). Managers download records as Excel,
  CSV or PDF, and any checklist or completed checklist as a PDF. Checklist photos count in the
  **Photos and files** total of the Saved data card.
- **Activity:** every publish, assignment, submit, sign-off, correction and locked-item change is
  in the Activity log.

**Not included yet:** a
checklist task that opens the previous shift's handover note in the Shift Log. The **Repairs**
list lives in the Checklist for now; the Shift Log can add to it.

### Cleaning Schedule
This follows the Between the Buns **Cleaning Schedule Module SOP**.

- **Who does what.** **Managers** (and owners and Corporate) list the location's equipment and
  areas, make the cleaning tasks (how often, the time it is due, who does it, the product, the
  steps, a "what clean looks like" photo, whether a before or after photo is needed, and whether
  it is **critical**), review finished tasks, and keep the Repair List. **Staff** see **My cleaning
  tasks** in order of the time they are due. **Supervisors** see the whole day. **Owners** and
  **Corporate** see every location on **All locations**. How-to **videos** (a short clip or a
  link) are added by owners and Corporate only.
- **Doing a task.** Open it, take the before photo, clean, take the after photo (side by side),
  then **Done**, or **Not done** with a reason. The time comes from the system and cannot be typed.
  A low supply can be noted on the way; it goes to the manager and is kept for the future Order
  Sheet. A manager can **Approve** it, **Send it back** (it must be done again today), **Correct**
  it with a reason (the old answer is kept), or give it to someone else for today only.
- **Statuses:** Not started, In progress, Done, Not done, Overdue (past its time) and Missed (not
  done when the day ends at 4 AM). Reminders go before the due time; overdue tasks go to the
  manager, and to the owner after the minutes set under **Settings**. A critical task not done
  tells the manager at once.
- **Problems.** Anyone can **Report a problem** with a photo or a short video. A cooler or freezer
  that is not cooling is marked as a **food safety risk**, with what to do right away. The screen
  shows **who to call** (the recommended company for that kind of problem from the Login Vault,
  with the Emergency Contacts as a backup) and sends the problem to the **Repair List** (the same
  list as the Checklist's). Calls made and the service report photo are kept on the repair. A
  repair still open after the set number of days is sent to the manager and the owner.
- **Try to fix it with AI.** Optional: it works only once an AI service key
  (`ANTHROPIC_API_KEY`) is added in Vercel (DEPLOY_VERCEL.md, step 17). It gives one simple, safe
  step at a time; it never asks staff to open panels, touch gas, wiring or refrigerant, and tells
  them to stop on a gas smell, smoke, sparks or water near electrics. If the steps do not work, the
  problem goes to the Repair List with the conversation attached. Managers can turn it off, or
  require their approval first. Without the key the button is hidden and problems go straight to
  the Repair List.
- **Checklists.** A checklist task can be linked to a cleaning task: staff tap **Open the cleaning
  task**, take the photos there, and it is ticked on the checklist by itself (one record). The
  checklist's links can also open **Report a problem** and **Today's cleaning tasks**.
- **Corporate templates.** Corporate keeps franchise-wide cleaning tasks; managers copy them, and a
  Corporate video shows wherever the template is used. Tasks can also be imported from Excel, CSV or
  PDF. A PDF laid out like the example file is read column by column. Any other PDF is read as a
  printed list: a heading such as Daily, Weekly or Monthly sets the repeat of the lines under it,
  any other heading is the equipment or area, and "(critical)" after a line makes it critical.
  Tasks from a list are due at 22:00 (weekly ones on Monday, monthly ones on the 1st) until changed.
- **Records:** kept **30 days**, with filters and Excel, CSV and PDF exports. Photos of repairs that
  are still open are kept until they are resolved. The coolers and freezers listed here are
  suggested by name when a unit is added in the Temperature Log.
- Photos need the internet: there is no offline mode for cleaning tasks.

### Temperature Log
This follows the Between the Buns **Temperature Log Module SOP**, sections 1 to 17. Every reading
is **typed in by hand**. There is nothing for Bluetooth probe thermometers, temperature or
humidity sensors, or label printers: those optional parts of the SOP (sections 18 and 19) are
left out on purpose.

- **Set-up (managers).** List the **coolers and freezers** (single door, double door, line cooler,
  chef base, walk-in cooler, chest freezer, walk-in freezer, or a custom type), the **hot holding**
  units (steam table or hot well, hot holding cabinet, heat lamp or hot pass, soup or sauce warmer), and the **sanitizer
  stations** (three-compartment sink, sanitizer bucket, dish machine) with the sanitizer used.
  Set the **three reading times** (Opening 8:00 AM, Middle of the day 2:00 PM and Closing 9:00 PM to
  start), the window to finish (30 minutes), and under **Duties** who takes each reading on each day
  of the week and which units and stations they check. A time with nobody given to it includes
  every unit and station, and anyone at the location can do it. A unit removed or replaced is
  **deactivated**, never deleted, so its history stays. Two active units never share a name.
- **Ranges (the owner).** Coolers: Safe 0.0 to 3.9 °C, Warning at 4.0 °C (or below 0.0 °C), Danger
  above 4.0 °C. Freezers: Safe -18.0 °C or colder, Warning up to -15.0 °C, Danger above that.
  Hot holding: Safe 60.0 °C or hotter, Danger below 60.0 °C (the owner can add a warning band, like
  57.0 to 59.9 °C). Only food kept hot for service is logged, not cooking temperatures.
  Sanitizer: Safe 200 ppm or more, Warning 150 to 199, Danger below 150. The freezer range and the
  sanitizer warning band are the SOP's suggested starting points; the owner can change them per type
  of unit. Changing a station's safe level also needs the owner.
- **Taking readings (staff).** **My duties** shows each reading time given to you. Type the
  temperature in °C with one decimal (like 3.5 or -18.2) and the sanitizer in ppm; the colour shows
  as you type. A **Warning** or **Danger** reading needs a comment with what was done, and shows what
  to do (close the door properly, move the food, adjust the setting, call for repair, remix the
  sanitizer). A yellow temperature is **taken again after 30 minutes**; a sanitizer reading that is
  not Safe is taken again right away. Readings can be entered from 30 minutes before the time. One
  not entered by the end of the window shows as **Missed** and the manager is told; it can still be
  entered as **Late** (with a comment) for up to 36 hours. The time comes from the system and cannot
  be typed.
- **Alerts.** Danger temperatures and sanitizer problems go to the managers at once; Warnings go to
  the managers. The owner can also be told of every Danger temperature (a setting). Missed readings,
  re-checks not done, and repairs still open after the set number of days are sent too. Alerts show
  under **Alerts** and go by email and text once those are set up.
- **Managers** see the whole day, give a reading time to someone else for today, add follow-up
  notes, and **correct** a value typed wrongly, with a reason. The original value stays on the record
  next to the correction, and it is in the Activity log.
- **Repair List.** A reading tagged **Repair needed** goes to the same Repair List as the Checklist
  and the Cleaning Schedule, with who to call (from the Login Vault's service contacts). It is
  resolved with a photo of the work done.
- **Records:** kept **90 days**, read-only, with filters by date, unit or station, and colour
  (missed readings included). **Inspector report:** a PDF of the chosen dates and units, with the
  ranges, every reading, comments, corrections and photos, to download or share. Each report made is
  logged.
- **All locations** (owners and Corporate): Danger, Warning and Missed readings at each location,
  today and over 7 days, open repairs, and units that keep showing yellow or red.
- The Checklist's **Temperature Log** link opens this page for its location.
- Photos need the internet: there is no offline mode for readings.

### Prep Count Sheet
This follows the Between the Buns **Prep Count Sheet SOP and Developer Specification** (version
1.1). There is **no link to a POS**: the SOP leaves which POS, and what it would exchange, as an
open question.

- **Items (kitchen managers).** Each prep item or freezer pull has a category (Sauces, Vegetables,
  Freezer pull…), a station or storage place, a unit (quarts, pans, lbs), an optional second unit to
  count in (for example pans of 4 quarts), a batch size to round up to, a **shelf life** (every prep
  item needs one, like 3 days or 48 hours), an Urgent flag and a **par for each day of the week**.
  An optional recipe chart (ingredients, method, yield) opens from the sheet. A removed item is made
  inactive: past sheets keep it. **Upload a list** reads the items from a **CSV, Excel (.xlsx) or
  PDF** file (titles like Item, Category, Type, Station, Unit, Shelf life, Batch size, Urgent, Mon …
  Sun, or one Par column); the manager checks every row on a preview before anything is saved, and
  items with the same name are updated. A scan or a photo cannot be read. A template (with three
  made-up examples) can be downloaded.
  **Printed prep sheets (PDF).** Each word is read where it sits on the page, so a printed sheet keeps
  its categories: several lists side by side (Produce | Unit, Sauces | Unit, Freezer pull) take their
  category from their title; a group name on a line of its own (bold, CAPS, "Sauces:", "-- Dairy --",
  "2. Dry goods") starts a new category; a Category column written only on the first item of a group
  carries down (CSV and Excel too); a value under an empty cell stays in its own column; titles
  printed again on the next page are skipped; a name that wraps onto a second line is joined. Items
  under Freezer pull are pulls, the rest prep items. A category spelled like one already on the list
  takes its spelling (SAUCES -> Sauces). Short units are written out: 1/6 S = 1/6 shallow pan,
  1/9 D = 1/9 deep pan, por = Portion (hotel pans from full to 1/9, shallow or deep, are offered when
  typing a unit). A name in the file twice (Turkey under Meats and Freezer pull) gets its category
  added. The check screen groups the rows by category: rename a category, change the type, unit,
  shelf life or par of any row, or fill the empty units, shelf lives and pars of a whole category at
  once; a row that still needs a unit or shelf life cannot be ticked. Make or Pull each day = par -
  on hand.
- **Duties.** Each category is given to one cook or to several for the day (Produce to Sam, Sauces to
  Kim and Sam): everyone on a category sees its items and any of them can sign them off; one cook can
  have several categories. The Duties page shows it by category (add or take off people) and by
  person (who has what, and with whom), and warns about a category nobody has. The next day starts
  with the same people.
  A change shows on the sheet at once and the cook is told. **Move their work** hands everything
  open from someone away or leaving to someone else. Managers always count **On hand**; a cook needs
  the manager's OK (recorded with who and when).
- **Today's sheet** is made automatically 2 hours before prep starts (none on a closed day). Cooks
  see only their own categories, never the par. They type **On hand**, and the app shows **Make** (or
  **Pull** for the freezer): par minus on hand, never below zero, rounded up to the batch. A different
  quantity needs a reason (a large event). After prepping, the cook enters what was made and **signs
  off** their own task; a prep item's **expiry** is then worked out from its shelf life. A count far
  above the par, or a prepped quantity far from the plan, shows a warning.
- **Managers** see every line with the par, a dashboard (done, pending, urgent, not started,
  overdue, below par, by person), change today's par or the Urgent flag or who does an item (today
  only), mark an item **Not counted** with a reason, reopen a task or the sheet with a reason, and
  **sign off the sheet** once everything is counted and done. Notes under the sheet keep the author
  and time. **Print** gives a PDF (pars only on the managers' copy).
- **Waste and expiry.** Waste is recorded with a quantity and reason (expired, spoiled, dropped,
  over-prepped, other). Items expiring within 24 hours and expired items show at the top and are
  sent as alerts; an expired batch is cleared only by recording it as waste.
- **Alerts and status updates (settings per location).** Status updates every 15, 30, 60 or 120
  minutes or once at the end, during the prep hours of each day, with the full summary, urgent items
  or overdue tasks only, to the chosen managers; in the app, by email and by text message once those
  are set up. Optional alerts for urgent items not started, overdue tasks and a sheet not signed off
  at closing, with escalation to the owners or a chosen person.
- **History and reports.** 60 days of sheets with filters, completion and on-time sign-off, prep by
  day, waste by item, reason and cook, and **pars to review** (items often at or above par, or at
  zero). CSV export. Sheets older than 60 days are removed.

### Digital Order Sheet
This follows the Between the Buns **Digital Order Sheet SOP**. **No supplier website is connected**
(not GFS or any other): the order is counted and reviewed here, the manager places it **by hand** with
the supplier (on their website or by phone), then types the **supplier's order number** in. A link
to the supplier can be added later, once there is a process for it. There is no POS link either.

- **Products (the owner and Corporate).** Name, category, the supplier's item code, the supplier,
  what it is counted in, how many in a case, whether it may be ordered as a **split case**, and
  whether it is a **special order** or **drop-ship**. Only the owner or Corporate adds, renames or
  removes a product (removed products stay on past orders). **Upload a list** reads the products from
  a **CSV, Excel (.xlsx) or PDF** file (for example a printed order guide); every row is checked on a
  preview first, and products with the same item code or name are updated. Managers ask for changes
  with **Ask the owner**. **Pars** are set by managers, owners and Corporate; staff never see them.
- **Counting.** A manager starts an order (one at a time). Staff count the categories given to them
  under **Settings**; managers count everything. The order quantity is **par minus on hand in full
  cases, rounded up** (single units when a split case is chosen, with a reason). The last order, what
  was received and the last price show beside each product, and a product short on the last order is
  flagged. A manager can change a quantity with a reason.
- **Sending.** **Send the order** locks it (the managers are told, and the owner too if chosen). Then
  place it with the supplier yourself and **enter the supplier order number** and the delivery day.
  **Print the order** or download it (CSV), sorted by item code, to place it. A sent order can be
  **reopened** by a manager, the owner or Corporate, with a reason, until it is received.
- **Receiving.** Enter what came for each product, with what was wrong (missing, short, damaged,
  substituted), a note and photos; **Delivery received** closes it (everything not changed counts as
  received in full). A delivery after the delivery day is marked **late**. **Shortages** go to the
  owner and Corporate and onto the **Claims** list until the credit is received. **Special and
  drop-ship** items stay open until they arrive; if not received within 14 days (a setting), the
  manager and owner are told.
- **Invoices.** Upload the invoice on the day of delivery (a PDF or a photo of each page); it is kept
  with the order. Its lines are **read from the invoice PDF**, from a **CSV or Excel** file from the
  supplier, or **typed in**. A photo cannot be read: its lines are typed in and the invoice is
  **flagged for review**. Saving checks the invoice against the order by item code: quantities that
  differ, products not ordered, and products ordered but not invoiced. If the invoice is not uploaded
  and checked within **48 hours** of the delivery, the manager is reminded.
- **Price alerts.** A price that moves more than **5%** (the owner's setting) from one invoice to the
  next goes to the owner and Corporate, with about how much it adds to an order; the owner accepts it.
- **Records.** Orders and invoices of the last **3 months** show by default, with filters and CSV
  export; older ones are **archived, never deleted**, and shown with **Include the archive**. **All
  locations** (owners and Corporate) compares each location's orders, late deliveries, shortages,
  claims, missing invoices and price alerts.
- Low supplies noted in the **Cleaning Schedule** show on the managers' page as a reminder.

### Brand plans: what a brand has taken
The Restaurants industry has **2 phases**: Task Management (14 modules) and Inventory Management (1
module). Only the **main admin** decides what each brand has taken, on the brand's **Task Management**
and **Inventory Management** tabs: **The whole phase**, **Only some modules** (tick them) or **Not
taken**, then **Save the plan**. Tick **Also turn the added modules on at every location now** to switch
them on everywhere at once; otherwise admins choose the locations as before.
- Modules not taken show **Not taken** and cannot be switched on at any location.
- Taking a module away from a brand also turns it off at every location of that brand (nothing is deleted).
- Brands that were already using modules before plans existed keep them: those modules count as taken.

### Duty Board
For managers to give out the day's work before the shift. Open **My modules → Duty Board** (or go to
the location's board from the card at the top of My modules).
- **Today** and the next **6 days** across the top. Past days (up to a week back) can be looked at, not changed.
- **Not given yet** on the left, then one row per person at the location. **Who is working** puts that
  day's team first; everyone else is under **Not working**.
- **Drag** a duty onto a person (on a phone, drag by the ⠿ handle), or **tap** it and pick the person.
  Near the edge of the screen the page scrolls while you drag.
- What can be given out: **checklists** (opening, closing…), **cleaning tasks**, **temperature rounds**
  (morning, middle of the day, closing) and **prep categories** (produce, sauces…), for the modules
  turned on at the location, plus **duties written on the board** (Add a duty: "Mop the walk-in").
  Moving a module's duty changes it in that module, and the person is told there.
- A checklist with nobody on that day asks for its start and due time, and is given for that day only.
- Cleaning tasks and temperature rounds always need a person. Finished, missed or started duties are locked.
- **Copy board duties from another day** copies the written duties (not the module duties).
- Everyone sees **My duties today** on My modules and ticks written duties **Done**.
- The Digital Order Sheet counters are not on the board.

### Inventory Management and Food Cost (Phase 2)
Phase 2 sits **next to Task Management** under the Restaurants industry, with **one module**:
Inventory Management. It is turned on per location like the Phase 1 modules (**Industries →
Restaurants → a brand → Inventory Management** tab).

**Not connected yet, on purpose:** vendor platforms (GFS or any other), emailed invoices, POS
systems, reading invoice photos, and phone push notifications. Everything works by **typing in or
uploading a file** (CSV, Excel or a PDF with text). The code keeps a place for these connections
(`app/inventory_connectors.py`): today only "manual" exists, and a vendor set to any other connection
is refused with "not set up yet".

- **Products.** Brand products (Corporate) and a location's own products (its managers): vendor,
  item code, what it is bought in and counted in (case of 10 kg, counted in kg), price, storage area,
  critical and high-cost items, pars by weekday and safety stock. Upload a list (CSV, Excel, PDF),
  download a template or an export, or copy the Digital Order Sheet's products. Every price change
  is kept with its date.
- **Recipes.** Prep recipes (a sauce) and menu recipes (a cheeseburger) with their cost, cost % and
  margin from today's prices. A change makes a new version; the food cost uses the version of the
  day sold. Vendor certificates with expiry dates.
- **Upload recipes from a PDF.** On **Recipes**, **Upload prep recipes** or **Upload menu recipes**
  reads a PDF of recipe cards or a recipe book (several recipes in one file): each recipe's name,
  lines like "Yield: 4 L", "Category: Sauces", "Menu price: $12.99", "PLU: 101", the ingredients
  with their quantities ("Mayonnaise 2 L", "150 g ground beef", a table with Ingredient, Qty, Unit and
  Trim %), and the method, which goes into the recipe's notes. An Excel or CSV list with one row per
  ingredient (the template) works too. Each ingredient is matched to a product or a prep recipe by
  its name; the manager checks every recipe, fixes the matches, the quantities and how much it makes,
  and leaves lines out ("Salt to taste"), then saves. All the ticked recipes are saved, or none. A
  recipe that is already there gets a new version. A scan or a photo has no text and cannot be read.
  Add the products first, and the prep recipes before the menu recipes that use them.
- **Deliveries.** An invoice is typed in, or read from a CSV, Excel or text PDF file (a photo is kept
  and its lines typed in). Each line is checked against the delivery (received, short, wrong,
  damaged, substitute). A manager posts it: the quantities received go to Purchases, price changes
  raise an alert, and short or damaged lines make a **credit request** with the email text to copy.
- **Sales.** No POS is connected: type in each day's total, or item by item, or upload the POS
  sales report (CSV, Excel, PDF; template provided). Each sold item (and modifier) is matched once to
  a recipe; items not matched are listed.
- **Cash Out.** Local purchases from Cash Out are given a purchase category (and product). Wastage
  and staff meals are linked to a product or prep item (same names link by themselves) and valued
  at current cost.
- **Counts.** Weekly (critical and high-cost items), monthly and quarterly (with a second counter),
  in storage-area order, saved as you type and **kept on the phone without internet**. Counts far
  from expected need a reason; corrections after submitting need a manager and a reason, and keep
  the old value. Only the location's owner or manager approves.
- **Food cost.** Opening stock + purchases + transfers in − transfers out − closing stock = food
  used; against net sales for the actual %, and against the recipes for the theoretical %. The
  difference is split into waste, extras (recorded with a reason) and what is not explained, by
  product and category, against the targets Corporate sets.
- **Transfers** between locations at the sender's cost; the receiving location checks them in.
- **Alerts** (stock that does not add up, extra use, price changes, deliveries, over target, low prep
  yield) go to the managers in the app and by email once email is set up; each is closed with what was
  done. **Reports** in CSV, Excel and PDF. A **suggested order** from use and pars can be shown and
  downloaded; it is not sent anywhere.

### Cash Out
This follows the Between the Buns Cash Out SOP.
In Cash Out, **owners and managers** approve and delete; **supervisors and staff** enter.
- **Count the till** by bill and coin ($100 down to 5¢). The totals add up by themselves.
- **Expected cash** = float + cash sales − driver fees and tips − cash purchases from that till that day.
  **Over/short** = counted − expected. It shows **green** when exact, **yellow** up to the
  manager's limit ($2 unless changed), and **red** above it. A red one needs a comment before it
  can be submitted. A submitted cash out keeps the limit it was counted under.
- **Set-up (managers, per location):** the float (when set, staff cannot change it), the
  over/short limit, the list of tills (staff pick one), the drivers, other items to count
  (gift cards, coupons…) with the number expected, whether the owner is told about red ones,
  whether a second person checks the safe deposit, how many hours before the owner hears that a
  cash out is not approved (24 unless changed), and who does each cash out on each day of the
  week. Every change is in the Activity log.
- **Alerts** (in the app and by email/text where set up): red over/short → the manager (and the
  owner if ticked); an open ticket → the manager; the incoming person questions the count → the
  manager; no end-of-day cash out for a till by the end of the business day (4 AM) → the
  manager; submitted but not approved after the set hours → the owner (the manager if there is
  no owner). Each alert is sent once.
- **From the last shift:** the Cash outs page shows who does today's cash outs, open tickets not
  settled yet (anyone at the location closes one, saying how it was settled), and the last cash
  out of each till with its handover note and photos.
- **Safe deposit:** ticking "Cash put in the safe" stamps who and when. When the second check is
  on, someone other than the counter taps "I checked the safe deposit".
- **Photos:** up to 4 on the comments, the handover note and each wastage entry.
- **Corrections:** a manager can **Correct** a submitted or approved cash out, and change anyone's
  purchase, wastage or staff meal. They must say why. The original values are kept and shown
  as "was X → now Y" with the manager's name, time and reason.
- **All locations** (managers and owners): over/short, red ones, waiting and late approvals,
  questioned handovers, open tickets, wastage, staff meals and purchases for each location.
- **Flow:** draft → **submitted**, which locks it → the manager **approves** it, or **sends it
  back** with a note saying what to fix.
- **Handover:** the incoming person (not the one who counted) accepts the cash out or questions it, with a reason.
- **One end-of-day cash out** per till per day. Shift changeovers can be as many as needed.
- **Local purchases:** a photo of the bill is required. The photo is taken on the phone and made
  smaller before it is saved. If there is no bill, only a manager can save it, with a reason.
  Cash purchases are taken off the expected cash automatically.
- **Local purchases** also record **who bought it** (the person entering it unless changed).
- **Wastage:** pick the item from the Order Sheet product list, or, with Inventory Management, from
  the products and the menu. The cost is filled in from the last price paid or the recipe
  cost. An item not on the list can be typed in. Reasons: dropped, expired, spoiled,
  overcooked, wrong order, customer return, made too much, other.
- **Staff meals.**
- Staff can change their own purchases, wastage and meals for 24 hours. After that, only a
  manager can. Every change is in the Activity log.
- **Kept for at least 2 years.** Cash outs, purchases, wastage, staff meals and bill photos are
  never erased by the system. A manager can **remove** an entry (with a reason), which only hides
  it from the lists and totals; under **Show removed** a manager sees who removed it, when and
  why, and can **put it back**. An approved cash out can only be removed by an admin. The rule is
  `KEEP_YEARS` in `app/cash.py`. Nothing is cleared after 2 years either.
- The lists show anything waiting for a manager, anything red, and anything waiting longer than the set hours.

### Inspection
This follows the Between the Buns **Inspection Module SOP**.

- **Who does what.** Admins are **Corporate**: they keep the templates and the settings, plan and
  do surprise inspections, see every inspection and every location side by side, and publish the
  rankings. A **Corporate inspector** (a login made under **People** with that role) plans and
  does surprise inspections for every location of the brand, in Inspection only. **Managers and
  supervisors** do the location's own (in-house) inspections, as each template allows (*Managers
  only*, *Supervisors only* or *Managers or supervisors*). **Managers and owners** see every
  inspection of their location, make and close the corrective actions, write the action plan
  after a poor surprise inspection and see the reports. **Owners** view; they add their own
  in-house templates only if Corporate allows it. **Supervisors** see their own inspections.
  **Staff** see only the corrective actions given to them.
- **In-house inspections:** done on a phone, point by point: **Pass**, **Needs attention**,
  **Fail** or **N/A**, with photos and comments (required where the template says so; a photo
  for every Fail if ticked). No score, no percent and no ranking. A template can be **due every
  month** (by the day Corporate sets; reminders before it, and an alert to the managers and
  owners when it was not done). It must be finished within **24 hours** of starting, or it
  expires. The person types their **full name** to submit; the date and time are recorded.
- **Surprise inspections:** Corporate starts one now or **plans** it for a date and time. A
  planned or unfinished surprise inspection is **never shown to the location**; the location
  sees the result once it is submitted. Each area gets a score from its points and weights, the
  total gets a **grade band** (90 Excellent, 80 Good, 70 Needs improvement, below that Failing;
  Corporate can change them), and a failed **critical point** either caps the score (at 79%) or
  fails the whole inspection, as the template says. Every failed point becomes a corrective
  action. Below **70%** the location must send an **action plan** with a follow-up date
  (Corporate can also ask for one after any inspection). The result shows the franchise average
  and the best score of the last year. A **follow-up** inspection covers just the points that
  failed or needed attention.
- **Nothing is changed after submitting.** A manager (in-house) or Corporate adds a
  **correction** with a reason; it can correct one point's answer, and the old answer stays in
  the note.
- **Templates:** 9 ready-made ones from the SOP. *Full restaurant inspection* is used for
  surprise inspections and *Food safety and cleanliness* is the monthly in-house one; the other 7
  are kept for reference until Corporate chooses to use them. Areas and points, each with its
  answer type (Pass/Needs attention/Fail, Yes/Partial/No, a rating from 1 to 5, or a number with
  its range), critical, photo and comment rules, points and weight, *what good looks like* with
  an example photo, and a link to a manual in the Manuals Library. **Every save is a new version**;
  inspections keep the version they used. **Copy and edit**, **lock** critical points or a whole
  template, **import** from Excel, CSV or PDF (a PDF like the example file is read column by column; any
  other PDF as a printed list, headings as areas and lines as Pass / Needs attention / Fail points),
  and **export** to Excel, CSV or PDF. A template can also be added to a checklist (Checklist
  module).
- **Corrective actions:** given to a person with a due date and a priority; they are told. They
  add a comment and an **after photo** when it is fixed; a manager **closes** it (or reopens it).
  Overdue actions are sent to the managers and owners. An action can go to the **Repair List**
  or onto a checklist (Checklist module).
- **Photos** are time-stamped (the phone's time and the server's), are never deleted while the
  inspection is kept, and the same point can be compared **over time**.
- **No internet:** an inspection in progress is kept on the phone. Answers and photos are sent
  by themselves when the phone is back online; submitting needs the internet.
- **Rankings** (off until Corporate turns them on): from **scored surprise inspections only**
  (never in-house ones or follow-ups), by month, quarter or year, with a minimum number of
  inspections, most improved, best score and a reward for the top location. Corporate chooses
  what each location sees (the full ranking, the top locations, only its own position, or
  nothing) and publishes it, or lets it publish itself at the end of each period.
- **Reports:** every location side by side, charts of the surprise scores and each area over
  time, and the in-house points that needed attention each month; inspections and actions as
  Excel or CSV, and each inspection as a PDF with its photos.
- **Alerts:** in the app (the **Alerts** tab), and by email once the email settings are added
  (DEPLOY_VERCEL.md, step 12). Corporate's alerts also go to the addresses under **Settings**.
- **Records:** inspections, answers, photos, actions and rankings are kept for **2 years**, then
  removed by themselves. Templates stay.

### Login Vault
This follows the Between the Buns **Login Vault SOP**. Every password is encrypted before it is
saved (AES-256-GCM, with the `VAULT_KEY` setting), and nobody can read it from the database.

**Every location has its own vault.** Nobody sees another location's vault, except the admins.

| Who | In a location's vault |
|---|---|
| **Owner of the location** | Always has access. Adds, changes, turns off and deletes logins; chooses who else has access (**Who has access**); sees old passwords, alerts and the activity log; keeps the service contacts and devices; downloads the list; works through the leaving checklists. |
| **People the owner ticked** | Any manager, supervisor or staff member who works at that location and whom the owner ticked in **Who has access**. They see every login of that location (not the turned-off ones), reveal and copy passwords, and see the service contacts and devices. They cannot add, change or delete anything. |
| **Everyone else at the location** | Cannot open the vault. They see a note telling them to ask the owner. |
| **Admin** | Every location's vault, with everything an owner can do. Also sets the service contacts for every location of a brand. |
| **Accountant** | Never the vault. |

- **No authenticator:** signing in to the app opens the vault. The app signs out after 30
  minutes without use (`IDLE_MINUTES`).
- **Who has access:** the owner ticks people and clicks **Save access**; it applies at once.
  When the owner takes someone's access away, the vault offers to start the leaving checklist.
- **Reveal and copy:** every reveal and copy is in the activity log (never the password itself).
  A copied password is cleared from the clipboard after 30 seconds.
- **Each login holds** the username, password, website or app, link, the account's email and
  phone, where sign-in codes go and who has that phone, the provider's support number, the
  account number, notes and a photo (for example the label on a tablet).
- **Password history:** old passwords are kept, encrypted, and the owner can open them.
- **Reminders:** "Change password" after the number of months chosen per login, and
  "Renewal soon" 30 days before a renewal date. Both also show under **Alerts**.
- **Someone left:** when an admin turns off an account, takes away a location, moves someone to
  another brand or lowers their role, their access ends at once. If they had access, a
  **leaving checklist** lists every login of that location with a password, to be changed within
  24 hours (the owner can change this). Logins whose sign-in codes go to that person are listed
  too. The owner can also start one by hand. The owner is alerted when it starts and if it is late.
- **Service contacts:** who to call for each kind of problem (internet, POS, alarm and so on),
  for every location of the brand (set by an admin) and for one location (set by its owner).
  Where **Emergency Contact List** is on, this tab shows that module's contacts instead, so each
  company is entered once.
- **Device list:** tablets, phones, computers and terminals at the location, and the logins used
  on them.
- **Turn off, not delete:** a login that is no longer used is turned off and stays on record. Only
  the owner (or an admin) can delete one for good, by typing its name.
- **Download list** (CSV) has every login's details **without any passwords**.
- **Starter list:** 16 blank logins from the SOP (banking, delivery platforms, POS, internet and
  so on), for a new location.

**Not included:** an authenticator or text-message codes (left out on purpose), alerts by email
or text (alerts are shown in the app, under **Alerts**), and links from the cleaning schedule,
which will come with that module.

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

### Emergency Contact List
This follows the Between the Buns **Emergency Contact List SOP**.

- **Who sees what.** All staff see the **911 banner**, the **Emergency steps** and the after-hours
  "who to call first" list. The **contact list** is for owners, managers, supervisors and the
  staff a manager ticks as **assigned supervisors** (Settings tab). Managers add, change and
  reorder contacts; owners also add categories, columns, the landlord note and the after-hours
  list. Admins are **Corporate**: franchise-wide defaults, categories and columns for every location
  of a brand. Accountants have no access.
- **Categories:** the SOP's 14 (plumber, HVAC and refrigeration, electrician, handyman, roofing,
  hood cleaning, fire safety services, grease trap, used oil, pest control, linen, garbage,
  internet, security) and the additions (power, gas and water utility lines, landlord or property
  manager, insurance claims line, locksmith and glass, water damage and restoration, snow removal,
  POS, debit machine, delivery platforms, phone provider, health inspector, fire department
  non-emergency, corporate support). Owners and Corporate can add more.
- **2 to 3 ranked contacts** in each: Primary, Backup 1, Backup 2, with main and after-hours
  phones (each with a label), email, hours, how fast they come, account (or policy) number,
  service area and notes; landlords also have the building address and the lease reference. At
  least one phone or email is needed. Move contacts up or down to change the call order.
- **Franchise-wide defaults** (set by an admin) show at every location below the location's own
  contacts, until the location hides one and adds its own. Owners are told when a default changes.
- **One tap** to Call, Text or Email. Afterwards the app asks how it went: *Reached*, *No answer*,
  *Booked* or *Not available*, and suggests the next contact. Each call goes in the **Service calls**
  log with the problem; the next calls about the same problem join the same entry.
- **Service calls:** who called whom, when, about what and how it went. The manager adds the job
  date, cost and a photo of the invoice; only managers and owners see costs. An entry stays
  **open** until it is resolved and a manager or owner has closed it (a supervisor's "resolved"
  waits for them). Filter by category and download as CSV.
- **Keeping it current:** every contact is checked every **6 months** (manager), then the owner is
  told when it is 14 days overdue. A contact not reached twice in a row is **flagged for review**;
  if a franchise-wide one is flagged at 2 or more locations, Corporate is told. When all contacts
  in a category were tried and none was reached, the manager and the owner are told. A contact that
  no longer works is marked **inactive** with a reason (the owner is told); it is never deleted.
- **Emergency steps** for fire, gas leak, no power, no internet, debit machine, phone line and POS,
  word for word from the SOP, with Call buttons for the matching contacts beside each step. The
  sign-in screen also has an **Emergency steps** button (the steps only, no saved details).
- **Locations tab:** a column for each location (Primary contact of every category) and extra
  rows the owner or Corporate add, such as the gas shut-off or the meeting point (text, phone,
  email, date or photo). Rows can be moved, hidden or shown, and marked for all staff to see.
- **Offline:** the list and the steps are kept on the phone or tablet of the person signed in, so
  they still work with no internet (calls work; logging a call needs the internet). Signing out
  removes them from the device.
- **Links:** the Compliance Folder's safety services show the Primary contact for fire safety,
  hood cleaning and grease trap; the insurance claims line links to the Compliance Folder's
  insurance; the Login Vault's Service contacts tab shows this list.

**Not included yet:** links from the Cleaning Schedule, Checklist and Temperature Log, a link to the lease document (the Compliance Folder has no lease folder yet),
and alerts by email or text (they are shown in the app, under **Alerts**).

### Manuals Library
This follows the Between the Buns **Manuals Library SOP**.

- **Who does what.** Staff and supervisors read and search the manuals for their location and
  role, and print the ones that allow it. Managers also add manuals for their location and update
  the ones they added; owners do the same for all their locations. Admins are **Corporate**:
  franchise-wide manuals, the locations and roles each manual is for, **Print allowed** or
  **Read only**, and approving what managers and owners add. A manager's or owner's manual, and
  each new version of it, waits for Corporate before staff can see it. Accountants have no access.
- **Folders:** Prep, Plating, Recipes, Menu information, Customer programs, Gift cards, Employee
  and Other, each with sub-folders. Corporate and owners can add more (an owner's folders are for
  their own locations).
- **Files:** PDF, Word (.docx), pictures (JPEG, PNG, WebP, GIF) and short videos (MP4, MOV, WebM),
  up to **4 MB each**, or links (for a long video, put it on YouTube or Google Drive). A manual can
  have several files, for example the same manual in another **language**. Each manual has a
  title, description, version number and effective date. Word files are shown as text (pictures
  and page layout are not); the Word file itself can be downloaded where printing is allowed.
- **Search** finds titles, descriptions and the words inside PDFs and Word files, and shows the
  page. **Recently opened** manuals are at the top, and anyone can **pin** favourites.
- **Versions:** a new version replaces the old one; only the **previous** version is kept, and it
  can be restored. Manuals show **New** or **Updated** for 30 days. A **notice to staff** can be
  sent with a new manual or version, or later; staff see it at the top until they tap *Got it*.
- **Printing:** a **Print** button only on **Print allowed** manuals: the whole manual, a page
  range, a Word section, or a one-page **poster** with a QR code that opens the latest version in
  the app. Pages are letter size, with a footer on each page: the manual's name, version, the
  print date and *Check the app for the latest version*. No staff name is printed. Every print is
  in the **Print log** (who, when, what), which managers, owners and Corporate see and download
  as CSV.
- **Offline:** *Save for offline* keeps a manual on the phone or tablet of the person signed in,
  to read with no internet. Signing out removes it from the device.
- **Saved data:** manual files count in the **Photos and files** total of the Saved data card.

**Not included yet:** links from the Training module (it comes with that module; the link is
ready), and reading text in pictures or scanned PDFs. A Checklist task can already open a manual.

### Branding Orders
This follows the Between the Buns **Branding and Corporate Supply Orders Module SOP**.

- **Who does what.** Managers and owners order for their location. Staff and supervisors order
  only when the manager ticks them under **Setup**; the others can look at the catalog and prices.
  Managers and owners see every order of their location; staff see their own. Admins are
  **Corporate**: they keep the catalog, stock, settings and budgets, and approve and send the
  orders. Corporate does not place orders.
- **Catalog:** only what Corporate adds can be ordered, in its categories (Packaging, Equipment,
  Gift cards, Uniforms, Printed marketing, Other), with photo, code, description, how it is sold
  (each, pack of 100, case of 500), price, lead time, smallest and largest order, and stock
  (In stock, Low stock, Out of stock, Made to order). Search, favourites and categories.
- **Sizes and options:** an item can have a size grid (a quantity for each size) and a choice
  (Colour, Style). A **size list** (names and sizes of a team) fills the grid in one tap.
- **Custom flyers:** the location fills in the details (location name, offer, dates). Corporate
  sends a **proof** (PDF or picture), the location checks it or asks for a change, and Corporate
  approves it before it is printed and sent.
- **The order:** the review shows every line, the item total, **GST and PST** for the
  location's province, stock and budget warnings. Pickup from head office (no charge) or delivery;
  Corporate sets the delivery price and the location sees it before the order ships. **PST is
  not charged on delivery** where the province does not charge it. Order numbers run per brand
  (BTB-00001). The order being built stays on the phone until it is sent.
- **Steps:** Submitted → Approved (or **Changed by Corporate**, which the location accepts or
  cancels, or Rejected with a reason) → Preparing → Ready for pickup, or Shipped → Out for
  delivery → Delivered → Closed. Corporate can send **part** of an order now and the rest later
  (Backordered), or not send the rest. Prices are kept as they were when the order was sent.
- **Cancelling:** the location cancels while it is Submitted. After approval it **requests**
  cancellation and Corporate accepts or declines. Corporate cancels before anything ships.
- **Receipt:** the person receiving or picking up checks against the **packing slip** (printed
  from the order) and signs on the screen. Missing, wrong or damaged items and returns are
  reported with photos; Corporate answers on the order. Each order has messages with Corporate.
  The manager is reminded when a delivery is not confirmed after 3 days (Corporate changes it).
- **Order again, starter kit and repeat orders:** any order can be put in a new one with today's
  prices; Corporate sets a **new location starter kit**; and an order can repeat on its own every
  month, quarter, 6 months or year.
- **Budgets:** Corporate sets spending limits per location (or all) and category (or all), by
  month, quarter or year. The location is warned before it goes over; it can still send the order
  and Corporate sees it marked **Over budget**.
- **Stock:** Corporate counts stock per size and colour, or sets the status by hand. Counted stock
  goes down when an order is ready for pickup or shipped, and Corporate is told when an item is
  low or out.
- **Reports:** spend by location, item and category, delivery and taxes, between two dates, and
  an export of every order line (CSV) for Corporate's billing system. Owners see all their
  locations together and can ask to be told about every step (**Setup → Copy me**).
- **Alerts:** in the app (the **Alerts** tab), and by email once the email settings are added
  (DEPLOY_VERCEL.md, step 12). Every new order is emailed to the Corporate addresses under
  **Settings**, to the person who placed it, and to the location's contact email.
- **Records:** orders, photos and proofs are kept for **7 years**, then removed by themselves.

**Not included:** payment and invoices (Corporate bills through its own system).

### Corporate Panel (the Corporate phase)
Head office's own workspace for a brand, next to Task Management and Inventory Management. The main
admin adds it to a brand's plan on the brand's **Corporate Panel** tab; then it is under **Corporate**
in the top menu.

- **Who.** Brand admins (and industry and master admins) are **corporate editors**: full access, and
  the only ones who change the Corporate team's access. A **Corporate team** login (role *Corporate
  team*, added under **Corporate → Team & access** or **People**) gets only what an editor sets: for
  each part — Inspections, Corporate inventory, Brand orders, Marketing, New openings, Agreements &
  manuals, Locations — **None**, **View**, **Edit** (do the work) or **Full** (also approve and change
  the set-up), and **All locations** or a list of locations. Ready-made roles fill this in: Director,
  Area manager, Operations manager, Inspector, Marketing / social media, Supply and orders, Franchise
  development, Accountant / legal, Custom. **Paused** removes access at once. Every change is logged.
- **The Task Management modules.** A team member covering **every location** also works as Corporate
  in the matching module: Full on Inspections, Brand orders, Marketing or Agreements & manuals makes
  them Corporate in Inspection, Branding Orders, Marketing or the Manuals Library; Edit on Inspections
  makes them a Corporate inspector there. A member limited to some locations works in the Corporate
  Panel only, where they see only those locations.
- **Overview:** the network inspection score, the leaderboard with grades, locations due for an
  inspection (90 days), what is waiting on Corporate (orders, cancel requests, promotion requests,
  posts, low stock), the next opening milestones and the documents to renew.
- **Inspections:** scored surprise inspections on a phone with the brand's checklist (Between the
  Buns: Environment 16 points, Product 20, Service 6, weighted). Yes / No / N/A, a comment and photos
  on each point; required points and the required Service comments must be filled in. Each section
  scores its Yes weights out of the weights answered; the overall score is the average of the
  sections (or every weight added together, a setting). Grades: 90%+ Excellent, 80% Meets standard,
  70% Needs improvement, below that Below standard; a failed critical point is flagged or scores 0.
  Reports with corrective actions, score history, Copy report, CSV of one inspection or all of them.
  The checklist is edited by those with Full; inspections keep the checklist they were scored on.
  An inspection in progress is kept on the phone until it is saved.
- **Corporate inventory and Brand orders** show head office's stock and the locations' orders from
  **Branding Orders** (one set of data); those with Full open them there to count stock and approve.
- **Marketing** shows the next three months of promotions and posts and the locations' requests
  with their answer-by date, from **Marketing and Social Media**.
- **New openings:** every new location gets the 153-task opening checklist in 18 sections, each task
  with its usual vendor, company, contact, phone, email, deadline, who did it and comments (Call and
  Text). Sections 16–18 are dated 7 days and 1 day before the opening day and on it; moving the
  opening day moves those open tasks. A Contacts tab, other contacts, and the targets (dates, budget,
  weekly sales, staff to hire).
- **Agreements and manuals:** franchise agreements, manuals, leases and other documents (PDF, Word,
  Excel, photos, video; up to 15 MB) for all locations or one, with version, dates and renewal
  reminders (agreements 3 months ahead, leases 6 months, others 90 days). The previous file is kept.

### Marketing and Social Media
This follows the Between the Buns **Marketing and Social Media Module SOP**.

- **Who does what.** Admins are **Corporate**: they plan the promotion calendar, approve every
  post and proof (the **brand check**), answer special promotion requests, send quotes and keep
  the print catalog, the asset library and the settings. The **social media team** (a login made
  under **People** with the role *Social media team*) works for every location of the brand in
  Marketing only. **Managers and owners** see the calendar and the posts for their location, make
  their location's own posts, ask for print and signage, send special promotion requests, tick the
  display up and down and enter the results. **Owners** also approve costs, see the budget and the
  reports, and choose which logins the team may use. **Staff and supervisors** see the promotion
  calendar only.
- **The 3-month promotion calendar:** promotions, holidays, local events and **blackout dates**,
  for every location or chosen ones, with the offer, items and prices, rules, what is not
  included, stock to order ahead and a review link. Canadian holidays and food days (National
  Burger Day, National Cheeseburger Day…) are shown already. A promotion is a draft until
  Corporate **publishes** it; then the managers and owners are told, and it can also go to the
  Shift Log's Announcements. Corporate is warned when dates clash with a blackout or another
  promotion. Filter by type.
- **Posts:** Facebook, Instagram and Google Business, with date and time, caption (or a caption
  template), hashtags, pictures, short videos (up to 4 MB) or a video link, and the promotion it
  belongs to. Draft → In review → **Approved by Corporate** after every line of the brand check is
  ticked (and the photo consent recorded when people can be recognized) → Scheduled → Posted, then
  the results (reach, likes, comments, shares, clicks). A change after approval sends it back for
  approval. Managers see the posts once they are past Draft and can **ask for a change** (a wrong
  price, a wrong date); Corporate and the team are told. Locations post their own content on the
  **location days** (Tuesday and Thursday to start; Corporate changes them), also approved first.
- **Print and signage:** the print catalog with size, use, price, lead time, rules, photo and
  template. Standard items (flyers, posters, table tents…) are ordered in **Branding Orders**;
  large formats and signage get a **quote** first. The owner approves the cost (it goes on the
  location's budget), the location checks the proof, Corporate approves it after the brand check,
  then production, ready, shipped or installed, and the location confirms it arrived. Channel
  letter signs also need the site check, installation date and permits before production.
- **Special promotion requests:** at least **1 month** ahead (or ticked for Corporate to decide),
  with the offer, products, reason, who it is for, posts and print needed, budget and files.
  Corporate answers within **2 business days** (it is reminded when late): approve, approve with
  changes, ask a question or decline with a reason. The location pays: the owner approves the
  cost first. An approved request goes on that location's calendar with draft posts for the team
  and quote requests for the print, and becomes Live and Completed by its dates. A declined one can
  be changed and sent again; a change to an approved one needs approval again.
- **In the restaurant:** the manager ticks when the materials are put up and taken down, adds
  display photos for Corporate, and enters how many were redeemed or sold. Reminders go out a few
  days before a promotion starts (with the stock to order), on the start day and when it ends.
- **Asset library:** logos, brand rules, menu and food photos, captions, print templates, videos,
  by type, season and promotion, with search. Locations see approved files only. A new version
  keeps the old ones.
- **Budget and reports:** every cost (quotes approved, spending added by the owner or Corporate)
  by promotion and location; the monthly report by location and promotion, also as a spreadsheet
  (CSV). Owners see their location; Corporate sees all.
- **Platform logins** stay in the **Login Vault**. The owner ticks which ones the social media
  team may use (**Logins** tab); the team can show or copy the password, and each time is logged
  with their name.
- **Alerts:** in the app (the **Alerts** tab), and by email once the email settings are added
  (DEPLOY_VERCEL.md, step 12). Requests and quote requests are emailed to the Corporate addresses
  under **Settings**.
- **Records:** promotions, requests, approvals, posts, results and costs are kept for **1 year**,
  then removed by themselves. The asset library and the print catalog stay.

**Not included:** posting to Facebook, Instagram or Google from the app (the team posts there
and marks it posted here), and reading the results from those sites (the team enters them).

### Shift Log & Team Chat
This follows the Between the Buns **Shift Log & Team Chat Module SOP**.

- **Who does what.** Staff read the shift log of the **last 7 days**, acknowledge handover notes
  and post in the team chat. Supervisors also write in the shift log, flag items for the manager
  and sign off a shift with its handover note (they read 7 days, like staff). Managers and owners
  read the whole log, write the **Manager log** that only managers see, open a signed-off shift
  again (with a reason), turn notes and messages into tasks, and add channels. Owners and admins
  (**Corporate**) send **announcements**. Accountants have no access.
- **Shift log:** each day has its shifts (Opening, Mid and Closing to start with; the manager
  changes them under **Settings**). Notes can be a log note, a **handover note** or a
  **manager log** note, with tags (Equipment, Stock, Customer, Staff, Safety,
  Cleaning, Other), photos and files. The day ends at **4 AM**, as in the Checklist.
- **Sign-off and handover:** signing off a shift posts its handover notes to the
  **Shift Handover** channel; the next shift acknowledges them. Managers are told when a shift
  is not signed off by the time it ends.
- **Team chat:** every location starts with **All Staff**, **Managers**, **Shift Handover** and
  **Announcements**; managers add more (Kitchen, Front Counter, ...) and choose who is in them.
  Replies in threads, @mentions, **Urgent** messages, "please acknowledge", "seen by", pinned
  messages and photos. New messages appear every few seconds while the chat is open.
- **Private chats:** between managers and owners, or a manager or owner and a staff member or
  supervisor. Staff cannot chat privately with other staff. Corporate can chat privately with
  managers and owners.
- **Changes:** people can change their own message for 15 minutes. After that, a manager can
  change or remove it with a reason; the earlier wording is kept in its **history**.
- **Tasks:** any note or message becomes a task for a person, with a due time, or goes to the
  Checklist's **Repair List** (when the Checklist is on). **Flagged** items wait on the manager's
  list until they are done.
- **Announcements:** to one location or all of the owner's locations at once, in the
  Announcements channel. Staff acknowledge but cannot reply; the sender sees who has not
  acknowledged yet.
- **Search:** by words, person, tag, dates and where (log or chat). Staff search what they can
  read; managers also search archived channels and the manager log.
- **Alerts:** always in the app (the **Alerts** tab). By email and text message once those
  settings are added (DEPLOY_VERCEL.md, step 12): texts for Urgent and Safety messages, email for
  announcements. Everyone sets their mobile number, quiet hours and language under **Settings**.
- **Translation (optional):** with `GOOGLE_TRANSLATE_KEY` set, anyone can show a message in their
  language (16 languages). Only the message's words are sent to Google, never names.
- **Without internet:** the log and the chat that were last opened on the phone can still be
  read, and new messages and notes are kept on the phone and sent, in order, once the internet is
  back. Photos and files need the internet. Signing out removes the copy from the phone.
- **Records:** the shift log, chat, photos and files are kept for **1 year**, then removed by
  themselves. Photos and files count in the **Photos and files** total of the Saved data card.
- **Cash Out:** a red cash out (short or over by more than the alert amount) adds a note to that
  day's **Manager log** with a link to it.

**Not included yet:** phone push notifications (alerts show in the app, and by email and text
once set up), links from the Order Sheet, the Cleaning Schedule and the
Temperature Log, and a checklist task that opens the handover note.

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
| `ENQUIRY_EMAIL` | Optional. Where website "Book a demo" alerts go at first (default info@onenetsolution.com). The master admin can change it on the Enquiries page. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_FROM` | Optional. Website demo request alerts, Checklist, Shift Log, Branding Orders, Marketing and Inspection alerts by email (and every new order, promotion request and quote request to Corporate), from any email service that offers SMTP. `SMTP_PORT` is usually 587. Without them, alerts show in the app only. See DEPLOY_VERCEL.md, step 12. |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM` | Optional. Checklist and Shift Log alerts by text message, through Twilio (each text costs a little). `TWILIO_FROM` is the Twilio phone number. |
| `APP_URL` | Optional. The app's address, for the link in emails and texts. Vercel's own address is used when it is missing. |
| `CRON_SECRET` | Optional. A password for `/api/tick` (the same as `/api/checklists/tick`), which a scheduler such as cron-job.org can call every few minutes so reminders, late-shift alerts, emails and texts go out even when nobody has the app open. |
| `ANTHROPIC_API_KEY` | Optional. An AI service key from the Claude Console, for **Try to fix it with AI** in the Cleaning Schedule. Without it, problems go straight to the Repair List. See DEPLOY_VERCEL.md, step 17. Add it in Vercel only: never send it in a chat or email. |
| `GOOGLE_TRANSLATE_KEY` | Optional. A Google Cloud Translation API key, so the Shift Log & Team Chat can show messages in another language. See DEPLOY_VERCEL.md, step 13. |
| `PLATFORM_NAME` | The name on the sign-in page and admin pages. The default is "OneNetSolution". Optional. If you set it in Vercel to the old name, change it or delete it. |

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
app/vault.py                   Login Vault: encryption, who can open which vault, alerts, leaving checklists
app/routers/vault.py           the Login Vault module
app/compliance.py              Compliance Folder: folders, who sees what, statuses, reminders, filing periods
app/policy_reader.py           reads insurance policy PDFs and suggests coverage lines
app/routers/compliance.py      the Compliance Folder module
app/emergency.py               Emergency Contacts: categories, who sees what, call order, flags and alerts
app/routers/emergency.py       the Emergency Contact List module
app/manuals.py                 Manuals Library: folders, who sees what, versions, reading PDF and Word files
app/routers/manuals.py         the Manuals Library module
app/checklist.py               Checklist: who does what, times and the 4 AM business day, statuses, reminders, alerts
app/checklist_files.py         Checklist: importing from Excel, CSV and PDF; exports to Excel, CSV and PDF
app/notify.py                  email and text messages (sent only once their settings are added)
app/routers/checklist.py       the Checklist module
app/notices.py                 alerts shared by the newer modules: in the app, then by email and text
app/shiftlog.py                Shift Log & Team Chat: who sees and writes what, shifts, channels, late-shift alerts
app/routers/shift_log.py       the Shift Log & Team Chat module
app/branding.py                Branding Orders: who orders, prices, GST and PST, steps, parts, stock, budgets, repeat orders
app/routers/branding.py        the Branding and Corporate Supply Orders module
app/marketing.py               Marketing: who sees what, holidays, clashes, numbers, reminders, keeping 1 year
app/routers/marketing.py       the Marketing and Social Media module
app/inspection.py              Inspection: who sees what, templates and versions, scoring, rankings, reminders, keeping 2 years
app/inspection_files.py        Inspection: importing templates from Excel and CSV; exports to Excel, CSV and PDF
app/routers/inspection.py      the Inspection module
app/cleaning.py                Cleaning Schedule: equipment, schedules, today's tasks, statuses, reminders, repairs, keeping 30 days
app/cleaning_ai.py             Cleaning Schedule: AI help, one safe step at a time
app/routers/cleaning.py        the Cleaning Schedule module
app/temperature.py             Temperature Log: units, stations, ranges, colours, reading times, alerts, repairs, keeping 90 days
app/routers/temperature.py     the Temperature Log module
app/prep_count.py              Prep Count Sheet: sheets, Make and Pull, duties, expiry, status updates, keeping 60 days
app/routers/prep_count.py      the Prep Count Sheet module
app/order_sheet.py             Digital Order Sheet: suggested quantities, sending, receiving, claims, invoice checking, price alerts, archiving
app/routers/order_sheet.py     the Digital Order Sheet module (no supplier website connected)
app/inventory.py               Inventory Management: units, prices, recipe costs, counts, food cost, alerts, suggested orders
app/inventory_connectors.py    the place for vendor and POS connections later (only "manual" today)
app/routers/inventory.py       the Inventory Management module (Phase 2)
app/recipe_import.py           reading prep and menu recipes from a PDF, Excel or CSV file
app/routers/duties.py          the Duty Board: giving the day's duties from every module to people
app/corporate.py               Corporate Panel: who may do what, the inspection checklist and scoring, the opening checklist
app/routers/corporate.py       the Corporate Panel (Corporate phase)
app/sheet_import.py            reading lists from CSV, Excel and PDF files (prep items, products, invoice lines)
app/routers/auth.py            sign in, sign out, change password
static/                        the screens (app.js, and checklist.js, cash-out.js, compliance.js, emergency.js,
                               login-vault.js, manuals.js, shift-log.js, branding-orders.js, marketing.js, inspection.js, cleaning.js, temperature.js, prep-count.js, order-sheet.js and inventory.js for the modules, duties.js for the Duty Board; sw.js keeps the app's files on the device for offline use)
static/vendor/pdfjs/           PDF.js (Apache-2.0), shows PDF manuals on the screen
tests/                         automatic tests
```
A new module gets its own `app/routers/<module>.py` and `static/<module>.js`. It stores its
entries in the shared `records` table, linked to a location (or in its own tables, as the Login
Vault does), and is marked `ready` in `app/phase1.py`.
