"""
Landscaping zone layouts and the pins dropped on them.

A layout is one image per zone (1-4). A pin is a marker on it at (x, y) as fractions of the image, so it stays put when
the map is zoomed or shown at another size. A pin can be tied to an area and to a scheduled item (an existing one, or a new
Landscaping item / Event created from the pin), or be just a labelled marker.
"""
from sqlalchemy import func

from core.db import db
from core.fm import catalog
from core.models import LandscapeArea, LandscapePin, MaintenanceJob, ZoneLayout
from core.services import edit_service

MAX_IMAGE_BYTES = 5 * 1024 * 1024
ALLOWED = {'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp'}
NEW_ITEM_CATEGORIES = (catalog.ZONE_CATEGORY_KEY, 'event')


class LayoutError(ValueError):
    """A message safe to show the person editing."""


def _zone(value):
    try:
        zone = catalog.parse_zone(value)
    except ValueError as exc:
        raise LayoutError(str(exc).capitalize() + '.')
    if zone is None:
        raise LayoutError('Choose a zone (1, 2, 3 or 4).')
    return zone


def sniff(data):
    """The image type from its first bytes (the browser's label is not trusted), or None."""
    if data[:8] == b'\x89PNG\r\n\x1a\n':
        return 'image/png'
    if data[:3] == b'\xff\xd8\xff':
        return 'image/jpeg'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'image/webp'
    return None


# --- layouts ---------------------------------------------------------------------------------------------
def set_layout(zone, data, filename=None):
    zone = _zone(zone)
    if not data:
        raise LayoutError('The file is empty.')
    if len(data) > MAX_IMAGE_BYTES:
        raise LayoutError(f'The image is larger than {MAX_IMAGE_BYTES // (1024 * 1024)} MB. Use a smaller picture.')
    mime = sniff(data)
    if mime is None:
        raise LayoutError('The layout must be a PNG, JPG or WebP image. (A PDF is converted in the browser first.)')
    row = db.session.get(ZoneLayout, zone)
    if row is None:
        row = ZoneLayout(zone=zone, image=data, mime=mime, filename=(filename or '')[:200] or None)
        db.session.add(row)
    else:
        row.image, row.mime, row.filename = data, mime, (filename or '')[:200] or None
    db.session.flush()
    return row


def get_layout(zone):
    return db.session.get(ZoneLayout, _zone(zone))


def delete_layout(zone):
    """Removes the image and the pins on it (their positions mean nothing without it). Returns how many pins went."""
    zone = _zone(zone)
    row = db.session.get(ZoneLayout, zone)
    if row is None:
        return 0
    removed = LandscapePin.query.filter_by(zone=zone).delete()
    db.session.delete(row)
    db.session.flush()
    return removed


def layouts_status():
    """[{zone, has_image, filename, updated_at, pin_count}] for zones 1-4 (no image bytes)."""
    rows = {r.zone: r for r in db.session.query(ZoneLayout.zone, ZoneLayout.filename, ZoneLayout.updated_at).all()}
    counts = dict(db.session.query(LandscapePin.zone, func.count(LandscapePin.id)).group_by(LandscapePin.zone).all())
    out = []
    for zone in catalog.ZONES:
        r = rows.get(zone)
        out.append({'zone': zone, 'has_image': r is not None, 'filename': r.filename if r else None,
                    'updated_at': r.updated_at.isoformat() if r else None, 'pin_count': counts.get(zone, 0)})
    return out


# --- pins ------------------------------------------------------------------------------------------------
def _position(data, creating):
    out = {}
    for key in ('x', 'y'):
        if key in data or creating:
            try:
                value = float(data.get(key))
            except (TypeError, ValueError):
                raise LayoutError('Click on the layout to place the pin.')
            if not 0 <= value <= 1:
                raise LayoutError('The pin is outside the layout.')
            out[key] = value
    return out


def _area(area_id, zone):
    if area_id in (None, ''):
        return None
    area = db.session.get(LandscapeArea, int(area_id))
    if area is None:
        raise LayoutError('That area does not exist.')
    if area.zone != zone:
        raise LayoutError(f'{area.name} is in zone {area.zone}, not zone {zone}.')
    return area


def _job(job_id):
    if job_id in (None, ''):
        return None
    job = db.session.get(MaintenanceJob, int(job_id))
    if job is None:
        raise LayoutError('That scheduled item does not exist.')
    return job


def _new_item(spec, zone, area, label, by_member_id):
    category = str(spec.get('category') or catalog.ZONE_CATEGORY_KEY).strip().lower()
    if category not in NEW_ITEM_CATEGORIES:
        raise LayoutError('A pin can create a Landscaping item or an Event.')
    description = str(spec.get('description') or label or '').strip()
    data = {'category': category, 'description': description,
            'location': (area.name if area else label) or description,
            'starts_at': spec.get('starts_at'), 'ends_at': spec.get('ends_at')}
    if category == catalog.ZONE_CATEGORY_KEY:
        data['zone'] = zone
    if area is not None and category == catalog.ZONE_CATEGORY_KEY:
        data['frequency'] = spec.get('frequency') or None
    for key in ('schedule_note', 'assignee_id', 'building'):
        if spec.get(key) not in (None, ''):
            data[key] = spec[key]
    try:
        job = edit_service.create_job(data, by_member_id)
    except edit_service.EditError as exc:
        raise LayoutError(str(exc))
    if area is not None and category == catalog.ZONE_CATEGORY_KEY:
        job.landscape_area_id = area.id
    return job


def create_pin(data, by_member_id=None):
    """
    {zone, x, y, label?, note?, area_id?, job_id? | new_item: {category, description, starts_at, ends_at, ...}}.
    The label defaults to the linked item's description.
    """
    zone = _zone(data.get('zone'))
    if db.session.get(ZoneLayout, zone) is None:
        raise LayoutError(f'Import the layout for zone {zone} before dropping pins on it.')
    pos = _position(data, True)
    area = _area(data.get('area_id'), zone)
    job = _job(data.get('job_id'))
    label = str(data.get('label') or '').strip()
    if job is None and isinstance(data.get('new_item'), dict):
        job = _new_item(data['new_item'], zone, area, label, by_member_id)
    if not label:
        label = (job.description if job else (area.name if area else ''))[:120]
    if not label:
        raise LayoutError('Give the pin a label, or link it to an item.')
    pin = LandscapePin(zone=zone, label=label[:120], note=str(data.get('note') or '').strip() or None,
                       area_id=area.id if area else None, job_id=job.id if job else None, **pos)
    db.session.add(pin)
    db.session.flush()
    return pin


def update_pin(pin, data):
    pin_fields = _position(data, False)
    for key, value in pin_fields.items():
        setattr(pin, key, value)
    if 'label' in data:
        label = str(data.get('label') or '').strip()
        if not label:
            raise LayoutError('The pin needs a label.')
        pin.label = label[:120]
    if 'note' in data:
        pin.note = str(data.get('note') or '').strip() or None
    if 'area_id' in data:
        area = _area(data.get('area_id'), pin.zone)
        pin.area_id = area.id if area else None
    if 'job_id' in data:
        job = _job(data.get('job_id'))
        pin.job_id = job.id if job else None
    db.session.flush()
    return pin


def delete_pin(pin):
    """Removes the pin only; a scheduled item it created stays (delete that on the Scheduled page)."""
    db.session.delete(pin)
    db.session.flush()


def list_pins(zone):
    return LandscapePin.query.filter_by(zone=_zone(zone)).order_by(LandscapePin.id).all()
