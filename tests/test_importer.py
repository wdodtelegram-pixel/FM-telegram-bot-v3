import datetime

from core import equipment
from core.importer import import_csv, parse_datetime
from core.models import Building, MaintenanceJob

HEADER = 'job_ref,category,description,location,frequency,starts_at,ends_at\n'


def test_imports_rows_with_timeline_frequency_and_event_category(session):
    res = import_csv(HEADER +
                     'IMP-1,ACMV,Replace filters,Level 3,Monthly,2026-11-02 09:00,2026-11-02 17:30\n'
                     'IMP-2,Event,Annual fire drill,Lobby,,05/12/2026 10:00,05/12/2026 11:00\n')
    assert (res.created, res.updated, res.skipped) == (2, 0, [])
    j = MaintenanceJob.query.filter_by(job_ref='IMP-1').one()
    assert j.category == 'ACMV' and j.equipment_type_id and j.frequency == 'Monthly' and not j.done
    assert j.starts_at == datetime.datetime(2026, 11, 2, 9, 0) and j.ends_at.hour == 17
    assert j.estimated_completion == datetime.date(2026, 11, 2)
    e = MaintenanceJob.query.filter_by(job_ref='IMP-2').one()
    assert e.category == 'Event' and e.starts_at == datetime.datetime(2026, 12, 5, 10, 0) and e.frequency is None


def test_frequency_is_normalised_and_unknown_ones_are_refused(session):
    res = import_csv(HEADER +
                     'F-1,ACMV,A,L1,annually,2026-11-01,\nF-2,ACMV,B,L1,Every 3 months,2026-11-01,\n'
                     'F-3,ACMV,C,L1,whenever,2026-11-01,\n')
    assert res.created == 2 and [line for line, _ in res.skipped] == [4] and 'unknown frequency' in res.skipped[0][1]
    assert MaintenanceJob.query.filter_by(job_ref='F-1').one().frequency == 'Yearly'
    assert MaintenanceJob.query.filter_by(job_ref='F-2').one().frequency == 'Quarterly'


def test_landscaping_needs_a_zone_and_zones_are_one_to_four(session):
    res = import_csv('job_ref,category,description,location,zone\n'
                     'L-1,Landscaping,Mow lawn,Podium,Zone 2\nL-2,Landscaping,Prune,Podium,\n'
                     'L-3,Landscaping,Water,Podium,9\nL-4,ACMV,Filter,Roof,3\n')
    assert res.created == 2 and [line for line, _ in res.skipped] == [3, 4]
    assert 'need a zone' in res.skipped[0][1] and 'unknown zone' in res.skipped[1][1]
    assert MaintenanceJob.query.filter_by(job_ref='L-1').one().zone == 2


def test_building_is_matched_case_insensitively_or_created(session):
    import_csv('job_ref,category,description,location,building\nB-1,ACMV,A,Roof,Block 2\nB-2,ACMV,B,Roof,block 2\nB-3,ACMV,C,Roof,Block 3\n')
    one, two, three = (MaintenanceJob.query.filter_by(job_ref=r).one() for r in ('B-1', 'B-2', 'B-3'))
    assert one.building_id == two.building_id != three.building_id
    assert Building.query.filter_by(name='Block 2').count() == 1


def test_old_files_still_import_type_and_next_job_are_ignored_and_completed_becomes_done(session):
    res = import_csv('job_ref,category,description,location,maintenance_type,status,next_job_date\n'
                     'OLD-1,ACMV,Done one,L1,Preventive,Completed,2027-01-01\nOLD-2,ACMV,Open one,L1,Corrective,In Progress,2027-01-01\n')
    assert (res.created, res.skipped) == (2, [])
    one, two = (MaintenanceJob.query.filter_by(job_ref=r).one() for r in ('OLD-1', 'OLD-2'))
    assert one.done and not two.done
    assert one.status is None and one.maintenance_type is None and one.frequency is None


def test_a_removed_trade_cannot_be_imported_into(session):
    res = import_csv('category,description,location\nElectrical,Test,L1\n')
    assert res.created == 0 and 'unknown equipment type' in res.skipped[0][1]


def test_reimport_updates_instead_of_duplicating(session):
    import_csv(HEADER + 'UPD-1,Lift,Inspect,B1,,2026-11-03,\n')
    res = import_csv(HEADER + 'UPD-1,Lift,Inspect and lubricate,B1,,2026-11-04,\n')
    assert (res.created, res.updated) == (0, 1)
    assert MaintenanceJob.query.filter_by(job_ref='UPD-1').count() == 1
    assert MaintenanceJob.query.filter_by(job_ref='UPD-1').one().description == 'Inspect and lubricate'


def test_bad_rows_are_skipped_with_line_and_reason_and_good_rows_still_load(session):
    res = import_csv(HEADER +
                     'BAD-1,Hovercraft,Fix,L1,,2026-11-01,\n'
                     'BAD-2,ACMV,Fix,L1,,not-a-date,\n'
                     'BAD-3,ACMV,Fix,L1,,2026-11-05 10:00,2026-11-05 09:00\n'
                     'GOOD-1,ACMV,Fix,L1,,2026-11-01,\n'
                     'BAD-4,ACMV,,L1,,2026-11-01,\n')
    assert res.created == 1 and [line for line, _ in res.skipped] == [2, 3, 4, 6]
    assert 'unknown equipment type' in res.skipped[0][1] and 'end is before start' in res.skipped[2][1]
    assert MaintenanceJob.query.filter_by(job_ref='GOOD-1').count() == 1
    assert MaintenanceJob.query.filter_by(job_ref='BAD-1').count() == 0


def test_missing_required_column_refuses_the_file(session):
    res = import_csv('job_ref,description\nX-1,Fix\n')
    assert res.created == 0 and 'missing required column' in res.skipped[0][1]


def test_dry_run_saves_nothing(session):
    res = import_csv(HEADER + 'DRY-1,ACMV,Fix,L1,,2026-11-01,\n', dry_run=True)
    assert res.created == 1 and MaintenanceJob.query.filter_by(job_ref='DRY-1').count() == 0


def test_flexible_headers_and_generated_refs(session):
    res = import_csv('Equipment Type,Job Description,Area,Start Date\nLift,Flush tank,Roof,2026-11-09\n')
    assert res.created == 1
    ref = MaintenanceJob.query.filter(MaintenanceJob.description == 'Flush tank').one().job_ref
    assert ref.startswith('LIFT-')


def test_free_text_dates_are_kept_as_a_note(session):
    import_csv('category,description,location,estimated_completion\nACMV,Overhaul,Plant,TBC\n')
    assert MaintenanceJob.query.filter_by(description='Overhaul').one().schedule_note == 'TBC'


def test_parse_datetime_formats():
    assert parse_datetime('2026-01-05 14:30') == datetime.datetime(2026, 1, 5, 14, 30)
    assert parse_datetime('Week 3 January 2026') == datetime.datetime(2026, 1, 15)
    assert parse_datetime('') is None and parse_datetime('-') is None and parse_datetime('soon') is None
