"""Landscaping areas, the monthly schedule grid and generating the visits."""
import datetime
import io

import pytest

from core import equipment
from core.models import Defect, DefectComment, LandscapeArea, MaintenanceJob
from core.services import landscape_service as ls
from tests.test_api import auth, client, master                       # noqa: F401  (fixtures)

D = datetime.date
TODAY = D(2026, 12, 14)                                               # a Monday


@pytest.fixture
def clean(session, world):
    DefectComment.query.delete(); MaintenanceJob.query.delete(); Defect.query.delete(); LandscapeArea.query.delete(); session.flush()
    equipment.load_catalog()


def area(zone=1, name='Butterfly Garden', tasks='Trimming & Pruning of Shrubs, Weeding', week=None):
    return ls.create_area({'zone': zone, 'name': name, 'tasks': tasks, 'week': week or zone})


# --- dates ---------------------------------------------------------------------------------------------------
def test_nth_monday_and_a_fifth_that_does_not_exist():
    assert ls.nth_monday(2026, 12, 1) == D(2026, 12, 7) and ls.nth_monday(2026, 12, 4) == D(2026, 12, 28)
    assert ls.nth_monday(2027, 1, 1) == D(2027, 1, 4) and ls.nth_monday(2027, 2, 4) == D(2027, 2, 22)
    assert ls.nth_monday(2027, 2, 5) == D(2027, 2, 22)                      # February 2027 has only four Mondays
    assert ls.nth_monday(2027, 3, 5) == D(2027, 3, 29)


def test_month_helpers():
    assert ls.parse_month('2026-12') == (2026, 12) and ls.parse_month('', TODAY) == (2026, 12)
    for bad in ('2026-13', 'abc', '99-1'):
        with pytest.raises(ls.LandscapeError):
            ls.parse_month(bad)
    assert ls.month_list((2026, 11), 3) == [(2026, 11), (2026, 12), (2027, 1)] and ls.label((2026, 12)) == 'Dec-26'


# --- areas -----------------------------------------------------------------------------------------------------
def test_create_update_delete_and_validation(session, clean):
    a = area()
    assert (a.zone, a.week, a.sort_order) == (1, 1, 1) and area(1, 'Pavilion Area').sort_order == 2
    with pytest.raises(ls.LandscapeError, match='already has an area'):
        area(1, 'butterfly garden')
    for bad in ({'zone': 9, 'name': 'x'}, {'zone': 1, 'name': ' '}, {'zone': 1, 'name': 'x', 'week': 7}, {'name': 'x'}):
        with pytest.raises(ls.LandscapeError):
            ls.create_area(bad)
    ls.update_area(a, {'name': 'Butterfly Garden North', 'week': 3, 'zone': 2})
    assert (a.name, a.week, a.zone, a.sort_order) == ('Butterfly Garden North', 3, 2, 1)
    ls.delete_area(a)
    assert LandscapeArea.query.count() == 1


def test_importing_areas_updates_by_zone_and_name_and_reports_bad_rows(session, clean):
    area(1, 'Butterfly Garden', 'Old tasks'); session.commit()            # a dry run rolls back anything uncommitted
    csv = 'zone,area,tasks,week\n1,Butterfly Garden,New tasks,1\n2,Cooling Tower,"Trimming, Weeding",2\n9,Bad,x,1\n3,,x,3\nZone 4,PFB Level 7,Turfs,4\n'
    dry = ls.import_areas_csv(csv, dry_run=True)
    assert (dry['created'], dry['updated'], len(dry['skipped'])) == (2, 1, 2) and LandscapeArea.query.count() == 1
    real = ls.import_areas_csv(csv)
    assert (real['created'], real['updated']) == (2, 1) and LandscapeArea.query.count() == 3
    assert LandscapeArea.query.filter_by(name='Butterfly Garden').one().tasks == 'New tasks'
    assert [line for line, _ in real['skipped']] == [4, 5]
    assert 'missing required' in ls.import_areas_csv('zone,tasks\n1,x\n')['skipped'][0][1]


# --- visits ----------------------------------------------------------------------------------------------------
def test_generate_creates_one_landscaping_item_per_area_and_month_and_is_repeatable(session, clean):
    area(1, 'Butterfly Garden'); area(2, 'Cooling Tower', 'Climbers')
    out = ls.generate_visits((2026, 12), 3, today=TODAY)
    # Dec: zone 1 = 7 Dec (past, skipped); zone 2 = 14 Dec (today, kept)
    assert out == {'created': 5, 'existing': 0, 'skipped_past': 1}
    jobs = MaintenanceJob.query.order_by(MaintenanceJob.starts_at).all()
    first = jobs[0]
    assert (first.category, first.zone, first.frequency) == ('Landscaping', 2, 'Monthly')
    assert first.starts_at == datetime.datetime(2026, 12, 14, 8, 0) and first.ends_at == datetime.datetime(2026, 12, 14, 18, 0)
    assert first.estimated_completion == D(2026, 12, 18) and first.landscape_area.name == 'Cooling Tower'
    assert first.description == 'Cooling Tower (Climbers)' and 'Week 2 visit, Dec-26' in first.schedule_note
    again = ls.generate_visits((2026, 12), 3, today=TODAY)
    assert again == {'created': 0, 'existing': 5, 'skipped_past': 1} and MaintenanceJob.query.count() == 5


def test_a_moved_or_ticked_visit_is_left_alone_and_past_visits_can_be_included(session, clean):
    area(1, 'Butterfly Garden')
    ls.generate_visits((2027, 1), 2, today=TODAY)
    job = MaintenanceJob.query.order_by(MaintenanceJob.starts_at).first()
    job.starts_at += datetime.timedelta(days=2); job.done = True; session.flush()
    ls.generate_visits((2027, 1), 2, today=TODAY)
    assert MaintenanceJob.query.count() == 2 and job.done and job.starts_at.day == 6
    out = ls.generate_visits((2026, 12), 1, include_past=True, today=TODAY)
    assert out['created'] == 1 and MaintenanceJob.query.filter(MaintenanceJob.starts_at < datetime.datetime(2026, 12, 14)).count() == 1


def test_generate_needs_areas_and_a_sane_range(session, clean):
    with pytest.raises(ls.LandscapeError, match='no landscaping areas'):
        ls.generate_visits((2026, 12), 3, today=TODAY)
    area()
    with pytest.raises(ls.LandscapeError):
        ls.generate_visits((2026, 12), 0, today=TODAY)
    with pytest.raises(ls.LandscapeError):
        ls.generate_visits((2026, 12), 99, today=TODAY)


def test_generate_only_the_chosen_areas(session, clean):
    a = area(1, 'Butterfly Garden'); area(2, 'Cooling Tower')
    assert ls.generate_visits((2027, 1), 1, area_ids={a.id}, today=TODAY)['created'] == 1


def test_grid_shows_planned_open_and_done(session, clean):
    a = area(1, 'Butterfly Garden')
    ls.generate_visits((2026, 12), 4, include_past=True, today=D(2026, 12, 1))
    jobs = {j.job_ref: j for j in MaintenanceJob.query.all()}
    jobs[ls.visit_ref(a, (2026, 12))].done = True                          # 7 Dec ticked
    session.flush()
    g = ls.grid((2026, 12), 5, today=TODAY)
    cells = g['areas'][0]['cells']
    assert [m['label'] for m in g['months']] == ['Dec-26', 'Jan-27', 'Feb-27', 'Mar-27', 'Apr-27']
    assert cells['2026-12']['state'] == 'done' and cells['2026-12']['date'] == '2026-12-07'
    assert cells['2027-01']['state'] == 'open' and cells['2027-01']['job_ref'] == ls.visit_ref(a, (2027, 1))
    jobs[ls.visit_ref(a, (2027, 2))].estimated_completion = D(2026, 12, 1); session.flush()
    assert ls.grid((2026, 12), 5, today=TODAY)['areas'][0]['cells']['2027-02']['state'] == 'open'       # past its week: still just scheduled
    assert cells['2027-04']['state'] == 'planned' and cells['2027-04']['job_id'] is None
    assert g['areas'][0]['visits'] == 4


def test_deleting_an_area_keeps_its_visits(session, clean):
    a = area()
    ls.generate_visits((2027, 1), 1, today=TODAY)
    ls.delete_area(a); session.flush(); session.expire_all()
    job = MaintenanceJob.query.one()
    assert job.landscape_area_id is None and job.zone == 1


# --- API -------------------------------------------------------------------------------------------------------
def test_api_needs_a_master_token(client, master):
    for method, path in (('get', '/api/landscaping/areas'), ('post', '/api/landscaping/areas'), ('patch', '/api/landscaping/areas/1'),
                         ('delete', '/api/landscaping/areas/1'), ('post', '/api/landscaping/areas/import'), ('post', '/api/landscaping/visits/generate')):
        assert getattr(client, method)(path, json={}).status_code == 401, path


def test_api_flow_add_import_generate_grid_and_errors(client, master, session, clean):
    h = auth(client)
    r = client.post('/api/landscaping/areas', headers=h, json={'zone': 1, 'name': 'Butterfly Garden', 'tasks': 'Weeding', 'week': 1})
    assert r.status_code == 201
    aid = r.get_json()['id']
    assert client.post('/api/landscaping/areas', headers=h, json={'zone': 1, 'name': 'Butterfly Garden'}).status_code == 400
    assert client.post('/api/landscaping/areas', headers=h, json={'zone': 7, 'name': 'x'}).status_code == 400
    assert client.patch(f'/api/landscaping/areas/{aid}', headers=h, json={'tasks': 'Weeding, Pruning'}).get_json()['tasks'] == 'Weeding, Pruning'
    assert client.patch('/api/landscaping/areas/9999', headers=h, json={}).status_code == 404
    csv = b'zone,area,tasks,week\n2,Cooling Tower,Climbers,2\n'
    dry = client.post('/api/landscaping/areas/import', headers=h, data={'dry_run': '1', 'file': (io.BytesIO(csv), 'a.csv')}, content_type='multipart/form-data')
    assert dry.get_json()['created'] == 1 and LandscapeArea.query.count() == 1
    real = client.post('/api/landscaping/areas/import', headers=h, data={'file': (io.BytesIO(csv), 'a.csv')}, content_type='multipart/form-data')
    assert real.get_json()['created'] == 1 and LandscapeArea.query.count() == 2
    assert client.post('/api/landscaping/areas/import', headers=h, data={}, content_type='multipart/form-data').status_code == 400
    gen = client.post('/api/landscaping/visits/generate', headers=h, json={'start': '2027-01', 'months': 2})
    assert gen.status_code == 200 and gen.get_json()['created'] == 4
    assert client.post('/api/landscaping/visits/generate', headers=h, json={'start': 'nope'}).status_code == 400
    assert client.post('/api/landscaping/visits/generate', headers=h, json={'start': '2027-01', 'months': 99}).status_code == 400
    grid = client.get('/api/landscaping/areas?start=2027-01&months=2', headers=h).get_json()
    assert [a['name'] for a in grid['areas']] == ['Butterfly Garden', 'Cooling Tower'] and grid['areas'][0]['visits'] == 2
    assert client.get('/api/landscaping/areas?months=0', headers=h).status_code == 400
    scheduled = client.get('/api/scheduled?type=landscaping', headers=h).get_json()
    assert {i['area'] for i in scheduled['items']} == {'Butterfly Garden', 'Cooling Tower'}
    assert client.delete(f'/api/landscaping/areas/{aid}', headers=h).status_code == 204
    assert client.get('/api/landscaping/areas?start=2027-01&months=2', headers=h).get_json()['areas'][0]['name'] == 'Cooling Tower'
