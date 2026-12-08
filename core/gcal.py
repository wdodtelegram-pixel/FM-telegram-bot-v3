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


def configuration():
    """
    What is configured, without touching the network. Both calendars are optional (at least one is needed):
    without a maintenance calendar nothing is pushed to Google (maintenance comes from CSV); without an operations
    calendar nothing is read. {'ready': bool, 'problems': [...], 'started': any Google setting present, 'account_email', ...}
    """
    path = config.google_service_account_file()
    maint, ops = config.google_maintenance_calendar_id(), config.google_operations_calendar_id()
    problems, email = [], None
    started = bool(path or maint or ops)
    if not path:
        problems.append('GOOGLE_SERVICE_ACCOUNT_FILE is not set.')
    elif not os.path.isfile(path):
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
    if not maint and not ops:
        problems.append('Set GOOGLE_OPERATIONS_CALENDAR_ID (to read WDOD events) and/or GOOGLE_MAINTENANCE_CALENDAR_ID (to publish maintenance).')
    if maint and ops and maint == ops:
        problems.append('The maintenance and operations calendars must be two different calendars.')
    return {'ready': not problems, 'problems': problems, 'started': started, 'account_email': email,
            'maintenance_calendar': maint, 'operations_calendar': ops}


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


def from_env():
    """(maintenance_client or None, operations_client or None) from the environment, or None when not configured or it fails."""
    conf = configuration()
    if not conf['ready']:
        return None
    try:
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2 import service_account
        credentials = service_account.Credentials.from_service_account_file(
            config.google_service_account_file(), scopes=[SCOPE])
        session = AuthorizedSession(credentials)
    except Exception as exc:                            # a library or key problem: stay off, say why in the log
        logger.error('Google Calendar sync is off: %s', exc)
        return None
    make = lambda cid: GoogleCalendar(session, cid) if cid else None
    return make(conf['maintenance_calendar']), make(conf['operations_calendar'])
