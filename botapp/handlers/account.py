"""
Account commands: /start, /help, /whoami.

/start is the one command a chat that is not approved can reach. It offers a
"Request access" button (once) or says where the request stands.
"""

import logging

from telegram.constants import ParseMode

from core.actor import Actor
from botapp.auth import require_member, resolve_actor_fields, state_for_chat
from core.db import run_db
from core.fm import catalog, formatters
from botapp.ui import nav_keyboard, reply, request_access_keyboard

logger = logging.getLogger(__name__)


def _welcome(chat_id):
    """Render inside the session; returns (text, keyboard_kind). kind: 'menu' | 'request' | None."""
    fields = resolve_actor_fields(chat_id)
    if fields is None:
        state = state_for_chat(chat_id)
        return formatters.access_state_message(state, chat_id), ('request' if state == 'none' else None)
    return formatters.home_message(fields['name']), 'menu'


async def start_command(update, context):
    """/start: welcome and the main menu (or the access request for a stranger)."""
    chat = update.effective_chat
    try:
        text, kind = await run_db(_welcome, chat.id)
        if kind == 'menu':
            from botapp import menus
            await reply(update, text, menus.home_keyboard())
        else:
            await reply(update, text, request_access_keyboard() if kind == 'request' else None)
    except Exception as exc:
        logger.exception('/start failed')
        await reply(update, formatters.error_message(exc))


@require_member
async def whoami_command(update, context, user, back=None):
    """/whoami -- who this chat is speaking as."""
    await reply(update, formatters.whoami_message(user), nav_keyboard(back=back))


@require_member
async def help_command(update, context, user):
    """/help -- the typed shortcuts."""
    await reply(update, formatters.help_message(user), nav_keyboard())


@require_member
async def menu_command(update, context, user):
    """/menu -- back to the main menu."""
    from botapp import menus
    await menus.show(update, user, 'home')


async def unknown_command(update, context):
    """
    Anything unrecognised, plus plain text.

    Without this a typo like /acvm produces total silence and the user assumes
    the bot is broken. Pointing back at /start is a better dead end.
    """
    if update.message is None:
        return
    # An equipment type added after the bot started has no command handler of its
    # own; /<key> still works.
    text = (update.message.text or '').strip()
    if text.startswith('/'):
        key = text[1:].split()[0].split('@')[0].lower()
        if key in catalog.CATEGORIES:
            from botapp.handlers import browse
            return await browse.category_command(update, context, key=key)
    await update.message.reply_text(
        "🤔 I didn't recognise that. Send /start to see what I can do."
    )
