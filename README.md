# FM Control: Telegram bot + master-control website

A facilities-management system with **two front ends on one PostgreSQL database**:

* a **guided Telegram bot** for everyone (query what is scheduled, report a defect), and
* a **website for master control** to view and edit the data, assign items to people, approve people, manage equipment types and import CSVs.

The bot never imports the web framework and the website never calls the bot; they share the database and the
code in `core/`. Stop either and the other keeps working.

## One-click download (Mac and Windows)

1. Install **Docker Desktop** once (free): <https://www.docker.com/products/docker-desktop/>.
2. Download **`FM-Control-<version>.zip`** from the [Releases page](../../releases) (or, before a release exists, GitHub's
   *Code → Download ZIP*) and unzip it.
3. Double-click **`Start-Mac.command`** (Mac) or **`Start-Windows.bat`** (Windows).

The launcher checks Docker, asks for your Telegram bot token (from @BotFather), generates the secrets, starts everything,
asks you to choose your admin email and password, prints a one-time code to send to your bot (`/claim CODE`), and opens the
website. Run the same file again any time: it starts the app and installs updates. `Stop-Mac.command` / `Stop-Windows.bat`
stop it and keep your data. A plain-language version is in [`START-HERE.txt`](START-HERE.txt).

Good to know, honestly:
* The launchers are **not code-signed**, so the first time your computer will warn you (Mac: right-click → *Open*;
  Windows: *More info → Run anyway*). `START-HERE.txt` shows how.
* It runs **on that computer**: the bot answers while the computer is on and Docker Desktop is running (tick *Start Docker
  Desktop when you sign in*). For a bot that must always answer, use an always-on computer.
* The launcher pulls prebuilt images when a release has published them, and otherwise **builds from the included source**
  (a few minutes the first time).
* The Mac launcher is tested against a fake Docker (`tests/test_launcher.py`). The Windows launcher (`launcher/start.ps1`)
  follows the same steps but has **not been executed** in the build environment.

*For maintainers:* `git tag v1.0.0 && git push origin v1.0.0` runs `.github/workflows/release.yml`, which publishes
multi-architecture images to GitHub Container Registry and attaches the zip (`tools/make_release.py`) to a GitHub Release.
`.github/workflows/ci.yml` runs the tests, builds the website and the images on every push.

## First sign-in: creating the admin account

**There is no sign-up page on the website, on purpose.** Anyone could reach a public sign-up, and the website controls
everything, so the first admin is created on the machine that runs the app, and every later admin is promoted by an existing
one. The first admin is made in three steps (the launcher walks you through all of them):

1. **Choose your login.** The launcher asks for an **email** and a **password** (10 characters or more). The password is stored
   only as a hash. Nothing is created yet: it is held, together with a one-time code, waiting for step 2.
2. **Claim it in Telegram.** The launcher prints a code such as `ABCDE-FGHJK`. Open your bot and send `/start`, then
   `/claim ABCDE-FGHJK`. You become **master control** and the website login from step 1 is created and linked to you. The
   bot deletes your `/claim` message so the code does not stay in the chat.
3. **Sign in to the website.** Open <http://localhost:3000> (the launcher opens it) and sign in with the email and password from
   step 1. You land on the dashboard.

The code works once, expires in 24 hours, locks after 10 wrong tries, and stops working the moment any master control exists.

| If this happens | Do this |
|---|---|
| You closed the launcher before sending the code | Run the launcher again: it prints a new code. (`docker compose run --rm migrate python -m botapp.admin first-run` does the same by hand.) |
| "That code is not right" / "expired" / "too many wrong codes" | Run the launcher again for a fresh code. |
| "This system is already set up" | A master control already exists. Ask them to approve you (see below). |
| Website says "Incorrect email or password" | Use the email and password from step 1. Passwords are case-sensitive. |
| Website says "does not have website access" | The account is not an approved **master control** member. Master control can promote you on the *Access* page. |
| You forgot the password | On the host: `python -m botapp.admin web-login <YOUR_TELEGRAM_ID> you@example.com --reset` (with Docker: prefix `docker compose run --rm migrate`). It prompts for a new password. |

**Adding more people later**
* **Another admin (website access):** they message the bot and tap *Request access*. An existing master control taps
  **Approve as master** in Telegram, or approves them on the website's *Access* page. They then need a website login, which an
  existing admin creates with `python -m botapp.admin web-login <THEIR_TELEGRAM_ID> their@email.com` (it asks for a password to
  hand over; they can be reset later with `--reset`).
* **An ordinary user (Telegram only):** the same request, then **Approve**. No website login is needed or possible.

Contents: [First sign-in](#first-sign-in-creating-the-admin-account) · [Capabilities](#capabilities) · [Architecture](#system-architecture) · [Data](#data-three-stores) ·
[Access flow](#access-flow) · [Guided flows](#guided-telegram-flows) · [Website](#the-website) ·
[Demos](#demos-what-it-looks-like-in-telegram) · [Setup](#setup) · [Administration](#administration-cli) ·
[Tests](#tests) · [Limits](#known-limitations) · [Ideas](#ideas-not-built)

---

## Capabilities

| # | Capability | Where | Who |
|---|---|---|---|
| 1 | **Request access once; master control approves; the decision is remembered** | Telegram, website | anyone / master control |
| 2 | **Event query**: ask when, see what is scheduled, grouped by equipment type | `/events`, Schedule > Find by date | members |
| 3 | **Defect reporting, match-first**: describe it; the bot searches scheduled items and earlier reports for the closest matches; records against a scheduled item, adds to an earlier report, or creates a fresh one | `/report`, Defects > Report a defect | members |
| 4 | Equipment types are **editable with add-ons**. Live trades: **ACMV, Lift & Escalator, Landscaping (Zones 1-4), Event**, and your own. Electrical, Fire Protection and Plumbing are **switched off** (kept in the database and visible on the website, hidden in Telegram); switch any type on or off on the *Equipment types* page | website, CLI | master control |
| 5 | Scheduled items and events in **one store**, imported from a CSV | website, CLI | master control |
| 6 | Dashboards and tables over scheduled items, defect reports and access | website | master control |
| 7 | **A layered, uncluttered menu**: `/start` greets you by name and offers Maintenance, Defects, Schedule, Others; each opens its sub-menu in place (Maintenance > Service > dashboard or a trade). Typed shortcuts still work | buttons; `/menu` `/service` `/acmv` `/defects` `/calendar` | members |
| 7b | **Trade lists that stay short**: a trade (ACMV, Lift, Landscaping...) shows 6 items a page with Prev/Next, and a **Filter** button narrows it **by block**, **by level** (always the six buttons Level 1 to Level 6, read from the location text; each shows its count, 0 included) or, for Landscaping, **by zone**; each choice shows how many items it holds and *Clear filter* undoes it. **Landscaping > Zone maps** sends the layout picture of Zone 1, 2, 3 or 4 (as a photo, with a *Full size* button for the original file) | buttons: Maintenance > Service > a trade | members |
| 8 | **Assign any item to a person** (scheduled item, event or defect), including a Telegram-only end user. They get a Telegram message when it is assigned, and a reminder the day before a scheduled item is due. The assignee shows in Telegram and on the website | website → Telegram | master control assigns; the assignee is any member |
| 8b | **Edit, add and delete from the website**: every field of a scheduled item or event, and of a defect report (status, priority, type, location, equipment, time), plus *New item* | website | master control |
| 8d | **Upcoming overview in Telegram**: every not-done maintenance item in one list (Maintenance > Upcoming, or `/upcoming`), earliest date first, each showing its start and end, with a **sort by date** button (soonest / latest / by trade), filter chips (all, this week, this month) and paging | Telegram | members |
| 8c | **Major maintenance**: a separate tab and table for overhauls, replacements and refurbishments (project name, scope, contractor, building, start and end, assigned person). **No budget, no status**: the dates decide the phase (upcoming, ongoing, finished). Add, edit, delete, assign and **import from CSV** on the website; members see a read-only list in Telegram (`/major`). Kept out of the routine dashboard and calendar | website; Telegram `/major` | master control edits; members view |
| 8e | **Clash detection and recommended dates**: maintenance is checked against WDOD's **operations calendar** (a clash = overlapping times **in the same building**; an event with no matching building is site-wide). The website recommends the next free dates, WDOD **reviews and accepts** them (the slot is re-checked on acceptance), and nothing changes on an item until then. Operations events come from a CSV, are typed in, or are **read from a Google Calendar** (see below) | website | master control |
| 8f | **Google Calendar sync**: maintenance and major projects are pushed to a Google calendar automatically (Done items stay, marked `[DONE]`), WDOD's operations calendar is read for clash checks, and a read-only `.ics` link lets any calendar app subscribe. Optional: nothing else needs it | website → Google | master control |
| 9 | Guided flows with Back / Cancel on every step, a 30-minute timeout, typed dates ("25 Nov 14:30") | Telegram | members |

**Two tiers.** *End user*: Telegram only. *Master control*: Telegram **and** the website, and the people who approve requests.

---

## System architecture

```
                       Telegram                                   Browser
                          ▲                                          ▲
                          │ long polling                             │ HTTPS
              ┌───────────┴────────────┐                 ┌───────────┴────────────┐
              │  bot   (botapp/)       │                 │  web   (web/)          │
              │  guided flows          │                 │  React + Tailwind      │
              │  alert + access poller │                 │  nginx  /api ──────────┼───┐
              └───────────┬────────────┘                 └────────────────────────┘   │
                          │                                                           ▼
                          │                                           ┌───────────────────────────┐
                          │                                           │  api   (api/)  Flask      │
                          │                                           │  JWT, master control only │
                          │                                           └─────────────┬─────────────┘
                          ▼                                                         ▼
              ┌──────────────────────────────────────────────────────────────────────────────────┐
              │  core/   models · services · similarity · access rules · importer · equipment    │
              │          (plain SQLAlchemy, no web framework; one Alembic chain: migrations/)    │
              └───────────────────────────────────────┬──────────────────────────────────────────┘
                                                      ▼
                                              PostgreSQL  (one database)
```

| Part | Folder | Runs as | Depends on |
|---|---|---|---|
| Bot | `botapp/` | one process (long polling, no inbound port) | `core/` |
| API | `api/` | gunicorn | `core/`, Flask |
| Website | `web/` | static files behind nginx, which proxies `/api` | the API |
| Shared logic | `core/` | imported, not run | SQLAlchemy |
| Schema | `migrations/` | one-shot `migrate` job | |

Rules that keep it honest (checked by tests): the bot imports no Flask; the website and bot never call each other;
a decision made in the website reaches the person via the bot's 30-second poller; every schema change is a migration.

### Request path in the bot
1. Telegram delivers the update; `@require_member` checks the chat's access state.
2. The handler calls `run_db(fn)`: a worker thread opens a **fresh session**, does the query *and* the rendering,
   returns a finished string, and closes the session (never return model instances).
3. `ui.reply()` sends it (splits long messages, edits in place on button taps).

### Code map
```
core/        models.py db.py config.py  access.py  equipment.py  importer.py  similarity.py  when.py
             services/{defect,maintenance,report}_service.py   fm/{catalog,formatters,date_utils}.py
botapp/      main.py  auth.py  admin.py  notifications.py  ui.py  handlers/{account,access,browse,defects,guided}.py
api/         app.py  auth.py  routes/{auth,dashboard,scheduled,defects,access,equipment}.py
web/         src/{App.jsx,pages/*,components/*}   (Vite 6 · React 18 · Tailwind 4 · BMS design tokens)
migrations/  versions/0000 … 0008 (one chain, table alembic_version_bot)
tests/       pytest against real PostgreSQL; harness.py drives the real Telegram dispatcher with a fake bot
tools/       render_demos.py  (regenerates the demos below from the real bot)
```

---

## Data: the stores

| Store | Table | What it holds |
|---|---|---|
| **Scheduled items & events** (merged) | `maintenance_jobs` | a start-to-end timeline, an equipment type, location, building, **frequency** (Weekly, Fortnightly, Monthly, Quarterly, Half-yearly, Yearly), **zone** (1-4, Landscaping), a **Done** tick. There is no Type or Status. **Event is just another equipment type.** Loaded from a CSV. |
| **Major maintenance** | `major_maintenance` | a project name, scope, contractor, building, a start and an optional end, notes, who it is assigned to. No status, no budget: `phase` is computed from the dates (upcoming / ongoing / finished). |
| **Defect reports** | `defects` (+ `defect_comments`) | `kind` = *scheduled* (matched a scheduled item) or *unscheduled*; **one** occurrence time (no end); location; specific equipment; the scheduled item it matched; the report it was added to. Starts empty. |
| **Access** | `bot_members` | one row per person who ever asked: tier, status, who decided and when, optional link to a web account. Also who items are **assigned to** (`assigned_member_id` on `maintenance_jobs` and `defects`). |

Supporting tables: `equipment_types` (editable list), `users` (website logins, bcrypt), `buildings`,
`bot_notification_log` (alerts already sent). The shared web-app tables keep their original names, so an existing BMS
database upgrades in place; an empty database gets them from the baseline migration.

---

## Access flow

```
(no record) ──ask──▶ pending ──approve──▶ approved ◀──▶ revoked
                        └──deny──▶ denied ──reconsider──▶ pending
```

* **Ask once.** A stranger sees only a *Request access* button. The request is stored; asking again notifies nobody twice.
* **Decide in Telegram or the website.** Every master control member gets *Approve / Approve as master / Deny* buttons;
  the website's Access page does the same. The person is told by the bot either way.
* **Remembered.** Approved people never ask again. A denied or revoked person cannot re-ask; master control can *reconsider*.
* **Safety.** Only master control decides. The **last** master control can never be revoked or demoted.
* **Website login** is for master control only: an email + password in `users`, *and* an approved master control member
  linked to it. Every request re-checks the member, so revoking someone cuts them off on their next click.

### Assignment, and what a "linked" web account is for
An item (scheduled item, event or defect) is assigned to a **member**: `maintenance_jobs.assigned_member_id` and
`defects.assigned_member_id` point at `bot_members`. So **any approved member can be assigned, including a Telegram-only end
user**; they do not need a website account. Master control assigns on the website (Scheduled & events or Defect reports → *Edit* →
*Assigned to*, or when adding an item). The bot picks it up within ~30 seconds and:

* sends the assignee a **Telegram message** with the item and a *My jobs* / *My defects* button (once per assignment; again if it is
  reassigned to them, or unassigned and assigned again);
* for scheduled items and events, sends a **reminder the day before** the item starts (or is due), while it is not ticked Done. An
  item already past its date gets no reminder (there is no overdue marker). Defects have one occurrence time and no due date, so they get
  the assignment message only;
* lists it under `/myjobs` or `/mydefects`, and shows *Assigned to* on the item.

A **web account** (`bot_members.user_id`) is now only for **website sign-in** by master control. The older
`assigned_technician_id` column is kept in step for the BMS web app that shares the database. Link someone on the Access page, or
`python -m botapp.admin link-user CHAT_ID USER_ID`.

---

## Guided Telegram flows

"Guided" means the bot leads: every step is a prompt with an example and buttons; nobody needs to know a command.
Back and Cancel on every step, `/cancel` anywhere, 30-minute timeout.

**Event query** (`/events`): *When?* → Today / Tomorrow / Next 7 days / type a date or range → the scheduled items in that
period, grouped by equipment type (timeline-aware: an item that spans the period is included).

**Defect reporting** (`/report`): *When did it happen?* → *Which equipment type?* → *Where?* → *What is the issue?* → then
the bot **searches both stores** and offers the closest records one at a time, "Is this it?":

| You say… | Result |
|---|---|
| Yes, a **scheduled item** | the report is recorded against it (`kind = scheduled`) |
| Yes, an **earlier unscheduled report** | the sighting is added to that report instead of creating a duplicate |
| None of these / nothing similar | a **fresh unscheduled report**: specific equipment (optional), priority, optional photo, confirm |

**How "similar" is decided** (`core/similarity.py`, deliberately plain and explainable; the reasons are shown to the user):
only records of the chosen equipment type are considered, then `score = 100 × (0.25·time + 0.35·location + 0.40·issue)`.
*time*: inside the scheduled window (± a day) = 1, fading to 0 over 7 days (earlier reports: 14 days);
*location* / *issue*: word overlap blended with a fuzzy ratio. Records under 40 are not suggested. Matches are ranked
by score across both stores; a scheduled item wins a near tie (within 5 points).

---

## Scheduling: operations calendar, clashes and recommended dates

Goal: cut the time WDOD spends evaluating and approving maintenance dates. The system cross-references **preventive maintenance**
with **operational activities**, flags clashes, recommends the **next best free date** (for IFM's proposals), and leaves the
decision to WDOD.

1. **Maintenance** is on the *Scheduled & events* page (import `samples/sample_schedule.csv` or add items). Give each item a **building**.
2. **Operations events** (what WDOD itself is doing) go on the *Operations calendar* page: import `samples/sample_operations_calendar.csv`
   or add events. Google Calendar (see below) fills the same list.
3. **Buildings** page: an event's *location* is matched to a building by name or **alias** (add the names exactly as they appear on the
   operations calendar, e.g. `Tower B` for Block 2). Matching uses whole words, so `Block 10` never matches `Block 1`. An event that matches
   no building is **site-wide** and clashes with every item. Changing names or aliases re-matches existing events immediately.
4. **Clash rule:** two things clash when their **times overlap and they are in the same building**. A site-wide event clashes with everything.
   An item with no building clashes only with site-wide events (the page tells you to set one). Also flagged: another not-done item of the
   **same trade in the same building** at the same time. Adjacent times (one ends as the next starts) do not clash. Items with a clash show a
   red badge on the Scheduled page; the *Dates* button shows the details.
5. **Recommend:** *Dates → Recommend a date* (or **Review dates → Recommend dates** for every item due in the next N days; by default only items
   that clash). The engine keeps the item's duration and preferred time of day, looks forward from its date (never the past, up to 180 days),
   uses working days only, slides by the hour inside the working day and returns the **first three clash-free slots**, with the reasons earlier days
   were skipped.
6. **Review:** the *Review dates* page lists each proposal with the current dates, the clashes and the three recommended slots (or type your own
   start time). **Accept** moves the item, after checking that slot again right then (if something new clashes, it refuses and says what);
   **Reject** leaves everything as it was. Editing an item's dates or ticking it Done retires its waiting proposals. The nav shows how many are waiting.

A worked example, produced by the real engine, is under *Scheduling: clashes and recommended dates* in the demos section below.

**Working hours are placeholders** until WDOD confirms them: Mon-Fri 08:00-18:00, and a 2-hour default for items with no end time. Change them in
`.env` (`WORK_DAYS`, `WORK_START`, `WORK_END`, `DEFAULT_DURATION_HOURS`); the Review page says so while they are unset. Items longer than a working
day (for example a 2-day job) keep their start time and duration. Recommendations are hourly, not minute-by-minute.

## Google Calendar

Optional, and switched off until you add a key. Three things can happen once it is on, all by the bot (the website never talks to Google):

1. **Push (maintenance → Google), optional.** Skip it if maintenance only comes from a CSV: leave `GOOGLE_MAINTENANCE_CALENDAR_ID` empty and nothing is published. Otherwise every scheduled item and major project is written to one Google calendar, the **maintenance calendar**. Titles look
   like `[ACMV] Check belts`, `[DONE] [ACMV] Check belts` once ticked Done, and `[MAJOR] Chiller replacement`; the location is the building, place and
   zone; the description holds the ref, frequency and assignee. It is **one way**: anything you edit inside Google is overwritten on the next sync.
   Done items stay for a year; not-done items are pushed only if their date was in the last 30 days (or is ahead); nothing more than about 13 months
   ahead. Switched-off trades and deleted items disappear from the calendar.
2. **Read (Google → clash checks).** WDOD's **operations calendar** is read (from yesterday to 180 days ahead, recurring events expanded) into the
   *Operations calendar* page, so clash detection uses live data. The app **never writes** to it. Events whose location matches a building (name or alias)
   clash only with that building; the rest are site-wide. Events you typed in or imported are never touched.
3. **Subscribe link (`.ics`).** The *Google Calendar* page shows a link any calendar app can subscribe to (Google: *Other calendars → From URL*). It
   shows the same events, read-only. Apps cannot log in, so the link carries a long secret key: **treat it like a password**. If it leaks, press
   *Generate a new link*; the old one stops working at once. Google refreshes subscribed links only every few hours up to a day, so the push is the fast path.

It syncs every 5 minutes (`GOOGLE_SYNC_MINUTES`), and straight away when you save an item, accept a proposal or press **Sync now** (the bot notices within
about 30 seconds). At most 50 changes are written per cycle; the rest follow on the next one. Failures are retried and shown on the page.

### How the data flows

```mermaid
flowchart TD
  subgraph A["Input A: WDOD events"]
    G1["Google operations calendar<br/>(read only)"] -->|"bot reads every 5 min or Sync now"| OE["operational_events<br/>matched to a building by name or alias"]
  end
  subgraph B["Input B: maintenance requirements"]
    CSV["External CSV (IFM's preventive maintenance list)"] -->|"website: Import CSV (check first)"| MJ["maintenance_jobs"]
  end
  OE --> CC{"Clash check<br/>same building and overlapping time<br/>(no building match = site-wide)"}
  MJ --> CC
  CC --> REC["Recommend a date: next 3 free slots"]
  REC --> REV["Review page: WDOD accepts or rejects<br/>(slot re-checked on accept)"]
  REV --> DB[("PostgreSQL")]
  DB --> TG["Telegram: Upcoming, Major, alerts"]
  DB -->|"bot pushes, one way"| G2["Google maintenance calendar"]
  DB --> ICS[".ics feed (read-only link)"]
```

The API and website never talk to Google; only the bot does. The app never writes to the operations calendar. Editing dates, accepting a
proposal or importing a CSV re-runs the clash check and asks the bot to sync.

### Easiest: read WDOD's events from a public link (no key at all)

If you cannot get a service-account key, and WDOD's calendar is **public**, you only need its public iCal address:

1. In Google Calendar open the calendar's *Settings and sharing → Access permissions* and tick **Make available to public**
   (only do this if nothing sensitive is in the events: anyone with the address can read them).
2. Under *Integrate calendar* copy **Public address in iCal format** (it ends in `basic.ics`).
3. In `.env` set `GOOGLE_OPERATIONS_ICS_URL=<that address>` and restart. Leave the other `GOOGLE_*` lines empty.
   **Shortcut:** if you only have the *Calendar ID*, set `GOOGLE_OPERATIONS_CALENDAR_ID=<the ID>` instead and leave `GOOGLE_SERVICE_ACCOUNT_FILE`
   empty: with no key file, the app builds the public link from the ID itself (the calendar must be public).
4. The *Google Calendar* page shows *Connected* with "Public iCal link" after the first sync.

This is **read only** (nothing is published to Google) and needs no key file. Repeating events are expanded, and the same filters apply as for the
API (free, out-of-office, declined and cancelled events are ignored). **Limit:** Google caches public links, so a change on the calendar
can take a few hours to reach the website; press *Sync now* after that and it will pick up whatever Google is serving. If you have a key file, a Calendar ID is read through the API instead
(it also works for private calendars); do not set both the link and an ID together with a key file.

### Setting it up with a service account (about 15 minutes, once)

You need a Google account that can create a Google Cloud project, and edit access to the two calendars.

1. Open <https://console.cloud.google.com/>, create a **project** (any name), then *APIs & Services → Library*, search **Google Calendar API**, **Enable**.
2. *APIs & Services → Credentials → Create credentials → Service account*. Name it (for example `fm-control`), skip the optional steps, **Done**.
3. Open the new service account → *Keys → Add key → Create new key → JSON*. A file downloads. **Keep it private: it is the app's password for Google.**
   Copy its `client_email` (looks like `fm-control@your-project.iam.gserviceaccount.com`).
4. Put the file at `secrets/google-service-account.json` next to `docker-compose.yml` (create the `secrets` folder). The folder is git-ignored and
   excluded from the images: **never commit it, email it or upload it to the website.**
5. *Optional (only to publish the schedule to Google).* In Google Calendar create a new calendar called *FM maintenance*. *Settings and sharing → Share with specific people* → add the service account's
   email with **Make changes to events**. Under *Integrate calendar* copy the **Calendar ID**.
6. Open WDOD's operations calendar → *Settings and sharing → Share with specific people* → add the same email with **See all event details**.
   Copy that calendar's **Calendar ID** too. (If you use both, they must be different calendars.)
7. In `.env` set:
   ```
   GOOGLE_SERVICE_ACCOUNT_FILE=/secrets/google-service-account.json
   GOOGLE_OPERATIONS_CALENDAR_ID=<the operations calendar ID>
   GOOGLE_MAINTENANCE_CALENDAR_ID=<the FM maintenance calendar ID, or leave this line out>
   ```
   then restart (run the Start script again, or `docker compose up -d`).
8. Open the website → **Google Calendar**. It should say *Connected* within a minute and show the service-account email and the counts.

### Live test checklist (I could not run this against real Google: please do)

- [ ] The page shows **Connected**, your service-account email and both calendar IDs; no red error box.
- [ ] Press **Sync now**: within about 30 seconds *Last sync* updates and *created* matches the number of items in the next year plus the last 30 days.
- [ ] Open the maintenance calendar in Google: events are there with the right dates, times, location and `[Trade]` titles; a major project shows as `[MAJOR]`.
- [ ] Change an item's date on the website: the Google event moves within a minute; nothing is duplicated.
- [ ] Tick an item **Done**: its title gains `[DONE]`. Untick it: the prefix goes.
- [ ] Delete an item: its event disappears.
- [ ] Edit an event inside Google, then press **Sync now**: your edit is overwritten (one way, as designed).
- [ ] Add an event on the operations calendar with a building name in its location: after a sync it appears under *Operations calendar* with the building, and a maintenance item at the same time in that building shows a clash.
- [ ] Delete that operations event: it disappears from the website after the next sync.
- [ ] Subscribe the `.ics` link in a calendar app; then press *Generate a new link* and confirm the old link now returns an error.
- [ ] Take away the share on the maintenance calendar: the page shows a clear red error and recovers after you share it again.

Limits, stated plainly: only tested here against a simulated Google, never the real one; Google's API quota applies (50 writes per cycle at most); the
subscribed `.ics` link lags in Google; a recurring maintenance item is one event for its next date, not a Google recurrence series; all-day operations
events block the whole day. Events on the operations calendar that are marked *free*, out-of-office, focus time, working location or birthdays, or that the calendar owner declined, are ignored. The feed link contains its key, so it shows in web-server logs: treat logs as sensitive too.

## The website

Master control only (Vite · React · Tailwind, the BMS design tokens and conventions).

| Page | Does |
|---|---|
| Dashboard | **Overview**: counts across the stores and a per-equipment-type table. **Data**: every store as a read-only, Excel-style sheet (Scheduled & events, Operations calendar, Defect reports, Major maintenance, Landscaping visits, **Date changes**) with sheet tabs along the bottom, row numbers, sticky header and first column, click-to-sort, a filter row (dates take `>2026-12-01`, `<2026-12-31` or a range `a..b`), show/hide columns, search and **Download CSV**; each row has an Open link to the page where it is edited. *Date changes* lists every accepted recommended date: old dates (struck through), new dates, how far the start moved, the clash avoided, suggested slot or custom time, and who accepted it |
| Scheduled & events | filter by type (incl. Event and switched-off trades), Done, zone, dates, search; a **Done checkbox** on every row; paging; **Edit** any field, **assign** to a person, **delete**; **New item**; **CSV import** with a *check first* dry run and per-line skip reasons. An item with defect reports linked to it cannot be deleted (tick it Done, or deal with the reports first) |
| Landscaping | the contract's **areas** in Zones 1-4 (import from CSV `zone, area, tasks, week`, add, edit, delete), a **schedule grid** of areas by month (planned / scheduled / done; click a visit to open it), and **Generate visits**, which creates one Landscaping scheduled item per area and month (safe to repeat; edited or ticked visits are never changed). "Week 2" means the 2nd Monday of the month. The **Zone layouts** view shows the four zones side by side: import each zone's layout plan (a **PDF**, read in the browser, or a PNG/JPG; one PDF with a page per zone fills all four, and empty white margins are cropped), open a zone's **interactive map**, and click **Add pin** to drop a pin where an item or event is. A pin can create a new Landscaping item or Event, link an existing item, or just be a labelled marker; pins show the item's status by colour, can be dragged to move, and open the item. Layouts are stored in the database (max 5 MB each) |
| Major maintenance | list with phase badges (ongoing / upcoming / finished); filter by phase, building, search; **New project**, **Edit** (all fields, assignee), **delete**, **CSV import** with *check first*. The dashboard has a Major maintenance card |
| Review dates | a **compact queue** of maintenance dates that clash with a WDOD event or each other, in three tabs (Waiting / Accepted / Dismissed, with counts). One row per item: the item, *why it needs a new date* in plain words, the current dates, a dropdown of the three suggested slots (first free preselected, or pick your own time) with a before-to-after line, and **Move to this date** / **Keep current date**. A toolbar has search, a clash-type filter and *More filters* (building, time of day, dates); **Find clashes and suggest dates** works out suggestions for items due in the next N days; the nav shows how many are waiting |
| Operations calendar | WDOD's own events: list, add, edit, delete, **CSV import** (check first), matched to buildings; site-wide badge |
| Google Calendar | connection status, last sync and counts, **Sync now**, the read-only `.ics` link with **Copy** and **Generate a new link**, and the setup steps |
| Buildings | names and **aliases** used to match operations events to buildings |
| Defect reports | filter by kind/type/status; detail with matched scheduled item, reports added to it, history; **Edit** (title, description, status, priority, type, location, equipment, time), **assign**, **delete** (soft: the row stays in the database). Status changes are added to the history |
| Access | pending requests (Approve / Approve as master / Deny), tier, link a web account, revoke, reconsider |
| Equipment types | add, rename, change emoji/description, enable/disable, and **delete** a category from its Edit window (refused, with the counts, while any scheduled item or defect report still uses it: disable it instead to keep the data) |

---

## Demos: what it looks like in Telegram

These are **generated** by `tools/render_demos.py`, which drives the real bot (same handlers, conversations and buttons) with a
fake Telegram against demo data. `you ▸` is what the person types or taps; boxes are the bot's messages; `[ … ]` are buttons.
Regenerate with `--write` after changing any message.

<!-- demos:start -->

#### First run: claiming master control

On a fresh install nobody can approve you, so the launcher prints a one-time code (it also asks you for an email and password for the website). The first person to send it becomes master control. It works once, expires in 24 hours and locks after 10 wrong tries.

```text
you ▸ /start
  ┌─ bot ───────────────────────────────────────────────
  │ 🔒 You do not have access to this bot yet.
  │ 
  │ Tap the button below to ask master control for access. You only
  │    need to do this once.
  └────────────────────────────────────────────────────
  [ 🙋 Request access ]
you ▸ /claim WRONG-CODE0
  ┌─ bot ───────────────────────────────────────────────
  │ ⚠️ That code is not right (9 attempts left).
  └────────────────────────────────────────────────────
you ▸ /claim ABCDE-FGHJK
  ┌─ bot ───────────────────────────────────────────────
  │ ✅ You are master control.
  │ 
  │ Website: http://localhost:3000
  │ Sign in with owner@example.test and the password you chose.
  │ 
  │ Send /start to begin. People who message this bot can now ask
  │    you for access.
  └────────────────────────────────────────────────────
```

#### Asking for access (once)

Someone who is not approved sees no data, only a button. After they ask, the bot remembers the request: asking again does not notify anyone twice.

```text
you ▸ /start
  ┌─ bot ───────────────────────────────────────────────
  │ 🔒 You do not have access to this bot yet.
  │ 
  │ Tap the button below to ask master control for access. You only
  │    need to do this once.
  └────────────────────────────────────────────────────
  [ 🙋 Request access ]
you ▸ (taps Request access)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 📨 Request sent.
  │ 
  │ Master control has been told. You will get a message here when
  │    it is decided. You do not need to ask again.
  └────────────────────────────────────────────────────
  ┌─ bot → Alex ────────────────────────────────────────
  │ 🔔 Access request
  │ 
  │ Sam (@tester) would like to use the bot.
  │ Telegram ID: 5003
  └────────────────────────────────────────────────────
  [ ✅ Approve ]  [ ⭐ Approve as master ]
  [ ❌ Deny ]
you ▸ /service
  ┌─ bot ───────────────────────────────────────────────
  │ ⏳ Your request is waiting for approval.
  │ 
  │ Master control has been told. You will get a message here as
  │    soon as it is decided. You do not need to ask again.
  └────────────────────────────────────────────────────
```

#### Master control approves

Approve, Approve as master, or Deny, in Telegram (or on the website). The person is told immediately and never has to ask again.

```text
· Sam has just asked for access; master control received this message:
  ┌─ bot → Alex ────────────────────────────────────────
  │ 🔔 Access request
  │ 
  │ Sam (@tester) would like to use the bot.
  │ Telegram ID: 5003
  └────────────────────────────────────────────────────
  [ ✅ Approve ]  [ ⭐ Approve as master ]
  [ ❌ Deny ]
Alex ▸ (taps Approve)
  ┌─ bot → Alex (edited in place) ──────────────────────
  │ ✅ Sam approved by Alex Admin.
  └────────────────────────────────────────────────────
  ┌─ bot → Sam ─────────────────────────────────────────
  │ ✅ You have been approved.
  │ 
  │ Send /start to begin.
  └────────────────────────────────────────────────────
Sam ▸ /start
  ┌─ bot → Sam ─────────────────────────────────────────
  │ 👋 Welcome, Sam!
  │ 
  │ 🏢 Building & Facilities Management
  │ Maintenance schedules and building defects, in one place.
  │ 
  │ What would you like to look at today?
  └────────────────────────────────────────────────────
  [ 🔧 Maintenance ]  [ 🛠 Defects ]
  [ 📅 Schedule ]  [ ⋯ Others ]
```

#### /start: the main menu

A short welcome by name, one question, four buttons. Nothing else on screen.

```text
you ▸ /start
  ┌─ bot ───────────────────────────────────────────────
  │ 👋 Welcome, Tess Tan!
  │ 
  │ 🏢 Building & Facilities Management
  │ Maintenance schedules and building defects, in one place.
  │ 
  │ What would you like to look at today?
  └────────────────────────────────────────────────────
  [ 🔧 Maintenance ]  [ 🛠 Defects ]
  [ 📅 Schedule ]  [ ⋯ Others ]
```

#### Drilling in: Maintenance > Service > a trade, or the dashboard

Each tap opens the next level in the same message (edited in place). A result carries only Back and Home. Trades come from the live equipment types, so one added on the website appears here within a minute.

```text
you ▸ /start
  ┌─ bot ───────────────────────────────────────────────
  │ 👋 Welcome, Tess Tan!
  │ 
  │ 🏢 Building & Facilities Management
  │ Maintenance schedules and building defects, in one place.
  │ 
  │ What would you like to look at today?
  └────────────────────────────────────────────────────
  [ 🔧 Maintenance ]  [ 🛠 Defects ]
  [ 📅 Schedule ]  [ ⋯ Others ]
you ▸ (taps Maintenance)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 🔧 Maintenance
  │ 
  │ What would you like to see?
  └────────────────────────────────────────────────────
  [ 📅 Upcoming ]
  [ ⚙️ Service ]
  [ 🏗 Major maintenance ]
  [ ⏳ Outstanding ]  [ 👤 My jobs ]
  [ ⬅️ Back ]
you ▸ (taps Service)
  ┌─ bot (edited in place) ─────────────────────────────
  │ ⚙️ Service
  │ 
  │ See everything at once, or pick a trade.
  └────────────────────────────────────────────────────
  [ 📋 Dashboard: all trades ]
  [ ❄️ ACMV ]  [ 🛗 Lift & Escalator ]
  [ 🌳 Landscaping ]
  [ ⬅️ Back ]  [ 🏠 Home ]
you ▸ (taps ACMV)
  ┌─ bot (edited in place) ─────────────────────────────
  │ ❄️ ACMV — Routine Maintenance
  │ 
  │ ⚪ Replace chiller filters  ACMV-001
  │    📍 Location: Level 3 Plant Room
  │    🗓 Start: Sun 20 Dec 2026 09:00
  │    🏁 End: Sun 20 Dec 2026 17:00
  │    🔁 Frequency: Quarterly
  │ 
  │ ⚪ Cooling tower belt check  ACMV-002
  │    📍 Location: Roof
  │    🗓 Start: Tue 22 Dec 2026 09:00
  │    🏁 End: Tue 22 Dec 2026 12:00
  │    🔁 Frequency: Monthly
  │ 
  │ ✅ Chilled water pump inspection  ACMV-000
  │    📍 Location: Basement plant room
  │    🗓 Start: Mon 30 Nov 2026 09:00
  │    🏁 End: Mon 30 Nov 2026 12:00
  │    🔁 Frequency: Yearly
  │    ✅ Done
  │ 
  │ ──────────────
  │ 3 item(s) in this category · /service for the full dashboard
  └────────────────────────────────────────────────────
  [ ⬅️ Back ]  [ 🏠 Home ]
you ▸ (taps Back)
  ┌─ bot (edited in place) ─────────────────────────────
  │ ⚙️ Service
  │ 
  │ See everything at once, or pick a trade.
  └────────────────────────────────────────────────────
  [ 📋 Dashboard: all trades ]
  [ ❄️ ACMV ]  [ 🛗 Lift & Escalator ]
  [ 🌳 Landscaping ]
  [ ⬅️ Back ]  [ 🏠 Home ]
you ▸ (taps Dashboard: all trades)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 📋 Routine Maintenance Dashboard
  │ 
  │ ❄️ ACMV  (/acmv)
  │    🟡 2 due this week   ✅ 1 done   — 3 item(s)
  │ 
  │ 🛗 Lift & Escalator  (/lift)
  │    🟡 1 due this week   ✅ 0 done   — 1 item(s)
  │ 
  │ 🌳 Landscaping  (/landscaping)
  │    🟡 1 due this week   ✅ 0 done   — 2 item(s)
  │ 
  │ ──────────────
  │ Total: 6 item(s) · 1 done · 4 due this week
  │ 
  │ 🟡 Due in the next 7 days  ✅ Done
  │ Tap a trade command above for the details.
  └────────────────────────────────────────────────────
  [ ⬅️ Back ]  [ 🏠 Home ]
```

#### The other branches: Schedule, Defects, Others

Schedule: find by date (guided), today, next 7 or 30 days. Defects: report one (guided), open defects, my defects. Others: my account, Access (master control only), help.

```text
you ▸ /start
  ┌─ bot ───────────────────────────────────────────────
  │ 👋 Welcome, Tess Tan!
  │ 
  │ 🏢 Building & Facilities Management
  │ Maintenance schedules and building defects, in one place.
  │ 
  │ What would you like to look at today?
  └────────────────────────────────────────────────────
  [ 🔧 Maintenance ]  [ 🛠 Defects ]
  [ 📅 Schedule ]  [ ⋯ Others ]
you ▸ (taps Schedule)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 📅 Schedule
  │ 
  │ When do you want to look?
  └────────────────────────────────────────────────────
  [ 🔎 Find by date ]
  [ Today ]  [ Next 7 days ]
  [ Next 30 days ]
  [ ⬅️ Back ]
you ▸ (taps Today)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 📅 Today
  │ 
  │ Sun 20 Dec 2026 (today)
  │    ⚪ Replace chiller filters — Level 3 Plant Room ACMV-001 · due
  └────────────────────────────────────────────────────
  [ ⬅️ Back ]  [ 🏠 Home ]
you ▸ (taps Home)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 👋 Welcome, Tess Tan!
  │ 
  │ 🏢 Building & Facilities Management
  │ Maintenance schedules and building defects, in one place.
  │ 
  │ What would you like to look at today?
  └────────────────────────────────────────────────────
  [ 🔧 Maintenance ]  [ 🛠 Defects ]
  [ 📅 Schedule ]  [ ⋯ Others ]
you ▸ (taps Defects)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 🛠 Defects
  │ 
  │ What would you like to see?
  └────────────────────────────────────────────────────
  [ 📝 Report a defect ]
  [ 📂 Open defects ]  [ 👤 My defects ]
  [ ⬅️ Back ]
you ▸ (taps Home)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 👋 Welcome, Tess Tan!
  │ 
  │ 🏢 Building & Facilities Management
  │ Maintenance schedules and building defects, in one place.
  │ 
  │ What would you like to look at today?
  └────────────────────────────────────────────────────
  [ 🔧 Maintenance ]  [ 🛠 Defects ]
  [ 📅 Schedule ]  [ ⋯ Others ]
you ▸ (taps Others)
  ┌─ bot (edited in place) ─────────────────────────────
  │ ⋯ Others
  │ 
  │ What would you like to see?
  └────────────────────────────────────────────────────
  [ 👤 My account ]
  [ ❓ Help: typed commands ]
  [ ⬅️ Back ]
```

#### /whoami

Tess is an end user (Telegram only); Priya also has a web account linked; Alex is master control.

```text
you ▸ /whoami
  ┌─ bot ───────────────────────────────────────────────
  │ 👤 Your membership
  │ 
  │    Name: Tess Tan
  │    Access: end user (Telegram)
  │    Web account: not linked — /myjobs and /mydefects will be
  │    empty
  │ 
  │ Access is managed by master control.
  └────────────────────────────────────────────────────
  [ 🏠 Home ]
you ▸ /whoami
  ┌─ bot ───────────────────────────────────────────────
  │ 👤 Your membership
  │ 
  │    Name: Priya Nair
  │    Access: end user (Telegram)
  │    Web account: linked (#3883) — /myjobs, /mydefects and
  │    assignment alerts work
  │ 
  │ Access is managed by master control.
  └────────────────────────────────────────────────────
  [ 🏠 Home ]
you ▸ /whoami
  ┌─ bot ───────────────────────────────────────────────
  │ 👤 Your membership
  │ 
  │    Name: Alex Admin
  │    Access: master control (Telegram and website)
  │    Web account: not linked — /myjobs and /mydefects will be
  │    empty
  │ 
  │ Access is managed by master control.
  └────────────────────────────────────────────────────
  [ 🏠 Home ]
```

#### Event query: a quick option

The bot asks when; tap a quick option.

```text
you ▸ /events
  ┌─ bot ───────────────────────────────────────────────
  │ 📅 Event query
  │ 
  │ When do you want to look?
  │ Tap a quick option, or choose Pick a date to type one.
  └────────────────────────────────────────────────────
  [ 📅 Today ]  [ ➡️ Tomorrow ]
  [ 🗓 Next 7 days ]  [ ✏️ Pick a date ]
  [ ✖️ Cancel ]
you ▸ (taps Today)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 📅 Today · Sun 20 Dec 2026
  │ 
  │ ❄️ ACMV
  │    ⚪ Replace chiller filters — Level 3 Plant Room ACMV-001
  │       🕒 Sun 20 Dec 09:00–17:00
  └────────────────────────────────────────────────────
  [ 📅 New query ]  [ 🏠 Home ]
```

#### Event query: type a date

A day or a range ("25 Nov", "25/11 - 30/11"). It says so if it cannot read it. "Event" is an equipment type like ACMV.

```text
you ▸ (taps Event query)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 📅 Event query
  │ 
  │ When do you want to look?
  │ Tap a quick option, or choose Pick a date to type one.
  └────────────────────────────────────────────────────
  [ 📅 Today ]  [ ➡️ Tomorrow ]
  [ 🗓 Next 7 days ]  [ ✏️ Pick a date ]
  [ ✖️ Cancel ]
you ▸ (taps Pick a date)
  ┌─ bot (edited in place) ─────────────────────────────
  │ ✏️ Which date?
  │ 
  │ Type a day, or a range:
  │ 25 Nov   25/11/2026   25 Nov - 30 Nov
  └────────────────────────────────────────────────────
  [ ✖️ Cancel ]
you ▸ whenever
  ┌─ bot ───────────────────────────────────────────────
  │ 🤔 I could not read that date.
  │ 
  │ Try 25 Nov, 25/11/2026 or 25 Nov - 30 Nov.
  └────────────────────────────────────────────────────
  [ ✖️ Cancel ]
you ▸ 23 Dec
  ┌─ bot ───────────────────────────────────────────────
  │ 📅 Wed 23 Dec 2026
  │ 
  │ Nothing is scheduled in that period.
  └────────────────────────────────────────────────────
  [ 📅 New query ]  [ 🏠 Home ]
```

#### Reporting: it matches a scheduled item

The bot asks, then looks through the scheduled and earlier unscheduled records and asks "Is this it?". A yes records the report against that scheduled item.

```text
you ▸ /report
  ┌─ bot ───────────────────────────────────────────────
  │ 🛠 Report a defect  (step 1 of 4)
  │ 
  │ 🕒 When did it happen?
  │ Tap an option, or type a date and time, e.g. 25 Nov 14:30 or
  │    14:30.
  └────────────────────────────────────────────────────
  [ ⚡ Just now ]  [ 1 hour ago ]
  [ 3 hours ago ]  [ Yesterday ]
  [ ✖️ Cancel ]
you ▸ (taps Just now)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 🛠 Report a defect  (step 2 of 4)
  │ 
  │ 🔧 Which equipment type?
  └────────────────────────────────────────────────────
  [ ❄️ ACMV ]  [ 🛗 Lift & Escalator ]
  [ 🌳 Landscaping ]
  [ ⬅️ Back ]  [ ✖️ Cancel ]
you ▸ (taps ACMV)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 🛠 Report a defect  (step 3 of 4)
  │ 
  │ 📍 Where is it?
  │ Type the location, e.g. Level 3 Plant Room or Tower A lift
  │    lobby.
  └────────────────────────────────────────────────────
  [ ⬅️ Back ]  [ ✖️ Cancel ]
you ▸ Level 3 plant room
  ┌─ bot ───────────────────────────────────────────────
  │ 🛠 Report a defect  (step 4 of 4)
  │ 
  │ 📝 What is the issue?
  │ Name the equipment and what is wrong, e.g. Chiller 2 making a
  │    loud grinding noise.
  └────────────────────────────────────────────────────
  [ ⬅️ Back ]  [ ✖️ Cancel ]
you ▸ Chiller filters look blocked
  ┌─ bot ───────────────────────────────────────────────
  │ 🔎 Possible match 1 of 1  (86% similar)
  │ 
  │ 📌 Scheduled item
  │ ACMV-001: Replace chiller filters (Level 3 Plant Room)
  │ 
  │ Why: same equipment type · falls within its scheduled time ·
  │    similar location · similar description
  │ 
  │ Is this what you are reporting?
  └────────────────────────────────────────────────────
  [ ✅ Yes, this one ]
  [ 🆕 None of these ]
  [ ⬅️ Back ]  [ ✖️ Cancel ]
you ▸ (taps Yes, this one)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 🔍 Ready to submit
  │ 
  │    🕒 When: Sun 20 Dec 2026 14:16
  │    🔧 Equipment type: ❄️ ACMV
  │    📍 Location: Level 3 plant room
  │ 
  │ Chiller filters look blocked
  │ 
  │ Recorded against scheduled item ACMV-001: Replace chiller
  │    filters (Level 3 Plant Room).
  └────────────────────────────────────────────────────
  [ ✅ Submit ]
  [ ⬅️ Back ]  [ ✖️ Cancel ]
you ▸ (taps Submit)
  ┌─ bot (edited in place) ─────────────────────────────
  │ ✅ Recorded against scheduled item ACMV-001.
  │ 
  │ 🛠 Chiller filters look blocked  #521
  │ 
  │ Thank you. It has been logged.
  └────────────────────────────────────────────────────
  [ 🛠 Report another ]  [ 🏠 Home ]
```

#### Reporting: nothing similar, so a fresh report

When neither store has a close match the bot says so and guides a new report: specific equipment (optional), priority, optional photo, confirm.

```text
you ▸ /report
  ┌─ bot ───────────────────────────────────────────────
  │ 🛠 Report a defect  (step 1 of 4)
  │ 
  │ 🕒 When did it happen?
  │ Tap an option, or type a date and time, e.g. 25 Nov 14:30 or
  │    14:30.
  └────────────────────────────────────────────────────
  [ ⚡ Just now ]  [ 1 hour ago ]
  [ 3 hours ago ]  [ Yesterday ]
  [ ✖️ Cancel ]
you ▸ (taps 3 hours ago)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 🛠 Report a defect  (step 2 of 4)
  │ 
  │ 🔧 Which equipment type?
  └────────────────────────────────────────────────────
  [ ❄️ ACMV ]  [ 🛗 Lift & Escalator ]
  [ 🌳 Landscaping ]
  [ ⬅️ Back ]  [ ✖️ Cancel ]
you ▸ (taps Landscaping)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 🛠 Report a defect  (step 3 of 4)
  │ 
  │ 📍 Where is it?
  │ Type the location, e.g. Level 3 Plant Room or Tower A lift
  │    lobby.
  └────────────────────────────────────────────────────
  [ ⬅️ Back ]  [ ✖️ Cancel ]
you ▸ Podium garden, Zone 1
  ┌─ bot ───────────────────────────────────────────────
  │ 🛠 Report a defect  (step 4 of 4)
  │ 
  │ 📝 What is the issue?
  │ Name the equipment and what is wrong, e.g. Chiller 2 making a
  │    loud grinding noise.
  └────────────────────────────────────────────────────
  [ ⬅️ Back ]  [ ✖️ Cancel ]
you ▸ Sprinkler head leaking onto the path
  ┌─ bot ───────────────────────────────────────────────
  │ 🔎 Possible match 1 of 1  (63% similar)
  │ 
  │ 📌 Scheduled item
  │ LAND-002: Lawn mowing and edging (Podium garden)
  │ 
  │ Why: same equipment type · falls within its scheduled time ·
  │    similar location
  │ 
  │ Is this what you are reporting?
  └────────────────────────────────────────────────────
  [ ✅ Yes, this one ]
  [ 🆕 None of these ]
  [ ⬅️ Back ]  [ ✖️ Cancel ]
you ▸ Sprinkler head 3
  ┌─ bot ───────────────────────────────────────────────
  │ 🤔 I didn't recognise that. Send /start to see what I can do.
  └────────────────────────────────────────────────────
you ▸ (taps High)
you ▸ (taps Skip)
you ▸ (taps Submit)
```

#### Reporting: it matches an earlier unscheduled report

Matches are offered most-similar first across both stores (a scheduled item wins a near tie). Saying yes adds the new sighting to it instead of creating a duplicate. "None of these" would create a fresh report.

```text
you ▸ /report
  ┌─ bot ───────────────────────────────────────────────
  │ 🛠 Report a defect  (step 1 of 4)
  │ 
  │ 🕒 When did it happen?
  │ Tap an option, or type a date and time, e.g. 25 Nov 14:30 or
  │    14:30.
  └────────────────────────────────────────────────────
  [ ⚡ Just now ]  [ 1 hour ago ]
  [ 3 hours ago ]  [ Yesterday ]
  [ ✖️ Cancel ]
you ▸ (taps Just now)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 🛠 Report a defect  (step 2 of 4)
  │ 
  │ 🔧 Which equipment type?
  └────────────────────────────────────────────────────
  [ ❄️ ACMV ]  [ 🛗 Lift & Escalator ]
  [ 🌳 Landscaping ]
  [ ⬅️ Back ]  [ ✖️ Cancel ]
you ▸ (taps ACMV)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 🛠 Report a defect  (step 3 of 4)
  │ 
  │ 📍 Where is it?
  │ Type the location, e.g. Level 3 Plant Room or Tower A lift
  │    lobby.
  └────────────────────────────────────────────────────
  [ ⬅️ Back ]  [ ✖️ Cancel ]
you ▸ cooling tower 2 on the roof
  ┌─ bot ───────────────────────────────────────────────
  │ 🛠 Report a defect  (step 4 of 4)
  │ 
  │ 📝 What is the issue?
  │ Name the equipment and what is wrong, e.g. Chiller 2 making a
  │    loud grinding noise.
  └────────────────────────────────────────────────────
  [ ⬅️ Back ]  [ ✖️ Cancel ]
you ▸ Cooling tower fan grinding again
  ┌─ bot ───────────────────────────────────────────────
  │ 🔎 Possible match 1 of 2  (92% similar)
  │ 
  │ 🛠 Earlier unscheduled report
  │ #520: Cooling tower fan is grinding loudly (Roof cooling tower
  │    2)
  │ 
  │ Why: same equipment type · reported around the same time ·
  │    similar location · similar description
  │ 
  │ Is this what you are reporting?
  └────────────────────────────────────────────────────
  [ ✅ Yes, this one ]
  [ ➡️ Next match ]
  [ 🆕 None of these ]
  [ ⬅️ Back ]  [ ✖️ Cancel ]
you ▸ (taps Yes, this one)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 🔍 Ready to submit
  │ 
  │    🕒 When: Sun 20 Dec 2026 14:16
  │    🔧 Equipment type: ❄️ ACMV
  │    📍 Location: cooling tower 2 on the roof
  │ 
  │ Cooling tower fan grinding again
  │ 
  │ Added to the earlier report #520: Cooling tower fan is grinding
  │    loudly (Roof cooling tower 2).
  └────────────────────────────────────────────────────
  [ ✅ Submit ]
  [ ⬅️ Back ]  [ ✖️ Cancel ]
you ▸ (taps Submit)
  ┌─ bot (edited in place) ─────────────────────────────
  │ ✅ Added to the earlier report #520.
  │ 
  │ 🛠 Cooling tower fan grinding again  #522
  │ 
  │ Thank you. It has been logged.
  └────────────────────────────────────────────────────
  [ 🛠 Report another ]  [ 🏠 Home ]
```

#### Back and Cancel

Every step has Back and Cancel; /cancel works anywhere. Nothing is logged on cancel. A flow left alone for 30 minutes is dropped with a message.

```text
you ▸ /report
  ┌─ bot ───────────────────────────────────────────────
  │ 🛠 Report a defect  (step 1 of 4)
  │ 
  │ 🕒 When did it happen?
  │ Tap an option, or type a date and time, e.g. 25 Nov 14:30 or
  │    14:30.
  └────────────────────────────────────────────────────
  [ ⚡ Just now ]  [ 1 hour ago ]
  [ 3 hours ago ]  [ Yesterday ]
  [ ✖️ Cancel ]
you ▸ (taps Just now)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 🛠 Report a defect  (step 2 of 4)
  │ 
  │ 🔧 Which equipment type?
  └────────────────────────────────────────────────────
  [ ❄️ ACMV ]  [ 🛗 Lift & Escalator ]
  [ 🌳 Landscaping ]
  [ ⬅️ Back ]  [ ✖️ Cancel ]
you ▸ (taps Lift & Escalator)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 🛠 Report a defect  (step 3 of 4)
  │ 
  │ 📍 Where is it?
  │ Type the location, e.g. Level 3 Plant Room or Tower A lift
  │    lobby.
  └────────────────────────────────────────────────────
  [ ⬅️ Back ]  [ ✖️ Cancel ]
you ▸ (taps Back)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 🛠 Report a defect  (step 2 of 4)
  │ 
  │ 🔧 Which equipment type?
  └────────────────────────────────────────────────────
  [ ❄️ ACMV ]  [ 🛗 Lift & Escalator ]
  [ 🌳 Landscaping ]
  [ ⬅️ Back ]  [ ✖️ Cancel ]
you ▸ (taps Back)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 🛠 Report a defect  (step 1 of 4)
  │ 
  │ 🕒 When did it happen?
  │ Tap an option, or type a date and time, e.g. 25 Nov 14:30 or
  │    14:30.
  └────────────────────────────────────────────────────
  [ ⚡ Just now ]  [ 1 hour ago ]
  [ 3 hours ago ]  [ Yesterday ]
  [ ✖️ Cancel ]
you ▸ (taps Cancel)
  ┌─ bot (edited in place) ─────────────────────────────
  │ ❎ Cancelled. Nothing was logged.
  └────────────────────────────────────────────────────
  [ 🛠 Report another ]  [ 🏠 Home ]
```

#### /service

Every equipment type on one screen. Types come from the editable list.

```text
you ▸ /service
  ┌─ bot ───────────────────────────────────────────────
  │ ⚙️ Service
  │ 
  │ See everything at once, or pick a trade.
  └────────────────────────────────────────────────────
  [ 📋 Dashboard: all trades ]
  [ ❄️ ACMV ]  [ 🛗 Lift & Escalator ]
  [ 🌳 Landscaping ]
  [ ⬅️ Back ]  [ 🏠 Home ]
```

#### /acmv  (and /lift, /landscaping, /event)

One equipment type, not-done items first, soonest due first. Frequency and Due replace the old Type, Status and Next job. Commands exist for the types present at start-up; types added later are always one tap away in the menu.

```text
you ▸ /acmv
  ┌─ bot ───────────────────────────────────────────────
  │ ❄️ ACMV — Routine Maintenance
  │ 
  │ ⚪ Replace chiller filters  ACMV-001
  │    📍 Location: Level 3 Plant Room
  │    🗓 Start: Sun 20 Dec 2026 09:00
  │    🏁 End: Sun 20 Dec 2026 17:00
  │    🔁 Frequency: Quarterly
  │ 
  │ ⚪ Cooling tower belt check  ACMV-002
  │    📍 Location: Roof
  │    🗓 Start: Tue 22 Dec 2026 09:00
  │    🏁 End: Tue 22 Dec 2026 12:00
  │    🔁 Frequency: Monthly
  │ 
  │ ✅ Chilled water pump inspection  ACMV-000
  │    📍 Location: Basement plant room
  │    🗓 Start: Mon 30 Nov 2026 09:00
  │    🏁 End: Mon 30 Nov 2026 12:00
  │    🔁 Frequency: Yearly
  │    ✅ Done
  │ 
  │ ──────────────
  │ 3 item(s) in this category · /service for the full dashboard
  └────────────────────────────────────────────────────
  [ ⬅️ Back ]  [ 🏠 Home ]
```

#### Tapping a button

Buttons edit the message in place instead of adding a new one.

```text
you ▸ (taps Lift)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 🛗 LIFT & ESCALATOR — Routine Maintenance
  │ 
  │ ⚪ Quarterly lift inspection  LIFT-001
  │    📍 Location: Block A lifts
  │    🗓 Start: Mon 21 Dec 2026 10:00
  │    🏁 End: Mon 21 Dec 2026 12:00
  │    🔁 Frequency: Quarterly
  │ 
  │ ──────────────
  │ 1 item(s) in this category · /service for the full dashboard
  └────────────────────────────────────────────────────
  [ ⬅️ Back ]  [ 🏠 Home ]
```

#### /pending

Everything not yet completed.

```text
you ▸ /pending
  ┌─ bot ───────────────────────────────────────────────
  │ ⏳ Outstanding (all trades)
  │ 
  │ ❄️ ACMV
  │    ⚪ Replace chiller filters — Level 3 Plant Room — due Week 3
  │    December 2026
  │    ⚪ Cooling tower belt check — Roof — due Week 4 December 2026
  │ 
  │ 🛗 Lift & Escalator
  │    ⚪ Quarterly lift inspection — Block A lifts — due Week 3
  │    December 2026
  │ 
  │ 🌳 Landscaping
  │    ⚪ Hedge trimming — Entrance drive — due Week 3 December 2026
  │    ⚪ Lawn mowing and edging — Podium garden — due Week 3
  │    December 2026
  │ 
  │ 5 outstanding item(s) in total.
  └────────────────────────────────────────────────────
  [ ⬅️ Back ]  [ 🏠 Home ]
```

#### /myjobs

Master control assigns an item to Tess on the website; she is a Telegram-only end user, and it shows here (and with "Assigned to" on the website). Priya has nothing assigned, so she sees nothing, never "everything".

```text
you ▸ /myjobs
  ┌─ bot ───────────────────────────────────────────────
  │ 🔧 Your Maintenance Jobs
  │ 
  │ ⚪ Hedge trimming  LAND-001
  │    📍 Location: Entrance drive
  │    🗺 Zone: 2
  │    🗓 Start: Thu 17 Dec 2026 09:00
  │    🏁 End: Thu 17 Dec 2026 13:00
  │    🔁 Frequency: Monthly
  │    👤 Assigned to: Tess Tan
  │ 
  │ ⚪ Replace chiller filters  ACMV-001
  │    📍 Location: Level 3 Plant Room
  │    🗓 Start: Sun 20 Dec 2026 09:00
  │    🏁 End: Sun 20 Dec 2026 17:00
  │    🔁 Frequency: Quarterly
  │    👤 Assigned to: Tess Tan
  │ 
  │ 2 item(s) assigned to you.
  └────────────────────────────────────────────────────
  [ ⬅️ Back ]  [ 🏠 Home ]
you ▸ /myjobs
  ┌─ bot ───────────────────────────────────────────────
  │ ✅ No maintenance jobs are assigned to you.
  └────────────────────────────────────────────────────
  [ ⬅️ Back ]  [ 🏠 Home ]
```

#### /defects

Open reports, newest first, up to 25. Reports added to an earlier one are not listed twice.

```text
you ▸ /defects
  ┌─ bot ───────────────────────────────────────────────
  │ 🛠 Open Defects
  │ 
  │ 🔴 Cooling tower fan is grinding loudly  #520
  │    📊 Status: Open
  │    🔸 Priority: medium
  │    🗓 Reported: 20 Dec 2026
  │ 
  │ 🔴 Chiller filters look blocked  #521
  │    📊 Status: Open
  │    🔸 Priority: medium
  │    🗓 Reported: 20 Dec 2026
  │ 
  │ 2 defect(s).
  └────────────────────────────────────────────────────
  [ ⬅️ Back ]  [ 🏠 Home ]
```

#### /calendar and /today

`/calendar [today|week|month]` and the /today shortcut.

```text
you ▸ /calendar
  ┌─ bot ───────────────────────────────────────────────
  │ 📅 Next 7 days
  │ 
  │ Sun 20 Dec 2026 (today)
  │    ⚪ Replace chiller filters — Level 3 Plant Room ACMV-001 · due
  │ 
  │ Mon 21 Dec 2026 (tomorrow)
  │    ⚪ Lawn mowing and edging — Podium garden LAND-002 · due
  │    ⚪ Quarterly lift inspection — Block A lifts LIFT-001 · due
  │ 
  │ Tue 22 Dec 2026
  │    ⚪ Cooling tower belt check — Roof ACMV-002 · due
  └────────────────────────────────────────────────────
  [ ⬅️ Back ]  [ 🏠 Home ]
you ▸ /today
  ┌─ bot ───────────────────────────────────────────────
  │ 📅 Today
  │ 
  │ Sun 20 Dec 2026 (today)
  │    ⚪ Replace chiller filters — Level 3 Plant Room ACMV-001 · due
  └────────────────────────────────────────────────────
  [ ⬅️ Back ]  [ 🏠 Home ]
```

#### /access  (master control only)

Pending requests with buttons, and who has access. End users get "Only master control can do that".

```text
you ▸ /access
  ┌─ bot ───────────────────────────────────────────────
  │ 🛡 Access
  │ 
  │ No pending requests.
  │ 
  │ Approved:
  │    • Sam — end user
  │    • Priya Nair — end user
  │    • Tess Tan — end user
  │    • Alex Admin — master control
  └────────────────────────────────────────────────────
```

#### Assignment alerts (pushed by the bot)

Anyone with access can be assigned, including a Telegram-only end user. They are messaged once per assignment (and again if it is reassigned to them), with a button to open their list. Checked every 30 s, retried on failure.

```text
· Master control assigned two scheduled items, a major maintenance project and a defect to Tess on the website. Within about 30 seconds:
  ┌─ bot → Tess ────────────────────────────────────────
  │ 🔔 A defect has been assigned to you.
  │ 
  │ 🔴 Water leak at B2 pump room  #523
  │    📊 Status: Open
  │    🔺 Priority: high
  │    👤 Assigned to: Tess Tan
  │    🗓 Reported: 20 Dec 2026
  │ 
  │ Steady drip from the main valve.
  │ 
  │ Use /mydefects to see everything assigned to you.
  └────────────────────────────────────────────────────
  [ 📂 My defects ]  [ 🏠 Home ]
  ┌─ bot → Tess ────────────────────────────────────────
  │ 🔔 A scheduled item has been assigned to you.
  │ 
  │ ⚪ Replace chiller filters  ACMV-001
  │    📍 Location: Level 3 Plant Room
  │    🗓 Start: Sun 20 Dec 2026 09:00
  │    🏁 End: Sun 20 Dec 2026 17:00
  │    🔁 Frequency: Quarterly
  │    👤 Assigned to: Tess Tan
  │ 
  │ Tap My jobs below, or send /myjobs, to see everything assigned
  │    to you.
  └────────────────────────────────────────────────────
  [ 👤 My jobs ]  [ 🏠 Home ]
  ┌─ bot → Tess ────────────────────────────────────────
  │ 🔔 A scheduled item has been assigned to you.
  │ 
  │ ⚪ Hedge trimming  LAND-001
  │    📍 Location: Entrance drive
  │    🗺 Zone: 2
  │    🗓 Start: Thu 17 Dec 2026 09:00
  │    🏁 End: Thu 17 Dec 2026 13:00
  │    🔁 Frequency: Monthly
  │    👤 Assigned to: Tess Tan
  │ 
  │ Tap My jobs below, or send /myjobs, to see everything assigned
  │    to you.
  └────────────────────────────────────────────────────
  [ 👤 My jobs ]  [ 🏠 Home ]
  ┌─ bot → Tess ────────────────────────────────────────
  │ 🔔 A major maintenance project has been assigned to you.
  │ 
  │ 🟡 Chiller plant replacement  MAJ-001
  │    📝 Replace two water-cooled chillers and pipework
  │    🏢 Contractor: Carrier Pte Ltd
  │    🗓 10 Dec 09:00 → 09 Jan 09:00  ·  ongoing
  │    👤 Assigned to: Tess Tan
  │ 
  │ Tap My jobs below, or send /myjobs, to see everything assigned
  │    to you.
  └────────────────────────────────────────────────────
  [ 👤 My jobs ]  [ 🏠 Home ]
```

#### Reminder before an item is due

A scheduled item assigned to someone is reminded the day before it starts (or is due), while it is not Done. An item already past its date gets no reminder. Sent once.

```text
· The day before an item is due (once):
  ┌─ bot → Tess ────────────────────────────────────────
  │ ⏰ Reminder: an item assigned to you is due soon.
  │ 
  │ ⚪ Replace chiller filters  ACMV-001
  │    📍 Location: Level 3 Plant Room
  │    🗓 Start: Sun 20 Dec 2026 09:00
  │    🏁 End: Sun 20 Dec 2026 17:00
  │    🔁 Frequency: Quarterly
  │    👤 Assigned to: Tess Tan
  │ 
  │ Send /myjobs to see everything assigned to you.
  └────────────────────────────────────────────────────
  [ 👤 My jobs ]  [ 🏠 Home ]
```

#### /major  (Maintenance > Major maintenance)

Major maintenance is kept apart from routine items: separate projects with a scope, a contractor and dates, and no status. The dates decide the phase: ongoing, upcoming, finished (hidden until asked). Read-only in Telegram; master control edits them on the website.

```text
you ▸ /major
  ┌─ bot ───────────────────────────────────────────────
  │ 🏗 Major Maintenance
  │ 
  │ Ongoing (1)
  │ 
  │ 🟡 Chiller plant replacement  MAJ-001
  │    📝 Replace two water-cooled chillers and pipework
  │    🏢 Contractor: Carrier Pte Ltd
  │    🗓 10 Dec 09:00 → 09 Jan 09:00  ·  ongoing
  │    👤 Assigned to: Tess Tan
  │ 
  │ Upcoming (1)
  │ 
  │ ⚪ Lift 3 modernisation  MAJ-002
  │    📝 New controller and drive
  │    🏢 Contractor: Otis Engineering
  │    🗓 03 Jan 09:00 → 20 Mar 09:00  ·  upcoming
  │ 
  │ 1 finished project(s) hidden.
  └────────────────────────────────────────────────────
  [ 🏁 Show finished ]
  [ ⬅️ Back ]  [ 🏠 Home ]
you ▸ (taps Show finished)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 🏗 Major Maintenance
  │ 
  │ Ongoing (1)
  │ 
  │ 🟡 Chiller plant replacement  MAJ-001
  │    📝 Replace two water-cooled chillers and pipework
  │    🏢 Contractor: Carrier Pte Ltd
  │    🗓 10 Dec 09:00 → 09 Jan 09:00  ·  ongoing
  │    👤 Assigned to: Tess Tan
  │ 
  │ Upcoming (1)
  │ 
  │ ⚪ Lift 3 modernisation  MAJ-002
  │    📝 New controller and drive
  │    🏢 Contractor: Otis Engineering
  │    🗓 03 Jan 09:00 → 20 Mar 09:00  ·  upcoming
  │ 
  │ Finished (1)
  │ 
  │ ✅ Irrigation upgrade  MAJ-000
  │    📝 New controllers for Zones 1 to 4
  │    🏢 Contractor: GreenScape
  │    🗓 21 Oct 09:00 → 20 Nov 09:00  ·  finished
  └────────────────────────────────────────────────────
  [ ⬅️ Hide finished ]
  [ ⬅️ Back ]  [ 🏠 Home ]
```

#### /myjobs  (with a project assigned)

Projects assigned to you are listed under their own heading, next to routine jobs.

```text
you ▸ /myjobs
  ┌─ bot ───────────────────────────────────────────────
  │ 🔧 Your Maintenance Jobs
  │ 
  │ ⚪ Hedge trimming  LAND-001
  │    📍 Location: Entrance drive
  │    🗺 Zone: 2
  │    🗓 Start: Thu 17 Dec 2026 09:00
  │    🏁 End: Thu 17 Dec 2026 13:00
  │    🔁 Frequency: Monthly
  │    👤 Assigned to: Tess Tan
  │ 
  │ ⚪ Replace chiller filters  ACMV-001
  │    📍 Location: Level 3 Plant Room
  │    🗓 Start: Sun 20 Dec 2026 09:00
  │    🏁 End: Sun 20 Dec 2026 17:00
  │    🔁 Frequency: Quarterly
  │    👤 Assigned to: Tess Tan
  │ 
  │ 🏗 Your Major Maintenance
  │ 
  │ 🟡 Chiller plant replacement  MAJ-001
  │    📝 Replace two water-cooled chillers and pipework
  │    🏢 Contractor: Carrier Pte Ltd
  │    🗓 10 Dec 09:00 → 09 Jan 09:00  ·  ongoing
  │    👤 Assigned to: Tess Tan
  │ 
  │ 3 item(s) assigned to you.
  └────────────────────────────────────────────────────
  [ ⬅️ Back ]  [ 🏠 Home ]
```

#### /upcoming  (Maintenance > Upcoming)

Everything not yet done, in one list, with the counts on top. Each item shows its start and end, and the next 7 days are 🟡; there is no overdue marker. The sort button cycles Soonest first, Latest first and By trade; the filter chips show All, This week or This month; long lists are paged (8 per page) with Prev and Next. Done items, switched-off trades and Major maintenance are not in it.

```text
you ▸ /upcoming
  ┌─ bot ───────────────────────────────────────────────
  │ 📅 Upcoming maintenance
  │ 4 this week · 5 not done
  │ Showing: All · Sorted: Soonest first
  │ 
  │ ⚪ Thu 17 Dec 09:00-13:00 — Hedge trimming
  │       Entrance drive · Zone 2 · LAND-001 · Monthly
  │ 🟡 Sun 20 Dec 09:00-17:00  (today) — Replace chiller filters
  │       Level 3 Plant Room · ACMV-001 · Quarterly
  │ 🟡 Mon 21 Dec 09:00-13:00  (tomorrow) — Lawn mowing and edging
  │       Podium garden · Zone 1 · LAND-002 · Weekly
  │ 🟡 Mon 21 Dec 10:00-12:00  (tomorrow) — Quarterly lift inspection
  │       Block A lifts · LIFT-001 · Quarterly
  │ 🟡 Tue 22 Dec 09:00-12:00  (in 2 days) — Cooling tower belt check
  │       Roof · ACMV-002 · Monthly
  └────────────────────────────────────────────────────
  [ ↕ Sort: Soonest first ]
  [ ✔ All ]  [ 🟡 This week ]  [ 🗓 This month ]
  [ ⬅️ Back ]  [ 🏠 Home ]
you ▸ (taps Sort: Soonest first)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 📅 Upcoming maintenance
  │ 4 this week · 5 not done
  │ Showing: All · Sorted: Latest first
  │ 
  │ 🟡 Tue 22 Dec 09:00-12:00  (in 2 days) — Cooling tower belt check
  │       Roof · ACMV-002 · Monthly
  │ 🟡 Mon 21 Dec 09:00-13:00  (tomorrow) — Lawn mowing and edging
  │       Podium garden · Zone 1 · LAND-002 · Weekly
  │ 🟡 Mon 21 Dec 10:00-12:00  (tomorrow) — Quarterly lift inspection
  │       Block A lifts · LIFT-001 · Quarterly
  │ 🟡 Sun 20 Dec 09:00-17:00  (today) — Replace chiller filters
  │       Level 3 Plant Room · ACMV-001 · Quarterly
  │ ⚪ Thu 17 Dec 09:00-13:00 — Hedge trimming
  │       Entrance drive · Zone 2 · LAND-001 · Monthly
  └────────────────────────────────────────────────────
  [ ↕ Sort: Latest first ]
  [ ✔ All ]  [ 🟡 This week ]  [ 🗓 This month ]
  [ ⬅️ Back ]  [ 🏠 Home ]
you ▸ (taps This week)
  ┌─ bot (edited in place) ─────────────────────────────
  │ 📅 Upcoming maintenance
  │ 4 this week · 5 not done
  │ Showing: This week · Sorted: Latest first
  │ 
  │ 🟡 Tue 22 Dec 09:00-12:00  (in 2 days) — Cooling tower belt check
  │       Roof · ACMV-002 · Monthly
  │ 🟡 Mon 21 Dec 09:00-13:00  (tomorrow) — Lawn mowing and edging
  │       Podium garden · Zone 1 · LAND-002 · Weekly
  │ 🟡 Mon 21 Dec 10:00-12:00  (tomorrow) — Quarterly lift inspection
  │       Block A lifts · LIFT-001 · Quarterly
  │ 🟡 Sun 20 Dec 09:00-17:00  (today) — Replace chiller filters
  │       Level 3 Plant Room · ACMV-001 · Quarterly
  └────────────────────────────────────────────────────
  [ ↕ Sort: Latest first ]
  [ All ]  [ ✔ 🟡 This week ]  [ 🗓 This month ]
  [ ⬅️ Back ]  [ 🏠 Home ]
```

#### Scheduling: clashes and recommended dates (website)

Produced by the real engine from three operations events: "Tower B lobby" matches Block 2 through its alias, a site-wide fire alarm test has no location, and a Block 1 event does not clash with a Block 2 item. The recommendation keeps the 3-hour duration and slides to the first free time (14:00 the same day), then offers the next days.

```text
Item        LIFT-210  Lift 2 safety gear test  (Block 2, Quarterly)
Planned     Tue 22 Dec 09:00 -> 12:00

Clashes on the planned dates:
  ! Tenant fair  [Block 2]  Tue 22 Dec 08:00 -> 14:00

Recommended dates (same duration, working days only):
  1. Tue 22 Dec 14:00 -> 17:00   <- first free
  2. Wed 23 Dec 10:00 -> 13:00
  3. Thu 24 Dec 09:00 -> 12:00

Nothing changes until WDOD accepts a recommendation (the date is checked again when accepted).
```

<!-- demos:end -->

---

## Setup

### A. The launcher (recommended)
See [One-click download](#one-click-download-mac-and-windows). It does everything below for you.

### B. Everything with Docker Compose by hand

```bash
cp .env.example .env        # set TELEGRAM_BOT_TOKEN (from @BotFather) and SECRET_KEY (long random value)
docker compose up --build   # db + migrate + api + web + bot
```
Website: <http://localhost:3000>. Then create the first master control (below).

### C. Without Docker
Prerequisites: Python 3.11+, PostgreSQL, Node 20+ (website only).

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r api/requirements.txt                  # bot + API (use requirements.txt for the bot alone)
cp .env.example .env                                 # set TELEGRAM_BOT_TOKEN, SECRET_KEY, DATABASE_URL
alembic -c migrations/alembic.ini upgrade head       # creates every table (works on an empty database)
python -m botapp.main                                # the bot
flask --app api.app run --port 5000                  # the API      (separate terminal)
cd web && npm install && npm run dev                 # the website  (separate terminal, http://localhost:3000)
```

### First master control (once)
**With the launcher this is automatic.** By hand, the safest way is the setup code:
`python -m botapp.admin first-run` asks for an email and password and prints a one-time code; send `/claim CODE` to your bot
and you are master control with a website login. The code is single-use, expires in 24 hours, locks after 10 wrong guesses,
only hashes are stored, and it stops working the moment any master control exists. See
[First sign-in](#first-sign-in-creating-the-admin-account) for the walkthrough and what to do when it goes wrong. Or, the manual way:

1. Send `/start` to your bot; it offers *Request access*. Tap it (this also tells you your Telegram ID).
2. On the host: `python -m botapp.admin requests` then `python -m botapp.admin approve <TELEGRAM_ID> --master`
   (or in one step: `python -m botapp.admin add <TELEGRAM_ID> "Your Name" --master`).
3. For the website: `python -m botapp.admin web-login <TELEGRAM_ID> you@example.com` (prompts for a password, 10+ characters).
4. Sign in at the website. From now on approve everyone else there or in Telegram.

With Docker, prefix commands: `docker compose run --rm migrate python -m botapp.admin …`.

### Load your data
Operations events (what WDOD itself is doing) load on the **Operations calendar** page: `title, starts_at, ends_at, location, notes`
(see `samples/sample_operations_calendar.csv`). Re-importing the same file updates rather than duplicates.

Major maintenance projects load the same way on the **Major maintenance** page (*Import CSV*, *Check first*) or with
`samples/sample_major_maintenance.csv` as a model. Columns: `ref, title, scope, contractor, building, starts_at, ends_at, notes`;
`title` and `starts_at` are required; rows with an existing `ref` are updated; a blank `ref` gets the next `MAJ-` number.

Scheduled items:
Website → *Scheduled & events* → *Import CSV* (use *Check first*), or `python -m botapp.admin import-csv file.csv [--dry-run]`.
Columns (case-insensitive, common aliases accepted): `job_ref, category, description, location, building, frequency, zone,
starts_at, ends_at, estimated_completion (the due date), schedule_note, done`. `category` (an equipment type name or key),
`description` and `location` are required; `Event` is a valid category; **Landscaping rows also need a `zone` (1-4)**;
`frequency` is Weekly, Fortnightly, Monthly, Quarterly, Half-yearly or Yearly; `building` is matched by name (created if new).
Older files with `maintenance_type`, `status` or `next_job_date` columns still import: those are ignored, except that a
status of Completed marks the item done. A ready-made example is `samples/sample_schedule.csv`. Rows with an existing `job_ref` are updated. Bad rows are skipped
with their line number and reason; good rows still load. (There is no JSON-schema validation yet.)

| Variable | Used by | Purpose |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | bot | from @BotFather |
| `DATABASE_URL` | all | the shared PostgreSQL database (Compose sets it for you) |
| `SECRET_KEY` | API | signs website logins |
| `TZ` | bot, API | decides what "today" means (e.g. `Asia/Singapore`) |
| `WEB_PORT` | Compose | website port (default 3000; the launcher picks another if it is busy) |
| `FM_REGISTRY`, `FM_VERSION` | Compose | where to pull the prebuilt images from, and which version (defaults: this repo's owner, `latest`) |
| `JWT_HOURS` | API | website session length (default 12) |

---

## Administration (CLI)

`python -m botapp.admin <command>` (run from the repository root):

| Command | Does |
|---|---|
| `first-run` | fresh install: choose the first admin's email and password; prints the one-time `/claim` code |
| `setup-status` | exit code 0 if a master control exists, 1 if not |
| `requests` / `members` | list pending requests / everyone |
| `approve CHAT_ID [--master]`, `deny`, `revoke`, `set-tier CHAT_ID end_user\|master_control` | decide (the person is told by the bot) |
| `add CHAT_ID "Name" [--master] [--web-user ID]` | add someone already approved |
| `link-user CHAT_ID USER_ID` / `--clear` | link / unlink a web account |
| `web-login CHAT_ID EMAIL [--reset]` | give a master control member a website login |
| `types`, `add-type KEY "Name" [--emoji X --blurb T]`, `edit-type KEY [--name …] [--disable\|--enable]` | equipment types |
| `import-csv FILE [--dry-run]` | load scheduled items / events |
| `remove CHAT_ID` | delete a member |

---

## Tests

```bash
createdb fm_test
DATABASE_URL=postgresql:///fm_test alembic -c migrations/alembic.ini upgrade head
TEST_DATABASE_URL=postgresql:///fm_test pytest
```
Each test runs in a rolled-back transaction. They need PostgreSQL (native enums), not SQLite. Highlights: the full Telegram
conversations run through the **real dispatcher** (`tests/harness.py`), the access rules (including the last-master guard and
"one request"), the similarity ranking, the importer's bad-row handling, every API endpoint and its auth, and migrations
on both an empty and an existing database.

## Troubleshooting

| Symptom | Cause |
|---|---|
| "CANNOT START - TOKEN PROBLEM" / "TELEGRAM REJECTED YOUR TOKEN" | token missing, mis-copied or revoked (@BotFather → `/mybots`) |
| "CANNOT START - DATABASE PROBLEM … connection refused" | PostgreSQL is not running or `DATABASE_URL` is wrong |
| "… missing table(s)" / "… missing column(s)" | run `alembic -c migrations/alembic.ini upgrade head` |
| Website: "does not have website access" | the person is not an approved **master control** member linked to a web login (`web-login`) |
| Website: "Your website access has been withdrawn" | they were revoked or demoted |
| Someone approved on the website did not get a message | the bot delivers it within ~30 s; the bot must be running |
| `/myjobs` empty for someone who should have jobs | the item is not assigned to *them* (check *Assigned to* on the website). A web account is not needed |
| Assigned someone but they got no message | the bot delivers within ~30 s and must be running; the person must be approved and must have started the bot (a blocked bot is not retried) |
| Two bots fighting | one polling process per token |
| Launcher: "Docker is not installed" / "not running" | install Docker Desktop and open it once; the launcher then waits for it |
| Launcher: "cannot be opened ... unidentified developer" (Mac) | right-click the file → *Open*, or `xattr -dr com.apple.quarantine <folder>` |
| Launcher: "Windows protected your PC" | *More info → Run anyway* (right-click the zip → Properties → *Unblock* before extracting avoids it) |
| "port is already allocated" | change `WEB_PORT` in `.env`, then run the launcher again |

## Known limitations

* **Messages sent while the bot is offline are discarded** (`drop_pending_updates=True`).
* Similarity is a transparent heuristic, not machine learning; thresholds (`core/similarity.py`) may need tuning on real data.
* No JSON-schema validation of CSVs yet (basic checks only).
* Photos: the largest Telegram size at or under 400 KB, otherwise the smallest; no resizing.
* Website edits are last-write-wins: if two people edit the same item at once, the later save overwrites the earlier (only the fields each changed). There is no edit history for scheduled items; defects record status changes.
* Reports cannot be added from the website (they come from Telegram); scheduled items can.
* A command for an equipment type added while the bot is running works (`/<key>`), and it appears under Maintenance > Service within a minute.
* Docker Compose and the Dockerfiles are validated (`docker compose config`) and the Mac launcher is tested against a fake Docker, but containers were **not run** in the build environment (no Docker daemon) and the Windows launcher was **not executed**. Try it on each platform before relying on it.
* The launchers are not code-signed or notarised, so Mac and Windows show a first-run warning.

## Ideas (not built)
Keep messages sent while the bot was down · scheduled digests (morning / midday / end of day) and alerts for **all** members
(there are no per-role audiences) · set Ongoing/Done and add a note from Telegram · `/defect <id>` and paging · real photo
resizing · audit log and a heartbeat · webhook mode · JSON-schema CSV validation.
