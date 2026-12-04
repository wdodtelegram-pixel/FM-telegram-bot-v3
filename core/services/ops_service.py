"""
Operational events (what WDOD itself is doing) and the buildings/aliases that place them.

Maintenance is checked against these events (core/services/schedule_service.py). An event is tied to a
building by its location text: an exact building name or alias first, else a name or alias that appears as
a whole word in the text ("Level 2, Block 2" matches "Block 2"; "Block 10" does not match "Block 1").
No match means the event is **site-wide** and clashes with every item.

Problems raise EditError with a message that is safe to show. The caller commits.
"""

import csv
import datetime
import io
import re

from sqlalchemy import func

from core import importer
from core.db import db
from core.models import Building, BuildingAlias, MaintenanceJob, OperationalEvent
from core.services.edit_service import EditError, _text, _when

COLUMN_ALIASES = {
    'title': ('title', 'event', 'summary', 'name', 'activity'),
    'starts_at': ('starts_at', 'start', 'start date', 'start date/time', 'from'),
    'ends_at': ('ends_at', 'end', 'end date', 'end date/time', 'to'),
    'location': ('location', 'where', 'venue', 'area'),
    'building': ('building', 'block', 'site'),
    'notes': ('notes', 'note', 'description', 'remarks'),
}
REQUIRED = ('title', 'starts_at')


# --- matching a location to a building ------------------------------------------------------
def _names():
    """(lowercase name, building_id) for every building name and alias."""
    out = [(b.name.strip().lower(), b.id) for b in Building.query.all() if (b.name or '').strip()]
    out += [(a.alias.strip().lower(), a.building_id) for a in BuildingAlias.query.all() if (a.alias or '').strip()]
    return out


def match_building(location_text):
    """The building_id a location text refers to, or None (= site-wide)."""
    text = (location_text or '').strip().lower()
    if not text:
        return None
    names = _names()
    for name, building_id in names:
        if name == text:
            return building_id
    best = None
    for name, building_id in names:
        if re.search(rf'(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])', text):
            if best is None or len(name) > len(best[0]):
                best = (name, building_id)
    return best[1] if best else None


def rematch_all():
    """Re-run building matching for every event (after buildings or aliases change). Returns how many changed."""
    changed = 0
    for event in OperationalEvent.query.all():
        new = match_building(event.location_text)
        if new != event.building_id:
            event.building_id = new
            changed += 1
    db.session.flush()
    return changed


# --- events ------------------------------------------------------------------------------------
def _apply(event, data, creating):
    if 'title' in data or creating:
        value = _text(data, 'title')
        if not value:
            raise EditError('The event name cannot be empty.')
        event.title = value
    if 'starts_at' in data or creating:
        starts = _when(data, 'starts_at', 'the start')
        if starts is None:
            raise EditError('A start time is required.')
        event.starts_at = starts
    if 'ends_at' in data or creating:
        ends = _when(data, 'ends_at', 'the end')
        event.ends_at = ends or (event.starts_at + datetime.timedelta(hours=1))
    if event.ends_at <= event.starts_at:
        raise EditError('The end must be after the start.')
    if 'location' in data or 'location_text' in data:
        event.location_text = _text(data, 'location' if 'location' in data else 'location_text') or None
    if 'notes' in data:
        event.notes = _text(data, 'notes') or None
    if 'building' in data and _text(data, 'building'):
        event.building_id = importer.get_or_create_building(_text(data, 'building')).id
    elif creating or 'location' in data or 'location_text' in data or ('building' in data and not _text(data, 'building')):
        event.building_id = match_building(event.location_text)


def create_event(data, source='manual', external_id=None):
    event = OperationalEvent(source=source, external_id=external_id)
    _apply(event, data, creating=True)
    db.session.add(event)
    db.session.flush()
    return event


def update_event(event, data):
    _apply(event, data, creating=False)
    event.updated_at = datetime.datetime.utcnow()
    db.session.flush()
    return event


def delete_event(event):
    db.session.delete(event)
    db.session.flush()


def list_events(search=None, building_id=None, start=None, end=None):
    q = OperationalEvent.query
    if search:
        like = f'%{search.strip()}%'
        q = q.filter(OperationalEvent.title.ilike(like) | OperationalEvent.location_text.ilike(like))
    if building_id:
        q = q.filter(OperationalEvent.building_id == building_id)
    if start:
        q = q.filter(OperationalEvent.ends_at > start)
    if end:
        q = q.filter(OperationalEvent.starts_at < end)
    return q.order_by(OperationalEvent.starts_at.asc(), OperationalEvent.id.asc())


def import_csv(source, dry_run=False):
    """
    Import operations events from a CSV. Columns: title, starts_at, ends_at, location, building, notes.
    Re-importing the same file updates rather than duplicates (matched on title + start + location).
    """
    result = importer.ImportResult(dry_run=dry_run)
    reader = csv.DictReader(io.StringIO(importer.read_source(source)))
    mapping = importer._map_headers(reader.fieldnames, COLUMN_ALIASES)
    missing = [c for c in REQUIRED if c not in mapping.values()]
    if missing:
        result.skipped.append((1, f'missing required column(s): {", ".join(missing)}'))
        return result
    for line_no, raw in enumerate(reader, start=2):
        if not any((v or '').strip() for v in raw.values()):
            continue
        row = {canonical: (raw.get(name) or '').strip() for name, canonical in mapping.items()}
        try:
            with db.session.begin_nested():
                starts = _when(row, 'starts_at', 'the start')
                existing = None
                if starts is not None and row.get('title'):
                    existing = (OperationalEvent.query
                                .filter(OperationalEvent.source == 'csv', OperationalEvent.title == row['title'],
                                        OperationalEvent.starts_at == starts,
                                        func.coalesce(OperationalEvent.location_text, '') == row.get('location', ''))
                                .first())
                if existing is None:
                    create_event(row, source='csv')
                    result.created += 1
                else:
                    update_event(existing, row)
                    result.updated += 1
        except EditError as exc:
            result.skipped.append((line_no, str(exc)))
    if dry_run:
        db.session.rollback()
    else:
        db.session.commit()
    return result


# --- buildings and aliases --------------------------------------------------------------------
def list_buildings():
    out = []
    for b in Building.query.order_by(Building.name).all():
        out.append({
            'id': b.id, 'name': b.name,
            'aliases': [{'id': a.id, 'alias': a.alias} for a in sorted(b.aliases, key=lambda x: x.alias.lower())],
            'event_count': OperationalEvent.query.filter_by(building_id=b.id).count(),
            'item_count': MaintenanceJob.query.filter_by(building_id=b.id).count()})
    return out


def create_building(name):
    name = (name or '').strip()
    if not name:
        raise EditError('The building name cannot be empty.')
    if Building.query.filter(func.lower(Building.name) == name.lower()).first():
        raise EditError(f'There is already a building called "{name}".')
    b = Building(name=name, address='')
    db.session.add(b)
    db.session.flush()
    rematch_all()
    return b


def rename_building(building, name):
    name = (name or '').strip()
    if not name:
        raise EditError('The building name cannot be empty.')
    clash = Building.query.filter(func.lower(Building.name) == name.lower(), Building.id != building.id).first()
    if clash:
        raise EditError(f'There is already a building called "{name}".')
    building.name = name
    db.session.flush()
    rematch_all()
    return building


def add_alias(building, alias):
    alias = (alias or '').strip()
    if not alias:
        raise EditError('The alias cannot be empty.')
    same = Building.query.filter(func.lower(Building.name) == alias.lower()).first()
    if same is not None:
        raise EditError('That is already the building name.' if same.id == building.id
                        else f'"{alias}" is the name of another building ({same.name}).')
    taken = BuildingAlias.query.filter(func.lower(BuildingAlias.alias) == alias.lower()).first()
    if taken:
        raise EditError(f'"{alias}" is already an alias of {taken.building.name}.')
    a = BuildingAlias(building_id=building.id, alias=alias)
    db.session.add(a)
    db.session.flush()
    rematch_all()
    return a


def remove_alias(alias):
    db.session.delete(alias)
    db.session.flush()
    rematch_all()
