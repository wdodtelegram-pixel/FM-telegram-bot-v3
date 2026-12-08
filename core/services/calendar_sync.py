"""
Google Calendar sync: push maintenance, read operations.

PUSH (app -> Google, one way). Every eligible item becomes one event on the maintenance calendar. This is a
RECONCILIATION, not a set of edit hooks: each run builds the events that should exist, compares each with a
hash of what was last pushed, and creates / updates / deletes only what differs. So it is idempotent and
self-healing: a failed run is simply retried, a lost event id is found again through a private property
(fmRef) rather than duplicated, and edits made in Google are overwritten on the next change.

  eligible:  routine items of live trades with dates, plus major projects. Not-done items are pushed when
             their date is within the last 30 days or in the future (up to 13 months). Done items stay
             on the calendar marked "[DONE]" for a year after their date. Disabled trades are removed.

READ (Google -> app). WDOD's operations calendar is read into `operational_events` (source 'google') so the
clash check uses live data. The app never writes to that calendar. Manual and CSV events are untouched.

At most MAX_WRITES calls per run (Google quota); the rest wait for the next run. A retryable failure (quota,
5xx, network) ends the run and is shown on the website; other failures are per item and the run continues.
"""

import datetime
import hashlib
import json
from zoneinfo import ZoneInfo

from core import config
from core.db import db
from core.models import CalendarSyncStatus, MajorMaintenance, MaintenanceJob, OperationalEvent
from core.gcal import GoogleError
from core.services import maintenance_service, ops_service
from core.services import schedule_service

PAST_DAYS = 30            # not-done items older than this stay out of Google
DONE_KEEP_DAYS = 365      # done items stay (marked [DONE]) this long after their date
FUTURE_DAYS = 395         # about 13 months ahead
READ_PAST_DAYS = 1
READ_FUTURE_DAYS = 180
MAX_WRITES = 50
MANAGED_NOTE = 'Managed by FM Control. Edit it in the app: changes made here are overwritten.'


def _zone():
    try:
        return ZoneInfo(config.timezone())
    except Exception:
        return ZoneInfo('UTC')


# --- what should be on the calendar -----------------------------------------------------------------
class Desired:
    def __init__(self, ref, row, payload):
        self.ref, self.row, self.payload = ref, row, payload
        self.hash = hashlib.sha256(json.dumps(payload, sort_keys=True).encode('utf-8')).hexdigest()


def _timed(start, end, tz):
    name = tz.key
    return {'start': {'dateTime': start.isoformat(), 'timeZone': name}, 'end': {'dateTime': end.isoformat(), 'timeZone': name}}


def _job_event(job, tz):
    window = schedule_service.job_window(job)
    if window is None:
        return None
    place = [x for x in (job.building.name if job.building else None, job.location, f'Zone {job.zone}' if job.zone else None) if x]
    lines = [f'Ref: {job.job_ref}', f'Trade: {job.category}']
    if job.frequency:
        lines.append(f'Frequency: {job.frequency}')
    lines.append('Done' if job.done else 'Not done')
    if job.assignee is not None:
        lines.append(f'Assigned to: {job.assignee.display_name}')
    if job.schedule_note:
        lines.append(f'Note: {job.schedule_note}')
    lines += ['', MANAGED_NOTE]
    return {
        'summary': ('[DONE] ' if job.done else '') + f'[{job.category}] {job.description}',
        'location': ', '.join(place), 'description': '\n'.join(lines),
        **_timed(window[0], window[1], tz),
        'extendedProperties': {'private': {'fmManaged': '1', 'fmKind': 'job', 'fmRef': f'job:{job.job_ref}'}},
    }


def _major_event(project, tz):
    place = [x for x in (project.building.name if project.building else None,) if x]
    lines = [f'Ref: {project.ref}']
    for label, value in (('Scope', project.scope), ('Contractor', project.contractor), ('Notes', project.notes)):
        if value:
            lines.append(f'{label}: {value}')
    if project.assignee is not None:
        lines.append(f'Assigned to: {project.assignee.display_name}')
    lines += ['', MANAGED_NOTE]
    if project.ends_at is not None:
        when = _timed(project.starts_at, project.ends_at, tz)
    else:                                                          # no end yet: an all-day marker on the start day
        day = project.starts_at.date()
        when = {'start': {'date': day.isoformat()}, 'end': {'date': (day + datetime.timedelta(days=1)).isoformat()}}
    return {'summary': f'[MAJOR] {project.title}', 'location': ', '.join(place), 'description': '\n'.join(lines), **when,
            'extendedProperties': {'private': {'fmManaged': '1', 'fmKind': 'major', 'fmRef': f'major:{project.ref}'}}}


def desired_events(today=None):
    """Every event that should exist right now, as Desired objects."""
    today = today or config.today()
    tz = _zone()
    past, done_past = today - datetime.timedelta(days=PAST_DAYS), today - datetime.timedelta(days=DONE_KEEP_DAYS)
    future = today + datetime.timedelta(days=FUTURE_DAYS)
    out = []
    for job in MaintenanceJob.query.filter(maintenance_service.visible()).all():
        window = schedule_service.job_window(job)
        if window is None:
            continue
        floor = done_past if job.done else past
        if window[1].date() < floor or window[0].date() > future:
            continue
        payload = _job_event(job, tz)
        out.append(Desired(f'job:{job.job_ref}', job, payload))
    for project in MajorMaintenance.query.all():
        end = project.ends_at or project.starts_at
        still_running = project.ends_at is None and project.starts_at.date() <= today
        if (not still_running and end.date() < done_past) or project.starts_at.date() > future:
            continue
        out.append(Desired(f'major:{project.ref}', project, _major_event(project, tz)))
    return out


# --- push ----------------------------------------------------------------------------------------------
def _empty_result():
    return {'created': 0, 'updated': 0, 'deleted': 0, 'failed': 0, 'pending': 0, 'errors': [], 'stopped': False}


def reconcile(client, today=None, max_writes=MAX_WRITES):
    """Make the maintenance calendar match the database. Returns counts; never raises for Google problems."""
    result = _empty_result()
    today = today or config.today()
    try:
        managed = client.list_managed()                              # {event_id: fmRef}
    except GoogleError as exc:
        result['errors'].append(f'Reading the maintenance calendar: {exc}')
        result['stopped'] = True
        return result
    by_ref = {ref: event_id for event_id, ref in managed.items()}
    wanted, writes = set(), 0

    for item in desired_events(today):
        row = item.row
        existing = row.google_event_id if row.google_event_id in managed else by_ref.get(item.ref)
        if existing:
            wanted.add(existing)
            if row.google_event_id == existing and row.gcal_hash == item.hash:
                continue                                              # already as it should be
        if writes >= max_writes:
            result['pending'] += 1
            continue
        try:
            if existing:
                try:
                    client.update(existing, item.payload)
                    result['updated'] += 1
                except GoogleError as exc:
                    if exc.status not in (404, 410):
                        raise
                    wanted.discard(existing)                          # it vanished meanwhile: create it again
                    existing = None
            if not existing:
                existing = client.insert(item.payload)
                wanted.add(existing)
                result['created'] += 1
            writes += 1
            row.google_event_id, row.gcal_hash = existing, item.hash
            db.session.commit()                                       # remember it now: Google already has it
        except GoogleError as exc:
            db.session.rollback()
            result['errors'].append(f'{item.ref}: {exc}')
            if exc.retryable:
                result['stopped'] = True
                return result
            result['failed'] += 1

    for event_id in managed:
        if event_id in wanted:
            continue
        if writes >= max_writes:
            result['pending'] += 1
            continue
        try:
            client.delete(event_id)
        except GoogleError as exc:
            result['errors'].append(f'delete {managed[event_id]}: {exc}')
            if exc.retryable:
                result['stopped'] = True
                return result
            result['failed'] += 1
            continue
        writes += 1
        result['deleted'] += 1
        for model in (MaintenanceJob, MajorMaintenance):
            model.query.filter_by(google_event_id=event_id).update({'google_event_id': None, 'gcal_hash': None})
        db.session.commit()
    return result


# --- read ---------------------------------------------------------------------------------------------
def _when(obj, tz):
    """(naive local datetime, all_day) from a Google start/end object."""
    if obj.get('dateTime'):
        moment = datetime.datetime.fromisoformat(obj['dateTime'].replace('Z', '+00:00'))
        if moment.tzinfo is not None:
            moment = moment.astimezone(tz).replace(tzinfo=None)
        return moment, False
    return datetime.datetime.combine(datetime.date.fromisoformat(obj['date']), datetime.time()), True


def _blocks_time(raw):
    """False for events that do not occupy the site: out of office, focus time, working location, birthdays,
    events shown as free, and ones the calendar owner declined."""
    if raw.get('eventType', 'default') != 'default':
        return False
    if raw.get('transparency') == 'transparent':
        return False
    return not any(a.get('self') and a.get('responseStatus') == 'declined' for a in raw.get('attendees') or [])


def read_operations(client, today=None):
    """Read the operations calendar into operational_events. Returns {'read': n, 'removed': n, 'errors': [...]}."""
    today = today or config.today()
    tz = _zone()
    lo = datetime.datetime.combine(today - datetime.timedelta(days=READ_PAST_DAYS), datetime.time())
    hi = datetime.datetime.combine(today + datetime.timedelta(days=READ_FUTURE_DAYS), datetime.time())
    utc = lambda dt: dt.replace(tzinfo=tz).astimezone(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    result = {'read': 0, 'removed': 0, 'errors': []}
    try:
        events = client.list_events(utc(lo), utc(hi))
    except GoogleError as exc:
        result['errors'].append(f'Reading the operations calendar: {exc}')
        return result

    seen = set()
    for raw in events:
        if raw.get('status') == 'cancelled' or not raw.get('id') or not _blocks_time(raw):
            continue
        try:
            start, all_day = _when(raw['start'], tz)
            end, _ = _when(raw['end'], tz)
        except (KeyError, ValueError):
            result['errors'].append(f'Skipped an event with unreadable times: {raw.get("summary") or raw.get("id")}')
            continue
        if end <= start:
            end = start + datetime.timedelta(hours=1)
        seen.add(raw['id'])
        event = OperationalEvent.query.filter_by(source='google', external_id=raw['id']).first()
        if event is None:
            event = OperationalEvent(source='google', external_id=raw['id'])
            db.session.add(event)
        event.title = (raw.get('summary') or '(no title)')[:300]
        event.starts_at, event.ends_at = start, end
        event.location_text = (raw.get('location') or '').strip() or None
        event.notes = (raw.get('description') or '').strip()[:500] or None
        event.building_id = ops_service.match_building(event.location_text)
        result['read'] += 1
    stale = OperationalEvent.query.filter(OperationalEvent.source == 'google', OperationalEvent.ends_at > lo,
                                          OperationalEvent.starts_at < hi)
    for event in stale.all():
        if event.external_id not in seen:
            db.session.delete(event)
            result['removed'] += 1
    db.session.commit()
    return result


# --- status, requests and the run loop ---------------------------------------------------------------------
def get_status():
    row = CalendarSyncStatus.query.get(1)
    if row is None:
        row = CalendarSyncStatus(id=1)
        db.session.add(row)
        db.session.flush()
    return row


def request_sync(now=None):
    """'Sync now' (from the website, or after an edit): the bot picks it up within ~30 seconds."""
    get_status().sync_requested_at = now or datetime.datetime.utcnow()
    db.session.commit()


def record_configuration(conf):
    row = get_status()
    row.configured = bool(conf['ready'])
    row.account_email = conf.get('account_email')
    row.maintenance_calendar = conf.get('maintenance_calendar') or None
    row.operations_calendar = conf.get('operations_calendar') or None
    if not conf['ready']:
        # Say why, but only once somebody has started setting it up (an all-empty config is simply "off").
        row.last_error = '; '.join(conf['problems'])[:2000] if conf.get('started') else None
    elif row.last_run_at is None:
        row.last_error = None                                      # an earlier set-up problem is fixed
    db.session.commit()


def should_run(now=None, interval_minutes=None):
    """True when a sync was requested since the last run, or the interval has passed."""
    now = now or datetime.datetime.utcnow()
    interval = datetime.timedelta(minutes=interval_minutes or config.google_sync_minutes())
    row = get_status()
    if row.last_run_at is None:
        return True
    if row.sync_requested_at is not None and row.sync_requested_at > row.last_run_at:
        return True
    return now - row.last_run_at >= interval


def run_sync(maintenance_client, operations_client, today=None, now=None, max_writes=MAX_WRITES):
    """One full cycle: push maintenance, read operations, record how it went. Returns the status row as a dict."""
    now = now or datetime.datetime.utcnow()
    row = get_status()
    row.last_run_at = now
    db.session.commit()
    pushed = reconcile(maintenance_client, today, max_writes) if maintenance_client is not None else _empty_result()
    read = read_operations(operations_client, today) if operations_client is not None else {'read': 0, 'removed': 0, 'errors': []}
    errors = pushed['errors'] + read['errors']
    row = get_status()
    row.created, row.updated, row.deleted = pushed['created'], pushed['updated'], pushed['deleted']
    row.failed, row.pending, row.operations_read = pushed['failed'], pushed['pending'], read['read']
    row.last_error = '; '.join(errors)[:2000] or None
    if not errors:
        row.last_ok_at = now
    db.session.commit()
    return status_dict(row)


def status_dict(row=None):
    row = row or get_status()
    iso = lambda v: v.isoformat() if v else None
    return {'configured': row.configured, 'account_email': row.account_email,
            'maintenance_calendar': row.maintenance_calendar, 'operations_calendar': row.operations_calendar,
            'last_run_at': iso(row.last_run_at), 'last_ok_at': iso(row.last_ok_at), 'last_error': row.last_error,
            'created': row.created, 'updated': row.updated, 'deleted': row.deleted, 'failed': row.failed,
            'pending': row.pending, 'operations_read': row.operations_read,
            'sync_requested_at': iso(row.sync_requested_at)}
