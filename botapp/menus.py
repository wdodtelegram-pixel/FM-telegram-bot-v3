"""
The layered button menu.

/start shows a short welcome and four buttons. Each button opens a small sub-menu
in the SAME message (the message is edited in place, so the chat does not fill up),
and each result has just Back and Home:

    Home ─┬─ Maintenance ─┬─ Service ─┬─ Dashboard (all trades)
          │               │           └─ one button per trade (from the live equipment types)
          │               ├─ Outstanding
          │               └─ My jobs
          ├─ Defects ─┬─ Report a defect (guided)
          │           ├─ Open defects
          │           └─ My defects
          ├─ Schedule ─┬─ Find by date (guided event query)
          │            ├─ Today · Next 7 days · Next 30 days
          └─ Others ─┬─ My account
                     ├─ Access (master control only)
                     └─ Help

Callback data is "m:<screen>" for menus and results, e.g. m:maint, m:svc:acmv.
The guided flows keep their own entry callbacks (menu:report, menu:events).
Slash commands (/service, /acmv, /report ...) still work as shortcuts.
"""

import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from botapp.auth import require_member
from botapp.handlers import access as access_handlers
from botapp.handlers import browse, defects
from botapp.ui import nav_keyboard, reply
from core.fm import catalog, formatters

logger = logging.getLogger(__name__)


def _btn(label, data):
    return InlineKeyboardButton(label, callback_data=data)


def _grid(buttons, per_row=2):
    return [buttons[i:i + per_row] for i in range(0, len(buttons), per_row)]


def _with_nav(rows, back=None, home=True):
    nav = nav_keyboard(back, home)
    return InlineKeyboardMarkup(rows + (list(nav.inline_keyboard) if nav else []))


# --- screens: (text, keyboard) ----------------------------------------------
def home_keyboard():
    return InlineKeyboardMarkup(_grid([
        _btn("🔧 Maintenance", "m:maint"), _btn("🛠 Defects", "m:def"),
        _btn("📅 Schedule", "m:sch"), _btn("⋯ Others", "m:oth"),
    ]))


def home_screen(user):
    return formatters.home_message(user.name), home_keyboard()


def maintenance_screen(user):
    return (formatters.menu_message("🔧 <b>Maintenance</b>"),
            _with_nav([[_btn("📅 Upcoming", "m:up:s:a:0")],
                       [_btn("⚙️ Service", "m:maint:service")],
                       [_btn("🏗 Major maintenance", "m:maint:major")],
                       [_btn("⏳ Outstanding", "m:maint:pending"), _btn("👤 My jobs", "m:maint:mine")]],
                      back="m:home", home=False))


def service_screen(user):
    trades = [_btn(f"{meta['emoji']} {meta['name']}", f"m:svc:{key}") for key, meta in catalog.CATEGORIES.items()]
    return (formatters.menu_message("⚙️ <b>Service</b>", "See everything at once, or pick a trade."),
            _with_nav([[_btn("📋 Dashboard: all trades", "m:svc:all")]] + _grid(trades), back="m:maint"))


def defects_screen(user):
    return (formatters.menu_message("🛠 <b>Defects</b>"),
            _with_nav([[_btn("📝 Report a defect", "menu:report")],
                       [_btn("📂 Open defects", "m:def:list"), _btn("👤 My defects", "m:def:mine")]],
                      back="m:home", home=False))


def schedule_screen(user):
    return (formatters.menu_message("📅 <b>Schedule</b>", "When do you want to look?"),
            _with_nav([[_btn("🔎 Find by date", "menu:events")],
                       [_btn("Today", "m:sch:today"), _btn("Next 7 days", "m:sch:week")],
                       [_btn("Next 30 days", "m:sch:month")]],
                      back="m:home", home=False))


def others_screen(user):
    rows = [[_btn("👤 My account", "m:oth:me")]]
    if user.is_master:
        rows.append([_btn("🛡 Access: requests & people", "m:oth:access")])
    rows.append([_btn("❓ Help: typed commands", "m:oth:help")])
    return formatters.menu_message("⋯ <b>Others</b>"), _with_nav(rows, back="m:home", home=False)


SCREENS = {
    'home': home_screen, 'maint': maintenance_screen, 'maint:service': service_screen,
    'def': defects_screen, 'sch': schedule_screen, 'oth': others_screen,
}


async def show(update, user, screen):
    """Send or edit-in-place one menu screen."""
    text, markup = SCREENS[screen](user)
    await reply(update, text, markup)


# --- the router ---------------------------------------------------------------
@require_member
async def menu_callback(update, context, user):
    """Every tap on an `m:` button. Menus are drawn here; results reuse the command handlers."""
    path = (update.callback_query.data or '')[2:]            # strip "m:"

    if path in SCREENS:
        await show(update, user, path)
    elif path == 'svc:all':
        await browse.service_dashboard(update, context)
    elif path.startswith('svc:'):
        await browse.category_command(update, context, key=path[4:])
    elif path.startswith('c:'):
        _, key, ft, val, pg = path.split(':')
        await browse.category_command(update, context, key=key, ft=ft, val=val, page=int(pg))
    elif path.startswith('fm:'):
        await browse.filter_menu(update, context, key=path[3:])
    elif path.startswith('fp:'):
        _, key, kind = path.split(':')
        await browse.filter_options(update, context, key=key, kind=kind)
    elif path == 'zm':
        await browse.zone_maps_menu(update, context)
    elif path.startswith(('zi:', 'zf:')):
        await browse.zone_map(update, context, zone=int(path[3:]), as_file=path.startswith('zf:'))
    elif path == 'maint:pending':
        await browse.pending_command(update, context)
    elif path == 'maint:mine':
        await browse.my_jobs_command(update, context)
    elif path.startswith('up:'):
        _, sort_code, show_code, page_no = path.split(':')
        await browse.upcoming_command(update, context, sort=sort_code, show=show_code, page=int(page_no))
    elif path == 'maint:major':
        await browse.major_command(update, context)
    elif path == 'maint:majorfin':
        await browse.major_command(update, context, finished=True)
    elif path == 'def:list':
        await defects.defects_command(update, context)
    elif path == 'def:mine':
        await defects.my_defects_command(update, context)
    elif path.startswith('sch:'):
        await browse.calendar_command(update, context, mode=path[4:])
    elif path == 'oth:me':
        from botapp.handlers import account
        await account.whoami_command(update, context, back="m:oth")
    elif path == 'oth:access':
        await access_handlers.access_command(update, context)
    elif path == 'oth:help':
        await reply(update, formatters.help_message(user), nav_keyboard(back="m:oth"))
    else:
        logger.warning('Unknown menu callback %r', update.callback_query.data)
        await show(update, user, 'home')
