"""Website API for the operations calendar, buildings, clash checks, recommendations and review."""
import datetime
import io

import pytest

from core import equipment
from core.models import Defect, DefectComment, MaintenanceJob, OperationalEvent, ScheduleProposal
from tests.test_api import auth, client, master                       # noqa: F401  (fixtures)

D = datetime.datetime


@pytest.fixture
def clean(session, world):
    DefectComment.query.delete(); MaintenanceJob.query.delete(); Defect.query.delete(); session.flush()
    equipment.load_catalog()


def _soon(days=3, hour=10):
    day = datetime.date.today() + datetime.timedelta(days=days)
    while day.weekday() > 4:
        day += datetime.timedelta(days=1)
    return D.combine(day, datetime.time(hour))


def _building(client, h, name='Block 1'):
    return client.post('/api/buildings', headers=h, json={'name': name}).get_json()


def _job(client, h, building='Block 1', start=None):
    start = start or _soon()
    r = client.post('/api/scheduled', headers=h, json={
        'category': 'acmv', 'description': 'Check belts', 'location': 'Roof', 'building': building,
        'starts_at': start.strftime('%Y-%m-%d %H:%M'), 'ends_at': (start + datetime.timedelta(hours=2)).strftime('%Y-%m-%d %H:%M')})
    assert r.status_code == 201
    return r.get_json()


def _event(client, h, start, hours=4, location='Block 1 lobby', title='Fire drill'):
    r = client.post('/api/operations', headers=h, json={
        'title': title, 'starts_at': start.strftime('%Y-%m-%d %H:%M'),
        'ends_at': (start + datetime.timedelta(hours=hours)).strftime('%Y-%m-%d %H:%M'), 'location': location})
    assert r.status_code == 201
    return r.get_json()


def test_everything_needs_a_master_token(client, master):
    for method, path in (('get', '/api/operations'), ('post', '/api/operations'), ('patch', '/api/operations/1'),
                         ('delete', '/api/operations/1'), ('post', '/api/operations/import'), ('get', '/api/buildings'),
                         ('post', '/api/buildings'), ('patch', '/api/buildings/1'), ('post', '/api/buildings/1/aliases'),
                         ('delete', '/api/aliases/1'), ('get', '/api/scheduled/1/clashes'), ('post', '/api/scheduled/1/recommend'),
                         ('get', '/api/proposals'), ('post', '/api/proposals/bulk'), ('post', '/api/proposals/1/accept'),
                         ('post', '/api/proposals/1/reject')):
        assert getattr(client, method)(path, json={}).status_code == 401, path


def test_operations_events_crud_and_building_matching(client, master, clean):
    h = auth(client)
    b = _building(client, h)
    assert client.post('/api/buildings/%d/aliases' % b['id'], headers=h, json={'alias': 'Tower One'}).status_code == 201
    e = _event(client, h, _soon(), location='Level 3, Tower One')
    assert e['building'] == 'Block 1' and e['site_wide'] is False and e['source'] == 'manual'
    wide = _event(client, h, _soon(5), title='Site closure', location='')
    assert wide['site_wide'] is True and wide['building'] is None
    assert client.get('/api/operations?site_wide=1', headers=h).get_json()['total'] == 1
    assert [x['title'] for x in client.get('/api/operations?building=Block 1', headers=h).get_json()['items']] == ['Fire drill']
    assert client.get('/api/operations?building=Nowhere', headers=h).get_json()['total'] == 0
    out = client.patch(f"/api/operations/{e['id']}", headers=h, json={'location': 'Main gate'}).get_json()
    assert out['site_wide'] is True                                              # no longer matches a building
    assert client.patch(f"/api/operations/{e['id']}", headers=h, json={'ends_at': '2000-01-01 00:00'}).status_code == 400
    assert client.post('/api/operations', headers=h, json={'title': '', 'starts_at': '2026-12-12'}).status_code == 400
    assert client.delete(f"/api/operations/{e['id']}", headers=h).status_code == 200
    assert client.delete(f"/api/operations/{e['id']}", headers=h).status_code == 404


def test_buildings_and_aliases_api(client, master, clean):
    h = auth(client)
    b = _building(client, h, 'Block 7')
    assert client.post('/api/buildings', headers=h, json={'name': 'block 7'}).status_code == 400
    assert client.patch(f"/api/buildings/{b['id']}", headers=h, json={'name': 'Block Seven'}).get_json()['name'] == 'Block Seven'
    a = client.post(f"/api/buildings/{b['id']}/aliases", headers=h, json={'alias': 'Tower 7'}).get_json()
    assert client.post(f"/api/buildings/{b['id']}/aliases", headers=h, json={'alias': 'tower 7'}).status_code == 400
    row = [x for x in client.get('/api/buildings', headers=h).get_json()['items'] if x['id'] == b['id']][0]
    assert row['aliases'] == [{'id': a['id'], 'alias': 'Tower 7'}] and row['event_count'] == 0
    assert client.delete(f"/api/aliases/{a['id']}", headers=h).status_code == 200
    assert client.post('/api/buildings/999999/aliases', headers=h, json={'alias': 'x'}).status_code == 404


def test_operations_import_dry_run_then_real(client, master, clean):
    h = auth(client)
    csv = 'title,starts_at,ends_at,location\nTenant fair,2026-12-12 10:00,2026-12-12 14:00,Block 2\n,2026-12-13,,\n'
    dry = client.post('/api/operations/import', headers=h, data={'dry_run': '1', 'file': (io.BytesIO(csv.encode()), 'a.csv')},
                      content_type='multipart/form-data').get_json()
    assert dry['created'] == 1 and dry['skipped'][0]['line'] == 3 and client.get('/api/operations', headers=h).get_json()['total'] == 0
    real = client.post('/api/operations/import', headers=h, data={'file': (io.BytesIO(csv.encode()), 'a.csv')},
                       content_type='multipart/form-data').get_json()
    assert real['created'] == 1 and client.get('/api/operations', headers=h).get_json()['total'] == 1
    assert client.post('/api/operations/import', headers=h, data={}, content_type='multipart/form-data').status_code == 400


def test_clash_check_recommend_review_accept_end_to_end(client, master, clean):
    h = auth(client)
    _building(client, h)
    start = _soon()
    job = _job(client, h, start=start)
    assert client.get('/api/scheduled', headers=h).get_json()['items'][0]['clash_count'] == 0
    _event(client, h, start - datetime.timedelta(hours=1), hours=5)                                  # overlaps the item
    row = client.get('/api/scheduled', headers=h).get_json()['items'][0]
    assert row['clash_count'] == 1
    c = client.get(f"/api/scheduled/{job['id']}/clashes", headers=h).get_json()
    assert c['clashes'][0]['title'] == 'Fire drill' and c['building_missing'] is False and c['work_hours']['placeholder'] is True

    r = client.post(f"/api/scheduled/{job['id']}/recommend", headers=h)
    assert r.status_code == 201
    p = r.get_json()
    assert p['state'] == 'pending' and len(p['alternatives']) == 3 and p['job']['job_ref'] == job['job_ref']
    assert client.get('/api/dashboard', headers=h).get_json()['proposals']['pending'] == 1
    assert [x['id'] for x in client.get('/api/proposals?state=pending', headers=h).get_json()['items']] == [p['id']]
    assert client.get('/api/proposals?state=weird', headers=h).status_code == 400

    assert client.post(f"/api/proposals/{p['id']}/accept", headers=h, json={}).status_code == 400          # nothing chosen
    assert client.post(f"/api/proposals/{p['id']}/accept", headers=h, json={'choice': 7}).status_code == 400
    done = client.post(f"/api/proposals/{p['id']}/accept", headers=h, json={'choice': 0})
    assert done.status_code == 200 and done.get_json()['state'] == 'accepted'
    moved = client.get(f"/api/scheduled/{job['id']}", headers=h).get_json()
    assert moved['starts_at'][:16] == p['alternatives'][0]['start'][:16]
    assert client.get('/api/scheduled', headers=h).get_json()['items'][0]['clash_count'] == 0
    assert client.get('/api/dashboard', headers=h).get_json()['proposals']['pending'] == 0
    assert client.post(f"/api/proposals/{p['id']}/accept", headers=h, json={'choice': 0}).status_code == 400   # already decided


def test_reject_bulk_and_404s(client, master, clean):
    h = auth(client)
    _building(client, h)
    start = _soon()
    job = _job(client, h, start=start)
    _event(client, h, start - datetime.timedelta(hours=1), hours=5)
    bulk = client.post('/api/proposals/bulk', headers=h, json={'days': 30})
    assert bulk.status_code == 200 and bulk.get_json()['created'] == 1
    assert client.post('/api/proposals/bulk', headers=h, json={'days': 30}).get_json()['already_pending'] == 1
    for bad in ({'days': 0}, {'days': 1000}, {'days': 'x'}):
        assert client.post('/api/proposals/bulk', headers=h, json=bad).status_code == 400
    pid = client.get('/api/proposals', headers=h).get_json()['items'][0]['id']
    assert client.post(f'/api/proposals/{pid}/reject', headers=h).get_json()['state'] == 'rejected'
    assert client.post(f'/api/proposals/{pid}/reject', headers=h).status_code == 400
    assert client.get(f"/api/scheduled/{job['id']}", headers=h).get_json()['starts_at'][:16] == start.strftime('%Y-%m-%dT%H:%M')
    for path in ('/api/scheduled/999999/clashes',):
        assert client.get(path, headers=h).status_code == 404
    assert client.post('/api/scheduled/999999/recommend', headers=h).status_code == 404
    assert client.post('/api/proposals/999999/accept', headers=h, json={'choice': 0}).status_code == 404
    assert client.post('/api/proposals/999999/reject', headers=h).status_code == 404


def test_recommending_for_a_done_item_is_refused(client, master, clean):
    h = auth(client)
    _building(client, h)
    job = _job(client, h)
    client.patch(f"/api/scheduled/{job['id']}", headers=h, json={'done': True})
    r = client.post(f"/api/scheduled/{job['id']}/recommend", headers=h)
    assert r.status_code == 400 and 'already done' in r.get_json()['error']
