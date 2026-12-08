"""
The .ics feed: the same events the Google push uses, for any calendar app to subscribe to (read-only).

Calendar apps cannot send a login when they refresh a subscription, so the feed is protected by an
unguessable key in the link (kept in app_settings, constant-time compared, regenerated on demand). Anyone
who has the link can see the schedule: treat it like a password. Written by hand to RFC 5545: times in UTC,
text escaped, lines folded at 75 octets, stable UIDs.
"""

import datetime
import hashlib
import hmac
import secrets
from zoneinfo import ZoneInfo

from core import config
from core.db import db
from core.models import AppSetting
from core.services import calendar_sync

KEY_NAME = 'ics_key'
CRLF = '\r\n'


# --- the key -----------------------------------------------------------------------------------------
def get_key():
    """The current feed key, created on first use."""
    row = AppSetting.query.get(KEY_NAME)
    if row is None:
        row = AppSetting(key=KEY_NAME, value=secrets.token_urlsafe(32))
        db.session.add(row)
        db.session.commit()
    return row.value


def regenerate_key():
    """A new key: the old link stops working at once."""
    row = AppSetting.query.get(KEY_NAME)
    value = secrets.token_urlsafe(32)
    if row is None:
        db.session.add(AppSetting(key=KEY_NAME, value=value))
    else:
        row.value, row.updated_at = value, datetime.datetime.utcnow()
    db.session.commit()
    return value


def key_is_valid(candidate):
    row = AppSetting.query.get(KEY_NAME)
    if row is None or not candidate:
        return False
    return hmac.compare_digest(row.value.encode('utf-8'), candidate.encode('utf-8'))


# --- RFC 5545 text -----------------------------------------------------------------------------------------
def escape(text):
    text = (text or '').replace('\r\n', '\n').replace('\r', '\n')
    return text.replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,').replace('\n', '\\n')


def fold(line):
    """Fold at 75 octets (continuation lines start with one space), never splitting a multi-byte character."""
    out, current, size, limit = [], '', 0, 75
    for ch in line:
        width = len(ch.encode('utf-8'))
        if size + width > limit:
            out.append(current)
            current, size, limit = ' ', 1, 75
        current += ch
        size += width
    out.append(current)
    return CRLF.join(out)


def _utc(naive_local, tz):
    return naive_local.replace(tzinfo=tz).astimezone(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def _uid(ref):
    return ref.replace(':', '-').replace(' ', '_') + '@fm-control'


def build_feed(today=None, now=None):
    """The whole feed as text (CRLF line endings)."""
    now = now or datetime.datetime.utcnow()
    try:
        tz = ZoneInfo(config.timezone())
    except Exception:
        tz = ZoneInfo('UTC')
    lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//FM Control//Maintenance//EN', 'CALSCALE:GREGORIAN',
             'METHOD:PUBLISH', 'X-WR-CALNAME:FM Control maintenance']
    for item in sorted(calendar_sync.desired_events(today), key=lambda d: d.ref):
        event = item.payload
        lines += ['BEGIN:VEVENT', f'UID:{_uid(item.ref)}', 'DTSTAMP:@@STAMP@@']
        if 'dateTime' in event['start']:
            lines += [f'DTSTART:{_utc(datetime.datetime.fromisoformat(event["start"]["dateTime"]), tz)}',
                      f'DTEND:{_utc(datetime.datetime.fromisoformat(event["end"]["dateTime"]), tz)}']
        else:
            lines += [f'DTSTART;VALUE=DATE:{event["start"]["date"].replace("-", "")}',
                      f'DTEND;VALUE=DATE:{event["end"]["date"].replace("-", "")}']
        lines.append(f'SUMMARY:{escape(event["summary"])}')
        if event.get('location'):
            lines.append(f'LOCATION:{escape(event["location"])}')
        lines += [f'DESCRIPTION:{escape(event["description"])}', 'STATUS:CONFIRMED', 'END:VEVENT']
    lines.append('END:VCALENDAR')
    body = CRLF.join(fold(line) for line in lines) + CRLF
    return body.replace('@@STAMP@@', _stamp(hashlib.sha256(body.encode('utf-8')).hexdigest(), now))


def _stamp(digest, now):
    """
    DTSTAMP changes only when the feed's content does. A fresh "now" on every fetch makes some apps think
    every event changed on every refresh. The stamp is remembered with the content digest it belongs to.
    """
    row = AppSetting.query.get('ics_stamp')
    if row is not None and row.value.startswith(digest + '|'):
        return row.value.split('|', 1)[1]
    stamp = now.strftime('%Y%m%dT%H%M%SZ')
    if row is None:
        db.session.add(AppSetting(key='ics_stamp', value=f'{digest}|{stamp}'))
    else:
        row.value, row.updated_at = f'{digest}|{stamp}', datetime.datetime.utcnow()
    db.session.commit()
    return stamp
