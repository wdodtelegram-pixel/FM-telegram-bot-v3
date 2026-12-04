"""Operations calendar events, and the buildings (with aliases) they are matched to."""
from flask import Blueprint, jsonify, request

from api import auth as authn
from api import serializers as ser
from api.app import ApiError
from api.paging import paginate
from core.db import db
from core.models import Building, BuildingAlias, OperationalEvent
from core.services import ops_service
from core.services.edit_service import EditError

bp = Blueprint('operations', __name__)


def _body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError('Send the fields as JSON.', 400)
    return data


def _save(fn, *args):
    try:
        out = fn(*args)
        db.session.commit()
        return out
    except EditError as exc:
        db.session.rollback()
        raise ApiError(str(exc), 400)


def _get(model, item_id):
    item = model.query.get(item_id)
    if item is None:
        raise ApiError('Not found', 404)
    return item


# --- operations events ----------------------------------------------------------------
@bp.get('/operations')
@authn.require_master
def list_operations():
    building = None
    if request.args.get('building'):
        building = Building.query.filter(Building.name.ilike(request.args['building'].strip())).first()
    q = ops_service.list_events(search=request.args.get('q'), building_id=building.id if building else None)
    if request.args.get('building') and building is None:
        q = q.filter(OperationalEvent.id < 0)
    if request.args.get('site_wide') in ('1', 'true'):
        q = q.filter(OperationalEvent.building_id.is_(None))
    page = paginate(q)
    return jsonify({'items': [ser.ops_event(e) for e in page.pop('rows')], **page})


@bp.post('/operations')
@authn.require_master
def create_operation():
    return jsonify(ser.ops_event(_save(ops_service.create_event, _body()))), 201


@bp.patch('/operations/<int:event_id>')
@authn.require_master
def update_operation(event_id):
    event = _get(OperationalEvent, event_id)
    _save(ops_service.update_event, event, _body())
    return jsonify(ser.ops_event(event))


@bp.delete('/operations/<int:event_id>')
@authn.require_master
def delete_operation(event_id):
    _save(ops_service.delete_event, _get(OperationalEvent, event_id))
    return jsonify({'deleted': event_id})


@bp.post('/operations/import')
@authn.require_master
def import_operations():
    upload = request.files.get('file')
    if upload is None:
        raise ApiError('Choose a CSV file to import.', 400)
    try:
        text = upload.read().decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ApiError('The file is not UTF-8 text. Save it as "CSV UTF-8" and try again.', 400)
    dry = (request.form.get('dry_run') or '').lower() in ('1', 'true', 'yes')
    result = ops_service.import_csv(text, dry_run=dry)
    return jsonify({'created': result.created, 'updated': result.updated, 'dry_run': dry,
                    'skipped': [{'line': line, 'reason': reason} for line, reason in result.skipped]})


# --- buildings and aliases -----------------------------------------------------------------
@bp.get('/buildings')
@authn.require_master
def buildings():
    return jsonify({'items': ops_service.list_buildings()})


@bp.post('/buildings')
@authn.require_master
def create_building():
    b = _save(ops_service.create_building, _body().get('name'))
    return jsonify({'id': b.id, 'name': b.name}), 201


@bp.patch('/buildings/<int:building_id>')
@authn.require_master
def rename_building(building_id):
    b = _get(Building, building_id)
    _save(ops_service.rename_building, b, _body().get('name'))
    return jsonify({'id': b.id, 'name': b.name})


@bp.post('/buildings/<int:building_id>/aliases')
@authn.require_master
def add_alias(building_id):
    a = _save(ops_service.add_alias, _get(Building, building_id), _body().get('alias'))
    return jsonify({'id': a.id, 'alias': a.alias}), 201


@bp.delete('/aliases/<int:alias_id>')
@authn.require_master
def remove_alias(alias_id):
    _save(ops_service.remove_alias, _get(BuildingAlias, alias_id))
    return jsonify({'deleted': alias_id})
