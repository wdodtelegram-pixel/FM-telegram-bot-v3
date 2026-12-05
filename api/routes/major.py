from flask import Blueprint, jsonify, request

from api import auth as authn
from api import serializers as ser
from api.app import ApiError
from api.paging import paginate
from core import config
from core.db import db
from core.models import Building, MajorMaintenance
from core.services import assignment_service, calendar_sync, edit_service, major_service

bp = Blueprint('major', __name__)


def _body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError('Send the fields as JSON.', 400)
    return data


def _save(fn, *args):
    try:
        out = fn(*args)
        db.session.commit()
        calendar_sync.request_sync()              # the bot pushes the change to Google within ~30 seconds
        return out
    except (edit_service.EditError, assignment_service.AssignError) as exc:
        db.session.rollback()
        raise ApiError(str(exc), 400)


def _get(project_id):
    project = MajorMaintenance.query.get(project_id)
    if project is None:
        raise ApiError('Not found', 404)
    return project


@bp.get('/major')
@authn.require_master
def list_major():
    q = MajorMaintenance.query
    phase = request.args.get('phase')
    if phase:
        try:
            q = q.filter(major_service.phase_filter(phase, config.today()))
        except edit_service.EditError as exc:
            raise ApiError(str(exc), 400)
    if request.args.get('building'):
        b = Building.query.filter(Building.name.ilike(request.args['building'].strip())).first()
        q = q.filter(MajorMaintenance.building_id == (b.id if b else -1))
    if request.args.get('q'):
        like = f"%{request.args['q'].strip()}%"
        q = q.filter(MajorMaintenance.title.ilike(like) | MajorMaintenance.scope.ilike(like)
                     | MajorMaintenance.contractor.ilike(like) | MajorMaintenance.ref.ilike(like))
    q = q.order_by(MajorMaintenance.starts_at.desc(), MajorMaintenance.ref.asc())
    page = paginate(q)
    return jsonify({'items': [ser.major(p) for p in page.pop('rows')], **page})


@bp.get('/major/<int:project_id>')
@authn.require_master
def get_major(project_id):
    return jsonify(ser.major(_get(project_id)))


@bp.post('/major')
@authn.require_master
def create_major():
    return jsonify(ser.major(_save(major_service.create_project, _body()))), 201


@bp.patch('/major/<int:project_id>')
@authn.require_master
def update_major(project_id):
    project = _get(project_id)
    _save(major_service.update_project, project, _body())
    return jsonify(ser.major(project))


@bp.delete('/major/<int:project_id>')
@authn.require_master
def delete_major(project_id):
    _save(major_service.delete_project, _get(project_id))
    return jsonify({'deleted': project_id})


@bp.post('/major/import')
@authn.require_master
def import_major():
    upload = request.files.get('file')
    if upload is None:
        raise ApiError('Choose a CSV file to import.', 400)
    try:
        text = upload.read().decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ApiError('The file is not UTF-8 text. Save it as "CSV UTF-8" and try again.', 400)
    dry = (request.form.get('dry_run') or '').lower() in ('1', 'true', 'yes')
    result = major_service.import_csv(text, dry_run=dry)
    if not dry:
        calendar_sync.request_sync()
    return jsonify({'created': result.created, 'updated': result.updated, 'dry_run': dry,
                    'skipped': [{'line': line, 'reason': reason} for line, reason in result.skipped]})
