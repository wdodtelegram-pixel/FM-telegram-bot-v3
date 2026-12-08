"""
Everything the bot reads from the environment, in one place.

The bot is its own application, so it has its own .env (Bot/.env) and needs
exactly three settings. No SECRET_KEY: it signs nothing, because sign-in is by
the allowlist (bot_members) rather than a token minted by the web app.
"""

import datetime
import os

from dotenv import load_dotenv

# Bot/.env, next to requirements.txt -- not the platform's Backend/.env.
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.env'))


def token():
    return (os.environ.get('TELEGRAM_BOT_TOKEN') or '').strip()


def database_url():
    url = (os.environ.get('DATABASE_URL') or '').strip()
    if not url:
        raise RuntimeError(
            'DATABASE_URL is not set. Point it at the same PostgreSQL database '
            'the web API uses, e.g. postgresql://user:pass@localhost:5432/building_defect_db'
        )
    # SQLAlchemy 2 only knows the "postgresql" name, not Heroku-style "postgres".
    if url.startswith('postgres://'):
        url = 'postgresql://' + url[len('postgres://'):]
    return url


def timezone():
    return os.environ.get('TZ', 'UTC')


def today():
    """Today's date in the configured timezone (TZ), not the server's clock."""
    import datetime
    from zoneinfo import ZoneInfo
    try:
        return datetime.datetime.now(ZoneInfo(timezone())).date()
    except Exception:
        return datetime.datetime.utcnow().date()


def now():
    """The current local date and time in the configured timezone, naive (as the data is stored)."""
    return datetime.datetime.now(_zone()).replace(tzinfo=None)


def _zone():
    from zoneinfo import ZoneInfo
    try:
        return ZoneInfo(timezone())
    except Exception:
        return datetime.timezone.utc


def website_url():
    """Where master control signs in, shown in the bot's messages. Compose sets WEBSITE_URL."""
    return (os.environ.get('WEBSITE_URL') or 'http://localhost:3000').strip()


# --- When maintenance may be scheduled (used by the date recommender) -------------------------
# PLACEHOLDER defaults until WDOD confirms the real working hours; set WORK_DAYS, WORK_START, WORK_END
# and DEFAULT_DURATION_HOURS in .env to change them.
_DAY_NAMES = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']


def work_days():
    """The weekdays maintenance may be scheduled on, as a set of 0 (Mon) .. 6 (Sun). Default Mon-Fri."""
    raw = (os.environ.get('WORK_DAYS') or 'Mon-Fri').strip().lower().replace(' ', '')
    days = set()
    for part in raw.split(','):
        if '-' in part:
            a, _, b = part.partition('-')
            if a[:3] in _DAY_NAMES and b[:3] in _DAY_NAMES:
                i, j = _DAY_NAMES.index(a[:3]), _DAY_NAMES.index(b[:3])
                days |= {k % 7 for k in range(i, j + (7 if j < i else 0) + 1)}
        elif part[:3] in _DAY_NAMES:
            days.add(_DAY_NAMES.index(part[:3]))
    return days or {0, 1, 2, 3, 4}


def _time(name, default):
    raw = (os.environ.get(name) or default).strip()
    try:
        h, _, m = raw.partition(':')
        return datetime.time(int(h), int(m or 0))
    except ValueError:
        h, _, m = default.partition(':')
        return datetime.time(int(h), int(m))


def work_hours():
    """(start, end) of the working day as datetime.time. Default 08:00-18:00."""
    start, end = _time('WORK_START', '08:00'), _time('WORK_END', '18:00')
    return (start, end) if start < end else (datetime.time(8, 0), datetime.time(18, 0))


def default_duration():
    """How long an item with no end time is assumed to take. Default 2 hours."""
    try:
        return datetime.timedelta(hours=max(0.5, float(os.environ.get('DEFAULT_DURATION_HOURS') or 2)))
    except ValueError:
        return datetime.timedelta(hours=2)


def work_settings():
    """What the recommender uses, for display; `placeholder` is true until any of it is configured."""
    configured = any(os.environ.get(k) for k in ('WORK_DAYS', 'WORK_START', 'WORK_END', 'DEFAULT_DURATION_HOURS'))
    start, end = work_hours()
    return {'days': sorted(work_days()), 'start': start.strftime('%H:%M'), 'end': end.strftime('%H:%M'),
            'default_hours': default_duration().total_seconds() / 3600, 'placeholder': not configured}


# --- Google Calendar sync (all optional: unset = the sync is simply off) -------------------------------
def google_service_account_file():
    return (os.environ.get('GOOGLE_SERVICE_ACCOUNT_FILE') or '').strip()


def google_operations_ics_url():
    """A public iCal link to read WDOD's events from instead of the API (no key needed)."""
    return (os.environ.get('GOOGLE_OPERATIONS_ICS_URL') or '').strip()


def google_maintenance_calendar_id():
    """The calendar the app WRITES maintenance to."""
    return (os.environ.get('GOOGLE_MAINTENANCE_CALENDAR_ID') or '').strip()


def google_operations_calendar_id():
    """WDOD's operations calendar, which the app only READS."""
    return (os.environ.get('GOOGLE_OPERATIONS_CALENDAR_ID') or '').strip()


def google_sync_minutes():
    try:
        return max(1, int(os.environ.get('GOOGLE_SYNC_MINUTES') or 5))
    except ValueError:
        return 5
