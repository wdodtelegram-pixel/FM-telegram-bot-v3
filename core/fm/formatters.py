"""
Telegram HTML message builders.

Ported from the FM chatbot's formatters.py. The message shapes are unchanged --
staff already read these every day -- but the inputs are now MaintenanceJob and
Defect model instances instead of pandas rows, and there are new builders for
the defect side of the platform.

Deliberately free of Telegram imports so it stays testable on its own.
"""

from __future__ import annotations

import html
import math
from typing import Any

from core import config
from core.fm import catalog
from core.fm.date_utils import to_week_format


def _is_missing(value: Any) -> bool:
    return value is None or (isinstance(value, float) and math.isnan(value))


def _esc(value: Any) -> str:
    """
    Escape text before it goes into an HTML message.

    "AHU <3" or "Level 5 & 6" typed into a description would otherwise make
    Telegram reject the whole message with a parse error.
    """
    if _is_missing(value):
        return "-"
    text = str(value).strip()
    return html.escape(text) if text else "-"


def _schedule(job_date, note=None) -> str:
    """Render a schedule column: the real date, else the note staff typed, else '-'."""
    if job_date is not None:
        return to_week_format(job_date)
    return _esc(note) if note else "-"


# ---------------------------------------------------------------------------
# Maintenance
# ---------------------------------------------------------------------------
def home_message(name) -> str:
    """The /start screen: a short welcome, what this is, and the one question."""
    return "\n".join([
        f"👋 Welcome, <b>{_esc(name)}</b>!",
        "",
        "🏢 <b>Building &amp; Facilities Management</b>",
        "<i>Maintenance schedules and building defects, in one place.</i>",
        "",
        "What would you like to look at today?",
    ])


def menu_message(title, hint="What would you like to see?") -> str:
    """A sub-menu heading: kept to two lines so the buttons are what you see."""
    return f"{title}\n\n{hint}"


def help_message(user=None) -> str:
    """
    /help: the typed-command shortcuts. The buttons cover everything; this is
    for people who prefer typing. The trade list comes from the live catalog.
    """
    if user is None:
        return access_state_message('none')

    lines = [
        "⌨️ <b>Typed shortcuts</b>",
        "<i>Everything is also reachable from the buttons: send /menu.</i>",
        "",
        "<b>Maintenance</b>",
        "/upcoming — everything not done, sorted by date (sort and filter)",
        "/service — routine maintenance dashboard",
        "/major — major maintenance projects",
        "",
        "Drill into a trade, e.g. /acmv for ACMV jobs:",
    ]

    for key, meta in catalog.CATEGORIES.items():
        lines.append(f"/{key} — {meta['emoji']} {meta['blurb']}")

    lines += [
        "",
        "<b>Guided</b>  (the bot asks, you answer)",
        "/events — what is scheduled, and when",
        "/report — report a defect: it checks for a match first",
        "",
        "<b>Defects</b>",
        "/defects — open defects you can see",
        "",
        "<b>Yours</b>",
        "/myjobs — maintenance jobs assigned to you",
        "/mydefects — defects assigned to you",
        "",
        "<b>Schedule</b>",
        "/calendar — agenda: week (default), today, month",
        "/today — what is scheduled today",
        "",
        *(["<b>Master control</b>", "/access — access requests and members", ""] if user.is_master else []),
        "<b>Other</b>",
        "/pending — everything not yet ticked done",
        "/whoami — show who you are signed in as",
        "/menu — back to the main menu",
    ]

    return "\n".join(lines)


def dashboard_message(summary: dict) -> str:
    """
    The reply to /service -- a one-screen overview of every trade, so a duty
    manager can see the whole position at a glance then drill in.
    """
    lines = [
        "📋 <b>Routine Maintenance Dashboard</b>",
        "",
    ]

    total = done = week = 0

    for key, meta in catalog.CATEGORIES.items():
        stats = summary.get(key, {})
        n = stats.get("total", 0)
        total += n
        done += stats.get("done", 0)
        week += stats.get("week", 0)

        lines.append(f"{meta['emoji']} <b>{meta['name']}</b>  (/{key})")

        if n == 0:
            lines.append("   No items recorded")
        else:
            lines.append(
                f"   🟡 {stats.get('week', 0)} due this week   "
                f"✅ {stats.get('done', 0)} done   "
                f"— {n} item(s)"
            )
        lines.append("")

    lines.append("──────────────")
    lines.append(f"<b>Total:</b> {total} item(s) · {done} done · {week} due this week")
    lines.append("")
    lines.append("<i>🟡 Due in the next 7 days  ✅ Done</i>")
    lines.append("Tap a trade command above for the details.")

    return "\n".join(lines)


def job_icon(job, today=None) -> str:
    """✅ done, ⚪ not done. (There is no overdue marker: the item just shows its start and end.)"""
    return "✅" if job.done else "⚪"


def _dt(value) -> str:
    return value.strftime("%a %d %b %Y %H:%M")


def date_lines(job):
    """The Start and End lines of an item; an item with only a due date shows that date."""
    lines = []
    if job.starts_at:
        lines.append(f"   🗓 Start: {_dt(job.starts_at)}")
    if job.ends_at:
        lines.append(f"   🏁 End: {_dt(job.ends_at)}")
    if not lines:
        lines.append(f"   🗓 Date: {_schedule(job.due_date, job.schedule_note)}")
    return lines


def span_text(job) -> str:
    """'Tue 16 Dec 08:00-18:00' on one day, 'Tue 16 Dec 08:00 → Thu 18 Dec 17:00' across days, '' with no dates."""
    s, e = job.starts_at, job.ends_at
    if s and e:
        if s.date() == e.date():
            return f"{s:%a %d %b %H:%M}-{e:%H:%M}"
        return f"{s:%a %d %b %H:%M} → {e:%a %d %b %H:%M}"
    if s or e:
        return f"{(s or e):%a %d %b %H:%M}"
    due = job.due_date
    return f"{due:%a %d %b}" if due else ""


def _job_block(job, show_zone=True) -> str:
    """
    Render one maintenance job as a compact block.

    Shared by the category view and /myjobs so a job always looks the same.
    """
    lines = [
        f"{job_icon(job)} <b>{_esc(job.description)}</b>  <code>{_esc(job.job_ref)}</code>",
        f"   📍 Location: {_esc(job.location)}",
    ]
    if job.building is not None:
        lines.append(f"   🏢 Building: {_esc(job.building.name)}")
    if job.zone and show_zone:
        lines.append(f"   🗺 Zone: {job.zone}")
    lines += date_lines(job)
    lines.append(f"   🔁 Frequency: {_esc(job.frequency) if job.frequency else '-'}")
    if job.done:
        lines.append("   ✅ Done")
    if job.assignee is not None:
        lines.append(f"   👤 Assigned to: {_esc(job.assignee.display_name)}")
    return "\n".join(lines)


CATEGORY_PAGE_SIZE = 6      # items per message, so a long trade never spills into several bubbles


def category_message(category_key: str, jobs, filter_text=None, page=0, pages=1, total=None) -> str:
    """
    The reply to a trade command (/acmv, /lift, /landscaping, ...). Landscaping is grouped by zone.

    `jobs` is the slice to show (one page). `total` is how many matched in all, and
    `filter_text` names the active filter ("Block 1", "Level 3", "Zone 2").
    """
    meta = catalog.CATEGORIES[category_key]
    header = f"{meta['emoji']} <b>{meta['name'].upper()} — Routine Maintenance</b>"
    if filter_text:
        header += f"\n🔎 <i>Filtered: {_esc(filter_text)}</i>"
    total = len(jobs) if total is None else total

    if not jobs:
        if filter_text:
            return f"{header}\n\nNothing matches this filter."
        return (
            f"{header}\n\n"
            "No items are currently recorded for this category.\n"
            "Use /service to see all categories."
        )

    page_note = f" · page {page + 1} of {pages}" if pages > 1 else ""
    footer = (
        "──────────────\n"
        f"<i>{total} item(s){' matching' if filter_text else ' in this category'}{page_note}"
        f"{'' if filter_text or pages > 1 else ' · /service for the full dashboard'}</i>"
    )
    if category_key == catalog.ZONE_CATEGORY_KEY:
        sections = []
        for zone in (*catalog.ZONES, None):
            rows = [j for j in jobs if j.zone == zone]
            if rows:
                sections.append(f"🗺 <b>{'Zone ' + str(zone) if zone else 'No zone set'}</b>\n\n"
                                + "\n\n".join(_job_block(j, show_zone=False) for j in rows))
        return f"{header}\n\n" + "\n\n".join(sections) + f"\n\n{footer}"

    blocks = [_job_block(job) for job in jobs]
    return f"{header}\n\n" + "\n\n".join(blocks) + f"\n\n{footer}"


def pending_message(jobs) -> str:
    """
    The reply to /pending -- every job not yet completed, grouped by trade.
    The view a duty officer wants at the start of a shift.
    """
    if not jobs:
        return (
            "✅ <b>No outstanding items.</b>\n"
            "Everything is ticked done."
        )

    lines = ["⏳ <b>Outstanding (all trades)</b>", ""]

    for key, meta in catalog.CATEGORIES.items():
        rows = [job for job in jobs if job.category == meta["name"]]
        if not rows:
            continue

        lines.append(f"{meta['emoji']} <b>{meta['name']}</b>")
        for job in rows:
            lines.append(
                f"   {job_icon(job)} "
                f"{_esc(job.description)} — "
                f"{_esc(job.location)} — "
                f"due {_schedule(job.due_date, job.schedule_note)}"
            )
        lines.append("")

    lines.append(f"<i>{len(jobs)} outstanding item(s) in total.</i>")
    return "\n".join(lines)


def my_jobs_message(jobs, projects=()) -> str:
    """The reply to /myjobs -- maintenance and major projects assigned to this member."""
    if not jobs and not projects:
        return "✅ <b>No maintenance jobs are assigned to you.</b>"

    parts = []
    if jobs:
        parts.append("🔧 <b>Your Maintenance Jobs</b>\n\n" + "\n\n".join(_job_block(job) for job in jobs))
    if projects:
        parts.append("🏗 <b>Your Major Maintenance</b>\n\n" + "\n\n".join(_major_block(p) for p in projects))
    total = len(jobs) + len(projects)
    return "\n\n".join(parts) + f"\n\n<i>{total} item(s) assigned to you.</i>"


# ---------------------------------------------------------------------------
# Major maintenance
# ---------------------------------------------------------------------------
_PHASE_ICON = {"ongoing": "🟡", "upcoming": "⚪", "finished": "✅"}
_PHASE_TITLE = {"ongoing": "Ongoing", "upcoming": "Upcoming", "finished": "Finished"}


def _major_block(project, today=None) -> str:
    """One major maintenance project as a compact block (the dates decide its phase)."""
    phase = project.phase(today or config.today())
    lines = [f"{_PHASE_ICON[phase]} <b>{_esc(project.title)}</b>  <code>{_esc(project.ref)}</code>"]
    if project.scope:
        scope = project.scope.strip()
        lines.append(f"   📝 {_esc(scope[:200] + ('…' if len(scope) > 200 else ''))}")
    if project.contractor:
        lines.append(f"   🏢 Contractor: {_esc(project.contractor)}")
    if project.building is not None:
        lines.append(f"   📍 Building: {_esc(project.building.name)}")
    lines.append(f"   🗓 {_span(project)}  ·  <i>{_PHASE_TITLE[phase].lower()}</i>")
    if project.assignee is not None:
        lines.append(f"   👤 Assigned to: {_esc(project.assignee.display_name)}")
    return "\n".join(lines)


def major_message(projects, show_finished=False, today=None) -> str:
    """The Major maintenance view: ongoing first, then upcoming by start date; finished only on request."""
    today = today or config.today()
    by_phase = {"ongoing": [], "upcoming": [], "finished": []}
    for project in projects:
        by_phase[project.phase(today)].append(project)
    by_phase["finished"].sort(key=lambda p: p.ends_at or p.starts_at, reverse=True)

    lines = ["🏗 <b>Major Maintenance</b>", ""]
    phases = ("ongoing", "upcoming") + (("finished",) if show_finished else ())
    shown = 0
    for phase in phases:
        rows = by_phase[phase]
        if not rows:
            continue
        lines.append(f"<b>{_PHASE_TITLE[phase]}</b> ({len(rows)})")
        lines.append("")
        for project in rows[:CALENDAR_MAX_ENTRIES]:
            lines += [_major_block(project, today), ""]
            shown += 1
    if not shown:
        lines.append("Nothing ongoing or upcoming." if not show_finished else "No major maintenance projects.")
    hidden_finished = 0 if show_finished else len(by_phase["finished"])
    if hidden_finished:
        lines.append(f"<i>{hidden_finished} finished project(s) hidden.</i>")
    return "\n".join(lines).rstrip()


def major_assigned_message(project) -> str:
    """Pushed to the assigned person when a major maintenance project is assigned to them."""
    return "\n".join([
        "🔔 <b>A major maintenance project has been assigned to you.</b>", "",
        _major_block(project), "",
        "Tap <b>My jobs</b> below, or send /myjobs, to see everything assigned to you."])


def major_start_message(project) -> str:
    """The reminder sent the day before an assigned project starts."""
    return "\n".join(["⏰ <b>Reminder: a major maintenance project assigned to you starts soon.</b>", "",
                       _major_block(project), "", "Send /myjobs to see everything assigned to you."])


# ---------------------------------------------------------------------------
# Defects
# ---------------------------------------------------------------------------
DEFECT_STATUS_ICONS = {
    "open": "🔴",
    "reviewed": "🟣",
    "ongoing": "🟡",
    "done": "🟢",
    "completed": "⚫",
}

PRIORITY_ICONS = {"high": "🔺", "medium": "🔸", "low": "🔹"}


def defect_status_icon(status) -> str:
    return DEFECT_STATUS_ICONS.get((status or "").strip().lower(), "⚪")


def _defect_block(defect) -> str:
    """Render one defect as a compact block, shared by /defects and /mydefects."""
    icon = defect_status_icon(defect.status)
    priority = PRIORITY_ICONS.get((defect.priority or "").lower(), "")

    lines = [
        f"{icon} <b>{_esc(defect.title)}</b>  <code>#{defect.id}</code>",
        f"   📊 Status: {_esc(defect.status)}",
        f"   {priority} Priority: {_esc(defect.priority)}",
    ]
    if defect.building is not None:
        lines.append(f"   🏢 Building: {_esc(defect.building.name)}")
    if defect.assignee is not None:
        lines.append(f"   👤 Assigned to: {_esc(defect.assignee.display_name)}")
    if defect.created_at is not None:
        lines.append(f"   🗓 Reported: {defect.created_at.strftime('%d %b %Y')}")
    return "\n".join(lines)


def defect_list_message(defects, heading="Open Defects") -> str:
    """The reply to /defects and /mydefects."""
    if not defects:
        return f"✅ <b>No defects to show.</b>\nNothing matches <i>{_esc(heading)}</i>."

    blocks = [_defect_block(defect) for defect in defects]
    return (
        f"🛠 <b>{_esc(heading)}</b>\n\n"
        + "\n\n".join(blocks)
        + f"\n\n<i>{len(defects)} defect(s).</i>"
    )


def defect_created_message(defect) -> str:
    """Confirmation shown at the end of the /report conversation."""
    return "\n".join([
        "✅ <b>Defect reported.</b>",
        "",
        _defect_block(defect),
        "",
        "<i>It will be reviewed shortly.</i>",
    ])


def job_assigned_message(job) -> str:
    """Pushed to the assigned person when a scheduled item is assigned to them."""
    return "\n".join([
        "🔔 <b>A scheduled item has been assigned to you.</b>",
        "",
        _job_block(job),
        "",
        "Tap <b>My jobs</b> below, or send /myjobs, to see everything assigned to you.",
    ])


def job_due_message(job) -> str:
    """The reminder sent the day before an assigned item is due."""
    head = "⏰ <b>Reminder: an item assigned to you is due soon.</b>"
    return "\n".join([head, "", _job_block(job), "",
                       "Send /myjobs to see everything assigned to you."])


def defect_assigned_message(defect) -> str:
    """
    Pushed to the assigned person when a defect is assigned to them (in the website).
    """
    return "\n".join([
        "🔔 <b>A defect has been assigned to you.</b>",
        "",
        _defect_block(defect),
        "",
        f"<i>{_esc(defect.description)}</i>",
        "",
        "Use /mydefects to see everything assigned to you.",
    ])


# ---------------------------------------------------------------------------
# Calendar
# ---------------------------------------------------------------------------
CALENDAR_MAX_ENTRIES = 60

_KIND_LABEL = {'due': 'due'}


def calendar_message(title, entries, today, empty) -> str:
    """
    A day-by-day agenda of maintenance jobs.

    `entries` are (date, kind, job) tuples, already sorted. Capped so a busy
    month cannot produce an unreadable wall of text.
    """
    lines = [f"📅 <b>{_esc(title)}</b>", ""]

    if not entries:
        lines.append(empty)
    else:
        shown, hidden = entries[:CALENDAR_MAX_ENTRIES], max(0, len(entries) - CALENDAR_MAX_ENTRIES)
        current = None
        for day, kind, job in shown:
            if day != current:
                if current is not None:
                    lines.append("")
                current = day
                lines.append(f"<b>{_day_heading(day, today)}</b>")
            icon = job_icon(job, today)
            lines.append(
                f"   {icon} {_esc(job.description)} — {_esc(job.location)} "
                f"<code>{_esc(job.job_ref)}</code> · <i>{_KIND_LABEL[kind]}</i>"
            )
        if hidden:
            lines += ["", f"<i>…and {hidden} more. Narrow it with /today or /calendar week.</i>"]

    return "\n".join(lines)


def _day_heading(day, today) -> str:
    text = day.strftime("%a %d %b %Y")
    delta = (day - today).days
    if delta == 0:
        return f"{text} (today)"
    if delta == 1:
        return f"{text} (tomorrow)"
    return text


# ---------------------------------------------------------------------------
# Upcoming: the all-items overview
# ---------------------------------------------------------------------------
UPCOMING_PAGE_SIZE = 8
_SORT_TITLE = {"soonest": "Soonest first", "latest": "Latest first", "trade": "By trade"}
_SHOW_TITLE = {"all": "All", "week": "This week", "month": "This month"}


def _relative(day, today) -> str:
    delta = (day - today).days
    if delta == 0:
        return "today"
    if delta == 1:
        return "tomorrow"
    if delta < 0:
        return ""                                  # a past date is just shown: there is no overdue marker
    return f"in {delta} days"


def _upcoming_icon(job, today) -> str:
    due = job.due_date
    if due is None or due < today:
        return "⚪"
    return "🟡" if (due - today).days <= 6 else "⚪"


def upcoming_message(page_items, counts, sort, show, page, pages, today=None) -> str:
    """One page of the Upcoming overview, with the counts in the header."""
    today = today or config.today()
    lines = ["📅 <b>Upcoming maintenance</b>",
             f"<i>{counts['week']} this week · {counts['total']} not done</i>",
             f"Showing: <b>{_SHOW_TITLE[show]}</b> · Sorted: <b>{_SORT_TITLE[sort]}</b>"
             + (f" · page {page + 1} of {pages}" if pages > 1 else ""),
             ""]
    if not page_items:
        lines.append({"all": "✅ Nothing is outstanding.",
                      "week": "Nothing is due in the next 7 days.",
                      "month": "Nothing is due in the next 30 days."}[show])
        return "\n".join(lines)

    current_trade = None
    for job in page_items:
        if sort == "trade" and job.category != current_trade:
            current_trade = job.category
            key = catalog.category_key(job.category)
            emoji = catalog.CATEGORIES[key]["emoji"] if key else "▫️"
            lines += ["", f"{emoji} <b>{_esc(job.category)}</b>"]
        span, due = span_text(job), job.due_date
        rel = _relative(due, today) if due else ""
        when = (f"{span}  <i>({rel})</i>" if rel else span) if span else "<i>no date</i>"
        lines.append(f"{_upcoming_icon(job, today)} <b>{when}</b> — {_esc(job.description)}")
        bits = [_esc(job.location)]
        if job.building is not None:
            bits.append(_esc(job.building.name))
        if job.zone:
            bits.append(f"Zone {job.zone}")
        bits.append(f"<code>{_esc(job.job_ref)}</code>")
        if job.frequency:
            bits.append(_esc(job.frequency))
        lines.append("      " + " · ".join(bits))
    return "\n".join(lines).strip()


# ---------------------------------------------------------------------------
# Account + errors
# ---------------------------------------------------------------------------
def whoami_message(user) -> str:
    tier = ("master control (Telegram and website)" if user.is_master
            else "end user (Telegram)")
    return "\n".join([
        "👤 <b>Your membership</b>",
        "",
        f"   Name: {_esc(user.name)}",
        f"   Access: {tier}",
        "   Web account: " + (
            f"linked (#{user.user_id}) — /myjobs, /mydefects and assignment alerts work"
            if user.user_id else "not linked — /myjobs and /mydefects will be empty"),
        "",
        "Access is managed by master control.",
    ])


def access_state_message(state, chat_id=None) -> str:
    """What a chat that is not approved is told, by where its request stands."""
    if state == 'pending':
        return ("⏳ <b>Your request is waiting for approval.</b>\n\n"
                "Master control has been told. You will get a message here as soon as it is decided. "
                "You do not need to ask again.")
    if state == 'denied':
        return ("🚫 <b>Your access request was declined.</b>\n\n"
                "Please contact master control if you think this is a mistake.")
    if state == 'revoked':
        return ("🚫 <b>Your access has been withdrawn.</b>\n\n"
                "Please contact master control.")
    return ("🔒 <b>You do not have access to this bot yet.</b>\n\n"
            "Tap the button below to ask master control for access. You only need to do this once.")


def master_only_message() -> str:
    return "🔒 <b>Only master control can do that.</b>"


def access_request_notice(member) -> str:
    """Sent to master control when someone asks for access."""
    who = _esc(member['name']) + (f" (@{_esc(member['username'])})" if member.get('username') else "")
    return ("🔔 <b>Access request</b>\n\n"
            f"{who} would like to use the bot.\n"
            f"Telegram ID: <code>{member['chat_id']}</code>")


def access_decision_notice(status) -> str:
    """Sent to the requester when master control decides (in Telegram or the website)."""
    if status == 'approved':
        return "✅ <b>You have been approved.</b>\n\nSend /start to begin."
    if status == 'denied':
        return access_state_message('denied')
    if status == 'revoked':
        return access_state_message('revoked')
    return access_state_message('pending')


def error_message(exc: Exception) -> str:
    """
    Turn an internal exception into something a facilities officer can act on,
    rather than showing a Python traceback in a chat window.
    """
    return (
        "⚠️ <b>Something went wrong.</b>\n\n"
        f"<code>{html.escape(str(exc))[:300]}</code>\n\n"
        "Please try again in a moment."
    )


# ---------------------------------------------------------------------------
# Guided flows: event query and defect reporting
# ---------------------------------------------------------------------------
def _span(job) -> str:
    """The time a scheduled item runs, in the shortest readable form."""
    s, e = job.starts_at, job.ends_at
    if s and e:
        if s.date() == e.date():
            return f"{s:%a %d %b} {s:%H:%M}–{e:%H:%M}" if (s.hour or s.minute or e.hour or e.minute) \
                else f"{s:%a %d %b}"
        return f"{s:%d %b %H:%M} → {e:%d %b %H:%M}"
    if s or e:
        t = s or e
        return f"{t:%a %d %b} {t:%H:%M}" if (t.hour or t.minute) else f"{t:%a %d %b}"
    due = job.due_date
    return f"{due:%a %d %b}" if due else "no date"


def events_message(title, jobs, empty="Nothing is scheduled in that period.") -> str:
    """Scheduled items grouped by equipment type, in catalog order."""
    lines = [f"📅 <b>{_esc(title)}</b>", ""]
    if not jobs:
        lines.append(empty)
        return "\n".join(lines)

    by_cat = {}
    for job in jobs:
        by_cat.setdefault(job.category, []).append(job)
    order = [meta["name"] for meta in catalog.CATEGORIES.values()]
    names = order + sorted(c for c in by_cat if c not in order)

    shown = 0
    for name in names:
        rows = by_cat.get(name)
        if not rows:
            continue
        key = catalog.category_key(name)
        emoji = catalog.CATEGORIES[key]["emoji"] if key else "▫️"
        lines.append(f"{emoji} <b>{_esc(name)}</b>")
        for job in rows:
            if shown >= CALENDAR_MAX_ENTRIES:
                break
            lines.append(f"   {job_icon(job)} {_esc(job.description)} — "
                         f"{_esc(job.location)} <code>{_esc(job.job_ref)}</code>")
            lines.append(f"      🕒 {_span(job)}")
            shown += 1
        lines.append("")
    if len(jobs) > shown:
        lines.append(f"<i>…and {len(jobs) - shown} more. Narrow the dates to see them.</i>")
    return "\n".join(lines).rstrip()


def match_message(match, index, total) -> str:
    """One suggested match, with why it was suggested, ready for 'Is this the one?'."""
    kind = ("📌 <b>Scheduled item</b>" if match["store"] == "scheduled"
            else "🛠 <b>Earlier unscheduled report</b>")
    return "\n".join([
        f"🔎 <b>Possible match {index} of {total}</b>  ({match['score']}% similar)",
        "",
        kind,
        _esc(match["label"]),
        "",
        "<i>Why: " + _esc(" · ".join(match["reasons"])) + "</i>",
        "",
        "Is this what you are reporting?",
    ])


def report_summary_message(data) -> str:
    choice = data.get("choice") or ("new", None)
    if choice[0] == "scheduled":
        outcome = f"Recorded against scheduled item <b>{_esc(data.get('choice_label'))}</b>"
    elif choice[0] == "unscheduled":
        outcome = f"Added to the earlier report <b>{_esc(data.get('choice_label'))}</b>"
    else:
        outcome = "A <b>new unscheduled report</b> will be created"
    lines = [
        "🔍 <b>Ready to submit</b>",
        "",
        f"   🕒 When: {data['when']:%a %d %b %Y %H:%M}",
        f"   🔧 Equipment type: {_esc(data.get('type_name'))}",
        f"   📍 Location: {_esc(data.get('location'))}",
    ]
    if data.get("specific_equipment"):
        lines.append(f"   ⚙️ Equipment: {_esc(data['specific_equipment'])}")
    if choice[0] == "new":
        lines.append(f"   {PRIORITY_ICONS.get(data.get('priority', 'medium'), '')} Priority: {_esc(data.get('priority', 'medium'))}")
        lines.append(f"   📷 Photo: {'yes' if data.get('image') else 'no'}")
    lines += ["", f"<i>{_esc(data.get('issue'))}</i>", "", outcome + "."]
    return "\n".join(lines)


def report_result_message(result) -> str:
    if result["outcome"] == "linked_scheduled":
        head = f"✅ <b>Recorded against scheduled item {_esc(result['job_ref'])}.</b>"
    elif result["outcome"] == "merged":
        head = f"✅ <b>Added to the earlier report #{result['parent_id']}.</b>"
    else:
        head = "✅ <b>New report created.</b>"
    return "\n".join([head, "", f"🛠 {_esc(result['title'])}  <code>#{result['defect_id']}</code>",
                      "", "<i>Thank you. It has been logged.</i>"])
