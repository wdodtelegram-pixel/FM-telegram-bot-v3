"""
Editing, adding and deleting scheduled items and defects (the website's write path).

Only the keys present in `data` change, so a form can send just what it edited. Empty
text clears an optional field. Every problem raises EditError with a message that is
safe to show the person. The caller commits.
"""

import datetime

from core import importer
from core.db import db
from core.equipment import get_by_key_or_name
from core.fm import catalog
from core.fm.date_utils import week_string_to_date
from core.models import Defect, DefectComment, EquipmentType, MaintenanceJob
from core.services import assignment_service

DEFECT_STATUSES = ('Open', 'Reviewed', 'Ongoing', 'Done', 'Completed')
DEFECT_PRIORITIES = ('low', 'medium', 'high')


class EditError(ValueError):
    """A message safe to show the person editing."""


def _text(data, key):
    return (data.get(key) or '').strip() if isinstance(data.get(key), str) or data.get(key) is None \
        else str(data.get(key)).strip()


def _type(value):
    etype = get_by_key_or_name(value)
    if etype is None or not etype.active:
        raise EditError(f'Unknown equipment type "{value}".')
    return etype


def _when(data, key, label):
    raw = _text(data, key)
    if not raw:
        return None
    parsed = importer.parse_datetime(raw)
    if parsed is None:
        raise EditError(f'Cannot read {label} "{raw}". Use a date and time like 2026-12-03 09:00.')
    return parsed


def _day(data, key, label):
    raw = _text(data, key)
    if not raw:
        return None
    parsed = week_string_to_date(raw)
    if parsed is None:
        raise EditError(f'Cannot read {label} "{raw}". Use a date like 2026-12-03.')
    return parsed


# --- scheduled items --------------------------------------------------------
def _apply_job(job, data, creating, by_member_id=None):
    if 'category' in data or creating:
        etype = _type(_text(data, 'category'))
        job.category, job.equipment_type_id = etype.name, etype.id
    for key, label in (('description', 'The description'), ('location', 'The location')):
        if key in data or creating:
            value = _text(data, key)
            if not value:
                raise EditError(f'{label} cannot be empty.')
            setattr(job, key, value)
    if 'frequency' in data:
        raw = _text(data, 'frequency')
        value = catalog.canonical_frequency(raw) if raw else None
        if raw and value is None:
            raise EditError(f'Frequency must be one of: {", ".join(catalog.FREQUENCIES)}.')
        job.frequency = value
    if 'zone' in data:
        try:
            job.zone = catalog.parse_zone(data.get('zone'))
        except ValueError as exc:
            raise EditError(str(exc).capitalize() + '.')
    if 'building' in data:
        building = importer.get_or_create_building(_text(data, 'building'))
        job.building_id = building.id if building else None
    if 'starts_at' in data:
        job.starts_at = _when(data, 'starts_at', 'the start')
    if 'ends_at' in data:
        job.ends_at = _when(data, 'ends_at', 'the end')
    if job.starts_at and job.ends_at and job.ends_at < job.starts_at:
        raise EditError('The end is before the start.')
    if 'estimated_completion' in data:
        job.estimated_completion = _day(data, 'estimated_completion', 'the due date')
    elif 'ends_at' in data and job.ends_at:
        job.estimated_completion = job.ends_at.date()          # the due date follows the end
    if 'schedule_note' in data:
        job.schedule_note = _text(data, 'schedule_note') or None
    if 'done' in data:
        done = bool(data['done'])
        if done != bool(job.done):
            job.done = done
            job.done_at = datetime.datetime.utcnow() if done else None
            job.done_by_member_id = by_member_id if done else None

    if job.id and any(k in data for k in ('starts_at', 'ends_at', 'estimated_completion', 'done', 'building')):
        from core.services import schedule_service        # pending proposals were made for the old dates
        schedule_service.supersede_pending(job.id)

    etype = EquipmentType.query.get(job.equipment_type_id) if job.equipment_type_id else None
    if etype is not None and etype.key == catalog.ZONE_CATEGORY_KEY and not job.zone:
        raise EditError('Landscaping items need a zone (1, 2, 3 or 4).')


def create_job(data, by_member_id=None):
    ref = _text(data, 'job_ref')
    if not ref:
        etype = _type(_text(data, 'category'))
        ref = importer._next_ref(etype.key)
    elif MaintenanceJob.query.filter_by(job_ref=ref).first():
        raise EditError(f'A scheduled item with reference {ref} already exists.')
    job = MaintenanceJob(job_ref=ref)
    _apply_job(job, data, creating=True, by_member_id=by_member_id)
    if job.estimated_completion is None and job.ends_at:
        job.estimated_completion = job.ends_at.date()
    db.session.add(job)
    db.session.flush()
    if data.get('assignee_id') not in (None, ''):
        assignment_service.assign('job', job, data['assignee_id'])
    return job


def update_job(job, data, by_member_id=None):
    _apply_job(job, data, creating=False, by_member_id=by_member_id)
    if 'assignee_id' in data:
        assignment_service.assign('job', job, data['assignee_id'])
    db.session.flush()
    return job


def delete_job(job):
    linked = Defect.query.filter(Defect.maintenance_job_id == job.id, Defect.deleted_at.is_(None)).count()
    if linked:
        raise EditError(f'{linked} defect report(s) are linked to {job.job_ref}. '
                        'Delete or edit those first, or mark this item Completed instead.')
    assignment_service.clear_alert_log('job', job.id)
    db.session.delete(job)
    db.session.flush()


# --- defects -----------------------------------------------------------------
def update_defect(defect, data):
    if 'title' in data:
        value = _text(data, 'title')
        if not value:
            raise EditError('The title cannot be empty.')
        defect.title = value
    if 'description' in data:
        value = _text(data, 'description')
        if not value:
            raise EditError('The description cannot be empty.')
        defect.description = value
    if 'status' in data:
        value = _text(data, 'status')
        if value not in DEFECT_STATUSES:
            raise EditError(f'Status must be one of: {", ".join(DEFECT_STATUSES)}.')
        if value != defect.status:
            db.session.add(DefectComment(defect_id=defect.id,
                                         initial_report=f'Status changed from {defect.status} to {value} (website).'))
        defect.status = value
    if 'priority' in data:
        value = _text(data, 'priority').lower()
        if value not in DEFECT_PRIORITIES:
            raise EditError('Priority must be low, medium or high.')
        defect.priority = value
    if 'location' in data:
        defect.location = _text(data, 'location') or None
    if 'specific_equipment' in data:
        defect.specific_equipment = _text(data, 'specific_equipment') or None
    if 'category' in data:
        raw = _text(data, 'category')
        defect.equipment_type_id = _type(raw).id if raw else None
    if 'occurred_at' in data:
        defect.occurred_at = _when(data, 'occurred_at', 'the time it happened')
    if 'assignee_id' in data:
        assignment_service.assign('defect', defect, data['assignee_id'])
    defect.updated_at = datetime.datetime.utcnow()
    db.session.flush()
    return defect


def delete_defect(defect):
    """Soft delete: the row stays in the database (deleted_at), and reports added to it stand alone again."""
    for child in Defect.query.filter_by(merged_into_id=defect.id).all():
        child.merged_into_id = None
    defect.deleted_at = datetime.datetime.utcnow()
    assignment_service.clear_alert_log('defect', defect.id)
    db.session.flush()
