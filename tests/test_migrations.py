"""
The migration chain, run for real on throwaway databases.

Needs a role that may CREATE DATABASE (the usual local postgres role).
"""
import os
import subprocess
import sys
import uuid

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

from tests.conftest import URL

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _admin_engine():
    return create_engine(make_url(URL).set(database='postgres'), isolation_level='AUTOCOMMIT')


@pytest.fixture()
def scratch_db():
    name = 'fm_mig_' + uuid.uuid4().hex[:8]
    admin = _admin_engine()
    try:
        with admin.connect() as c:
            c.execute(text(f'CREATE DATABASE {name}'))
    except Exception as exc:
        pytest.skip(f'cannot create a scratch database: {exc}')
    url = make_url(URL).set(database=name).render_as_string(hide_password=False)
    yield url
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS {name} WITH (FORCE)'))


def alembic(url, *args):
    env = dict(os.environ, DATABASE_URL=url)
    return subprocess.run([sys.executable, '-m', 'alembic', '-c', 'migrations/alembic.ini', *args],
                          cwd=ROOT, env=env, capture_output=True, text=True)


def test_an_empty_database_gets_the_whole_schema_and_the_seeded_types(scratch_db):
    r = alembic(scratch_db, 'upgrade', 'head')
    assert r.returncode == 0, r.stderr
    eng = create_engine(scratch_db)
    tables = set(inspect(eng).get_table_names())
    assert {'users', 'buildings', 'defects', 'defect_comments', 'maintenance_jobs', 'equipment_types',
            'bot_members', 'bot_notification_log'} <= tables
    with eng.connect() as c:
        keys = [r[0] for r in c.execute(text('SELECT key FROM equipment_types ORDER BY sort_order'))]
    assert keys == ['acmv', 'lift', 'electrical', 'fire', 'plumbing', 'event', 'landscaping']
    with eng.connect() as c:
        active = [r[0] for r in c.execute(text('SELECT key FROM equipment_types WHERE active ORDER BY sort_order'))]
    assert active == ['acmv', 'lift', 'event', 'landscaping']      # the old three are switched off, not deleted
    cols = {c['name'] for c in inspect(eng).get_columns('defects')}
    assert {'kind', 'occurred_at', 'location', 'specific_equipment', 'maintenance_job_id', 'merged_into_id',
            'bot_reporter_id', 'reporter_label'} <= cols
    assert inspect(eng).get_columns('defects')[[c['name'] for c in inspect(eng).get_columns('defects')]
                                                 .index('building_id')]['nullable']


def test_upgrade_is_repeatable_and_downgrade_then_upgrade_round_trips(scratch_db):
    assert alembic(scratch_db, 'upgrade', 'head').returncode == 0
    assert alembic(scratch_db, 'upgrade', 'head').returncode == 0
    down = alembic(scratch_db, 'downgrade', '0004')
    assert down.returncode == 0, down.stderr
    up = alembic(scratch_db, 'upgrade', 'head')
    assert up.returncode == 0, up.stderr


def test_an_existing_web_app_database_is_upgraded_in_place_and_keeps_its_rows(scratch_db):
    # Reach the state of a database made by the old web app + the first bot release: baseline then 0004.
    assert alembic(scratch_db, 'upgrade', '0004').returncode == 0
    eng = create_engine(scratch_db)
    with eng.begin() as c:
        c.execute(text("INSERT INTO users (name, email, password_hash, role) "
                       "VALUES ('Old User', 'old@example.test', 'x', 'admin')"))
        uid = c.execute(text("SELECT id FROM users")).scalar()
        c.execute(text("INSERT INTO buildings (name, address) VALUES ('Tower A', '1 Rd')"))
        bid = c.execute(text("SELECT id FROM buildings")).scalar()
        c.execute(text("INSERT INTO defects (title, description, priority, building_id, reporter_id, created_at) "
                       "VALUES ('Old defect', 'from before', 'low', :b, :u, now())"), {'b': bid, 'u': uid})
        c.execute(text("INSERT INTO maintenance_jobs (job_ref, category, description, location, "
                       "estimated_completion, next_job_date) VALUES ('OLD-1', 'ACMV', 'Old job', 'L1', "
                       "'2026-12-01', '2026-12-15')"))
        c.execute(text("INSERT INTO bot_members (telegram_chat_id, display_name, joined_at) "
                       "VALUES (4242, 'Old Member', now())"))
    r = alembic(scratch_db, 'upgrade', 'head')
    assert r.returncode == 0, r.stderr
    with eng.connect() as c:
        d = c.execute(text("SELECT kind, occurred_at IS NOT NULL FROM defects")).one()
        j = c.execute(text("SELECT equipment_type_id IS NOT NULL, starts_at, ends_at FROM maintenance_jobs")).one()
        m = c.execute(text("SELECT tier, status, notified_status FROM bot_members")).one()
    assert tuple(d) == ('unscheduled', True)                        # old defects are backfilled
    assert j[0] and str(j[1]).startswith('2026-12-15') and str(j[2]).startswith('2026-12-01')
    assert tuple(m) == ('master_control', 'approved', 'approved')   # existing members stay approved, not re-announced


def test_0010_moves_existing_assignments_to_members_without_re_announcing_them(scratch_db):
    assert alembic(scratch_db, 'upgrade', '0009').returncode == 0
    eng = create_engine(scratch_db)
    with eng.begin() as c:
        c.execute(text("INSERT INTO users (name, email, password_hash, role) VALUES ('Tech', 't@example.test', 'x', 'admin')"))
        uid = c.execute(text("SELECT id FROM users")).scalar()
        c.execute(text("INSERT INTO buildings (name, address) VALUES ('Tower A', '1 Rd')"))
        bid = c.execute(text("SELECT id FROM buildings")).scalar()
        c.execute(text("INSERT INTO bot_members (telegram_chat_id, display_name, user_id, tier, status, joined_at) "
                       "VALUES (1, 'Tess', :u, 'end_user', 'approved', now())"), {'u': uid})
        c.execute(text("INSERT INTO defects (title, description, priority, building_id, reporter_id, "
                       "assigned_technician_id, created_at) VALUES ('Leak', 'x', 'low', :b, :u, :u, now())"),
                  {'b': bid, 'u': uid})
        c.execute(text("INSERT INTO maintenance_jobs (job_ref, category, description, location, assigned_technician_id) "
                       "VALUES ('J-1', 'ACMV', 'Job', 'L1', :u)"), {'u': uid})
        c.execute(text("INSERT INTO defects (title, description, priority, building_id, reporter_id, created_at) "
                       "VALUES ('Unassigned', 'x', 'low', :b, :u, now())"), {'b': bid, 'u': uid})
    r = alembic(scratch_db, 'upgrade', 'head')
    assert r.returncode == 0, r.stderr
    with eng.connect() as c:
        mid = c.execute(text("SELECT id FROM bot_members")).scalar()
        d = c.execute(text("SELECT title, assigned_member_id FROM defects ORDER BY id")).all()
        j = c.execute(text("SELECT assigned_member_id FROM maintenance_jobs")).scalar()
        logs = c.execute(text("SELECT kind, member_id, delivered_at IS NOT NULL FROM bot_notification_log ORDER BY kind")).all()
    assert [tuple(x) for x in d] == [('Leak', mid), ('Unassigned', None)] and j == mid
    assert [tuple(x) for x in logs] == [('defect', mid, True), ('job', mid, True)]   # already announced
    # and the whole chain still goes down and up again
    assert alembic(scratch_db, 'downgrade', '0009').returncode == 0
    assert alembic(scratch_db, 'upgrade', 'head').returncode == 0


def test_0011_switches_off_three_trades_keeps_their_data_and_turns_completed_into_done(scratch_db):
    assert alembic(scratch_db, 'upgrade', '0010').returncode == 0
    eng = create_engine(scratch_db)
    with eng.begin() as c:
        for ref, cat, status in (('E-1', 'Electrical', 'Completed'), ('A-1', 'ACMV', 'In Progress')):
            c.execute(text("INSERT INTO maintenance_jobs (job_ref, category, description, location, status, "
                           "maintenance_type, equipment_type_id) SELECT :r, :c, 'x', 'L1', "
                           "CAST(:s AS maintenance_statuses), 'Preventive', t.id FROM equipment_types t WHERE t.name = :c"),
                      {'r': ref, 'c': cat, 's': status})
    r = alembic(scratch_db, 'upgrade', 'head')
    assert r.returncode == 0, r.stderr
    with eng.connect() as c:
        rows = c.execute(text("SELECT job_ref, done, status IS NOT NULL FROM maintenance_jobs ORDER BY job_ref")).all()
        types = dict(c.execute(text("SELECT key, active FROM equipment_types")).all())
        zone_ok = c.execute(text("SELECT count(*) FROM pg_constraint WHERE conname = 'ck_maintenance_jobs_zone'")).scalar()
    assert [tuple(x) for x in rows] == [('A-1', False, True), ('E-1', True, True)]     # old data kept
    assert types['electrical'] is False and types['fire'] is False and types['plumbing'] is False
    assert types['landscaping'] is True and types['acmv'] is True and zone_ok == 1
    # status and type are optional now
    with eng.begin() as c:
        c.execute(text("INSERT INTO maintenance_jobs (job_ref, category, description, location) VALUES ('N-1', 'ACMV', 'x', 'L')"))
    # and it reverses and re-applies
    assert alembic(scratch_db, 'downgrade', '0010').returncode == 0
    with eng.connect() as c:
        assert dict(c.execute(text("SELECT key, active FROM equipment_types")).all()).get('fire') is True
    assert alembic(scratch_db, 'upgrade', 'head').returncode == 0


def test_0012_adds_major_maintenance_with_no_budget_or_status_and_reverses(scratch_db):
    assert alembic(scratch_db, 'upgrade', '0011').returncode == 0
    eng = create_engine(scratch_db)
    assert 'major_maintenance' not in inspect(eng).get_table_names()
    r = alembic(scratch_db, 'upgrade', 'head')
    assert r.returncode == 0, r.stderr
    cols = {c['name']: c for c in inspect(create_engine(scratch_db)).get_columns('major_maintenance')}
    assert {'ref', 'title', 'scope', 'contractor', 'building_id', 'starts_at', 'ends_at', 'notes',
            'assigned_member_id'} <= set(cols)
    assert not set(cols) & {'budget', 'status', 'done'}
    assert cols['starts_at']['nullable'] is False and cols['ends_at']['nullable'] is True
    assert alembic(scratch_db, 'downgrade', '0011').returncode == 0
    assert 'major_maintenance' not in inspect(create_engine(scratch_db)).get_table_names()
    assert alembic(scratch_db, 'upgrade', 'head').returncode == 0


def test_0013_adds_operations_aliases_and_proposals_and_reverses(scratch_db):
    assert alembic(scratch_db, 'upgrade', '0012').returncode == 0
    eng = create_engine(scratch_db)
    before = set(inspect(eng).get_table_names())
    assert not before & {'operational_events', 'building_aliases', 'schedule_proposals'}
    r = alembic(scratch_db, 'upgrade', 'head')
    assert r.returncode == 0, r.stderr
    insp = inspect(create_engine(scratch_db))
    assert {'operational_events', 'building_aliases', 'schedule_proposals'} <= set(insp.get_table_names())
    ev = {c['name']: c for c in insp.get_columns('operational_events')}
    assert {'source', 'external_id', 'title', 'starts_at', 'ends_at', 'location_text', 'building_id', 'notes'} <= set(ev)
    assert ev['building_id']['nullable'] is True and ev['ends_at']['nullable'] is False
    with create_engine(scratch_db).begin() as c:                      # the alias index is case-insensitive
        c.execute(text("INSERT INTO buildings (name, address) VALUES ('B', 'a')"))
        bid = c.execute(text("SELECT id FROM buildings")).scalar()
        c.execute(text("INSERT INTO building_aliases (building_id, alias) VALUES (:b, 'Tower A')"), {'b': bid})
    import pytest as _pytest
    from sqlalchemy.exc import IntegrityError
    with _pytest.raises(IntegrityError):
        with create_engine(scratch_db).begin() as c:
            c.execute(text("INSERT INTO building_aliases (building_id, alias) VALUES (:b, 'tower a')"), {'b': bid})
    assert alembic(scratch_db, 'downgrade', '0012').returncode == 0
    assert not set(inspect(create_engine(scratch_db)).get_table_names()) & {'operational_events', 'building_aliases', 'schedule_proposals'}
    assert alembic(scratch_db, 'upgrade', 'head').returncode == 0


def test_0014_adds_google_columns_and_tables_and_reverses(scratch_db):
    assert alembic(scratch_db, 'upgrade', '0013').returncode == 0
    insp = inspect(create_engine(scratch_db))
    assert not {'calendar_sync_status', 'app_settings'} & set(insp.get_table_names())
    r = alembic(scratch_db, 'upgrade', 'head')
    assert r.returncode == 0, r.stderr
    insp = inspect(create_engine(scratch_db))
    assert {'calendar_sync_status', 'app_settings'} <= set(insp.get_table_names())
    for table in ('maintenance_jobs', 'major_maintenance'):
        assert {'google_event_id', 'gcal_hash'} <= {c['name'] for c in insp.get_columns(table)}
    assert alembic(scratch_db, 'downgrade', '0013').returncode == 0
    insp = inspect(create_engine(scratch_db))
    assert not {'calendar_sync_status', 'app_settings'} & set(insp.get_table_names())
    assert 'google_event_id' not in {c['name'] for c in insp.get_columns('maintenance_jobs')}
    assert alembic(scratch_db, 'upgrade', 'head').returncode == 0


def test_0015_adds_landscape_areas_and_the_visit_link_and_reverses(scratch_db):
    assert alembic(scratch_db, 'upgrade', '0014').returncode == 0
    assert 'landscape_areas' not in inspect(create_engine(scratch_db)).get_table_names()
    r = alembic(scratch_db, 'upgrade', 'head')
    assert r.returncode == 0, r.stderr
    insp = inspect(create_engine(scratch_db))
    assert 'landscape_areas' in insp.get_table_names() and 'landscape_area_id' in {c['name'] for c in insp.get_columns('maintenance_jobs')}
    from sqlalchemy.exc import IntegrityError
    with create_engine(scratch_db).begin() as c:
        c.execute(text("INSERT INTO landscape_areas (zone, name, week) VALUES (1, 'A', 1)"))
    for bad in ("INSERT INTO landscape_areas (zone, name, week) VALUES (9, 'B', 1)",
                "INSERT INTO landscape_areas (zone, name, week) VALUES (1, 'C', 9)",
                "INSERT INTO landscape_areas (zone, name, week) VALUES (1, 'A', 2)"):
        with pytest.raises(IntegrityError):
            with create_engine(scratch_db).begin() as c:
                c.execute(text(bad))
    assert alembic(scratch_db, 'downgrade', '0014').returncode == 0
    insp = inspect(create_engine(scratch_db))
    assert 'landscape_areas' not in insp.get_table_names() and 'landscape_area_id' not in {c['name'] for c in insp.get_columns('maintenance_jobs')}
    assert alembic(scratch_db, 'upgrade', 'head').returncode == 0


def test_0016_adds_zone_layouts_and_pins_and_reverses(scratch_db):
    assert alembic(scratch_db, 'upgrade', '0015').returncode == 0
    assert not {'zone_layouts', 'landscape_pins'} & set(inspect(create_engine(scratch_db)).get_table_names())
    r = alembic(scratch_db, 'upgrade', 'head')
    assert r.returncode == 0, r.stderr
    assert {'zone_layouts', 'landscape_pins'} <= set(inspect(create_engine(scratch_db)).get_table_names())
    from sqlalchemy.exc import IntegrityError
    with create_engine(scratch_db).begin() as c:
        c.execute(text("INSERT INTO zone_layouts (zone, image, mime) VALUES (1, 'x', 'image/png')"))
        c.execute(text("INSERT INTO landscape_pins (zone, x, y, label) VALUES (1, 0.5, 0.5, 'ok')"))
    for bad in ("INSERT INTO zone_layouts (zone, image, mime) VALUES (9, 'x', 'image/png')",
                "INSERT INTO landscape_pins (zone, x, y, label) VALUES (1, 1.5, 0.5, 'bad')",
                "INSERT INTO landscape_pins (zone, x, y, label) VALUES (7, 0.5, 0.5, 'bad')"):
        with pytest.raises(IntegrityError):
            with create_engine(scratch_db).begin() as c:
                c.execute(text(bad))
    assert alembic(scratch_db, 'downgrade', '0015').returncode == 0
    assert not {'zone_layouts', 'landscape_pins'} & set(inspect(create_engine(scratch_db)).get_table_names())
    assert alembic(scratch_db, 'upgrade', 'head').returncode == 0
