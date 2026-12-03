"""Trades (Lift, ACMV, Landscaping + Event), Frequency, Zone and Done; switched-off trades stay out of Telegram."""
import datetime

import pytest

from botapp import admin
from core import config, equipment
from core.fm import catalog, formatters
from core.models import Building, MaintenanceJob
from tests.harness import Chat, callbacks, make_app

TODAY = config.today()


@pytest.fixture
def chat(session, world):
    from core.models import Defect, DefectComment
    DefectComment.query.delete(); MaintenanceJob.query.delete(); Defect.query.delete()   # rolled back after the test
    session.flush()
    equipment.load_catalog()
    app, bot = make_app()
    admin.add_member(9301, 'Mo')
    return Chat(app, bot, 9301, 'Mo')


def _job(session, ref, trade, desc, due, **kw):
    t = equipment.get_by_key_or_name(trade)
    j = MaintenanceJob(job_ref=ref, category=t.name, equipment_type_id=t.id, description=desc, location='Roof',
                       estimated_completion=due, **kw)
    session.add(j); session.flush()
    return j


def test_catalog_helpers():
    assert catalog.canonical_frequency('Half yearly') == 'Half-yearly' and catalog.canonical_frequency('nope') is None
    assert catalog.parse_zone('Zone 3') == 3 and catalog.parse_zone('') is None
    with pytest.raises(ValueError):
        catalog.parse_zone('5')
    assert set(catalog.FREQUENCIES) == set(catalog.FREQUENCY_DAYS)


def test_a_switched_off_trade_is_hidden_in_telegram_but_its_rows_remain_in_the_database(session, world, chat):
    _job(session, 'FIRE-9', 'fire', 'Sprinkler test', TODAY - datetime.timedelta(days=2))     # disabled by migration 0011
    _job(session, 'ACMV-9', 'acmv', 'Filter change', TODAY - datetime.timedelta(days=2))
    for cmd in ('/pending', '/overdue', '/calendar month'):
        out = chat.say(cmd)[1]
        assert 'Sprinkler' not in out and 'Fire Protection' not in out, cmd
    chat.say('/start'); chat.tap('m:maint'); chat.tap('m:maint:service')
    assert 'Fire Protection' not in chat.tap('m:svc:all')[1]
    assert 'Filter change' in chat.say('/pending')[1]
    assert "didn't recognise" in chat.say('/fire')[1]
    assert MaintenanceJob.query.filter_by(job_ref='FIRE-9').count() == 1                          # data kept
    chat.say('/start'); chat.tap('m:maint'); out = chat.tap('m:maint:service')
    assert not {'m:svc:fire', 'm:svc:plumbing', 'm:svc:electrical'} & set(callbacks(out))


def test_my_jobs_hides_an_assigned_item_of_a_switched_off_trade(session, world, chat):
    from core import access
    from core.services import assignment_service
    j = _job(session, 'ELEC-9', 'electrical', 'Switchboard scan', TODAY)
    assignment_service.assign('job', j, access.by_chat(9301).id)
    session.flush()
    assert 'Switchboard' not in chat.say('/myjobs')[1]


def test_job_text_has_frequency_and_due_but_no_type_or_status(session, world, chat):
    _job(session, 'ACMV-8', 'acmv', 'Chiller service', TODAY + datetime.timedelta(days=3), frequency='Quarterly')
    out = chat.say('/acmv')[1]
    assert 'Frequency: Quarterly' in out and 'Due:' in out
    assert 'Status' not in out and 'Type:' not in out and 'Next job' not in out and 'Est. completion' not in out


def test_done_items_drop_out_of_pending_and_overdue_and_the_dashboard_counts_them(session, world, chat):
    late = TODAY - datetime.timedelta(days=4)
    _job(session, 'ACMV-7', 'acmv', 'Late one', late)
    _job(session, 'ACMV-6', 'acmv', 'Finished one', late, done=True)
    _job(session, 'ACMV-5', 'acmv', 'Soon one', TODAY + datetime.timedelta(days=2))
    assert 'Late one' in chat.say('/overdue')[1] and 'Finished one' not in chat.say('/overdue')[1]
    assert 'Finished one' not in chat.say('/pending')[1]
    chat.say('/start'); chat.tap('m:maint'); chat.tap('m:maint:service')
    dash = chat.tap('m:svc:all')[1]
    assert '1 overdue' in dash and '1 due this week' in dash and '1 done' in dash


def test_landscaping_is_grouped_by_zone(session, world, chat):
    _job(session, 'LAND-1', 'landscaping', 'Mow lawn', TODAY, zone=2)
    _job(session, 'LAND-2', 'landscaping', 'Prune hedges', TODAY, zone=1)
    out = chat.say('/landscaping')[1]
    assert out.index('Zone 1') < out.index('Prune hedges') < out.index('Zone 2') < out.index('Mow lawn')


def test_building_shows_on_the_item(session, world, chat):
    b = Building(name='Block 2', address=''); session.add(b); session.flush()
    _job(session, 'LIFT-5', 'lift', 'Lift inspection', TODAY, building_id=b.id)
    assert 'Building: Block 2' in chat.say('/lift')[1]
