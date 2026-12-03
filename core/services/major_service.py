"""
Major maintenance projects (overhauls, replacements, refurbishments).

Kept apart from routine preventive maintenance: a separate table, never counted in the routine
dashboard, overdue list, calendar or event query. There is no status and no tick: the dates decide
the phase (upcoming, ongoing, finished; see MajorMaintenance.phase). There is no budget field.

Edits, adds and deletes come from the website (API); the bot only reads. Problems raise EditError
with a message that is safe to show. The caller commits.
"""

import csv
import datetime
import io
import re

from sqlalchemy import and_, or_

from core import config, importer
from core.db import db
from core.models import MajorMaintenance
from core.services import assignment_service
from core.services.edit_service import EditError, _text, _when

PHASES = ('ongoing', 'upcoming', 'finished')

COLUMN_ALIASES = {
    'ref': ('ref', 'project ref', 'id', 'reference', 'job_ref'),
    'title': ('title', 'project', 'project name', 'name'),
    'scope': ('scope', 'description', 'scope of work', 'works'),
    'contractor': ('contractor', 'vendor', 'company'),
    'building': ('building', 'block', 'site'),
    'starts_at': ('starts_at', 'start', 'start date', 'from', 'date'),
    'ends_at': ('ends_at', 'end', 'end date', 'to', 'completion'),
    'notes': ('notes', 'note', 'remarks'),
}
REQUIRED = ('title', 'starts_at')


def phase_filter(phase, today=None):
    """SQL filter for 'upcoming' | 'ongoing' | 'finished', matching MajorMaintenance.phase()."""
    today = today or config.today()
    day_start = datetime.datetime.combine(today, datetime.time())
    next_day = day_start + datetime.timedelta(days=1)
    M = MajorMaintenance
    if phase == 'upcoming':
        return M.starts_at >= next_day
    if phase == 'finished':
        return and_(M.ends_at.isnot(None), M.ends_at < day_start)
    if phase == 'ongoing':
        return and_(M.starts_at < next_day, or_(M.ends_at.is_(None), M.ends_at >= day_start))
    raise EditError(f'Phase must be one of: {", ".join(PHASES)}.')


def list_projects(phase=None, member_id=None, building_id=None, search=None, today=None, limit=None):
    """Projects, soonest start first. Every filter is optional."""
    q = MajorMaintenance.query
    if phase:
        q = q.filter(phase_filter(phase, today))
    if member_id:
        q = q.filter(MajorMaintenance.assigned_member_id == member_id)
    if building_id:
        q = q.filter(MajorMaintenance.building_id == building_id)
    if search:
        like = f'%{search.strip()}%'
        q = q.filter(or_(MajorMaintenance.title.ilike(like), MajorMaintenance.scope.ilike(like),
                         MajorMaintenance.contractor.ilike(like), MajorMaintenance.ref.ilike(like)))
    q = q.order_by(MajorMaintenance.starts_at.asc(), MajorMaintenance.ref.asc())
    if limit:
        q = q.limit(limit)
    return q.all()


def next_ref():
    nums = [int(m.group(1)) for (ref,) in db.session.query(MajorMaintenance.ref).all()
            if (m := re.match(r'^MAJ-(\d+)$', ref))]
    return f'MAJ-{(max(nums) + 1 if nums else 1):03d}'


def _apply(project, data, creating):
    if 'title' in data or creating:
        value = _text(data, 'title')
        if not value:
            raise EditError('The project name cannot be empty.')
        project.title = value
    for key in ('scope', 'contractor', 'notes'):
        if key in data:
            setattr(project, key, _text(data, key) or None)
    if 'building' in data:
        building = importer.get_or_create_building(_text(data, 'building'))
        project.building_id = building.id if building else None
    if 'starts_at' in data or creating:
        starts = _when(data, 'starts_at', 'the start')
        if starts is None:
            raise EditError('A start date is required.')
        project.starts_at = starts
    if 'ends_at' in data:
        project.ends_at = _when(data, 'ends_at', 'the end')
    if project.ends_at and project.ends_at < project.starts_at:
        raise EditError('The end is before the start.')


def create_project(data):
    ref = _text(data, 'ref')
    if ref and MajorMaintenance.query.filter_by(ref=ref).first():
        raise EditError(f'A project with reference {ref} already exists.')
    project = MajorMaintenance(ref=ref or next_ref())
    _apply(project, data, creating=True)
    db.session.add(project)
    db.session.flush()
    if data.get('assignee_id') not in (None, ''):
        assignment_service.assign('major', project, data['assignee_id'])
    return project


def update_project(project, data):
    _apply(project, data, creating=False)
    if 'assignee_id' in data:
        assignment_service.assign('major', project, data['assignee_id'])
    project.updated_at = datetime.datetime.utcnow()
    db.session.flush()
    return project


def delete_project(project):
    assignment_service.clear_alert_log('major', project.id)
    db.session.delete(project)
    db.session.flush()


# --- CSV import ---------------------------------------------------------------
def import_csv(source, dry_run=False):
    """
    Import projects from a CSV (path, open file or text). Columns: ref, title, scope, contractor,
    building, starts_at, ends_at, notes (aliases accepted). Rows with an existing ref update that
    project. Bad rows are skipped with their line number and reason. Nothing is saved on a dry run.
    """
    result = importer.ImportResult(dry_run=dry_run)
    reader = csv.DictReader(io.StringIO(importer.read_source(source)))
    mapping = importer._map_headers(reader.fieldnames, COLUMN_ALIASES)
    missing = [c for c in REQUIRED if c not in mapping.values()]
    if missing:
        result.skipped.append((1, f'missing required column(s): {", ".join(missing)}'))
        return result

    for line_no, raw in enumerate(reader, start=2):
        if not any((v or '').strip() for v in raw.values()):
            continue
        row = {canonical: (raw.get(name) or '').strip() for name, canonical in mapping.items()}
        try:
            with db.session.begin_nested():
                existing = MajorMaintenance.query.filter_by(ref=row['ref']).first() if row.get('ref') else None
                if existing is None:
                    create_project(row)
                    result.created += 1
                else:
                    update_project(existing, row)
                    result.updated += 1
        except EditError as exc:
            result.skipped.append((line_no, str(exc)))

    if dry_run:
        db.session.rollback()
    else:
        db.session.commit()
    return result
