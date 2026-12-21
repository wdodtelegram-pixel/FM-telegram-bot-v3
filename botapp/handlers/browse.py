"""
Maintenance browsing: /service, the per-trade commands, /pending, /myjobs.

Same commands and same message shapes the FM chatbot always had -- staff read
these daily -- but every one now queries the database instead of re-reading a
spreadsheet off a OneDrive sync.

Each handler passes a query-and-render function to run_db, which
returns a finished string. Nothing that is still attached to a session ever
escapes back to the event loop; see botapp/db.py.
"""

import io
import logging

import datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from core import config
from botapp.auth import require_member
from core.db import run_db
from botapp.ui import nav_keyboard, reply
from core.fm import catalog, formatters
from core.services import maintenance_service, major_service

logger = logging.getLogger(__name__)


# --- render functions: these run inside an app context ---------------------
def _render_dashboard():
    return formatters.dashboard_message(maintenance_service.summary_counts())


def _render_category(key, ft='n', val='0', page=0):
    """(text, pages, page, matches): one page of a trade, narrowed by the active filter (n none, b block, l level, z zone)."""
    from core.models import Building
    kwargs, label = {}, None
    if ft == 'b':
        kwargs['building_id'] = int(val)
        b = Building.query.get(int(val))
        label = b.name if b else 'Block'
    elif ft == 'l':
        kwargs['level'] = val
        label = next((lab for code, lab, _ in maintenance_service.category_filter_options(key)['levels'] if code == val), val)
    elif ft == 'z':
        kwargs['zone'] = int(val)
        label = f'Zone {int(val)}'
    jobs = maintenance_service.jobs_for_category(key, **kwargs)
    size = formatters.CATEGORY_PAGE_SIZE
    pages = max(1, -(-len(jobs) // size))
    page = min(max(page, 0), pages - 1)
    text = formatters.category_message(key, jobs[page * size:(page + 1) * size], filter_text=label,
                                       page=page, pages=pages, total=len(jobs))
    return text, pages, page, len(jobs)


def category_keyboard(key, ft, val, page, pages, has_items=True):
    """Paging, the Filter button (and Clear when one is on), Zone maps for landscaping, then Back and Home."""
    def data(pg):
        return f"m:c:{key}:{ft}:{val}:{pg}"
    rows = []
    if pages > 1:
        paging = []
        if page > 0:
            paging.append(InlineKeyboardButton("◀ Prev", callback_data=data(page - 1)))
        if page < pages - 1:
            paging.append(InlineKeyboardButton("Next ▶", callback_data=data(page + 1)))
        rows.append(paging)
    tools = [InlineKeyboardButton("🔎 Filter", callback_data=f"m:fm:{key}")] if (has_items or ft != 'n') else []
    if ft != 'n':
        tools.append(InlineKeyboardButton("✖ Clear filter", callback_data=f"m:c:{key}:n:0:0"))
    if tools:
        rows.append(tools)
    if key == catalog.ZONE_CATEGORY_KEY:
        rows.append([InlineKeyboardButton("🗺 Zone maps", callback_data="m:zm")])
    return InlineKeyboardMarkup(rows + list(nav_keyboard(back="m:maint:service").inline_keyboard))


def _render_filter_options(key, kind):
    """(heading, [(label, callback)]) for the blocks, floors or zones of a trade that have items."""
    opts = maintenance_service.category_filter_options(key)
    if kind == 'b':
        return 'block', [(f"{name} ({n})", f"m:c:{key}:b:{bid}:0") for bid, name, n in opts['blocks']]
    if kind == 'l':
        return 'level', [(f"{label} ({n})", f"m:c:{key}:l:{code}:0") for code, label, n in opts['levels']]
    return 'zone', [(f"Zone {z} ({n})", f"m:c:{key}:z:{z}:0") for z, n in opts['zones']]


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
_SHOW_CODES = {'a': 'all', 'w': 'week', 'm': 'month'}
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
    chips = [("All", 'a'), ("🟡 This week", 'w'), ("🗓 This month", 'm')]
    rows = [[InlineKeyboardButton(f"↕ Sort: {sort_label}", callback_data=data(srt=_SORT_NEXT[sort], pg=0))],
            [InlineKeyboardButton(("✔ " if code == show else "") + label, callback_data=data(shw=code))
             for label, code in chips]]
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
    show = show if show in _SHOW_CODES else 'a'          # an old message may still carry the removed Overdue button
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
async def category_command(update, context, user, key, ft='n', val='0', page=0):
    """
    /acmv, /lift, /electrical, /fire, /plumbing.

    One function serves all of them: `key` is bound per command with
    functools.partial in main(), which is why adding a sixth trade to
    fm/catalog.py needs no new code here. Six items per page; the Filter
    button narrows by block, level (and zone for landscaping).
    """
    try:
        text, pages, page, count = await run_db(_render_category, key, ft, val, page)
        await reply(update, text, category_keyboard(key, ft, val, page, pages, has_items=count > 0))
    except Exception as exc:
        logger.exception('/%s failed', key)
        await reply(update, formatters.error_message(exc))


@require_member
async def filter_menu(update, context, user, key):
    """The Filter button: what do you want to narrow this trade by?"""
    meta = catalog.CATEGORIES[key]
    rows = [[InlineKeyboardButton("🏢 By block", callback_data=f"m:fp:{key}:b"),
             InlineKeyboardButton("🪜 By level", callback_data=f"m:fp:{key}:l")]]
    if key == catalog.ZONE_CATEGORY_KEY:
        rows.append([InlineKeyboardButton("🗺 By zone", callback_data=f"m:fp:{key}:z")])
        rows.append([InlineKeyboardButton("🗺 Zone maps", callback_data="m:zm")])
    rows.append([InlineKeyboardButton("⬅️ Back to list", callback_data=f"m:c:{key}:n:0:0")])
    await reply(update, formatters.menu_message(f"🔎 <b>Filter {meta['name']}</b>", "Narrow the list by:"),
                InlineKeyboardMarkup(rows))


@require_member
async def filter_options(update, context, user, key, kind):
    """The choices for one filter (blocks, levels or zones), each with how many items it holds."""
    try:
        word, options = await run_db(_render_filter_options, key, kind)
        meta = catalog.CATEGORIES[key]
        if not options:
            await reply(update, formatters.menu_message(f"🔎 <b>{meta['name']}</b>", f"No {word} information on these items."),
                        InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data=f"m:fm:{key}")]]))
            return
        buttons = [InlineKeyboardButton(label, callback_data=cb) for label, cb in options]
        rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
        rows.append([InlineKeyboardButton("⬅️ Back", callback_data=f"m:fm:{key}")])
        await reply(update, formatters.menu_message(f"🔎 <b>{meta['name']}: by {word}</b>", f"Which {word}?"),
                    InlineKeyboardMarkup(rows))
    except Exception as exc:
        logger.exception('filter options failed')
        await reply(update, formatters.error_message(exc))


# --- landscaping zone maps ---------------------------------------------------
def _zone_status():
    from core.services import layout_service
    return {r['zone']: r for r in layout_service.layouts_status()}


def _zone_image(zone):
    from core.services import layout_service
    row = layout_service.get_layout(zone)
    return (bytes(row.image), row.mime, row.filename) if row else None


@require_member
async def zone_maps_menu(update, context, user):
    """Landscaping > Zone maps: one button per zone; a zone with no image uploaded says so."""
    try:
        status = await run_db(_zone_status)
        buttons = [InlineKeyboardButton(f"🗺 Zone {z}" + ("" if status.get(z, {}).get('has_image') else " (no map)"),
                                        callback_data=f"m:zi:{z}") for z in catalog.ZONES]
        rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
        rows.append([InlineKeyboardButton("⬅️ Back to landscaping", callback_data=f"m:c:{catalog.ZONE_CATEGORY_KEY}:n:0:0")])
        await reply(update, formatters.menu_message("🗺 <b>Zone maps</b>", "Which zone do you want to see?"),
                    InlineKeyboardMarkup(rows))
    except Exception as exc:
        logger.exception('zone maps menu failed')
        await reply(update, formatters.error_message(exc))


@require_member
async def zone_map(update, context, user, zone, as_file=False):
    """Send the layout picture of one zone (a photo, or the original file when asked)."""
    from telegram.error import BadRequest
    try:
        found = await run_db(_zone_image, zone)
        chat = update.effective_chat
        keys = InlineKeyboardMarkup([
            [InlineKeyboardButton("📄 Full size" if not as_file else "🖼 As picture", callback_data=f"m:z{'i' if as_file else 'f'}:{zone}")],
            [InlineKeyboardButton("🗺 Other zones", callback_data="m:zm"),
             InlineKeyboardButton(f"📋 Zone {zone} jobs", callback_data=f"m:c:{catalog.ZONE_CATEGORY_KEY}:z:{zone}:0")]])
        if not found:
            await reply(update, f"🗺 <b>Zone {zone}</b>\n\nNo layout map has been uploaded for this zone yet. "
                                "Master control can add one on the website (Landscaping > Zone layouts).",
                        InlineKeyboardMarkup([[InlineKeyboardButton("🗺 Other zones", callback_data="m:zm")]]))
            return
        data, mime, name = found
        ext = {'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp'}.get(mime, 'bin')
        caption = f"🗺 Zone {zone} layout"
        buf = io.BytesIO(data)
        buf.name = name or f"zone-{zone}.{ext}"
        if as_file:
            await chat.send_document(buf, caption=caption, reply_markup=keys)
        else:
            try:
                await chat.send_photo(buf, caption=caption, reply_markup=keys)
            except BadRequest:                      # too large or odd proportions for a photo: send the file
                buf.seek(0)
                await chat.send_document(buf, caption=caption, reply_markup=keys)
    except Exception as exc:
        logger.exception('zone map failed')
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
CALENDAR_TITLES = {'today': 'Today', 'week': 'Next 7 days', 'month': 'Next 30 days'}


def _render_calendar(mode, today):
    end = today + datetime.timedelta(days=CALENDAR_WINDOWS[mode])
    entries = maintenance_service.calendar_entries(today, end)
    return formatters.calendar_message(
        CALENDAR_TITLES[mode], entries, today,
        empty="Nothing scheduled in this period.")


@require_member
async def calendar_command(update, context, user, mode=None):
    """
    /calendar [today|week|month], plus the /today shortcut.

    `mode` is bound by functools.partial for the shortcuts; for /calendar it
    comes from the first argument and defaults to a week.
    """
    if mode is not None and mode not in CALENDAR_WINDOWS:
        mode = 'week'                                    # an old message may still carry the removed Overdue button
    if mode is None:
        arg = (context.args[0].lower() if context.args else 'week')
        if arg not in CALENDAR_TITLES:
            await reply(update, "Use <code>/calendar today</code>, <code>week</code>, "
                                "or <code>month</code>.")
            return
        mode = arg
    try:
        text = await run_db(_render_calendar, mode, config.today())
        await reply(update, text, nav_keyboard(back="m:sch"))
    except Exception as exc:
        logger.exception('/calendar failed')
        await reply(update, formatters.error_message(exc))
