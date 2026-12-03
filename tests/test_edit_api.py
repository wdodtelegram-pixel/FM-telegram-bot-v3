"""Master control edits, adds, deletes and assigns from the website; the bot reflects it."""
import datetime
import types

import pytest

from botapp import admin
from botapp import notifications as n
from core import access
from core.models import BotNotificationLog, Defect, MaintenanceJob
from tests.harness import Chat, make_app
from tests.test_api import auth, client, master, seed_store          # noqa: F401  (fixtures)


@pytest.fixture()
def eve(session):
    """A Telegram-only end user: approved, no web account."""
    admin.add_member(9101, 'Eve', tier='end_user')
    # a plain value: every API request closes the session, so a model instance would detach
    return types.SimpleNamespace(id=access.by_chat(9101).id)


def _new_job(client, h, **over):
    body = {'category': 'acmv', 'description': 'Check belts', 'location': 'Roof',
            'starts_at': '2026-12-10 09:00', 'ends_at': '2026-12-10 11:00', **over}
    return client.post('/api/scheduled', headers=h, json=body)


def test_create_edit_and_delete_a_scheduled_item(client, master, session):
    h = auth(client)
    r = _new_job(client, h)
    assert r.status_code == 201
    job = r.get_json()
    assert job['job_ref'].startswith('ACMV-') and job['assignee'] is None and job['done'] is False

    r = client.patch(f"/api/scheduled/{job['id']}", headers=h,
                     json={'frequency': 'quarterly', 'location': 'Roof plant', 'schedule_note': 'Parts on site',
                           'building': 'Block 2'})
    out = r.get_json()
    assert r.status_code == 200 and out['frequency'] == 'Quarterly' and out['location'] == 'Roof plant'
    assert out['building'] == 'Block 2' and out['schedule_note'] == 'Parts on site'
    assert out['description'] == 'Check belts' and 'status' not in out    # untouched fields stay; no Status any more

    assert client.delete(f"/api/scheduled/{job['id']}", headers=h).status_code == 200
    assert client.get(f"/api/scheduled/{job['id']}", headers=h).status_code == 404


def test_bad_edits_are_refused_with_a_reason_and_save_nothing(client, master, session):
    h = auth(client)
    job = _new_job(client, h).get_json()
    for body, word in [({'frequency': 'Banana'}, 'Frequency'), ({'starts_at': 'soonish'}, 'start'),
                       ({'description': '  '}, 'description'), ({'category': 'nope'}, 'equipment type'),
                       ({'starts_at': '2026-12-10 12:00', 'ends_at': '2026-12-10 09:00'}, 'before'),
                       ({'zone': 7}, 'zone'), ({'category': 'electrical'}, 'equipment type')]:      # switched off
        r = client.patch(f"/api/scheduled/{job['id']}", headers=h, json=body)
        assert r.status_code == 400 and word.lower() in r.get_json()['error'].lower(), body
    assert client.get(f"/api/scheduled/{job['id']}", headers=h).get_json()['frequency'] is None
    assert client.patch('/api/scheduled/999999', headers=h, json={'done': True}).status_code == 404
    assert _new_job(client, h, job_ref=job['job_ref']).status_code == 400     # duplicate reference


def test_landscaping_needs_a_zone_and_done_is_a_tick(client, master, session):
    h = auth(client)
    assert _new_job(client, h, category='landscaping').status_code == 400           # no zone
    job = _new_job(client, h, category='landscaping', zone=3).get_json()
    assert job['zone'] == 3 and job['done'] is False
    assert client.patch(f"/api/scheduled/{job['id']}", headers=h, json={'zone': ''}).status_code == 400
    r = client.patch(f"/api/scheduled/{job['id']}", headers=h, json={'done': True}).get_json()
    assert r['done'] is True and r['done_at'] and r['overdue'] is False
    assert client.patch(f"/api/scheduled/{job['id']}", headers=h, json={'done': False}).get_json()['done'] is False
    shown = lambda q: [j['job_ref'] for j in client.get(f'/api/scheduled?{q}', headers=h).get_json()['items']]
    client.patch(f"/api/scheduled/{job['id']}", headers=h, json={'done': True})
    assert job['job_ref'] in shown('show=done') and job['job_ref'] not in shown('show=open')
    assert job['job_ref'] in shown('zone=3')


def test_ending_later_moves_the_due_date_with_it(client, master, session):
    h = auth(client)
    job = _new_job(client, h).get_json()
    assert job['due_date'].startswith('2026-12-10')
    r = client.patch(f"/api/scheduled/{job['id']}", headers=h, json={'ends_at': '2026-12-20 11:00'}).get_json()
    assert r['due_date'].startswith('2026-12-20')


def test_assign_a_scheduled_item_to_an_end_user_shows_on_the_website_and_in_telegram(client, master, eve, session):
    h = auth(client)
    members = client.get('/api/assignees', headers=h).get_json()['items']
    assert {'Eve', 'Boss'} <= {m['name'] for m in members}
    job = _new_job(client, h).get_json()
    r = client.patch(f"/api/scheduled/{job['id']}", headers=h, json={'assignee_id': eve.id})
    assert r.get_json()['assignee']['name'] == 'Eve'
    listed = client.get('/api/scheduled', headers=h).get_json()['items']
    assert [j['assignee']['name'] for j in listed if j['id'] == job['id']] == ['Eve']

    # Telegram: Eve's My jobs shows it, with her name on it
    app, bot = make_app()
    chat = Chat(app, bot, 9101, 'Eve')
    out = chat.say('/myjobs')[1]
    assert 'Check belts' in out and 'Assigned to: Eve' in out
    # ... and the bot's poller has an alert ready for her
    alerts = [p for p in n.collect_pending() if p['kind'] == 'job' and p['ref_id'] == job['id']]
    assert len(alerts) == 1 and alerts[0]['chat_id'] == 9101


def test_cannot_assign_to_someone_without_approved_access(client, master, session):
    h = auth(client)
    job = _new_job(client, h).get_json()
    admin.add_member(9102, 'Gone', tier='end_user')
    access.revoke(access.by_chat(9102).id, by_member_id=master.id)
    r = client.patch(f"/api/scheduled/{job['id']}", headers=h, json={'assignee_id': access.by_chat(9102).id})
    assert r.status_code == 400 and 'approved' in r.get_json()['error']
    assert client.patch(f"/api/scheduled/{job['id']}", headers=h, json={'assignee_id': 999999}).status_code == 400


def test_unassigning_clears_it(client, master, eve, session):
    h = auth(client)
    job = _new_job(client, h, assignee_id=eve.id).get_json()
    assert job['assignee']['name'] == 'Eve'
    assert client.patch(f"/api/scheduled/{job['id']}", headers=h, json={'assignee_id': None}).get_json()['assignee'] is None


def test_a_scheduled_item_with_reports_cannot_be_deleted(client, master, session):
    seed_store(session)
    h = auth(client)
    job = MaintenanceJob.query.filter_by(job_ref='API-1').one()
    session.add(Defect(title='Noise', description='loud', priority='low', kind='scheduled',
                       maintenance_job_id=job.id, bot_reporter_id=1, reporter_label='Sam'))
    session.flush()
    r = client.delete(f'/api/scheduled/{job.id}', headers=h)
    assert r.status_code == 400 and 'linked' in r.get_json()['error']


def test_edit_a_defect_assign_it_and_soft_delete(client, master, eve, session):
    seed_store(session)
    h = auth(client)
    d = Defect(title='Leak', description='Roof drips', priority='low', bot_reporter_id=1, reporter_label='Sam',
               occurred_at=datetime.datetime(2026, 12, 1, 8, 0))
    session.add(d); session.flush()
    child = Defect(title='Leak', description='Still dripping', priority='low', bot_reporter_id=2,
                   reporter_label='Pat', merged_into_id=d.id)
    session.add(child); session.flush()
    d_id, child_id = d.id, child.id

    r = client.patch(f'/api/defects/{d_id}', headers=h,
                     json={'status': 'Ongoing', 'priority': 'HIGH', 'location': 'Level 9 roof',
                           'category': 'lift', 'assignee_id': eve.id})
    out = r.get_json()
    assert r.status_code == 200 and out['status'] == 'Ongoing' and out['priority'] == 'high'
    assert out['type']['key'] == 'lift' and out['assignee']['name'] == 'Eve'
    assert any('Open to Ongoing' in c['text'] for c in out['comments'])        # history line

    assert client.patch(f'/api/defects/{d_id}', headers=h, json={'priority': 'urgent'}).status_code == 400
    assert client.patch(f'/api/defects/{d_id}', headers=h, json={'title': ''}).status_code == 400

    chat = Chat(*make_app(), 9101, 'Eve')
    assert 'Leak' in chat.say('/mydefects')[1]

 
    assert client.delete(f'/api/defects/{d_id}', headers=h).status_code == 200
    assert client.get(f'/api/defects/{d_id}', headers=h).status_code == 404
    listed = client.get('/api/defects', headers=h).get_json()['items']
    assert d_id not in [x['id'] for x in listed] and child_id in [x['id'] for x in listed]   # child stands alone
    assert Defect.query.get(d_id).deleted_at is not None                                      # still in the database


def test_reassigning_from_the_website_re_alerts_in_telegram(client, master, eve, session):
    h = auth(client)
    admin.add_member(9103, 'Bo', tier='end_user')
    bo = types.SimpleNamespace(id=access.by_chat(9103).id)
    job = _new_job(client, h, assignee_id=eve.id).get_json()
    n.record_result('job', job['id'], eve.id, True)
    assert not [p for p in n.collect_pending() if p['ref_id'] == job['id'] and p['kind'] == 'job']
    client.patch(f"/api/scheduled/{job['id']}", headers=h, json={'assignee_id': bo.id})
    got = [p for p in n.collect_pending() if p['ref_id'] == job['id'] and p['kind'] == 'job']
    assert [p['chat_id'] for p in got] == [9103]


def test_editing_needs_a_master_control_token(client, master):
    for method, path in (('post', '/api/scheduled'), ('patch', '/api/scheduled/1'),
                         ('delete', '/api/scheduled/1'), ('patch', '/api/defects/1'),
                         ('delete', '/api/defects/1'), ('get', '/api/assignees')):
        assert getattr(client, method)(path, json={}).status_code == 401, path
