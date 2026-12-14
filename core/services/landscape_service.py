"""
Landscaping: the areas of the contract and their monthly visits.

An area (zone 1-4) is visited once a month in a fixed week. "Week 2" means the 2nd Monday of the month: the
contractor's schedule counts weeks on a 4-4-5 calendar that cannot be derived exactly, so the visit gets a Monday
and the person editing can move it. Each visit is an ordinary scheduled Landscaping item, so it shows up in
Upcoming, Telegram, clash checks and Google like everything else.
"""
import csv
import datetime
import io

from sqlalchemy import func

from core import config
from core.db import db
from core.fm import catalog
from core.models import LandscapeArea, MaintenanceJob
from core.services import edit_service

MONTH_NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
VISIT_START, VISIT_END = datetime.time(8, 0), datetime.time(18, 0)


class LandscapeError(ValueError):
    """A message safe to show the person editing."""


# --- dates -----------------------------------------------------------------------------------------------
def nth_monday(year, month, n):
    """The n-th Monday of the month (a 5th that does not exist gives the last Monday)."""
    first = datetime.date(year, month, 1)
    day = first + datetime.timedelta(days=(0 - first.weekday()) % 7 + 7 * (n - 1))
    return day if day.month == month else day - datetime.timedelta(days=7)


def parse_month(value, default=None):
    """(year, month) from 'YYYY-MM'; the default (a date) when blank."""
    text = (value or '').strip()
    if not text:
        base = default or config.today()
        return base.year, base.month
    try:
        year, month = text.split('-')[:2]
        year, month = int(year), int(month)
        if 1 <= month <= 12 and 2000 <= year <= 2100:
            return year, month
    except ValueError:
        pass
    raise LandscapeError('Use a month like 2026-12.')


def month_list(start, count):
    """[(year, month), ...] for `count` months from `start` (year, month)."""
    year, month = start
    out = []
    for _ in range(count):
        out.append((year, month))
        month += 1
        if month > 12:
            year, month = year + 1, 1
    return out


def label(ym):
    return f'{MONTH_NAMES[ym[1] - 1]}-{str(ym[0])[2:]}'


def visit_ref(area, ym):
    return f'LS-{area.id:03d}-{ym[0]}{ym[1]:02d}'


# --- areas -----------------------------------------------------------------------------------------------
def _clean(data, creating):
    out = {}
    if 'zone' in data or creating:
        try:
            zone = catalog.parse_zone(data.get('zone'))
        except ValueError as exc:
            raise LandscapeError(str(exc).capitalize() + '.')
        if zone is None:
            raise LandscapeError('Choose a zone (1, 2, 3 or 4).')
        out['zone'] = zone
    if 'name' in data or creating:
        name = str(data.get('name') or '').strip()
        if not name:
            raise LandscapeError('The area needs a name.')
        out['name'] = name[:120]
    if 'tasks' in data:
        out['tasks'] = str(data.get('tasks') or '').strip() or None
    if 'week' in data or creating:
        try:
            week = int(str(data.get('week') or '1').strip())
        except ValueError:
            raise LandscapeError('The week must be 1, 2, 3, 4 or 5.')
        if not 1 <= week <= 5:
            raise LandscapeError('The week must be 1, 2, 3, 4 or 5.')
        out['week'] = week
    return out


def _next_sort(zone):
    last = db.session.query(func.max(LandscapeArea.sort_order)).filter(LandscapeArea.zone == zone).scalar()
    return (last or 0) + 1


def _name_taken(zone, name, except_id=None):
    q = LandscapeArea.query.filter(LandscapeArea.zone == zone, func.lower(LandscapeArea.name) == name.lower())
    if except_id:
        q = q.filter(LandscapeArea.id != except_id)
    return q.first() is not None


def create_area(data):
    values = _clean(data, True)
    if _name_taken(values['zone'], values['name']):
        raise LandscapeError(f'Zone {values["zone"]} already has an area called "{values["name"]}".')
    area = LandscapeArea(sort_order=_next_sort(values['zone']), **values)
    db.session.add(area)
    db.session.flush()
    return area


def update_area(area, data):
    values = _clean(data, False)
    zone, name = values.get('zone', area.zone), values.get('name', area.name)
    if ('zone' in values or 'name' in values) and _name_taken(zone, name, area.id):
        raise LandscapeError(f'Zone {zone} already has an area called "{name}".')
    if 'zone' in values and values['zone'] != area.zone:
        area.sort_order = _next_sort(values['zone'])
    for key, value in values.items():
        setattr(area, key, value)
    db.session.flush()
    return area


def delete_area(area):
    """The area goes; its visits stay as ordinary scheduled items (unlinked)."""
    db.session.delete(area)
    db.session.flush()


def list_areas():
    return LandscapeArea.query.order_by(LandscapeArea.zone, LandscapeArea.sort_order, LandscapeArea.id).all()


# --- importing areas -------------------------------------------------------------------------------------
_HEADERS = {'zone': 'zone', 'area': 'name', 'name': 'name', 'area name': 'name', 'tasks': 'tasks', 'task': 'tasks',
            'scope': 'tasks', 'work': 'tasks', 'week': 'week', 'week of month': 'week', 'visit week': 'week'}


def import_areas_csv(text, dry_run=False):
    """
    Columns: zone, area (or name), tasks, week. Rows are matched on zone + area name: existing ones are updated.
    Returns {'created', 'updated', 'skipped': [(line, reason)], 'dry_run'}; nothing is saved when dry_run is true.
    """
    reader = csv.DictReader(io.StringIO(text.lstrip('﻿')))
    mapping = {}
    for header in reader.fieldnames or []:
        key = _HEADERS.get((header or '').strip().lower())
        if key:
            mapping[header] = key
    missing = [c for c in ('zone', 'name') if c not in mapping.values()]
    result = {'created': 0, 'updated': 0, 'skipped': [], 'dry_run': dry_run}
    if missing:
        result['skipped'].append((1, 'missing required column(s): ' + ', '.join('area' if m == 'name' else m for m in missing)))
        return result
    for line, raw in enumerate(reader, start=2):
        row = {mapping[k]: (v or '').strip() for k, v in raw.items() if k in mapping}
        if not any(row.values()):
            continue
        try:
            values = _clean(row, True)
            existing = LandscapeArea.query.filter(LandscapeArea.zone == values['zone'],
                                                  func.lower(LandscapeArea.name) == values['name'].lower()).first()
            if existing is None:
                if 'tasks' not in row:
                    values['tasks'] = None
                db.session.add(LandscapeArea(sort_order=_next_sort(values['zone']), **values))
                result['created'] += 1
            else:
                for key in ('tasks', 'week'):
                    if key in row and (row[key] or key == 'week'):
                        setattr(existing, key, values.get(key, getattr(existing, key)))
                result['updated'] += 1
            db.session.flush()
        except LandscapeError as exc:
            result['skipped'].append((line, str(exc)))
    if dry_run:
        db.session.rollback()
    return result


# --- visits ----------------------------------------------------------------------------------------------
def generate_visits(start, months, include_past=False, area_ids=None, today=None, by_member_id=None):
    """
    Create the monthly visit items for every area (or the chosen ones). Safe to repeat: a visit that already exists
    (even if it was edited, moved or ticked) is left alone. Visits before today are skipped unless include_past.
    Returns {'created', 'existing', 'skipped_past'}.
    """
    today = today or config.today()
    if not 1 <= months <= 36:
        raise LandscapeError('Choose between 1 and 36 months.')
    areas = [a for a in list_areas() if not area_ids or a.id in area_ids]
    if not areas:
        raise LandscapeError('There are no landscaping areas yet. Import or add the areas first.')
    result = {'created': 0, 'existing': 0, 'skipped_past': 0}
    existing = {r[0] for r in db.session.query(MaintenanceJob.job_ref).filter(MaintenanceJob.job_ref.like('LS-%')).all()}
    for ym in month_list(start, months):
        for area in areas:
            monday = nth_monday(ym[0], ym[1], area.week)
            ref = visit_ref(area, ym)
            if ref in existing:
                result['existing'] += 1
                continue
            if monday < today and not include_past:
                result['skipped_past'] += 1
                continue
            friday = monday + datetime.timedelta(days=4)
            job = edit_service.create_job({
                'job_ref': ref, 'category': catalog.ZONE_CATEGORY_KEY, 'zone': area.zone, 'frequency': 'Monthly',
                'description': f'{area.name} ({area.tasks})' if area.tasks else area.name, 'location': area.name,
                'starts_at': f'{monday.isoformat()} {VISIT_START.strftime("%H:%M")}',
                'ends_at': f'{monday.isoformat()} {VISIT_END.strftime("%H:%M")}',
                'estimated_completion': friday.isoformat(),          # due by the end of that week
                'schedule_note': f'Week {area.week} visit, {label(ym)} (landscaping schedule)'}, by_member_id)
            job.landscape_area_id = area.id
            result['created'] += 1
    db.session.flush()
    return result


def grid(start, months, today=None):
    """
    The schedule as a grid: {'months': [{'key','label'}], 'areas': [{id, zone, name, tasks, week, cells: {key: cell}}]}.
    A cell is {'date', 'job_id', 'job_ref', 'state'} with state planned (no item yet), open, done or overdue.
    """
    today = today or config.today()
    cols = month_list(start, months)
    refs = {}
    for job in MaintenanceJob.query.filter(MaintenanceJob.landscape_area_id.isnot(None)).all():
        refs[job.job_ref] = job
    areas = []
    for area in list_areas():
        cells = {}
        for ym in cols:
            key = f'{ym[0]}-{ym[1]:02d}'
            job = refs.get(visit_ref(area, ym))
            planned = nth_monday(ym[0], ym[1], area.week)
            if job is None:
                cells[key] = {'date': planned.isoformat(), 'job_id': None, 'job_ref': None, 'state': 'planned'}
                continue
            date = (job.starts_at.date() if job.starts_at else job.due_date) or planned
            due = job.due_date or date
            state = 'done' if job.done else 'overdue' if due < today else 'open'
            cells[key] = {'date': date.isoformat(), 'job_id': job.id, 'job_ref': job.job_ref, 'state': state}
        areas.append({'id': area.id, 'zone': area.zone, 'name': area.name, 'tasks': area.tasks, 'week': area.week,
                      'visits': sum(1 for c in cells.values() if c['job_id']), 'cells': cells})
    return {'months': [{'key': f'{y}-{m:02d}', 'label': label((y, m))} for y, m in cols], 'areas': areas}
