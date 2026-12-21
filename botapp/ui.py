"""
Shared Telegram presentation helpers.

Carried over from the FM chatbot's bot.py, where the message chunker and the
typed-command/button-press unifier already lived. Split out here so the handler
modules stay short.
"""

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.error import BadRequest

MAX_MESSAGE_LENGTH = 4096  # Telegram's hard limit


def split_message(text, limit=MAX_MESSAGE_LENGTH - 100):
    """
    Telegram rejects any message over 4096 characters.

    A trade with 40+ jobs would silently fail to send, so split on the blank
    line between job blocks. Splitting mid-block would also cut an unclosed
    <b> tag in half and cause a parse error on top of the truncation.
    """
    if len(text) <= limit:
        return [text]

    chunks, current = [], ""
    for block in text.split("\n\n"):
        # +2 accounts for the "\n\n" we re-insert.
        if len(current) + len(block) + 2 > limit and current:
            chunks.append(current)
            current = block
        else:
            current = f"{current}\n\n{block}" if current else block

    if current:
        chunks.append(current)
    return chunks


def nav_keyboard(back=None, home=True):
    """
    The only buttons under a result: Back (to the menu it came from) and Home.

    Deliberately minimal. The old keyboard repeated every trade and both guided
    flows under every message, which buried the answer in buttons.
    """
    row = []
    if back:
        row.append(InlineKeyboardButton("⬅️ Back", callback_data=back))
    if home:
        row.append(InlineKeyboardButton("🏠 Home", callback_data="m:home"))
    return InlineKeyboardMarkup([row]) if row else None


def request_access_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton("🙋 Request access", callback_data="acc:request")]])


def access_decision_keyboard(member_id):
    """Approve / deny buttons shown to master control under a request."""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Approve", callback_data=f"acc:ap:{member_id}"),
         InlineKeyboardButton("⭐ Approve as master", callback_data=f"acc:ma:{member_id}")],
        [InlineKeyboardButton("❌ Deny", callback_data=f"acc:dn:{member_id}")],
    ])


def buildings_keyboard(buildings):
    """One button per building, for the /report conversation."""
    rows = [
        [InlineKeyboardButton(b['name'], callback_data=f"bld:{b['id']}")]
        for b in buildings
    ]
    rows.append([InlineKeyboardButton("✖️ Cancel", callback_data="report:cancel")])
    return InlineKeyboardMarkup(rows)


def priority_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔹 Low", callback_data="pri:low"),
            InlineKeyboardButton("🔸 Medium", callback_data="pri:medium"),
            InlineKeyboardButton("🔺 High", callback_data="pri:high"),
        ],
        [InlineKeyboardButton("✖️ Cancel", callback_data="report:cancel")],
    ])


async def reply(update, text, keyboard=None):
    """
    Answer both a typed command and a tapped button with one call.

    A typed command arrives with update.message set; a button press arrives
    with update.callback_query instead. Without this every handler would carry
    that if/else.

    The keyboard is attached only to the LAST chunk, so the buttons always sit
    at the bottom of the conversation where the user expects them.
    """
    chunks = split_message(text)

    for index, chunk in enumerate(chunks):
        markup = keyboard if index == len(chunks) - 1 else None

        # A button press edits its message in place, but only for the first
        # chunk -- any overflow has to be sent as a new message.
        # A photo or file message has no text to edit (the zone maps): answer with a new message.
        cq = update.callback_query
        editable = cq is not None and (not hasattr(cq, 'message') or bool(getattr(cq.message, 'text', None)))
        if editable and index == 0:
            try:
                await update.callback_query.edit_message_text(
                    chunk, parse_mode=ParseMode.HTML, reply_markup=markup
                )
            except BadRequest as exc:
                # Tapping a button that leads to the screen already shown is not an error.
                if 'not modified' not in str(exc).lower():
                    raise
        else:
            await update.effective_chat.send_message(
                chunk, parse_mode=ParseMode.HTML, reply_markup=markup
            )
