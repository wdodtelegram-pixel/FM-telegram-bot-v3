"""Clash detection, date recommendation and proposals (the rule: same building + overlapping times)."""
import datetime

import pytest

from core import config, equipment
from core.models import Building, Defect, DefectComment, MaintenanceJob, OperationalEvent, ScheduleProposal
from core.services import edit_service, ops_service
from core.services import schedule_service as ss
from core.services.edit_service import EditError

D = datetime.datetime
TODAY = datetime.date(2026, 12, 7)             # a Monday
NOW = D(2026, 12, 7, 8, 0)


@pytest.fixture(autouse=True)
def default_hours(monkeypatch):
    for k in ('WORK_DAYS', 'WORK_START', 'WORK_END', 'DEFAULT_DURATION_HOURS'):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def clean(session, world):
    DefectComment.query.delete(); MaintenanceJob.query.delete(); Defect.query.delete(); session.flush()
    equipment.load_catalog()


def _b(session, name):
    b = Building(name=name, address=''); session.add(b); session.flush()
    return b


def _ev(session, title, start, end, building=None, location=None):
    e = OperationalEvent(title=title, starts_at=start, ends_at=end, building_id=building.id if building else None,
                         location_text=location)
    session.add(e); session.flush()
    return e


def _job(session, ref='J-1', start=D(2026, 12, 7, 10), end=D(2026, 12, 7, 12), building=None, trade='acmv', **kw):
    t = equipment.get_by_key_or_name(trade)
    j = MaintenanceJob(job_ref=ref, category=t.name, equipment_type_id=t.id, description=f'Work {ref}', location='Roof',
                       starts_at=start, ends_at=end, building_id=building.id if building else None, **kw)
    session.add(j); session.flush()
    return j


# --- the clash rule --------------------------------------------------------------------------
@pytest.mark.parametrize('ev_start, ev_end, clash', [
    (D(2026, 12, 7, 12), D(2026, 12, 7, 14), False),       # starts as the job ends: adjacent
    (D(2026, 12, 7, 8), D(2026, 12, 7, 10), False),        # ends as the job starts: adjacent
    (D(2026, 12, 7, 11), D(2026, 12, 7, 13), True),        # partial overlap
    (D(2026, 12, 7, 10, 30), D(2026, 12, 7, 11), True),    # event inside the job
    (D(2026, 12, 7, 9), D(2026, 12, 7, 15), True),         # job inside the event
    (D(2026, 12, 8, 10), D(2026, 12, 8, 12), False),       # another day
])
def test_overlap_edge_cases(session, clean, ev_start, ev_end, clash):
    b = _b(session, 'Block 1')
    _ev(session, 'Fire drill', ev_start, ev_end, b)
    assert bool(ss.clashes_for(_job(session, building=b))['clashes']) is clash


def test_same_building_clashes_other_building_does_not_site_wide_clashes_everyone(session, clean):
    b1, b2 = _b(session, 'Block 1'), _b(session, 'Block 2')
    _ev(session, 'Block 2 closure', D(2026, 12, 7, 10), D(2026, 12, 7, 12), b2)
    assert not ss.clashes_for(_job(session, 'A', building=b1))['clashes']               # different building
    assert [c['title'] for c in ss.clashes_for(_job(session, 'B', building=b2))['clashes']] == ['Block 2 closure']
    _ev(session, 'Power shutdown', D(2026, 12, 7, 11), D(2026, 12, 7, 13))               # no building: site-wide
    found = ss.clashes_for(_job(session, 'C', building=b1, trade='lift'))['clashes']
    assert [(c['title'], c['site_wide']) for c in found] == [('Power shutdown', True)]


def test_an_item_with_no_building_clashes_only_with_site_wide_events(session, clean):
    b = _b(session, 'Block 1')
    _ev(session, 'Block 1 event', D(2026, 12, 7, 10), D(2026, 12, 7, 12), b)
    nb = _job(session, 'NB')
    out = ss.clashes_for(nb)
    assert out['clashes'] == [] and out['building_missing'] is True
    _ev(session, 'Site-wide', D(2026, 12, 7, 10), D(2026, 12, 7, 12))
    assert [c['title'] for c in ss.clashes_for(nb)['clashes']] == ['Site-wide']


def test_double_booking_same_trade_same_building_only(session, clean):
    b1, b2 = _b(session, 'Block 1'), _b(session, 'Block 2')
    mine = _job(session, 'MINE', building=b1)
    _job(session, 'OTHER-TRADE', building=b1, trade='lift')
    _job(session, 'OTHER-BLDG', building=b2)
    _job(session, 'DONE', building=b1, done=True)
    assert ss.clashes_for(mine)['clashes'] == []
    twin = _job(session, 'TWIN', building=b1, start=D(2026, 12, 7, 11), end=D(2026, 12, 7, 13))
    found = ss.clashes_for(mine)['clashes']
    assert [(c['kind'], c['title'].split(':')[0]) for c in found] == [('double_booking', 'TWIN')]
    assert ss.clashes_for(twin)['clashes'][0]['title'].startswith('MINE')


# --- matching locations to buildings ------------------------------------------------------------
def test_building_matching_exact_alias_whole_word_longest_and_site_wide(session, clean):
    b1, b10, annex = _b(session, 'Block 1'), _b(session, 'Block 10'), _b(session, 'Block 1 Annex')
    assert ops_service.match_building('block 1') == b1.id                       # exact, any case
    assert ops_service.match_building('Level 2, Block 1') == b1.id             # as a whole word
    assert ops_service.match_building('Block 10 lobby') == b10.id              # not confused with Block 1
    assert ops_service.match_building('Block 1 Annex roof') == annex.id        # the longest name wins
    assert ops_service.match_building('Main gate') is None and ops_service.match_building('') is None
    ops_service.add_alias(b1, 'Podium Tower')
    assert ops_service.match_building('Podium Tower podium') == b1.id
    e = ops_service.create_event({'title': 'x', 'starts_at': '2026-12-07 10:00', 'location': 'Podium Tower lobby'})
    assert e.building_id == b1.id
    ops_service.remove_alias(b1.aliases[0])
    assert e.building_id is None                                               # re-matched: now site-wide


def test_alias_and_building_validation(session, clean):
    b1, b2 = _b(session, 'Block 1'), _b(session, 'Block 2')
    ops_service.add_alias(b1, 'Podium Tower')
    for bad in ('', 'podium tower', 'block 1', 'BLOCK 2'):
        with pytest.raises(EditError):
            ops_service.add_alias(b2, bad)
    with pytest.raises(EditError, match='already a building'):
        ops_service.create_building('block 2')
    with pytest.raises(EditError):
        ops_service.rename_building(b2, 'BLOCK 1')


# --- recommendation -----------------------------------------------------------------------------
def test_the_next_free_slot_slides_past_an_event_in_the_same_building(session, clean):
    b = _b(session, 'Block 1')
    _ev(session, 'Fire drill', D(2026, 12, 7, 9), D(2026, 12, 7, 13), b)            # 09:00-13:00 on the job's day
    job = _job(session, building=b)                                                  # wants 10:00-12:00
    rec = ss.recommend(job, today=TODAY)
    starts = [s['start'] for s in rec['slots']]
    assert starts == [D(2026, 12, 7, 13), D(2026, 12, 8, 10), D(2026, 12, 9, 10)]   # 13:00 starts as the event ends
    assert all((s['end'] - s['start']) == datetime.timedelta(hours=2) for s in rec['slots'])


def test_weekends_are_skipped_and_the_reason_is_reported(session, clean):
    b = _b(session, 'Block 1')
    _ev(session, 'Open day', D(2026, 12, 11, 8), D(2026, 12, 11, 18), b)             # all of Friday
    job = _job(session, building=b, start=D(2026, 12, 11, 10), end=D(2026, 12, 11, 12))
    rec = ss.recommend(job, today=TODAY)
    assert rec['slots'][0]['start'] == D(2026, 12, 14, 10)                           # next Monday
    assert rec['skipped'][0]['date'] == '2026-12-11' and 'Open day' in rec['skipped'][0]['reason']


def test_a_site_wide_event_blocks_every_building(session, clean):
    b = _b(session, 'Block 3')
    _ev(session, 'Site shutdown', D(2026, 12, 7, 8), D(2026, 12, 8, 18))
    rec = ss.recommend(_job(session, building=b), today=TODAY)
    assert rec['slots'][0]['start'] == D(2026, 12, 9, 10)
    assert 'site-wide' in rec['skipped'][0]['reason']


def test_never_recommends_a_date_in_the_past(session, clean):
    rec = ss.recommend(_job(session, start=D(2026, 12, 1, 10), end=D(2026, 12, 1, 12)), today=TODAY)
    assert rec['slots'][0]['start'] == D(2026, 12, 7, 10)


def test_default_duration_and_multi_day_items(session, clean):
    only_start = _job(session, 'S', start=D(2026, 12, 9, 10), end=None)
    assert ss.job_window(only_start) == (D(2026, 12, 9, 10), D(2026, 12, 9, 12))        # default 2 h
    multi = _job(session, 'M', start=D(2026, 12, 9, 9), end=D(2026, 12, 10, 17))        # 32 hours
    slot = ss.recommend(multi, today=TODAY)['slots'][0]
    assert slot['start'] == D(2026, 12, 9, 9) and slot['end'] - slot['start'] == datetime.timedelta(hours=32)
    assert slot['is_current'] is True


def test_working_hours_come_from_configuration(session, clean, monkeypatch):
    monkeypatch.setenv('WORK_START', '09:00'); monkeypatch.setenv('WORK_END', '12:00'); monkeypatch.setenv('WORK_DAYS', 'Mon-Wed')
    b = _b(session, 'Block 1')
    _ev(session, 'Block event', D(2026, 12, 7, 9), D(2026, 12, 7, 11), b)
    job = _job(session, building=b, start=D(2026, 12, 7, 9), end=D(2026, 12, 7, 11))
    starts = [s['start'] for s in ss.recommend(job, today=TODAY)['slots']]
    assert starts == [D(2026, 12, 8, 9), D(2026, 12, 9, 9), D(2026, 12, 14, 9)]         # Thu-Sun are not work days
    s = config.work_settings()
    assert s['start'] == '09:00' and s['end'] == '12:00' and s['placeholder'] is False


def test_work_day_parsing_and_placeholder_flag(monkeypatch):
    for raw, expected in (('Mon-Fri', {0, 1, 2, 3, 4}), ('mon-sat', {0, 1, 2, 3, 4, 5}), ('Mon,Wed,Fri', {0, 2, 4}),
                          ('Sat-Mon', {5, 6, 0}), ('nonsense', {0, 1, 2, 3, 4})):
        monkeypatch.setenv('WORK_DAYS', raw)
        assert config.work_days() == expected, raw
    monkeypatch.delenv('WORK_DAYS')
    assert config.work_settings()['placeholder'] is True


# --- proposals ------------------------------------------------------------------------------------
def _setup_clash(session):
    b = _b(session, 'Block 1')
    _ev(session, 'Fire drill', D(2026, 12, 7, 9), D(2026, 12, 7, 13), b)
    return b, _job(session, building=b)


def test_create_proposal_stores_alternatives_and_clashes_and_supersedes_the_previous(session, clean):
    b, job = _setup_clash(session)
    first = ss.create_proposal(job, today=TODAY)
    assert first.state == 'pending' and len(first.alternatives) == 3 and first.clashes[0]['title'] == 'Fire drill'
    second = ss.create_proposal(job, today=TODAY)
    session.refresh(first)
    assert first.state == 'superseded' and second.state == 'pending'


def test_accept_moves_the_item_and_closes_the_other_proposals(session, clean):
    b, job = _setup_clash(session)
    p = ss.create_proposal(job, today=TODAY)
    ss.accept_proposal(p, by_member_id=None, choice=1)
    assert (job.starts_at, job.ends_at) == (D(2026, 12, 8, 10), D(2026, 12, 8, 12))
    assert job.estimated_completion == datetime.date(2026, 12, 8)
    assert p.state == 'accepted' and p.chosen_start == D(2026, 12, 8, 10) and p.decided_at is not None
    assert not ss.clashes_for(job)['clashes']
    with pytest.raises(ss.ScheduleError, match='already been decided'):
        ss.accept_proposal(p, choice=0)


def test_accept_rechecks_the_slot_and_refuses_a_new_clash(session, clean):
    b, job = _setup_clash(session)
    p = ss.create_proposal(job, today=TODAY)
    _ev(session, 'Late booking', D(2026, 12, 8, 9), D(2026, 12, 8, 17), b)            # appears after the proposal
    with pytest.raises(ss.ScheduleError, match='Late booking'):
        ss.accept_proposal(p, choice=1)
    assert job.starts_at == D(2026, 12, 7, 10) and p.state == 'pending'              # nothing changed
    ss.accept_proposal(p, choice=0)                                                   # the first slot is still free


def test_accept_with_a_custom_start_and_bad_inputs(session, clean):
    b, job = _setup_clash(session)
    p = ss.create_proposal(job, today=TODAY)
    for kwargs, word in (({}, 'Choose one'), ({'choice': 9}, 'does not exist'), ({'start': 'soon'}, 'Cannot read'),
                         ({'choice': 0, 'start': '2026-12-10 09:00'}, 'not both')):
        with pytest.raises(ss.ScheduleError, match=word):
            ss.accept_proposal(p, **kwargs)
    ss.accept_proposal(p, start='2026-12-10 14:00')
    assert (job.starts_at, job.ends_at) == (D(2026, 12, 10, 14), D(2026, 12, 10, 16))


def test_reject_and_done_items(session, clean):
    b, job = _setup_clash(session)
    p = ss.create_proposal(job, today=TODAY)
    ss.reject_proposal(p)
    assert p.state == 'rejected' and job.starts_at == D(2026, 12, 7, 10)
    with pytest.raises(ss.ScheduleError):
        ss.reject_proposal(p)
    job.done = True
    with pytest.raises(ss.ScheduleError, match='already done'):
        ss.create_proposal(job, today=TODAY)


def test_no_free_slot_in_the_horizon_is_refused_with_advice(session, clean):
    _ev(session, 'Closed for the year', D(2026, 12, 1), D(2027, 12, 1))
    with pytest.raises(ss.ScheduleError, match='No free slot'):
        ss.create_proposal(_job(session), today=TODAY)


def test_editing_the_dates_or_ticking_done_retires_pending_proposals(session, clean):
    b, job = _setup_clash(session)
    p = ss.create_proposal(job, today=TODAY)
    edit_service.update_job(job, {'starts_at': '2026-12-15 10:00', 'ends_at': '2026-12-15 12:00'})
    session.refresh(p)
    assert p.state == 'superseded'
    p2 = ss.create_proposal(job, today=TODAY)
    edit_service.update_job(job, {'done': True})
    session.refresh(p2)
    assert p2.state == 'superseded'


def test_bulk_recommend_only_clashing_items_in_range_and_skips_done_pending_and_hidden_trades(session, clean):
    b, clashing = _setup_clash(session)
    _job(session, 'FREE', building=b, start=D(2026, 12, 9, 10), end=D(2026, 12, 9, 12))        # no clash
    _job(session, 'FAR', building=b, start=D(2027, 3, 1, 10), end=D(2027, 3, 1, 12))
    _ev(session, 'Wide', D(2027, 3, 1, 8), D(2027, 3, 1, 18), b)
    _job(session, 'DONE', building=b, start=D(2026, 12, 7, 10), end=D(2026, 12, 7, 12), done=True)
    _job(session, 'HIDDEN', building=b, trade='fire', start=D(2026, 12, 7, 11), end=D(2026, 12, 7, 12))   # switched off
    counts = ss.bulk_recommend(14, today=TODAY)
    assert counts == {'created': 1, 'no_clash': 1, 'no_slot': 0, 'already_pending': 0}
    assert ScheduleProposal.query.filter_by(state='pending').one().job_id == clashing.id
    assert ss.bulk_recommend(14, today=TODAY)['already_pending'] == 1
    assert ss.bulk_recommend(14, only_clashing=False, today=TODAY)['created'] == 1              # now includes FREE


# --- operations import --------------------------------------------------------------------------------
def test_operations_csv_import_matches_buildings_dedupes_and_reports_bad_rows(session, clean):
    b = _b(session, 'Block 2')
    session.commit()                                  # a dry run rolls back anything not yet committed
    csv = ('title,starts_at,ends_at,location,notes\n'
           'Tenant fair,2026-12-12 10:00,2026-12-12 14:00,Block 2 lobby,\n'
           'Power outage,2026-12-13 00:00,2026-12-13 06:00,,Whole site\n'
           ',2026-12-14 10:00,,Block 2,\n'
           'No end,2026-12-14 10:00,,Block 2,\n'
           'Backwards,2026-12-15 12:00,2026-12-15 10:00,Block 2,\n')
    dry = ops_service.import_csv(csv, dry_run=True)
    assert (dry.created, [line for line, _ in dry.skipped]) == (3, [4, 6]) and OperationalEvent.query.count() == 0
    res = ops_service.import_csv(csv)
    assert res.created == 3
    fair = OperationalEvent.query.filter_by(title='Tenant fair').one()
    assert fair.building_id == b.id and OperationalEvent.query.filter_by(title='Power outage').one().building_id is None
    assert OperationalEvent.query.filter_by(title='No end').one().ends_at == D(2026, 12, 14, 11)      # defaults to 1 hour
    again = ops_service.import_csv(csv)
    assert (again.created, again.updated) == (0, 3) and OperationalEvent.query.count() == 3
    assert 'missing required column' in ops_service.import_csv('foo,bar\n1,2\n').skipped[0][1]
