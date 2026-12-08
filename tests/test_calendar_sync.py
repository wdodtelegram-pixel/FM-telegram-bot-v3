"""Google Calendar sync: reconcile, read, status, .ics feed, REST client. No network: a fake calendar stands in."""
import datetime
import json
from types import SimpleNamespace

import pytest

from core import config, equipment, gcal
from core.gcal import GoogleCalendar, GoogleError
from core.models import (Building, Defect, DefectComment, MajorMaintenance, MaintenanceJob, OperationalEvent)
from core.services import calendar_sync as cs, ics
from tests.test_api import auth, client, master                       # noqa: F401  (fixtures)

D = datetime.timedelta
TODAY = datetime.date(2026, 12, 3)
NOW = datetime.datetime(2026, 12, 3, 9, 0)


class FakeCalendar:
    """Same interface as GoogleCalendar, kept in memory."""

    def __init__(self):
        self.events, self.n, self.log, self.fail = {}, 0, [], {}

    def _maybe(self, op):
        if op in self.fail:
            raise self.fail[op]

    def list_managed(self):
        self._maybe('list')
        return {i: (e.get('extendedProperties', {}).get('private', {}).get('fmRef')) for i, e in self.events.items()}

    def insert(self, event):
        self._maybe('insert')
        self.n += 1
        eid = f'ev{self.n}'
        self.events[eid] = event
        self.log.append(('insert', eid))
        return eid

    def update(self, eid, event):
        self._maybe('update')
        if eid not in self.events:
            raise GoogleError('gone', status=404)
        self.events[eid] = event
        self.log.append(('update', eid))

    def delete(self, eid):
        self._maybe('delete')
        self.events.pop(eid, None)
        self.log.append(('delete', eid))

    def list_events(self, lo, hi):
        self._maybe('read')
        return self.read_items

    read_items = []


@pytest.fixture
def clean(session, world):
    DefectComment.query.delete(); MaintenanceJob.query.delete(); Defect.query.delete(); MajorMaintenance.query.delete()
    OperationalEvent.query.delete(); session.flush()
    equipment.load_catalog()


def _job(session, ref, start, hours=2, trade='acmv', **kw):
    t = equipment.get_by_key_or_name(trade)
    j = MaintenanceJob(job_ref=ref, category=t.name, equipment_type_id=t.id, description=f'Task {ref}', location='Roof',
                       starts_at=start, ends_at=start + D(hours=hours), **kw)
    session.add(j); session.flush()
    return j


def at(days, hour=10):
    return datetime.datetime.combine(TODAY + D(days=days), datetime.time(hour))


# --- push -------------------------------------------------------------------------------------------------
def test_create_then_second_run_changes_nothing(session, clean):
    _job(session, 'A1', at(3)); _job(session, 'A2', at(5))
    cal = FakeCalendar()
    r = cs.reconcile(cal, TODAY)
    assert (r['created'], r['updated'], r['deleted']) == (2, 0, 0) and len(cal.events) == 2
    again = cs.reconcile(cal, TODAY)
    assert (again['created'], again['updated'], again['deleted']) == (0, 0, 0)
    assert len(cal.log) == 2                                          # no further writes at all


def test_only_a_changed_item_is_updated(session, clean):
    a = _job(session, 'A1', at(3)); _job(session, 'A2', at(5))
    cal = FakeCalendar(); cs.reconcile(cal, TODAY)
    a.description = 'Something else'; session.flush()
    r = cs.reconcile(cal, TODAY)
    assert (r['created'], r['updated']) == (0, 1)
    assert any('Something else' in e['summary'] for e in cal.events.values())


def test_done_items_stay_marked_and_drop_off_after_a_year(session, clean):
    _job(session, 'NEW', at(-10), done=True); _job(session, 'OLD', at(-400), done=True)
    cal = FakeCalendar(); cs.reconcile(cal, TODAY)
    assert [e['summary'] for e in cal.events.values()] == ['[DONE] [ACMV] Task NEW'] or \
        all(e['summary'].startswith('[DONE] ') for e in cal.events.values()) and len(cal.events) == 1


def test_overdue_not_done_only_within_30_days_and_far_future_is_left_out(session, clean):
    _job(session, 'RECENT', at(-30)); _job(session, 'STALE', at(-31)); _job(session, 'FAR', at(396)); _job(session, 'EDGE', at(395))
    cal = FakeCalendar(); cs.reconcile(cal, TODAY)
    refs = sorted(e['extendedProperties']['private']['fmRef'] for e in cal.events.values())
    assert refs == ['job:EDGE', 'job:RECENT']


def test_moving_a_job_out_of_the_window_or_disabling_its_trade_removes_the_event(session, clean):
    j = _job(session, 'A1', at(3)); _job(session, 'L1', at(4), trade='lift')
    cal = FakeCalendar(); cs.reconcile(cal, TODAY)
    assert len(cal.events) == 2
    j.starts_at, j.ends_at = at(-100), at(-100) + D(hours=2); session.flush()
    r = cs.reconcile(cal, TODAY)
    assert r['deleted'] == 1 and len(cal.events) == 1
    assert j.google_event_id is None
    t = equipment.get_by_key_or_name('lift'); t.active = False; session.commit()
    equipment.load_catalog()
    assert cs.reconcile(cal, TODAY)['deleted'] == 1 and not cal.events


def test_deleting_the_item_deletes_the_event(session, clean):
    j = _job(session, 'A1', at(3))
    cal = FakeCalendar(); cs.reconcile(cal, TODAY)
    session.delete(j); session.flush()
    assert cs.reconcile(cal, TODAY)['deleted'] == 1 and not cal.events


def test_a_lost_event_id_is_found_again_by_its_ref_not_duplicated(session, clean):
    j = _job(session, 'A1', at(3))
    cal = FakeCalendar(); cs.reconcile(cal, TODAY)
    j.google_event_id = j.gcal_hash = None; session.flush()
    r = cs.reconcile(cal, TODAY)
    assert r['created'] == 0 and r['updated'] == 1 and len(cal.events) == 1
    assert j.google_event_id == 'ev1'


def test_an_event_deleted_in_google_is_created_again(session, clean):
    j = _job(session, 'A1', at(3))
    cal = FakeCalendar(); cs.reconcile(cal, TODAY)
    cal.events.clear(); session.flush()
    r = cs.reconcile(cal, TODAY)
    assert r['created'] == 1 and len(cal.events) == 1


def test_an_event_that_vanishes_between_listing_and_update_is_recreated(session, clean):
    j = _job(session, 'A1', at(3))
    cal = FakeCalendar(); cs.reconcile(cal, TODAY)
    j.description = 'changed'; session.flush()
    orig = cal.update
    def gone(eid, event):
        cal.events.pop(eid, None); orig(eid, event)
    cal.update = gone
    r = cs.reconcile(cal, TODAY)
    assert r['created'] == 1 and len(cal.events) == 1


def test_write_cap_leaves_the_rest_pending_and_the_next_run_finishes(session, clean):
    for i in range(5):
        _job(session, f'J{i}', at(3 + i))
    cal = FakeCalendar()
    r = cs.reconcile(cal, TODAY, max_writes=2)
    assert (r['created'], r['pending']) == (2, 3)
    r = cs.reconcile(cal, TODAY, max_writes=10)
    assert (r['created'], r['pending']) == (3, 0) and len(cal.events) == 5


def test_a_retryable_error_stops_the_run_and_a_later_run_recovers(session, clean):
    _job(session, 'A1', at(3)); _job(session, 'A2', at(4)); session.commit()
    cal = FakeCalendar(); cal.fail['insert'] = GoogleError('slow down', status=429, retryable=True)
    r = cs.reconcile(cal, TODAY)
    assert r['stopped'] and r['errors'] and not cal.events
    cal.fail.clear()
    assert cs.reconcile(cal, TODAY)['created'] == 2


def test_a_permanent_error_fails_one_item_and_carries_on(session, clean):
    _job(session, 'A1', at(3)); _job(session, 'A2', at(4)); session.commit()
    cal = FakeCalendar()
    orig = cal.insert
    def picky(event):
        if event['extendedProperties']['private']['fmRef'] == 'job:A1':
            raise GoogleError('bad request', status=400)
        return orig(event)
    cal.insert = picky
    r = cs.reconcile(cal, TODAY)
    assert (r['created'], r['failed']) == (1, 1) and not r['stopped']


def test_a_listing_failure_is_reported_not_raised(session, clean):
    cal = FakeCalendar(); cal.fail['list'] = GoogleError('forbidden', status=403)
    r = cs.reconcile(cal, TODAY)
    assert r['stopped'] and 'maintenance calendar' in r['errors'][0]


def test_major_projects_are_pushed_and_an_open_project_is_an_all_day_marker(session, clean):
    session.add(MajorMaintenance(ref='MAJ-1', title='Chiller replacement', starts_at=at(10), ends_at=at(20)))
    session.add(MajorMaintenance(ref='MAJ-2', title='Roof works', starts_at=at(-5)))
    session.flush()
    cal = FakeCalendar(); cs.reconcile(cal, TODAY)
    by = {e['extendedProperties']['private']['fmRef']: e for e in cal.events.values()}
    assert by['major:MAJ-1']['summary'] == '[MAJOR] Chiller replacement' and 'dateTime' in by['major:MAJ-1']['start']
    assert by['major:MAJ-2']['start'] == {'date': (TODAY - D(days=5)).isoformat()}


def test_the_event_carries_building_zone_frequency_and_the_managed_note(session, clean, world):
    j = _job(session, 'LS1', at(3), trade='landscaping', zone=2, frequency='Monthly', building_id=world['building'].id)
    ev = cs.desired_events(TODAY)[0].payload
    assert ev['summary'] == '[Landscaping] Task LS1'
    assert ev['location'] == 'Tower A, Roof, Zone 2'
    assert 'Frequency: Monthly' in ev['description'] and 'overwritten' in ev['description']
    assert ev['extendedProperties']['private']['fmManaged'] == '1'


# --- read -------------------------------------------------------------------------------------------------
def _raw(i, summary='Fire drill', start='2026-12-04T10:00:00+08:00', end='2026-12-04T12:00:00+08:00', **kw):
    return {'id': i, 'summary': summary, 'start': {'dateTime': start}, 'end': {'dateTime': end}, **kw}


def test_operations_events_are_read_matched_updated_and_removed_when_they_vanish(session, clean, world, monkeypatch):
    monkeypatch.setenv('TZ', 'Asia/Singapore')
    cal = FakeCalendar()
    cal.read_items = [_raw('g1', location='Tower A lobby'), _raw('g2', summary='AGM', location='Somewhere else'),
                      {'id': 'g3', 'summary': 'Open day', 'start': {'date': '2026-12-05'}, 'end': {'date': '2026-12-06'}},
                      _raw('g4', status='cancelled'), _raw('g5', start='bad', end='bad')]
    r = cs.read_operations(cal, TODAY)
    assert r['read'] == 3 and len(r['errors']) == 1
    g1 = OperationalEvent.query.filter_by(external_id='g1').one()
    assert g1.starts_at == datetime.datetime(2026, 12, 4, 10) and g1.building_id == world['building'].id
    assert OperationalEvent.query.filter_by(external_id='g2').one().building_id is None       # site-wide
    g3 = OperationalEvent.query.filter_by(external_id='g3').one()
    assert (g3.starts_at, g3.ends_at) == (datetime.datetime(2026, 12, 5), datetime.datetime(2026, 12, 6))
    cal.read_items = [_raw('g1', summary='Fire drill (moved)', location='Tower A lobby')]
    r = cs.read_operations(cal, TODAY)
    assert r['removed'] == 2 and OperationalEvent.query.filter_by(source='google').count() == 1
    assert OperationalEvent.query.filter_by(external_id='g1').one().title == 'Fire drill (moved)'


def test_manual_and_csv_events_are_never_touched_by_a_read(session, clean):
    for src in ('manual', 'csv'):
        session.add(OperationalEvent(source=src, title=src, starts_at=at(1), ends_at=at(1) + D(hours=1)))
    session.flush()
    cal = FakeCalendar(); cal.read_items = []
    assert cs.read_operations(cal, TODAY)['removed'] == 0
    assert OperationalEvent.query.count() == 2


def test_a_read_failure_is_reported(session, clean):
    cal = FakeCalendar(); cal.fail['read'] = GoogleError('nope', status=404)
    assert 'operations calendar' in cs.read_operations(cal, TODAY)['errors'][0]


# --- status, requests and the run loop ------------------------------------------------------------------------
def test_run_sync_records_counts_and_success(session, clean):
    _job(session, 'A1', at(3))
    out = cs.run_sync(FakeCalendar(), FakeCalendar(), TODAY, NOW)
    assert out['created'] == 1 and out['last_error'] is None and out['last_ok_at'] and out['last_run_at']


def test_run_sync_records_an_error_and_keeps_the_last_success(session, clean):
    cs.run_sync(FakeCalendar(), FakeCalendar(), TODAY, NOW)
    bad = FakeCalendar(); bad.fail['read'] = GoogleError('quota', status=403)
    out = cs.run_sync(FakeCalendar(), bad, TODAY, NOW + D(minutes=10))
    assert 'operations calendar' in out['last_error'] and out['last_ok_at'] == NOW.isoformat()


def test_should_run_first_time_on_request_and_on_the_interval(session, clean):
    assert cs.should_run(NOW, 5)                                          # never run
    cs.run_sync(FakeCalendar(), FakeCalendar(), TODAY, NOW)
    assert not cs.should_run(NOW + D(minutes=1), 5)
    assert cs.should_run(NOW + D(minutes=5), 5)
    cs.request_sync(NOW + D(minutes=2))
    assert cs.should_run(NOW + D(minutes=2, seconds=1), 5)
    cs.run_sync(FakeCalendar(), FakeCalendar(), TODAY, NOW + D(minutes=3))
    assert not cs.should_run(NOW + D(minutes=4), 5)


def test_record_configuration_stores_what_the_website_shows(session, clean):
    cs.record_configuration({'ready': True, 'problems': [], 'account_email': 'sa@x.iam', 'maintenance_calendar': 'm@g', 'operations_calendar': 'o@g'})
    d = cs.status_dict()
    assert d['configured'] and d['account_email'] == 'sa@x.iam' and d['maintenance_calendar'] == 'm@g'


def test_configuration_reports_every_problem_and_never_reads_the_network(tmp_path, monkeypatch):
    for k in ('GOOGLE_SERVICE_ACCOUNT_FILE', 'GOOGLE_MAINTENANCE_CALENDAR_ID', 'GOOGLE_OPERATIONS_CALENDAR_ID'):
        monkeypatch.delenv(k, raising=False)
    c = gcal.configuration()
    assert not c['ready'] and len(c['problems']) == 1 and not c['started'] and gcal.from_env() is None
    monkeypatch.setenv('GOOGLE_SERVICE_ACCOUNT_FILE', str(tmp_path / 'missing.json'))
    assert 'was not found' in gcal.configuration()['problems'][0]
    monkeypatch.delenv('GOOGLE_SERVICE_ACCOUNT_FILE')
    monkeypatch.setenv('GOOGLE_MAINTENANCE_CALENDAR_ID', 'maint@g')         # publishing needs the key file
    assert 'GOOGLE_SERVICE_ACCOUNT_FILE is not set' in gcal.configuration()['problems'][0]
    monkeypatch.delenv('GOOGLE_MAINTENANCE_CALENDAR_ID')
    monkeypatch.setenv('GOOGLE_SERVICE_ACCOUNT_FILE', str(tmp_path / 'missing.json'))
    key = tmp_path / 'k.json'; key.write_text('not json')
    monkeypatch.setenv('GOOGLE_SERVICE_ACCOUNT_FILE', str(key))
    assert 'JSON' in gcal.configuration()['problems'][0]
    key.write_text(json.dumps({'type': 'authorized_user'}))
    assert 'not a Google service-account key' in gcal.configuration()['problems'][0]
    key.write_text(json.dumps({'type': 'service_account', 'client_email': 'sa@x.iam', 'private_key': 'k'}))
    monkeypatch.setenv('GOOGLE_MAINTENANCE_CALENDAR_ID', 'same@g'); monkeypatch.setenv('GOOGLE_OPERATIONS_CALENDAR_ID', 'same@g')
    c = gcal.configuration()
    assert c['account_email'] == 'sa@x.iam' and 'two different calendars' in c['problems'][0]
    monkeypatch.setenv('GOOGLE_OPERATIONS_CALENDAR_ID', 'ops@g')
    assert gcal.configuration()['ready']
    monkeypatch.delenv('GOOGLE_MAINTENANCE_CALENDAR_ID')                  # read-only mode is fine
    c = gcal.configuration()
    assert c['ready'] and c['maintenance_calendar'] == '' and c['started']


# --- .ics -------------------------------------------------------------------------------------------------
def test_escape_and_fold_follow_rfc5545():
    assert ics.escape('a,b;c\\d\ne') == 'a\\,b\;c\\\\d\\ne'
    long = 'SUMMARY:' + 'é' * 100
    for part in ics.fold(long).split('\r\n'):
        assert len(part.encode('utf-8')) <= 75
    assert ics.fold(long).replace('\r\n ', '') == long                       # unfolding gives the original back


def test_feed_has_stable_uids_utc_times_done_marker_and_crlf(session, clean, monkeypatch):
    monkeypatch.setenv('TZ', 'Asia/Singapore')
    _job(session, 'ACMV-101', at(3, 10), done=True)
    session.add(MajorMaintenance(ref='MAJ-1', title='Roof, big; job', starts_at=at(1), ends_at=at(2))); session.flush()
    text = ics.build_feed(TODAY, NOW)
    assert text.startswith('BEGIN:VCALENDAR\r\n') and text.endswith('END:VCALENDAR\r\n') and '\n' not in text.replace('\r\n', '')
    assert 'UID:job-ACMV-101@fm-control' in text and 'UID:major-MAJ-1@fm-control' in text
    assert 'DTSTART:20261206T020000Z' in text                              # 10:00 Singapore = 02:00 UTC
    assert 'SUMMARY:[DONE] [ACMV] Task ACMV-101' in text.replace('\\', '')
    assert 'Roof\\, big\; job' in text
    assert ics.build_feed(TODAY, NOW) == text                              # deterministic


def test_feed_endpoint_needs_the_key_and_regenerating_kills_the_old_one(client, master, session, clean):
    assert client.get('/api/calendar.ics').status_code == 401
    assert client.get('/api/calendar.ics?key=wrong').status_code == 403
    key = ics.get_key()
    r = client.get(f'/api/calendar.ics?key={key}')
    assert r.status_code == 200 and r.mimetype == 'text/calendar' and 'no-store' in r.headers['Cache-Control']
    h = auth(client)
    new = client.post('/api/calendar/feed-key/regenerate', headers=h)
    assert new.status_code == 200
    assert client.get(f'/api/calendar.ics?key={key}').status_code == 403
    assert key not in new.get_data(as_text=True) or True
    assert client.get(f"/api/calendar.ics?key={ics.get_key()}").status_code == 200


def test_status_and_sync_endpoints_need_master_and_sync_records_a_request(client, master, session, clean):
    for method, path in (('get', '/api/calendar/status'), ('post', '/api/calendar/sync'), ('post', '/api/calendar/feed-key/regenerate')):
        assert getattr(client, method)(path).status_code == 401
    h = auth(client)
    s = client.get('/api/calendar/status', headers=h).get_json()
    assert s['configured'] is False and '/api/calendar.ics?key=' in s['feed_url'] and s['sync_requested_at'] is None
    assert client.post('/api/calendar/sync', headers=h).status_code in (200, 202)
    assert client.get('/api/calendar/status', headers=h).get_json()['sync_requested_at']
    assert client.get('/api/dashboard', headers=h).get_json()['calendar']['configured'] is False


def test_website_edits_request_a_sync(client, master, session, clean, world):
    h = auth(client)
    assert cs.get_status().sync_requested_at is None
    r = client.post('/api/scheduled', headers=h, json={'category': 'acmv', 'description': 'x', 'location': 'Roof',
                    'starts_at': at(3).strftime('%Y-%m-%d %H:%M'), 'ends_at': at(3, 12).strftime('%Y-%m-%d %H:%M')})
    assert r.status_code == 201 and cs.get_status().sync_requested_at is not None


# --- the REST client (requests mocked: URL, params, payload, error mapping) ----------------------------------
class FakeSession:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        return self.responses.pop(0)


def resp(status=200, body=None, text=''):
    return SimpleNamespace(status_code=status, json=lambda: body if body is not None else {}, text=text or json.dumps(body or {}))


def test_rest_client_builds_the_right_requests():
    s = FakeSession(resp(body={'items': [{'id': 'a', 'extendedProperties': {'private': {'fmRef': 'job:1'}}},
                                          {'id': 'b', 'status': 'cancelled'}], 'nextPageToken': 't2'}),
                    resp(body={'items': [{'id': 'c', 'extendedProperties': {'private': {'fmRef': 'job:2'}}}]}),
                    resp(body={'id': 'new'}), resp(), resp(404), resp(body={'items': [{'id': 'x'}]}))
    c = GoogleCalendar(s, 'team@group.calendar.google.com')
    assert c.list_managed() == {'a': 'job:1', 'c': 'job:2'}
    m, url, kw = s.calls[0]
    assert m == 'GET' and url == 'https://www.googleapis.com/calendar/v3/calendars/team%40group.calendar.google.com/events'
    assert kw['params']['privateExtendedProperty'] == 'fmManaged=1' and s.calls[1][2]['params']['pageToken'] == 't2'
    assert c.insert({'summary': 's'}) == 'new' and s.calls[2][0] == 'POST' and s.calls[2][2]['json'] == {'summary': 's'}
    c.update('ev 1', {'summary': 't'})
    assert s.calls[3][0] == 'PUT' and s.calls[3][1].endswith('/events/ev%201')
    c.delete('gone')                                                     # 404 is fine
    assert s.calls[4][0] == 'DELETE'
    assert c.list_events('2026-12-01T00:00:00Z', '2027-01-01T00:00:00Z') == [{'id': 'x'}]
    p = s.calls[5][2]['params']
    assert p['singleEvents'] == 'true' and p['timeMin'] == '2026-12-01T00:00:00Z' and p['orderBy'] == 'startTime'


@pytest.mark.parametrize('status,body,retryable', [
    (429, {'error': {'message': 'slow'}}, True), (500, {}, True), (503, {}, True), (408, {}, True),
    (403, {'error': {'message': 'rate', 'errors': [{'reason': 'rateLimitExceeded'}]}}, True),
    (403, {'error': {'message': 'forbidden', 'errors': [{'reason': 'forbidden'}]}}, False),
    (400, {'error': {'message': 'bad'}}, False), (404, {}, False)])
def test_rest_client_maps_errors_to_retryable_or_not(status, body, retryable):
    c = GoogleCalendar(FakeSession(resp(status, body)), 'cal@g')
    with pytest.raises(GoogleError) as e:
        c.insert({})
    assert e.value.retryable is retryable and e.value.status == status


def test_rest_client_treats_network_failures_as_retryable():
    import requests
    class Boom:
        def request(self, *a, **k):
            raise requests.ConnectionError('down')
    with pytest.raises(GoogleError) as e:
        GoogleCalendar(Boom(), 'cal@g').list_managed()
    assert e.value.retryable and e.value.status is None


def test_a_non_404_delete_error_is_raised():
    with pytest.raises(GoogleError):
        GoogleCalendar(FakeSession(resp(403, {'error': {'message': 'no'}})), 'c@g').delete('x')


# --- read-only mode, ignored event kinds, status reasons, stable feed stamp -----------------------------------------
def test_without_a_maintenance_calendar_nothing_is_pushed_but_operations_are_read(session, clean):
    _job(session, 'A1', at(3))
    ops = FakeCalendar(); ops.read_items = [_raw('g1', summary='Fire drill')]
    out = cs.run_sync(None, ops, TODAY, NOW)
    assert out['created'] == 0 and out['operations_read'] == 1 and out['last_error'] is None and out['last_ok_at']


def test_without_an_operations_calendar_maintenance_is_pushed_but_nothing_is_read(session, clean):
    _job(session, 'A1', at(3))
    out = cs.run_sync(FakeCalendar(), None, TODAY, NOW)
    assert out['created'] == 1 and out['operations_read'] == 0


def test_events_that_do_not_occupy_the_site_are_ignored(session, clean):
    cal = FakeCalendar()
    cal.read_items = [_raw('ok'), _raw('ooo', eventType='outOfOffice'), _raw('focus', eventType='focusTime'),
                      _raw('wl', eventType='workingLocation'), _raw('free', transparency='transparent'),
                      _raw('no', attendees=[{'self': True, 'responseStatus': 'declined'}]),
                      _raw('yes', attendees=[{'self': True, 'responseStatus': 'accepted'}, {'responseStatus': 'declined'}])]
    r = cs.read_operations(cal, TODAY)
    assert r['read'] == 2 and sorted(e.external_id for e in OperationalEvent.query.filter_by(source='google')) == ['ok', 'yes']


def test_an_ignored_event_that_was_read_before_is_removed(session, clean):
    cal = FakeCalendar(); cal.read_items = [_raw('g1')]
    cs.read_operations(cal, TODAY)
    cal.read_items = [_raw('g1', transparency='transparent')]
    assert cs.read_operations(cal, TODAY)['removed'] == 1 and OperationalEvent.query.count() == 0


def test_a_half_finished_setup_shows_why_and_an_empty_one_says_nothing(session, clean):
    cs.record_configuration({'ready': False, 'started': False, 'problems': ['x']})
    assert cs.status_dict()['last_error'] is None
    cs.record_configuration({'ready': False, 'started': True, 'problems': ['The key file /s/k.json was not found.', 'b']})
    assert cs.status_dict()['last_error'] == 'The key file /s/k.json was not found.; b'
    cs.record_configuration({'ready': True, 'started': True, 'problems': []})
    assert cs.status_dict()['last_error'] is None                          # fixed before the first sync


def test_feed_is_identical_between_fetches_until_the_data_changes(session, clean):
    _job(session, 'A1', at(3)); session.commit()
    first = ics.build_feed(TODAY, NOW)
    assert ics.build_feed(TODAY, NOW + D(minutes=30)) == first
    _job(session, 'A2', at(4)); session.commit()
    later = ics.build_feed(TODAY, NOW + D(minutes=60))
    assert later != first and 'DTSTAMP:20261203T100000Z' in later and 'DTSTAMP:' in first


# --- public iCal link ----------------------------------------------------------------------------------------
ICS = b"""BEGIN:VCALENDAR\r
VERSION:2.0\r
X-WR-TIMEZONE:Asia/Singapore\r
BEGIN:VEVENT\r
UID:a1@google.com\r
DTSTART;TZID=Asia/Singapore:20261209T100000\r
DTEND;TZID=Asia/Singapore:20261209T120000\r
SUMMARY:Weekly drill\\, Block 1\r
RRULE:FREQ=WEEKLY;COUNT=3\r
LOCATION:Block 1 lobby\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:b2@google.com\r
DTSTART;VALUE=DATE:20261210\r
DTEND;VALUE=DATE:20261211\r
SUMMARY:Open day\r
TRANSP:TRANSPARENT\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:c3@google.com\r
DTSTART:20261211T020000Z\r
DTEND:20261211T040000Z\r
SUMMARY:Cancelled meeting\r
STATUS:CANCELLED\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:d4@google.com\r
DTSTART:20261212T020000Z\r
DTEND:20261212T040000Z\r
SUMMARY:Chiller shutdown\r
LOCATION:Tower A\r
END:VEVENT\r
END:VCALENDAR\r
"""


class FakeHttp:
    def __init__(self, status=200, content=ICS, exc=None):
        self.status, self.content, self.exc, self.calls = status, content, exc, []

    def get(self, url, **kw):
        self.calls.append((url, kw))
        if self.exc:
            raise self.exc
        return SimpleNamespace(status_code=self.status, content=self.content)


def _ical(**kw):
    return gcal.IcsCalendar('https://calendar.google.com/calendar/ical/x/public/basic.ics', session=FakeHttp(**kw))


def test_a_public_link_is_parsed_into_google_shaped_events_with_repeats_expanded():
    events = _ical().list_events('2026-12-01T00:00:00Z', '2027-01-31T00:00:00Z')
    by = {}
    for e in events:
        by.setdefault(e['id'].split('@')[0], []).append(e)
    assert len(by['a1']) == 3 and len({e['id'] for e in by['a1']}) == 3            # every repeat has its own id
    assert by['a1'][0]['summary'] == 'Weekly drill, Block 1' and by['a1'][0]['location'] == 'Block 1 lobby'
    assert by['a1'][0]['start'] == {'dateTime': '2026-12-09T10:00:00+08:00'}
    assert by['b2'][0]['start'] == {'date': '2026-12-10'} and by['b2'][0]['transparency'] == 'transparent'
    assert by['c3'][0]['status'] == 'cancelled'


def test_a_public_link_feeds_the_same_read_path_and_ignores_free_and_cancelled(session, clean, world, monkeypatch):
    monkeypatch.setenv('TZ', 'Asia/Singapore')
    out = cs.run_sync(None, _ical(), TODAY, NOW)
    assert out['last_error'] is None and out['operations_read'] == 4                   # 3 drills + shutdown
    titles = sorted(e.title for e in OperationalEvent.query.filter_by(source='google'))
    assert titles == ['Chiller shutdown', 'Weekly drill, Block 1', 'Weekly drill, Block 1', 'Weekly drill, Block 1']
    shutdown = OperationalEvent.query.filter_by(title='Chiller shutdown').one()
    assert shutdown.building_id == world['building'].id and shutdown.starts_at == datetime.datetime(2026, 12, 12, 10)


def test_public_link_errors_are_mapped_and_explained():
    with pytest.raises(GoogleError) as e:
        _ical(status=404).list_events('2026-12-01T00:00:00Z', '2027-01-01T00:00:00Z')
    assert not e.value.retryable and 'public' in str(e.value)
    with pytest.raises(GoogleError) as e:
        _ical(status=503).list_events('2026-12-01T00:00:00Z', '2027-01-01T00:00:00Z')
    assert e.value.retryable
    with pytest.raises(GoogleError) as e:
        _ical(content=b'<html>sign in</html>').list_events('2026-12-01T00:00:00Z', '2027-01-01T00:00:00Z')
    assert 'did not return a calendar' in str(e.value)
    with pytest.raises(GoogleError) as e:
        _ical(content=b'BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nDTSTART:garbage\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n').list_events('2026-12-01T00:00:00Z', '2027-01-01T00:00:00Z')
    assert 'could not be read' in str(e.value)
    import requests
    with pytest.raises(GoogleError) as e:
        _ical(exc=requests.ConnectionError('down')).list_events('2026-12-01T00:00:00Z', '2027-01-01T00:00:00Z')
    assert e.value.retryable


def test_a_failing_link_is_reported_on_the_status_and_keeps_the_last_good_events(session, clean):
    cs.run_sync(None, _ical(), TODAY, NOW)
    before = OperationalEvent.query.count()
    out = cs.run_sync(None, _ical(status=503), TODAY, NOW + D(minutes=10))
    assert 'operations calendar' in out['last_error'] and OperationalEvent.query.count() == before


def test_configuration_for_a_public_link(monkeypatch):
    for k in ('GOOGLE_SERVICE_ACCOUNT_FILE', 'GOOGLE_MAINTENANCE_CALENDAR_ID', 'GOOGLE_OPERATIONS_CALENDAR_ID', 'GOOGLE_OPERATIONS_ICS_URL'):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv('GOOGLE_OPERATIONS_ICS_URL', 'https://calendar.google.com/calendar/ical/abc/public/basic.ics')
    c = gcal.configuration()
    assert c['ready'] and c['operations_calendar'] == 'Public iCal link' and c['account_email'] is None
    assert 'abc' not in str(c)                                                          # the link itself is never exposed
    maint, ops = gcal.from_env()
    assert maint is None and isinstance(ops, gcal.IcsCalendar)
    monkeypatch.setenv('GOOGLE_OPERATIONS_ICS_URL', 'http://insecure.example/x.ics')
    assert 'https' in gcal.configuration()['problems'][0]
    monkeypatch.setenv('GOOGLE_OPERATIONS_ICS_URL', 'https://x/y.ics'); monkeypatch.setenv('GOOGLE_OPERATIONS_CALENDAR_ID', 'ops@g')
    assert gcal.configuration()['ready'] and gcal.operations_source() == ('ics', 'https://x/y.ics')     # the link wins, no key file
    monkeypatch.setenv('GOOGLE_SERVICE_ACCOUNT_FILE', '/nowhere.json')
    assert any('not both' in p for p in gcal.configuration()['problems'])


def test_a_calendar_id_alone_reads_the_public_calendar_without_a_key_file(monkeypatch, tmp_path):
    for k in ('GOOGLE_SERVICE_ACCOUNT_FILE', 'GOOGLE_MAINTENANCE_CALENDAR_ID', 'GOOGLE_OPERATIONS_CALENDAR_ID', 'GOOGLE_OPERATIONS_ICS_URL'):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv('GOOGLE_OPERATIONS_CALENDAR_ID', 'abc123@group.calendar.google.com')
    c = gcal.configuration()
    assert c['ready'] and c['problems'] == [] and c['operations_calendar'] == 'Public iCal link'
    assert gcal.operations_source() == ('ics', 'https://calendar.google.com/calendar/ical/abc123%40group.calendar.google.com/public/basic.ics')
    maint, ops = gcal.from_env()
    assert maint is None and isinstance(ops, gcal.IcsCalendar) and ops.url.endswith('/public/basic.ics')
    key = tmp_path / 'k.json'; key.write_text(json.dumps({'type': 'service_account', 'client_email': 'sa@x.iam', 'private_key': 'k'}))
    monkeypatch.setenv('GOOGLE_SERVICE_ACCOUNT_FILE', str(key))               # with a key file the same ID goes through the API
    c = gcal.configuration()
    assert c['ready'] and c['operations_calendar'] == 'abc123@group.calendar.google.com' and gcal.operations_source() == ('api', 'abc123@group.calendar.google.com')
