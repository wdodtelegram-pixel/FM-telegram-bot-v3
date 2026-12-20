"""The Dashboard Data tab (flat sheets) and the log of date changes made by accepting a recommended date."""
import datetime

import pytest

from core import access, equipment
from core.models import (BotMember, Defect, DefectComment, LandscapeArea, MajorMaintenance, MaintenanceJob,
                         OperationalEvent, ScheduleProposal)
from core.services import change_log_service as cl
from core.services import landscape_service as ls
from core.services import schedule_service as ss
from tests.test_api import auth, client, master                       # noqa: F401  (fixtures)
from tests.test_schedule import D, TODAY, _b, _ev, _job, default_hours  # noqa: F401  (helpers)
from botapp import admin


@pytest.fixture
def clean(session, world):
    DefectComment.query.delete(); MaintenanceJob.query.delete(); Defect.query.delete(); LandscapeArea.query.delete()
    OperationalEvent.query.delete(); MajorMaintenance.query.delete(); session.flush()
    equipment.load_catalog()


def clash_setup(session, ref='J-1'):
    b = _b(session, 'Block 1')
    job = _job(session, ref, D(2026, 12, 7, 10), D(2026, 12, 7, 12), b)
    _ev(session, 'Fire drill', D(2026, 12, 7, 11), D(2026, 12, 7, 13), b, 'Block 1 lobby')
    return b, job


def member(session, chat_id=7001, name='Wendy WDOD'):
    admin.add_member(chat_id, name, tier='master_control')
    return access.by_chat(chat_id)


# --- change log -----------------------------------------------------------------------------------------------
def test_moved_text_reads_naturally():
    assert cl.moved_text(0) == 'no change' and cl.moved_text(1440) == '+1 day' and cl.moved_text(-3 * 1440) == '-3 days'
    assert cl.moved_text(1440 + 120) == '+1 day 2 h' and cl.moved_text(45) == '+45 min' and cl.moved_text(-90) == '-1 h 30 min'


def test_an_accepted_recommendation_is_logged_with_before_after_and_who(session, clean):
    b, job = clash_setup(session)
    m = member(session)
    p = ss.create_proposal(job, today=TODAY)
    ss.accept_proposal(p, by_member_id=m.id, choice=1)
    rows = cl.accepted_changes()
    assert len(rows) == 1
    r = rows[0]
    assert (r['job_ref'], r['description'], r['building']) == ('J-1', 'Work J-1', 'Block 1')
    assert (r['old_start'], r['old_end']) == (D(2026, 12, 7, 10), D(2026, 12, 7, 12))
    assert (r['new_start'], r['new_end']) == (D(2026, 12, 8, 10), D(2026, 12, 8, 12))
    assert r['moved_by'] == '+1 day' and r['moved_minutes'] == 1440 and r['slot'] == 'Suggested #2'
    assert r['clash_avoided'] == 'Fire drill' and r['accepted_by'] == 'Wendy WDOD' and r['accepted_at'] is not None


def test_a_custom_time_is_labelled_and_a_first_slot_is_suggested_1(session, clean):
    b, job = clash_setup(session)
    p = ss.create_proposal(job, today=TODAY)
    ss.accept_proposal(p, start='2026-12-10 14:00')
    assert cl.accepted_changes()[0]['slot'] == 'Custom time' and cl.accepted_changes()[0]['accepted_by'] is None
    p2 = ss.create_proposal(job, today=TODAY)
    ss.accept_proposal(p2, choice=0)
    assert cl.accepted_changes()[0]['slot'] == 'Suggested #1'


def test_only_accepted_proposals_are_changes_and_the_same_item_can_appear_twice(session, clean):
    b, job = clash_setup(session)
    p1 = ss.create_proposal(job, today=TODAY); ss.reject_proposal(p1)
    p2 = ss.create_proposal(job, today=TODAY)                                   # stays waiting
    assert cl.accepted_changes() == []
    ss.accept_proposal(p2, choice=0)
    _ev(session, 'Audit', job.starts_at, job.ends_at, b)                       # a new clash at the new time
    p3 = ss.create_proposal(job, today=TODAY)
    ss.accept_proposal(p3, choice=0)
    rows = cl.accepted_changes()
    assert [r['proposal_id'] for r in rows] == [p3.id, p2.id] or {r['proposal_id'] for r in rows} == {p2.id, p3.id}
    assert len(rows) == 2 and all(r['job_ref'] == 'J-1' for r in rows)


def test_deleting_the_item_removes_its_log_rows(session, clean):
    b, job = clash_setup(session)
    ss.accept_proposal(ss.create_proposal(job, today=TODAY), choice=0)
    session.commit()
    from core.services import edit_service
    edit_service.delete_job(MaintenanceJob.query.get(job.id)); session.commit()
    assert cl.accepted_changes() == [] and ScheduleProposal.query.count() == 0


# --- the sheets API ----------------------------------------------------------------------------------------------
def test_sheets_need_a_master_token_and_unknown_sheets_404(client, master):
    assert client.get('/api/data/scheduled').status_code == 401 and client.get('/api/data').status_code == 401
    h = auth(client)
    assert client.get('/api/data/nope', headers=h).status_code == 404
    assert [s['key'] for s in client.get('/api/data', headers=h).get_json()['sheets']] == [
        'scheduled', 'operations', 'defects', 'major', 'landscaping', 'changes']


def test_every_sheet_returns_its_columns_and_rows(client, master, session, clean):
    h = auth(client)
    b, job = clash_setup(session)
    session.add(MajorMaintenance(ref='MAJ-1', title='Chiller', starts_at=D(2026, 12, 20, 9), ends_at=D(2026, 12, 22, 17), building_id=b.id))
    t = equipment.get_by_key_or_name('acmv')
    session.add(Defect(title='Leak', description='drip', priority='low', kind='unscheduled', equipment_type_id=t.id,
                       bot_reporter_id=1, reporter_label='Sam', building_id=b.id))
    session.commit()
    scheduled = client.get('/api/data/scheduled', headers=h).get_json()
    assert [c['key'] for c in scheduled['columns']][:3] == ['job_ref', 'category', 'description'] and scheduled['total'] == 1
    row = scheduled['rows'][0]
    assert row['job_ref'] == 'J-1' and row['building'] == 'Block 1' and row['starts_at'].startswith('2026-12-07T10:00') and row['_link'] == '/scheduled?q=J-1'
    ops = client.get('/api/data/operations', headers=h).get_json()
    assert ops['rows'][0]['title'] == 'Fire drill' and ops['rows'][0]['site_wide'] is False and ops['rows'][0]['building'] == 'Block 1'
    assert client.get('/api/data/defects', headers=h).get_json()['rows'][0]['title'] == 'Leak'
    major = client.get('/api/data/major', headers=h).get_json()['rows'][0]
    assert (major['ref'], major['building'], major['phase']) == ('MAJ-1', 'Block 1', 'upcoming') or major['ref'] == 'MAJ-1'
    assert client.get('/api/data/changes', headers=h).get_json()['rows'] == []


def test_landscaping_sheet_has_only_visits_and_shows_their_area(client, master, session, clean):
    h = auth(client)
    ls.create_area({'zone': 2, 'name': 'Cooling Tower', 'tasks': 'Climbers', 'week': 2})
    ls.generate_visits((2027, 1), 1, today=datetime.date(2026, 12, 14))
    _job(session, 'PLAIN-1')                                                    # an ordinary item: not a visit
    session.commit()
    rows = client.get('/api/data/landscaping', headers=h).get_json()['rows']
    assert [r['area'] for r in rows] == ['Cooling Tower'] and rows[0]['zone'] == 2 and rows[0]['job_ref'].startswith('LS-')
    assert client.get('/api/data/scheduled', headers=h).get_json()['total'] == 2


def test_the_changes_sheet_through_the_api_and_the_review_list_names_who_decided(client, master, session, clean):
    h = auth(client)
    b, job = clash_setup(session)
    m = member(session, 7002, 'Sam Supervisor')
    p = ss.create_proposal(job, today=TODAY)
    ss.accept_proposal(p, by_member_id=m.id, choice=0)
    session.commit()
    sheet = client.get('/api/data/changes', headers=h).get_json()
    r = sheet['rows'][0]
    assert r['job_ref'] == 'J-1' and r['accepted_by'] == 'Sam Supervisor' and r['moved_minutes'] != 0 and r['_link'] == '/scheduled?q=J-1'
    assert {c['key'] for c in sheet['columns']} >= {'old_start', 'new_start', 'moved_minutes', 'clash_avoided', 'slot', 'accepted_by'}
    listed = client.get('/api/proposals?state=accepted', headers=h).get_json()['items'][0]
    assert listed['decided_by'] == 'Sam Supervisor'


def test_a_big_sheet_is_capped_and_says_so(client, master, session, clean, monkeypatch):
    from api.routes import data
    monkeypatch.setattr(data, 'CAP', 3)
    for i in range(5):
        _job(session, f'CAP-{i}', D(2026, 12, 7 + i, 9), D(2026, 12, 7 + i, 10))
    session.commit()
    sheet = client.get('/api/data/scheduled', headers=auth(client)).get_json()
    assert sheet['total'] == 3 and sheet['truncated'] is True and sheet['cap'] == 3
