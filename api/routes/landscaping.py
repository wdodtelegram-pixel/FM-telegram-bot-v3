"""Landscaping tab: areas, the monthly schedule grid and generating the visits."""
from flask import Blueprint, g, jsonify, request

from api import auth as authn
from api.app import ApiError
from core import config
from core.db import db
from core.models import LandscapeArea
from core.services import calendar_sync, edit_service, landscape_service

bp = Blueprint('landscaping', __name__)


def _body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError('Send the fields as JSON.', 400)
    return data


def _area(area_id):
    area = db.session.get(LandscapeArea, area_id)
    if area is None:
        raise ApiError('Area not found', 404)
    return area


def _save(fn, *args, **kwargs):
    try:
        out = fn(*args, **kwargs)
        db.session.commit()
        return out
    except (landscape_service.LandscapeError, edit_service.EditError) as exc:
        db.session.rollback()
        raise ApiError(str(exc), 400)


def _area_dict(a):
    return {'id': a.id, 'zone': a.zone, 'name': a.name, 'tasks': a.tasks, 'week': a.week}


@bp.get('/landscaping/areas')
@authn.require_master
def list_areas():
    """The schedule grid: ?start=YYYY-MM (default this month) &months=13."""
    try:
        start = landscape_service.parse_month(request.args.get('start'))
        months = int(request.args.get('months', 13))
    except (landscape_service.LandscapeError, ValueError):
        raise ApiError('Use start=YYYY-MM and a number of months.', 400)
    if not 1 <= months <= 36:
        raise ApiError('Choose between 1 and 36 months.', 400)
    return jsonify(landscape_service.grid(start, months))


@bp.post('/landscaping/areas')
@authn.require_master
def add_area():
    return jsonify(_area_dict(_save(landscape_service.create_area, _body()))), 201


@bp.patch('/landscaping/areas/<int:area_id>')
@authn.require_master
def edit_area(area_id):
    return jsonify(_area_dict(_save(landscape_service.update_area, _area(area_id), _body())))


@bp.delete('/landscaping/areas/<int:area_id>')
@authn.require_master
def remove_area(area_id):
    _save(landscape_service.delete_area, _area(area_id))
    return '', 204


@bp.post('/landscaping/areas/import')
@authn.require_master
def import_areas():
    upload = request.files.get('file')
    if upload is None:
        raise ApiError('Choose a CSV file to import.', 400)
    try:
        text = upload.read().decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ApiError('The file is not UTF-8 text. Save it as "CSV UTF-8" and try again.', 400)
    dry = (request.form.get('dry_run') or '').lower() in ('1', 'true', 'yes')
    result = landscape_service.import_areas_csv(text, dry_run=dry)
    if not dry:
        db.session.commit()
    return jsonify({'created': result['created'], 'updated': result['updated'], 'dry_run': dry,
                    'skipped': [{'line': line, 'reason': reason} for line, reason in result['skipped']]})


@bp.post('/landscaping/visits/generate')
@authn.require_master
def generate():
    data = _body()
    try:
        start = landscape_service.parse_month(data.get('start'))
        months = int(data.get('months') or 13)
    except (landscape_service.LandscapeError, ValueError):
        raise ApiError('Use a start month like 2026-12 and a number of months.', 400)
    ids = {int(i) for i in data.get('area_ids') or []} or None
    out = _save(landscape_service.generate_visits, start, months, bool(data.get('include_past')), ids,
                config.today(), g.member.id)
    calendar_sync.request_sync()
    return jsonify(out)
