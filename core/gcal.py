"""
A thin client for the Google Calendar REST API (service-account credentials).

Only what the sync needs: list/insert/update/delete events on one calendar. It uses google-auth for the
service-account token and `requests` for the calls, so there is no large client library. Everything above
this module (core/services/calendar_sync.py) talks to a client with these methods, so the tests use an
in-memory fake with the same shape and never touch the network.

Credentials are a JSON key file whose path is in GOOGLE_SERVICE_ACCOUNT_FILE (never committed, never uploaded
through the website). A missing or broken configuration is reported, not raised: the sync just stays off.
"""

import json
import logging
import os

from core import config

logger = logging.getLogger(__name__)

API = 'https://www.googleapis.com/calendar/v3'
SCOPE = 'https://www.googleapis.com/auth/calendar'
TIMEOUT = 20


class GoogleError(Exception):
    """A failed Google call. `retryable` = try again later (quota, 5xx, network); otherwise it is the data's fault."""

    def __init__(self, message, status=None, retryable=False):
        super().__init__(message)
        self.status, self.retryable = status, retryable


def public_ics_url(calendar_id):
    """The public iCal address Google serves for a public calendar, built from its Calendar ID."""
    from urllib.parse import quote
    return f'https://calendar.google.com/calendar/ical/{quote(calendar_id, safe="")}/public/basic.ics'


def operations_source():
    """
    How WDOD's events are read: ('ics', url) for a public link, ('api', calendar_id) through the API, or None.
    - GOOGLE_OPERATIONS_ICS_URL always means the public link.
    - GOOGLE_OPERATIONS_CALENDAR_ID with a key file means the API (works for private calendars shared with the account).
    - GOOGLE_OPERATIONS_CALENDAR_ID alone (no key file) means the calendar is public: its public iCal link is built from the ID.
    """
    ics_url, ops = config.google_operations_ics_url(), config.google_operations_calendar_id()
    if ics_url:
        return 'ics', ics_url
    if ops and config.google_service_account_file():
        return 'api', ops
    if ops:
        return 'ics', public_ics_url(ops)
    return None


def configuration():
    """
    What is configured, without touching the network. Everything is optional but at least one source is needed:
    - GOOGLE_OPERATIONS_ICS_URL, or GOOGLE_OPERATIONS_CALENDAR_ID without a key file: read WDOD's events from a
      PUBLIC calendar, no key file needed (see operations_source);
    - GOOGLE_OPERATIONS_CALENDAR_ID with the key file: read them through the API (also works for private calendars);
    - GOOGLE_MAINTENANCE_CALENDAR_ID: publish maintenance to a calendar (needs the service-account key).
    {'ready': bool, 'problems': [...], 'started': any Google setting present, 'account_email', 'maintenance_calendar',
     'operations_calendar' (the id, or a label for a public link: the link itself is never shown)}
    """
    path = config.google_service_account_file()
    maint, ops = config.google_maintenance_calendar_id(), config.google_operations_calendar_id()
    ics_url = config.google_operations_ics_url()
    problems, email = [], None
    started = bool(path or maint or ops or ics_url)
    if maint and not path:
        problems.append('GOOGLE_SERVICE_ACCOUNT_FILE is not set (needed to publish maintenance to GOOGLE_MAINTENANCE_CALENDAR_ID).')
    if path:
        if not os.path.isfile(path):
            problems.append(f'The key file {path} was not found.')
        else:
            try:
                with open(path, encoding='utf-8') as fh:
                    data = json.load(fh)
                email = data.get('client_email')
                if data.get('type') != 'service_account' or not email or not data.get('private_key'):
                    problems.append('The key file is not a Google service-account key.')
            except (OSError, ValueError):
                problems.append('The key file could not be read as JSON.')
    if ics_url and not ics_url.lower().startswith('https://'):
        problems.append('GOOGLE_OPERATIONS_ICS_URL must start with https://')
    if ics_url and ops and path:
        problems.append('Set either GOOGLE_OPERATIONS_ICS_URL or GOOGLE_OPERATIONS_CALENDAR_ID (with the key file), not both.')
    if not (maint or ops or ics_url):
        problems.append('Set GOOGLE_OPERATIONS_CALENDAR_ID (WDOD\'s calendar ID; it must be public unless you add a key file) '
                        'and/or GOOGLE_MAINTENANCE_CALENDAR_ID (to publish maintenance, needs the key file).')
    if maint and ops and maint == ops:
        problems.append('The maintenance and operations calendars must be two different calendars.')
    source = operations_source()
    label = ops if source and source[0] == 'api' else ('Public iCal link' if source else '')
    return {'ready': not problems, 'problems': problems, 'started': started, 'account_email': email,
            'maintenance_calendar': maint, 'operations_calendar': label}


class GoogleCalendar:
    """One calendar, reached through an authorised requests session."""

    def __init__(self, session, calendar_id):
        self.session, self.calendar_id = session, calendar_id
        self._base = f'{API}/calendars/{self._quote(calendar_id)}/events'

    @staticmethod
    def _quote(value):
        from urllib.parse import quote
        return quote(value, safe='')

    # --- plumbing ------------------------------------------------------------------------------
    def _call(self, method, url, **kwargs):
        import requests
        try:
            response = self.session.request(method, url, timeout=TIMEOUT, **kwargs)
        except requests.RequestException as exc:
            raise GoogleError(f'Could not reach Google: {exc}', retryable=True)
        if response.status_code < 300:
            return response
        try:
            reason = response.json().get('error', {})
            message = reason.get('message') or response.text[:200]
            quota = any(e.get('reason') in ('rateLimitExceeded', 'userRateLimitExceeded', 'quotaExceeded')
                        for e in reason.get('errors', []) if isinstance(e, dict))
        except ValueError:
            message, quota = response.text[:200], False
        retryable = response.status_code in (408, 429) or response.status_code >= 500 or quota
        raise GoogleError(f'Google said {response.status_code}: {message}', status=response.status_code,
                          retryable=retryable)

    # --- the interface the sync uses ------------------------------------------------------------
    def list_managed(self):
        """{event_id: fmRef} for every event this app created on the calendar (marked with the private property fmManaged)."""
        out, token = {}, None
        while True:
            params = {'privateExtendedProperty': 'fmManaged=1', 'showDeleted': 'false', 'maxResults': 250}
            if token:
                params['pageToken'] = token
            data = self._call('GET', self._base, params=params).json()
            for event in data.get('items', []):
                if event.get('status') == 'cancelled':
                    continue
                ref = ((event.get('extendedProperties') or {}).get('private') or {}).get('fmRef')
                if ref:
                    out[event['id']] = ref
            token = data.get('nextPageToken')
            if not token:
                return out

    def insert(self, event):
        return self._call('POST', self._base, json=event).json()['id']

    def update(self, event_id, event):
        self._call('PUT', f'{self._base}/{self._quote(event_id)}', json=event)

    def delete(self, event_id):
        try:
            self._call('DELETE', f'{self._base}/{self._quote(event_id)}')
        except GoogleError as exc:
            if exc.status not in (404, 410):          # already gone is fine
                raise

    def list_events(self, time_min, time_max):
        """Raw events overlapping [time_min, time_max] (UTC ISO strings), recurring events expanded."""
        out, token = [], None
        while True:
            params = {'timeMin': time_min, 'timeMax': time_max, 'singleEvents': 'true', 'orderBy': 'startTime',
                      'showDeleted': 'false', 'maxResults': 250}
            if token:
                params['pageToken'] = token
            data = self._call('GET', self._base, params=params).json()
            out.extend(data.get('items', []))
            token = data.get('nextPageToken')
            if not token:
                return out


class IcsCalendar:
    """
    Reads a public iCal link and returns events in the same shape as the Google API, so the sync code is shared.
    No login and no key: the calendar must be public. Google caches public links, so changes can take hours to show.
    """
    MAX_BYTES = 10 * 1024 * 1024

    def __init__(self, url, session=None):
        self.url, self._session = url, session

    def _fetch(self):
        import requests
        try:
            response = (self._session or requests).get(self.url, timeout=TIMEOUT, stream=False,
                                                         headers={'Accept': 'text/calendar'})
        except requests.RequestException as exc:
            raise GoogleError(f'Could not reach the calendar link: {exc}', retryable=True)
        status = response.status_code
        if status in (403, 404, 410):
            raise GoogleError(f'The calendar link answered {status}: check that the calendar is public and the link is right.', status=status)
        if status >= 400:
            raise GoogleError(f'The calendar link answered {status}.', status=status, retryable=status in (408, 429) or status >= 500)
        content = response.content
        if len(content) > self.MAX_BYTES:
            raise GoogleError('The calendar link returned more than 10 MB.')
        return content

    def list_events(self, time_min, time_max):
        """Events overlapping [time_min, time_max] (UTC ISO strings), repeating events expanded."""
        import datetime as dt
        import icalendar
        import recurring_ical_events
        body = self._fetch()
        if b'BEGIN:VCALENDAR' not in body[:2048]:
            raise GoogleError('The link did not return a calendar (is it the public iCal address?).')
        try:
            cal = icalendar.Calendar.from_ical(body)
            lo = dt.datetime.fromisoformat(time_min.replace('Z', '+00:00'))
            hi = dt.datetime.fromisoformat(time_max.replace('Z', '+00:00'))
            found = recurring_ical_events.of(cal).between(lo, hi)
        except Exception as exc:                      # a malformed calendar: say so instead of crashing the sync
            raise GoogleError(f'The calendar could not be read: {exc}')
        out = []
        for item in found:
            event = self._convert(item)
            if event:
                out.append(event)
        return out

    @staticmethod
    def _convert(item):
        import datetime as dt

        def part(value):
            if isinstance(value, dt.datetime):
                return {'dateTime': value.isoformat()}
            return {'date': value.isoformat()}

        try:
            start, end = item.start, item.end
            uid = str(item.get('UID') or '')
            if not uid:
                return None
        except Exception:
            return None
        event = {'id': f'{uid}@{start.isoformat()}', 'summary': str(item.get('SUMMARY') or ''),
                 'location': str(item.get('LOCATION') or ''), 'description': str(item.get('DESCRIPTION') or ''),
                 'start': part(start), 'end': part(end)}
        if str(item.get('STATUS') or '').upper() == 'CANCELLED':
            event['status'] = 'cancelled'
        if str(item.get('TRANSP') or '').upper() == 'TRANSPARENT':
            event['transparency'] = 'transparent'
        return event


def from_env():
    """(maintenance_client or None, operations_client or None) from the environment, or None when not configured or it fails."""
    conf = configuration()
    if not conf['ready']:
        return None
    source = operations_source()
    ops = IcsCalendar(source[1]) if source and source[0] == 'ics' else None
    maint_id = conf['maintenance_calendar']
    ops_id = source[1] if source and source[0] == 'api' else None
    maint = None
    if maint_id or ops_id:                                  # only API access needs the service-account key
        try:
            from google.auth.transport.requests import AuthorizedSession
            from google.oauth2 import service_account
            credentials = service_account.Credentials.from_service_account_file(
                config.google_service_account_file(), scopes=[SCOPE])
            session = AuthorizedSession(credentials)
        except Exception as exc:                            # a library or key problem: stay off, say why in the log
            logger.error('Google Calendar sync is off: %s', exc)
            return None
        maint = GoogleCalendar(session, maint_id) if maint_id else None
        ops = GoogleCalendar(session, ops_id) if ops_id else ops
    return maint, ops
