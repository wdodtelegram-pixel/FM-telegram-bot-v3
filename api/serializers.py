"""JSON shapes for the website. Datetimes are ISO strings in the data's own (local, naive) time."""

from core import config
from core.fm import catalog


def iso(value):
    return value.isoformat() if value else None


def assignee(member):
    return {'id': member.id, 'name': member.display_name, 'tier': member.tier} if member else None


def etype(t):
    return {'id': t.id, 'key': t.key, 'name': t.name, 'emoji': t.emoji, 'blurb': t.blurb,
            'sort_order': t.sort_order, 'active': t.active} if t else None


def scheduled(job):
    from core.models import EquipmentType
    t = EquipmentType.query.get(job.equipment_type_id) if job.equipment_type_id else None
    return {
        'id': job.id, 'job_ref': job.job_ref, 'type': etype(t), 'category': job.category,
        'description': job.description, 'location': job.location,
        'frequency': job.frequency, 'zone': job.zone, 'area': job.landscape_area.name if job.landscape_area else None, 'building': job.building.name if job.building else None,
        'starts_at': iso(job.starts_at), 'ends_at': iso(job.ends_at),
        'estimated_completion': iso(job.estimated_completion), 'due_date': iso(job.due_date),
        'done': bool(job.done), 'done_at': iso(job.done_at),
        'schedule_note': job.schedule_note, 'assignee': assignee(job.assignee),
    }


def ops_event(e):
    return {'id': e.id, 'source': e.source, 'title': e.title, 'starts_at': iso(e.starts_at), 'ends_at': iso(e.ends_at),
            'location': e.location_text, 'building': e.building.name if e.building else None,
            'site_wide': e.building_id is None, 'notes': e.notes}


def proposal(p):
    job = p.job
    return {'id': p.id, 'state': p.state, 'created_at': iso(p.created_at), 'decided_at': iso(p.decided_at),
            'decided_by': p.decided_by.display_name if getattr(p, 'decided_by', None) else None,
            'current_start': iso(p.current_start), 'current_end': iso(p.current_end),
            'alternatives': p.alternatives, 'clashes': p.clashes,
            'chosen_start': iso(p.chosen_start), 'chosen_end': iso(p.chosen_end),
            'job': {'id': job.id, 'job_ref': job.job_ref, 'description': job.description, 'location': job.location,
                    'building': job.building.name if job.building else None, 'category': job.category,
                    'zone': job.zone, 'frequency': job.frequency}}


def major(project):
    return {
        'id': project.id, 'ref': project.ref, 'title': project.title, 'scope': project.scope,
        'contractor': project.contractor, 'building': project.building.name if project.building else None,
        'starts_at': iso(project.starts_at), 'ends_at': iso(project.ends_at), 'notes': project.notes,
        'phase': project.phase(config.today()), 'assignee': assignee(project.assignee),
    }


def defect(d, with_detail=False):
    from core.models import EquipmentType, MaintenanceJob, Defect, DefectComment
    t = EquipmentType.query.get(d.equipment_type_id) if d.equipment_type_id else None
    job = MaintenanceJob.query.get(d.maintenance_job_id) if d.maintenance_job_id else None
    out = {
        'id': d.id, 'title': d.title, 'description': d.description, 'status': d.status,
        'priority': d.priority, 'kind': d.kind, 'type': etype(t), 'location': d.location,
        'specific_equipment': d.specific_equipment, 'occurred_at': iso(d.occurred_at),
        'created_at': iso(d.created_at), 'updated_at': iso(d.updated_at),
        'reporter': d.reporter_label, 'reported_via_bot': d.bot_reporter_id is not None,
        'scheduled_job': {'id': job.id, 'job_ref': job.job_ref, 'description': job.description} if job else None,
        'merged_into_id': d.merged_into_id,
        'merged_count': Defect.query.filter_by(merged_into_id=d.id).count(),
        'building': d.building.name if d.building else None,
        'assignee': assignee(d.assignee),
    }
    if with_detail:
        out['comments'] = [{'id': c.id, 'text': c.initial_report, 'created_at': iso(c.created_at)}
                           for c in DefectComment.query.filter_by(defect_id=d.id)
                           .order_by(DefectComment.id).all() if c.initial_report]
        out['merged_reports'] = [
            {'id': m.id, 'description': m.description, 'reporter': m.reporter_label,
             'occurred_at': iso(m.occurred_at)}
            for m in Defect.query.filter_by(merged_into_id=d.id).order_by(Defect.id).all()]
        out['has_image'] = bool(d.initial_report_image)
    return out
