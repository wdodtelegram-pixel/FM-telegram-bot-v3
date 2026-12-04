"""Clash checks, date recommendations and WDOD's review of them."""
from flask import Blueprint, g, jsonify, request

from api import auth as authn
from api import serializers as ser
from api.app import ApiError
from api.paging import paginate
from core import config
from core.db import db
from core.models import MaintenanceJob, ScheduleProposal
from core.services import calendar_sync, schedule_service
from core.services.edit_service import EditError

bp = Blueprint('proposals', __name__)


def _save(fn, *args, **kwargs):
    try:
        out = fn(*args, **kwargs)
        db.session.commit()
        calendar_sync.request_sync()
        return out
    except EditError as exc:
        db.session.rollback()
        raise ApiError(str(exc), 400)


def _job(job_id):
    job = MaintenanceJob.query.get(job_id)
    if job is None:
        raise ApiError('Not found', 404)
    return job


def _proposal(proposal_id):
    p = ScheduleProposal.query.get(proposal_id)
    if p is None:
        raise ApiError('Not found', 404)
    return p


def _iso(value):
    return value.isoformat() if value else None


@bp.get('/scheduled/<int:job_id>/clashes')
@authn.require_master
def job_clashes(job_id):
    job = _job(job_id)
    result = schedule_service.clashes_for(job)
    window = result['window']
    return jsonify({'clashes': result['clashes'], 'building_missing': result['building_missing'],
                    'window': {'start': _iso(window[0]), 'end': _iso(window[1])} if window else None,
                    'work_hours': config.work_settings()})


@bp.post('/scheduled/<int:job_id>/recommend')
@authn.require_master
def recommend(job_id):
    """Work out the next free dates for an item and put them in front of WDOD as a proposal."""
    job = _job(job_id)
    proposal = _save(schedule_service.create_proposal, job, g.member.id)
    return jsonify(ser.proposal(proposal)), 201


@bp.get('/proposals')
@authn.require_master
def list_proposals():
    state = request.args.get('state')
    if state and state not in ('pending', 'accepted', 'rejected', 'superseded'):
        raise ApiError('State must be pending, accepted, rejected or superseded.', 400)
    page = paginate(schedule_service.list_proposals(state))
    return jsonify({'items': [ser.proposal(p) for p in page.pop('rows')], 'work_hours': config.work_settings(), **page})


@bp.post('/proposals/bulk')
@authn.require_master
def bulk():
    data = request.get_json(silent=True) or {}
    try:
        days = int(data.get('days', 14))
    except (TypeError, ValueError):
        raise ApiError('Give the number of days as a whole number.', 400)
    if not 1 <= days <= 365:
        raise ApiError('Days must be between 1 and 365.', 400)
    counts = _save(schedule_service.bulk_recommend, days, g.member.id, bool(data.get('only_clashing', True)))
    return jsonify(counts)


@bp.post('/proposals/<int:proposal_id>/accept')
@authn.require_master
def accept(proposal_id):
    data = request.get_json(silent=True) or {}
    proposal = _proposal(proposal_id)
    _save(schedule_service.accept_proposal, proposal, g.member.id, choice=data.get('choice'), start=data.get('start'))
    return jsonify(ser.proposal(proposal))


@bp.post('/proposals/<int:proposal_id>/reject')
@authn.require_master
def reject(proposal_id):
    proposal = _proposal(proposal_id)
    _save(schedule_service.reject_proposal, proposal, g.member.id)
    return jsonify(ser.proposal(proposal))
