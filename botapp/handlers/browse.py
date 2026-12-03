"""
Maintenance browsing: /service, the per-trade commands, /pending, /myjobs.

Same commands and same message shapes the FM chatbot always had -- staff read
these daily -- but every one now queries the database instead of re-reading a
spreadsheet off a OneDrive sync.

Each handler passes a query-and-render function to run_db, which
returns a finished string. Nothing that is still attached to a session ever
escapes back to the event loop; see botapp/db.py.
"""

import logging

import datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from core import config
from botapp.auth import require_member
from core.db import run_db
from botapp.ui import nav_keyboard, reply
from core.fm import formatters
from core.services import maintenance_service, major_service

logger = logging.getLogger(__name__)


# --- render functions: these run inside an app context ---------------------
def _render_dashboard():
    return formatters.dashboard_message(maintenance_service.summary_counts())


def _render_category(key):
    return formatters.category_message(key, maintenance_service.jobs_for_category(key))


def _render_pending():
    jobs = maintenance_service.list_jobs(outstanding=True)
    return formatters.pending_message(jobs)


def _render_my_jobs(member_id):
    # list_jobs treats a falsy member_id as "no filter"; a real member always has an id.
    if not member_id:
        return formatters.my_jobs_message([])
    jobs = maintenance_service.list_jobs(member_id=member_id, outstanding=True)
    projects = [p for p in major_service.list_projects(member_id=member_id)
                if p.phase(config.today()) != 'finished']
    return formatters.my_jobs_message(jobs, projects)


_SORT_CODES = {'s': 'soonest', 'l': 'latest', 't': 'trade'}
_SHOW_CODES = {'a': 'all', 'o': 'overdue', 'w': 'week', 'm': 'month'}
_SORT_NEXT = {'s': 'l', 'l': 't', 't': 's'}


def _render_upcoming(sort, show, page):
    """(text, pages, page): one page of the Upcoming overview; an out-of-range page is clamped."""
    data = maintenance_service.upcoming(_SORT_CODES[sort], _SHOW_CODES[show])
    items = data['items']
    size = formatters.UPCOMING_PAGE_SIZE
    pages = max(1, -(-len(items) // size))
    page = min(max(page, 0), pages - 1)
    text = formatters.upcoming_message(items[page * size:(page + 1) * size], data['counts'],
                                       _SORT_CODES[sort], _SHOW_CODES[show], page, pages)
    return text, pages, page


def upcoming_keyboard(sort, show, page, pages):
    """Sort (cycles), the four filters, paging, then Back and Home. State lives in the button data."""
    def data(srt=sort, shw=show, pg=0):
        return f"m:up:{srt}:{shw}:{pg}"
    sort_label = {'s': 'Soonest first', 'l': 'Latest first', 't': 'By trade'}[sort]
    chips = [("All", 'a'), ("🔴 Overdue", 'o'), ("🟡 This week", 'w'), ("🗓 This month", 'm')]
    rows = [[InlineKeyboardButton(f"↕ Sort: {sort_label}", callback_data=data(srt=_SORT_NEXT[sort], pg=0))],
            [InlineKeyboardButton(("✔ " if code == show else "") + label, callback_data=data(shw=code))
             for label, code in chips[:2]],
            [InlineKeyboardButton(("✔ " if code == show else "") + label, callback_data=data(shw=code))
             for label, code in chips[2:]]]
    if pages > 1:
        paging = []
        if page > 0:
            paging.append(InlineKeyboardButton("◀ Prev", callback_data=data(pg=page - 1)))
        if page < pages - 1:
            paging.append(InlineKeyboardButton("Next ▶", callback_data=data(pg=page + 1)))
        rows.append(paging)
    return InlineKeyboardMarkup(rows + list(nav_keyboard(back="m:maint").inline_keyboard))


@require_member
async def upcoming_command(update, context, user, sort='s', show='a', page=0):
    """/upcoming -- everything not done, sorted by date; sort, filter and page with the buttons."""
    try:
        text, pages, page = await run_db(_render_upcoming, sort, show, page)
        await reply(update, text, upcoming_keyboard(sort, show, page, pages))
    except Exception as exc:
        logger.exception('/upcoming failed')
        await reply(update, formatters.error_message(exc))


def _render_major(show_finished):
    return formatters.major_message(major_service.list_projects(), show_finished=show_finished)


def _count_jobs():
    return len(maintenance_service.list_jobs())


# --- handlers --------------------------------------------------------------
@require_member
async def service_command(update, context, user):
    """/service -- opens the Service menu (the dashboard, or one trade)."""
    from botapp import menus
    await menus.show(update, user, 'maint:service')


@require_member
async def service_dashboard(update, context, user):
    """The routine maintenance dashboard: every trade on one screen."""
    try:
        text = await run_db(_render_dashboard)
        await reply(update, text, nav_keyboard(back="m:maint:service"))
    except Exception as exc:
        logger.exception('dashboard failed')
        await reply(update, formatters.error_message(exc))


@require_member
async def category_command(update, context, user, key):
    """
    /acmv, /lift, /electrical, /fire, /plumbing.

    One function serves all of them: `key` is bound per command with
    functools.partial in main(), which is why adding a sixth trade to
    fm/catalog.py needs no new code here.
    """
    try:
        text = await run_db(_render_category, key)
        await reply(update, text, nav_keyboard(back="m:maint:service"))
    except Exception as exc:
        logger.exception('/%s failed', key)
        await reply(update, formatters.error_message(exc))


@require_member
async def pending_command(update, context, user):
    """/pending -- every job across all trades that is not yet completed."""
    try:
        text = await run_db(_render_pending)
        await reply(update, text, nav_keyboard(back="m:maint"))
    except Exception as exc:
        logger.exception('/pending failed')
        await reply(update, formatters.error_message(exc))


@require_member
async def my_jobs_command(update, context, user):
    """/myjobs -- outstanding maintenance assigned to you."""
    try:
        text = await run_db(_render_my_jobs, user.member_id)
        await reply(update, text, nav_keyboard(back="m:maint"))
    except Exception as exc:
        logger.exception('/myjobs failed')
        await reply(update, formatters.error_message(exc))


@require_member
async def major_command(update, context, user, finished=False):
    """/major -- major maintenance projects: ongoing, then upcoming (finished on request). Read-only."""
    try:
        text = await run_db(_render_major, finished)
        toggle = (InlineKeyboardButton("⬅️ Hide finished", callback_data="m:maint:major") if finished
                  else InlineKeyboardButton("🏁 Show finished", callback_data="m:maint:majorfin"))
        nav = nav_keyboard(back="m:maint").inline_keyboard
        await reply(update, text, InlineKeyboardMarkup([[toggle], *nav]))
    except Exception as exc:
        logger.exception('/major failed')
        await reply(update, formatters.error_message(exc))


@require_member
async def refresh_command(update, context, user):
    """
    /refresh -- kept from the spreadsheet era.

    There is no cache to bust any more; the database is the source of truth and
    every command already reads it live. It stays because staff have the habit,
    and answering with a live count is a useful "yes, I can see your edit".
    """
    try:
        count = await run_db(_count_jobs)
        await reply(
            update,
            f"🔄 <b>Up to date.</b>\n{count} maintenance job(s) in the system.\n\n"
            "<i>Data is read live from the database, so it is never stale.</i>",
            nav_keyboard(),
        )
    except Exception as exc:
        logger.exception('/refresh failed')
        await reply(update, formatters.error_message(exc))


# --- calendar --------------------------------------------------------------
CALENDAR_WINDOWS = {'today': 0, 'week': 6, 'month': 29}
CALENDAR_TITLES = {'today': 'Today', 'week': 'Next 7 days', 'month': 'Next 30 days',
                   'overdue': 'Overdue maintenance'}


def _render_calendar(mode, today):
    if mode == 'overdue':
        entries = maintenance_service.overdue_entries(today)
        return formatters.calendar_message(
            CALENDAR_TITLES[mode], entries, today,
            empty="✅ Nothing is overdue.", show_overdue_hint=False)

    end = today + datetime.timedelta(days=CALENDAR_WINDOWS[mode])
    entries = maintenance_service.calendar_entries(today, end)
    overdue = len(maintenance_service.overdue_entries(today))
    return formatters.calendar_message(
        CALENDAR_TITLES[mode], entries, today,
        empty="Nothing scheduled in this period.", overdue_count=overdue)


@require_member
async def calendar_command(update, context, user, mode=None):
    """
    /calendar [today|week|month|overdue], plus the /today and /overdue shortcuts.

    `mode` is bound by functools.partial for the shortcuts; for /calendar it
    comes from the first argument and defaults to a week.
    """
    if mode is None:
        arg = (context.args[0].lower() if context.args else 'week')
        if arg not in CALENDAR_TITLES:
            await reply(update, "Use <code>/calendar today</code>, <code>week</code>, "
                                "<code>month</code> or <code>overdue</code>.")
            return
        mode = arg
    try:
        text = await run_db(_render_calendar, mode, config.today())
        await reply(update, text, nav_keyboard(back="m:sch"))
    except Exception as exc:
        logger.exception('/calendar failed')
        await reply(update, formatters.error_message(exc))
