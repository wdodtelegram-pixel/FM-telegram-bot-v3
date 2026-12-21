"""The Dashboard's Data tab: every store as a flat sheet (columns and rows) for the Excel-style grid. Read-only."""
from flask import Blueprint, jsonify

from api import auth as authn
from api import serializers as ser
from api.app import ApiError
from core.models import Defect, MajorMaintenance, MaintenanceJob, OperationalEvent
from core.services import change_log_service

bp = Blueprint('data', __name__)
CAP = 5000

# (key, label, type): text | number | date | datetime | bool | minutes. A column with few distinct values gets a dropdown filter.
SHEETS = {
    'scheduled': ('Scheduled & events', '/scheduled', [
        ('job_ref', 'Ref', 'text'), ('category', 'Type', 'text'), ('description', 'Description', 'text'),
        ('location', 'Location', 'text'), ('building', 'Building', 'text'), ('zone', 'Zone', 'number'),
        ('frequency', 'Frequency', 'text'), ('starts_at', 'Start', 'datetime'), ('ends_at', 'End', 'datetime'),
        ('done', 'Done', 'bool'), ('assignee', 'Assigned to', 'text'), ('schedule_note', 'Note', 'text')]),
    'operations': ('Operations calendar', '/operations', [
        ('title', 'Event', 'text'), ('starts_at', 'Start', 'datetime'), ('ends_at', 'End', 'datetime'),
        ('location', 'Location', 'text'), ('building', 'Building', 'text'), ('site_wide', 'Site-wide', 'bool'),
        ('source', 'Source', 'text'), ('notes', 'Notes', 'text')]),
    'defects': ('Defect reports', '/defects', [
        ('id', 'No.', 'number'), ('title', 'Title', 'text'), ('status', 'Status', 'text'), ('priority', 'Priority', 'text'),
        ('kind', 'Kind', 'text'), ('type', 'Type', 'text'), ('building', 'Building', 'text'), ('location', 'Location', 'text'),
        ('specific_equipment', 'Equipment', 'text'), ('occurred_at', 'Happened', 'datetime'), ('reporter', 'Reported by', 'text'),
        ('assignee', 'Assigned to', 'text'), ('merged_count', 'Merged reports', 'number')]),
    'major': ('Major maintenance', '/major', [
        ('ref', 'Ref', 'text'), ('title', 'Project', 'text'), ('scope', 'Scope', 'text'), ('contractor', 'Contractor', 'text'),
        ('building', 'Building', 'text'), ('starts_at', 'Start', 'datetime'), ('ends_at', 'End', 'datetime'),
        ('phase', 'Phase', 'text'), ('assignee', 'Assigned to', 'text'), ('notes', 'Notes', 'text')]),
    'landscaping': ('Landscaping visits', '/scheduled', [
        ('job_ref', 'Ref', 'text'), ('zone', 'Zone', 'number'), ('area', 'Area', 'text'), ('description', 'Work', 'text'),
        ('starts_at', 'Start', 'datetime'), ('ends_at', 'End', 'datetime'), ('done', 'Done', 'bool'),
        ('assignee', 'Assigned to', 'text')]),
    'changes': ('Date changes', '/review', [
        ('accepted_at', 'Accepted', 'datetime'), ('job_ref', 'Ref', 'text'), ('description', 'Description', 'text'),
        ('category', 'Type', 'text'), ('building', 'Building', 'text'), ('location', 'Location', 'text'),
        ('old_start', 'Old start', 'datetime'), ('old_end', 'Old end', 'datetime'),
        ('new_start', 'New start', 'datetime'), ('new_end', 'New end', 'datetime'),
        ('moved_minutes', 'Moved by', 'minutes'), ('clash_avoided', 'Clash avoided', 'text'),
        ('slot', 'Slot', 'text'), ('accepted_by', 'Accepted by', 'text'), ('done', 'Done', 'bool')]),
}


def _rows(sheet):
    """(rows, truncated). Each row is a flat dict of the sheet's column keys, plus `_link` for the Open link."""
    if sheet in ('scheduled', 'landscaping'):
        q = MaintenanceJob.query
        if sheet == 'landscaping':
            q = q.filter(MaintenanceJob.landscape_area_id.isnot(None))
        jobs = q.order_by(MaintenanceJob.starts_at.asc().nullslast(), MaintenanceJob.job_ref).limit(CAP + 1).all()
        out = []
        for j in jobs:
            r = ser.scheduled(j)
            r['assignee'] = r['assignee']['name'] if r['assignee'] else None
            r['_link'] = f"/scheduled?q={j.job_ref}"
            out.append(r)
    elif sheet == 'operations':
        events = OperationalEvent.query.order_by(OperationalEvent.starts_at.desc()).limit(CAP + 1).all()
        out = [{**ser.ops_event(e), '_link': '/operations'} for e in events]
    elif sheet == 'defects':
        defects = (Defect.query.filter(Defect.deleted_at.is_(None), Defect.merged_into_id.is_(None))
                   .order_by(Defect.id.desc()).limit(CAP + 1).all())
        out = []
        for d in defects:
            r = ser.defect(d)
            r['type'] = r['type']['name'] if r['type'] else None
            r['assignee'] = r['assignee']['name'] if r['assignee'] else None
            r['_link'] = '/defects'
            out.append(r)
    elif sheet == 'major':
        projects = MajorMaintenance.query.order_by(MajorMaintenance.starts_at.desc()).limit(CAP + 1).all()
        out = []
        for p in projects:
            r = ser.major(p)
            r['assignee'] = r['assignee']['name'] if r['assignee'] else None
            r['_link'] = '/major'
            out.append(r)
    else:                                                          # changes
        out = []
        for r in change_log_service.accepted_changes(limit=CAP + 1):
            row = {k: (v.isoformat() if hasattr(v, 'isoformat') else v) for k, v in r.items()}
            row['_link'] = f"/scheduled?q={r['job_ref']}"
            out.append(row)
    return out[:CAP], len(out) > CAP


@bp.get('/data/<sheet>')
@authn.require_master
def sheet_data(sheet):
    if sheet not in SHEETS:
        raise ApiError('Unknown sheet. Use one of: ' + ', '.join(SHEETS), 404)
    title, link, columns = SHEETS[sheet]
    rows, truncated = _rows(sheet)
    return jsonify({'sheet': sheet, 'title': title, 'open_label': 'Open',
                    'columns': [{'key': k, 'label': l, 'type': t} for k, l, t in columns],
                    'rows': rows, 'total': len(rows), 'truncated': truncated, 'cap': CAP})


@bp.get('/data')
@authn.require_master
def sheets():
    return jsonify({'sheets': [{'key': k, 'title': v[0]} for k, v in SHEETS.items()]})
