"""Google Calendar status and controls for master control, and the .ics feed for calendar apps."""
from flask import Blueprint, Response, jsonify, request

from api import auth as authn
from api.app import ApiError
from core.services import calendar_sync, ics

bp = Blueprint('calendar', __name__)


def _feed_url():
    return f"{request.host_url.rstrip('/')}/api/calendar.ics?key={ics.get_key()}"


@bp.get('/calendar.ics')
def feed():
    """The subscribable feed. No login (calendar apps cannot send one): the unguessable key is the protection."""
    key = request.args.get('key', '')
    if not key:
        raise ApiError('This feed needs its key.', 401)
    if not ics.key_is_valid(key):
        raise ApiError('That feed link is not valid. Ask master control for the current one.', 403)
    body = ics.build_feed()
    return Response(body, mimetype='text/calendar', headers={
        'Content-Disposition': 'inline; filename="fm-control.ics"', 'Cache-Control': 'no-store'})


@bp.get('/calendar/status')
@authn.require_master
def status():
    out = calendar_sync.status_dict()
    out['feed_url'] = _feed_url()
    return jsonify(out)


@bp.post('/calendar/sync')
@authn.require_master
def sync_now():
    """Ask the bot to sync: it picks the request up within about 30 seconds."""
    calendar_sync.request_sync()
    return jsonify(calendar_sync.status_dict())


@bp.post('/calendar/feed-key/regenerate')
@authn.require_master
def regenerate():
    ics.regenerate_key()
    return jsonify({'feed_url': _feed_url()})
