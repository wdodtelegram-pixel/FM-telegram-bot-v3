"""Major maintenance: a separate module with no status, no budget and no tick; the dates decide the phase."""
import datetime
import io
import types

import pytest

from botapp import admin
from botapp import notifications as n
from core import access
from core.models import BotNotificationLog, MajorMaintenance
from core.services import assignment_service as asg
from core.services import major_service as ms
from core.services.edit_service import EditError
from tests.harness import Chat, callbacks, make_app
from tests.test_api import auth, client, master                       # noqa: F401  (fixtures)

D = datetime.datetime
TODAY = datetime.date(2026, 12, 3)
NOW = D(2026, 12, 3, 12, 0)


def _p(session, ref='MAJ-T1', title='Chiller replacement', starts=D(2026, 12, 10, 9), ends=D(2026, 12, 20, 17), **kw):
    p = MajorMaintenance(ref=ref, title=title, starts_at=starts, ends_at=ends, **kw)
    session.add(p); session.flush()
    return p


def _member(session, chat=9401, name='Eve'):
    admin.add_member(chat, name, tier='end_user')
    return types.SimpleNamespace(id=access.by_chat(chat).id)


# --- phases ---------------------------------------------------------------------
@pytest.mark.parametrize('starts, ends, phase', [
    (D(2026, 12, 4, 9), D(2026, 12, 9), 'upcoming'),
    (D(2026, 12, 4, 0), None, 'upcoming'),
    (D(2026, 12, 3, 9), D(2026, 12, 9), 'ongoing'),            # starts today
    (D(2026, 11, 1), D(2026, 12, 3, 8), 'ongoing'),            # ends today: still ongoing all day
    (D(2026, 11, 1), None, 'ongoing'),                         # no end: ongoing once started
    (D(2026, 11, 1), D(2026, 12, 2, 23, 59), 'finished'),
])
def test_phase_is_decided_by_the_dates(session, starts, ends, phase):
    p = _p(session, starts=starts, ends=ends)
    assert p.phase(TODAY) == phase
    ids = {x.id for x in ms.list_projects(phase=phase, today=TODAY)}
    assert p.id in ids                                                       # the SQL filter agrees
    for other in set(ms.PHASES) - {phase}:
        assert p.id not in {x.id for x in ms.list_projects(phase=other, today=TODAY)}


# --- service --------------------------------------------------------------------
def test_create_edit_delete_and_validation(session, world):
    p = ms.create_project({'title': 'Roof waterproofing', 'starts_at': '2026-12-10 09:00', 'contractor': 'ABC Pte',
                           'building': 'Block 2', 'scope': 'Strip and re-lay'})
    assert p.ref == 'MAJ-001' and p.building.name == 'Block 2' and p.ends_at is None
    assert ms.create_project({'title': 'Second', 'starts_at': '2026-12-11'}).ref == 'MAJ-002'
    ms.update_project(p, {'ends_at': '2026-12-30 17:00', 'contractor': ''})
    assert p.ends_at == D(2026, 12, 30, 17) and p.contractor is None
    for bad, word in [({'title': ' ', 'starts_at': '2026-12-10'}, 'name'), ({'title': 'x'}, 'start date'),
                      ({'title': 'x', 'starts_at': 'soon'}, 'read the start'),
                      ({'title': 'x', 'starts_at': '2026-12-10', 'ends_at': '2026-12-01'}, 'before'),
                      ({'ref': 'MAJ-001', 'title': 'x', 'starts_at': '2026-12-10'}, 'already exists')]:
        with pytest.raises(EditError, match=word):
            ms.create_project(bad)
    ms.delete_project(p)
    assert MajorMaintenance.query.filter_by(ref='MAJ-001').count() == 0


def test_there_is_no_budget_status_or_done_column():
    cols = {c.name for c in MajorMaintenance.__table__.columns}
    assert not cols & {'budget', 'status', 'done', 'cost'}


def test_search_and_assignee_filters(session, world):
    e = _member(session)
    a = _p(session, 'MAJ-A', 'Lift modernisation', contractor='Otis')
    _p(session, 'MAJ-B', 'Roof works', contractor='ABC')
    asg.assign('major', a, e.id)
    assert [p.ref for p in ms.list_projects(search='otis')] == ['MAJ-A']
    assert [p.ref for p in ms.list_projects(member_id=e.id)] == ['MAJ-A']


# --- import ---------------------------------------------------------------------
def test_import_creates_updates_skips_and_dry_runs(session, world):
    csv = ('ref,title,scope,contractor,building,starts_at,ends_at,notes\n'
           'MAJ-IMP1,Chiller replacement,Replace 2 chillers,Carrier,Block 1,2026-12-10 09:00,2026-12-20 17:00,\n'
           ',Roof works,,ABC,Block 2,2026-12-15,,\n'
           'MAJ-IMP3,,x,,,2026-12-15,,\n'
           'MAJ-IMP4,No dates,,,,,,\n')
    dry = ms.import_csv(csv, dry_run=True)
    assert (dry.created, len(dry.skipped)) == (2, 2) and MajorMaintenance.query.filter_by(ref='MAJ-IMP1').count() == 0
    res = ms.import_csv(csv)
    assert (res.created, res.updated) == (2, 0) and [line for line, _ in res.skipped] == [4, 5]
    assert MajorMaintenance.query.filter_by(ref='MAJ-IMP1').one().contractor == 'Carrier'
    again = ms.import_csv('ref,title,starts_at\nMAJ-IMP1,Chiller replacement (phase 2),2026-12-12\n')
    assert (again.created, again.updated) == (0, 1)
    assert MajorMaintenance.query.filter_by(ref='MAJ-IMP1').one().title == 'Chiller replacement (phase 2)'


def test_import_needs_title_and_start_columns_and_accepts_aliases(session, world):
    assert 'missing required column' in ms.import_csv('ref,scope\nX,y\n').skipped[0][1]
    res = ms.import_csv('Project Name,Start Date,Vendor\nGlass wall,2026-12-20,Acme\n')
    assert res.created == 1 and MajorMaintenance.query.filter_by(title='Glass wall').one().contractor == 'Acme'


# --- API ------------------------------------------------------------------------
def test_api_needs_a_master_token(client, master):
    for method, path in (('get', '/api/major'), ('post', '/api/major'), ('patch', '/api/major/1'),
                         ('delete', '/api/major/1'), ('post', '/api/major/import')):
        assert getattr(client, method)(path, json={}).status_code == 401, path


def test_api_crud_filters_dashboard_and_errors(client, master, session):
    h = auth(client)
    r = client.post('/api/major', headers=h, json={'title': 'Cooling tower replacement', 'starts_at': '2026-12-01 09:00',
                                                   'ends_at': '2099-01-01 17:00', 'building': 'Block 3', 'scope': 'Replace'})
    assert r.status_code == 201
    p = r.get_json()
    assert p['phase'] == 'ongoing' and p['building'] == 'Block 3' and 'budget' not in p and 'status' not in p
    assert client.get('/api/major?phase=ongoing', headers=h).get_json()['total'] >= 1
    assert p['id'] not in [i['id'] for i in client.get('/api/major?phase=finished', headers=h).get_json()['items']]
    assert client.get('/api/major?phase=weird', headers=h).status_code == 400
    assert [i['ref'] for i in client.get('/api/major?q=cooling', headers=h).get_json()['items']] == [p['ref']]
    out = client.patch(f"/api/major/{p['id']}", headers=h, json={'contractor': 'Acme', 'ends_at': '2020-01-02 10:00'})
    assert out.status_code == 400                                               # end before start: refused, nothing saved
    assert client.get(f"/api/major/{p['id']}", headers=h).get_json()['contractor'] is None
    ok = client.patch(f"/api/major/{p['id']}", headers=h, json={'contractor': 'Acme'}).get_json()
    assert ok['contractor'] == 'Acme'
    d = client.get('/api/dashboard', headers=h).get_json()['major']
    assert d['ongoing'] >= 1 and set(d) == {'ongoing', 'upcoming', 'finished'}
    assert client.delete(f"/api/major/{p['id']}", headers=h).status_code == 200
    assert client.get(f"/api/major/{p['id']}", headers=h).status_code == 404
    assert client.patch('/api/major/999999', headers=h, json={'title': 'x'}).status_code == 404


def test_api_import_dry_run_then_real(client, master, session):
    h = auth(client)
    csv = 'title,starts_at\nRoof works,2026-12-20\n,2026-12-21\n'
    dry = client.post('/api/major/import', headers=h, data={'dry_run': '1', 'file': (io.BytesIO(csv.encode()), 'a.csv')},
                      content_type='multipart/form-data').get_json()
    assert dry['created'] == 1 and len(dry['skipped']) == 1 and dry['skipped'][0]['line'] == 3
    assert client.get('/api/major?q=Roof works', headers=h).get_json()['total'] == 0
    real = client.post('/api/major/import', headers=h, data={'file': (io.BytesIO(csv.encode()), 'a.csv')},
                       content_type='multipart/form-data').get_json()
    assert real['created'] == 1 and client.get('/api/major?q=Roof works', headers=h).get_json()['total'] == 1
    assert client.post('/api/major/import', headers=h, data={}, content_type='multipart/form-data').status_code == 400


# --- Telegram -------------------------------------------------------------------
@pytest.fixture
def chat(session, world):
    from core import equipment
    equipment.load_catalog()
    app, bot = make_app()
    admin.add_member(9402, 'Mo')
    return Chat(app, bot, 9402, 'Mo')


def test_major_list_is_read_only_ongoing_then_upcoming_and_finished_on_request(session, chat):
    today = datetime.date.today()
    mk = lambda ref, title, a, b: _p(session, ref, title, starts=D.combine(today + datetime.timedelta(days=a), datetime.time(9)),
                                     ends=D.combine(today + datetime.timedelta(days=b), datetime.time(17)))
    mk('MAJ-U', 'Upcoming works', 5, 9); mk('MAJ-O', 'Ongoing works', -2, 3); mk('MAJ-F', 'Finished works', -30, -20)
    out = chat.say('/major')
    text = out[1]
    assert text.index('Ongoing works') < text.index('Upcoming works') and 'Finished works' not in text
    assert 'finished project(s) hidden' in text
    assert set(callbacks(out)) == {'m:maint:majorfin', 'm:maint', 'm:home'}                # read-only: toggle, Back, Home
    shown = chat.tap('m:maint:majorfin')
    assert 'Finished works' in shown[1] and 'm:maint:major' in callbacks(shown)
    assert 'Budget' not in text and 'Status' not in text


def test_the_maintenance_menu_has_the_major_button(session, chat):
    chat.say('/start')
    assert 'm:maint:major' in callbacks(chat.tap('m:maint'))
    assert 'Major Maintenance' in chat.tap('m:maint:major')[1]


def test_major_projects_stay_out_of_the_routine_views(session, world, chat):
    from core.models import Defect, DefectComment, MaintenanceJob
    DefectComment.query.delete(); MaintenanceJob.query.delete(); Defect.query.delete(); session.flush()
    today = datetime.date.today()
    _p(session, 'MAJ-X', 'Secret overhaul', starts=D.combine(today, datetime.time(9)), ends=D.combine(today, datetime.time(17)))
    for cmd in ('/pending', '/overdue', '/calendar today', '/calendar month'):
        assert 'Secret overhaul' not in chat.say(cmd)[1], cmd
    chat.say('/start'); chat.tap('m:maint'); chat.tap('m:maint:service')
    assert 'Secret overhaul' not in chat.tap('m:svc:all')[1]


def test_my_jobs_lists_assigned_projects_but_not_finished_ones(session, chat):
    today = datetime.date.today()
    me = access.by_chat(9402)
    live = _p(session, 'MAJ-L', 'My live project', starts=D.combine(today, datetime.time(9)), ends=None)
    old = _p(session, 'MAJ-OLD', 'Old project', starts=D(2020, 1, 1), ends=D(2020, 2, 1))
    asg.assign('major', live, me.id); asg.assign('major', old, me.id)
    out = chat.say('/myjobs')[1]
    assert 'Your Major Maintenance' in out and 'My live project' in out and 'Assigned to: Mo' in out
    assert 'Old project' not in out


# --- alerts ---------------------------------------------------------------------
def _for(items, kind, ref):
    return [p for p in items if p['kind'] == kind and p['ref_id'] == ref]


def test_assignment_alert_once_then_a_reminder_the_day_before_it_starts(session, world):
    e = _member(session)
    p = _p(session, starts=D(2026, 12, 4, 9), ends=D(2026, 12, 8, 17))                # starts tomorrow
    asg.assign('major', p, e.id)
    got = _for(n.collect_pending(TODAY, NOW), 'major', p.id)
    assert len(got) == 1 and got[0]['chat_id'] == 9401 and 'major maintenance project' in got[0]['text']
    assert not _for(n.collect_pending(TODAY, NOW), 'major_start', p.id)              # not told about the assignment yet
    n.record_result('major', p.id, e.id, True)
    assert not _for(n.collect_pending(TODAY, NOW), 'major', p.id)                    # only once
    assert not _for(n.collect_pending(TODAY, NOW), 'major_start', p.id)              # alert was only just sent
    BotNotificationLog.query.filter_by(kind='major', ref_id=p.id).one().delivered_at = NOW - datetime.timedelta(hours=7)
    session.flush()
    rem = _for(n.collect_pending(TODAY, NOW), 'major_start', p.id)
    assert len(rem) == 1 and 'starts soon' in rem[0]['text']
    n.record_result('major_start', p.id, e.id, True)
    assert not _for(n.collect_pending(TODAY, NOW), 'major_start', p.id)              # once


def test_no_reminder_for_far_off_ongoing_or_finished_and_no_alert_for_finished(session, world):
    e = _member(session)
    far = _p(session, 'MAJ-FAR', starts=D(2026, 12, 20), ends=D(2026, 12, 25))
    going = _p(session, 'MAJ-GO', starts=D(2026, 12, 1), ends=D(2026, 12, 8))
    done = _p(session, 'MAJ-DONE', starts=D(2026, 11, 1), ends=D(2026, 11, 8))
    for p in (far, going, done):
        asg.assign('major', p, e.id)
    for p in (far, going):
        n.record_result('major', p.id, e.id, True)
        BotNotificationLog.query.filter_by(kind='major', ref_id=p.id).one().delivered_at = NOW - datetime.timedelta(hours=9)
    session.flush()
    items = n.collect_pending(TODAY, NOW)
    assert not [i for i in items if i['kind'] == 'major_start']
    assert not _for(items, 'major', done.id)                                         # finished: not announced
    assert not _for(items, 'major', far.id)                                          # already announced


def test_reassigning_a_project_alerts_the_new_person(session, world):
    a, b = _member(session), _member(session, 9403, 'Bo')
    p = _p(session)
    asg.assign('major', p, a.id)
    n.record_result('major', p.id, a.id, True)
    asg.assign('major', p, b.id)
    assert [x['chat_id'] for x in _for(n.collect_pending(TODAY, NOW), 'major', p.id)] == [9403]
