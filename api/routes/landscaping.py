"""Landscaping tab: areas, the monthly schedule grid and generating the visits."""
from flask import Blueprint, Response, g, jsonify, request

from api import auth as authn
from api.app import ApiError
from core import config
from core.db import db
from api import serializers as ser
from core.models import LandscapeArea, LandscapePin
from core.services import calendar_sync, edit_service, landscape_service, layout_service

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
    except (landscape_service.LandscapeError, layout_service.LayoutError, edit_service.EditError) as exc:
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



# --- zone layouts ---------------------------------------------------------------------------------------
@bp.get('/landscaping/layouts')
@authn.require_master
def layouts():
    return jsonify({'zones': layout_service.layouts_status()})


@bp.put('/landscaping/layouts/<int:zone>')
@authn.require_master
def put_layout(zone):
    upload = request.files.get('file')
    if upload is None:
        raise ApiError('Choose an image for the layout.', 400)
    row = _save(layout_service.set_layout, zone, upload.read(), upload.filename)
    return jsonify({'zone': row.zone, 'filename': row.filename, 'updated_at': row.updated_at.isoformat()})


@bp.get('/landscaping/layouts/<int:zone>/image')
@authn.require_master
def layout_image(zone):
    try:
        row = layout_service.get_layout(zone)
    except layout_service.LayoutError as exc:
        raise ApiError(str(exc), 400)
    if row is None:
        raise ApiError('No layout has been imported for that zone yet.', 404)
    return Response(row.image, mimetype=row.mime, headers={'Cache-Control': 'private, max-age=0, must-revalidate',
                                                           'X-Content-Type-Options': 'nosniff'})


@bp.delete('/landscaping/layouts/<int:zone>')
@authn.require_master
def remove_layout(zone):
    removed = _save(layout_service.delete_layout, zone)
    return jsonify({'pins_removed': removed})


# --- pins ------------------------------------------------------------------------------------------------
def _pin(p):
    job = p.job
    return {'id': p.id, 'zone': p.zone, 'x': p.x, 'y': p.y, 'label': p.label, 'note': p.note,
            'area': {'id': p.area.id, 'name': p.area.name} if p.area else None,
            'item': ser.scheduled(job) if job else None}


def _pin_row(pin_id):
    pin = db.session.get(LandscapePin, pin_id)
    if pin is None:
        raise ApiError('Pin not found', 404)
    return pin


@bp.get('/landscaping/pins')
@authn.require_master
def pins():
    try:
        zone = request.args.get('zone', type=int)
        rows = layout_service.list_pins(zone)
    except layout_service.LayoutError as exc:
        raise ApiError(str(exc), 400)
    return jsonify({'items': [_pin(p) for p in rows]})


@bp.post('/landscaping/pins')
@authn.require_master
def add_pin():
    pin = _save(layout_service.create_pin, _body(), g.member.id)
    calendar_sync.request_sync()
    return jsonify(_pin(pin)), 201


@bp.patch('/landscaping/pins/<int:pin_id>')
@authn.require_master
def edit_pin(pin_id):
    return jsonify(_pin(_save(layout_service.update_pin, _pin_row(pin_id), _body())))


@bp.delete('/landscaping/pins/<int:pin_id>')
@authn.require_master
def remove_pin(pin_id):
    _save(layout_service.delete_pin, _pin_row(pin_id))
    return '', 204
