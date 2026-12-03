"""
Maintenance job reads for the bot (the website reads and writes through core/services/edit_service.py).

Two rules apply to everything here:

* **Done is a tick**, not a status: an item is outstanding until master control ticks it done on
  the website. Overdue means "not done and its due date has passed".
* **Disabled trades are invisible.** A trade that master control disables (Electrical, Fire
  Protection and Plumbing at the moment) must not appear in Telegram, so every query here is
  limited to the live catalog. The website still shows those rows.
"""

import datetime

from sqlalchemy import and_, case, func, or_

from core import config
from core.db import db
from core.fm import catalog
from core.models import MaintenanceJob


class MaintenanceError(Exception):
    """A request that is well-formed but cannot be satisfied (bad category)."""


def visible():
    """Filter: only trades that are switched on (the live catalog)."""
    return MaintenanceJob.category.in_(list(catalog.CATEGORY_NAMES))


def list_jobs(category=None, building_id=None, member_id=None, outstanding=None, overdue=None,
              search=None, limit=None):
    """
    Filtered job list, soonest due first. Every filter is optional and independent.
    `outstanding` = not ticked done. `overdue` = not done and due before today.
    """
    query = MaintenanceJob.query.filter(visible())

    if category:
        resolved = catalog.resolve_category(category)
        if not resolved:
            raise MaintenanceError(f'Unknown category: {category}')
        query = query.filter(MaintenanceJob.category == resolved)

    if building_id:
        query = query.filter(MaintenanceJob.building_id == building_id)

    if member_id:
        query = query.filter(MaintenanceJob.assigned_member_id == member_id)

    if outstanding:
        query = query.filter(MaintenanceJob.done.is_(False))

    if overdue:
        query = query.filter(MaintenanceJob.done.is_(False), MaintenanceJob.due_expr() < config.today())

    if search:
        like = f'%{search.strip()}%'
        query = query.filter(
            or_(
                MaintenanceJob.description.ilike(like),
                MaintenanceJob.location.ilike(like),
                MaintenanceJob.job_ref.ilike(like),
            )
        )

    query = query.order_by(MaintenanceJob.due_expr().asc().nullslast(), MaintenanceJob.job_ref.asc())

    if limit:
        query = query.limit(limit)

    return query.all()


def jobs_for_category(category_key, limit=None):
    """
    Jobs for one trade: not-done first, soonest due first.

    That ordering is what the chatbot's category_message did with a pandas sort,
    and it is what people open the bot to check.
    """
    resolved = catalog.resolve_category(category_key)
    if not resolved:
        raise MaintenanceError(f'Unknown category: {category_key}')

    query = (
        MaintenanceJob.query
        .filter(MaintenanceJob.category == resolved, visible())
        .order_by(MaintenanceJob.done.asc(), MaintenanceJob.due_expr().asc().nullslast(),
                  MaintenanceJob.job_ref.asc())
    )
    if limit:
        query = query.limit(limit)
    return query.all()


def summary_counts(today=None):
    """
    Per-trade counts for the /service dashboard: total, done, overdue, due in the next 7 days.

    Every live trade appears even when it has no jobs, so the dashboard shape is stable.
    """
    today = today or config.today()
    week_end = today + datetime.timedelta(days=6)
    rows = db.session.query(MaintenanceJob.category, MaintenanceJob.done, MaintenanceJob.due_expr()).all()

    summary = {key: {'name': meta['name'], 'emoji': meta['emoji'], 'total': 0, 'done': 0, 'overdue': 0,
                     'week': 0, 'open': 0}
               for key, meta in catalog.CATEGORIES.items()}

    for category, done, due in rows:
        key = catalog.category_key(category)
        if key is None:
            continue          # a disabled or unknown trade: not shown in Telegram
        entry = summary[key]
        entry['total'] += 1
        if done:
            entry['done'] += 1
            continue
        entry['open'] += 1
        if due is not None and due < today:
            entry['overdue'] += 1
        elif due is not None and due <= week_end:
            entry['week'] += 1

    return summary


# ---------------------------------------------------------------------------
# Calendar
# ---------------------------------------------------------------------------
def calendar_entries(start, end):
    """
    Not-done items due from `start` to `end` inclusive, soonest first, as (date, 'due', job).
    Only maintenance items have dates; defects do not.
    """
    due = MaintenanceJob.due_expr()
    jobs = (MaintenanceJob.query
            .filter(visible(), MaintenanceJob.done.is_(False), due >= start, due <= end)
            .all())
    entries = [(j.due_date, 'due', j) for j in jobs]
    entries.sort(key=lambda e: (e[0], e[2].job_ref))
    return entries


def overdue_entries(today):
    """Not-done items whose due date is before `today`, oldest first."""
    due = MaintenanceJob.due_expr()
    jobs = (MaintenanceJob.query
            .filter(visible(), MaintenanceJob.done.is_(False), due < today)
            .order_by(due.asc(), MaintenanceJob.job_ref.asc())
            .all())
    return [(j.due_date, 'overdue', j) for j in jobs]


def events_between(start, end, equipment_type_id=None):
    """
    Scheduled items (maintenance and events) that overlap [start, end], soonest first.

    Uses the start-to-end timeline; an item with no timeline falls back to its due date. Done
    items are included: a query for "yesterday" should still show what was done.
    """
    day_start, day_end = start.date(), end.date()
    has_timeline = or_(MaintenanceJob.starts_at.isnot(None), MaintenanceJob.ends_at.isnot(None))
    timeline_overlap = (
        func.coalesce(MaintenanceJob.starts_at, MaintenanceJob.ends_at) <= end,
        func.coalesce(MaintenanceJob.ends_at, MaintenanceJob.starts_at) >= start,
    )
    dated_only = (~has_timeline, MaintenanceJob.due_expr() >= day_start, MaintenanceJob.due_expr() <= day_end)
    query = MaintenanceJob.query.filter(visible(), or_(and_(has_timeline, *timeline_overlap), and_(*dated_only)))
    if equipment_type_id:
        query = query.filter(MaintenanceJob.equipment_type_id == equipment_type_id)
    return query.order_by(
        func.coalesce(MaintenanceJob.starts_at, MaintenanceJob.ends_at,
                      MaintenanceJob.estimated_completion).asc(),
        MaintenanceJob.job_ref.asc()).all()


# ---------------------------------------------------------------------------
# Upcoming: everything not done, one list, sortable (the Telegram overview)
# ---------------------------------------------------------------------------
SORTS = ('soonest', 'latest', 'trade')
SHOWS = ('all', 'overdue', 'week', 'month')


def upcoming(sort='soonest', show='all', today=None):
    """
    Every not-done item of a live trade, as {'items': [...], 'counts': {...}}.

    sort:  soonest (oldest overdue first, then the nearest), latest (the furthest first), or trade
           (grouped by trade in catalog order, soonest first inside each).
    show:  all, overdue (before today), week (today..+6) or month (today..+29). Undated items are
           listed last under 'all' and left out of the other filters.
    counts (over everything not done, whatever the filter): total, overdue, week, month, undated.
    """
    if sort not in SORTS:
        raise MaintenanceError(f'Unknown sort: {sort}')
    if show not in SHOWS:
        raise MaintenanceError(f'Unknown filter: {show}')
    today = today or config.today()
    week_end = today + datetime.timedelta(days=6)
    month_end = today + datetime.timedelta(days=29)

    jobs = MaintenanceJob.query.filter(visible(), MaintenanceJob.done.is_(False)).all()
    dated = [(j.due_date, j) for j in jobs]

    counts = {'total': len(jobs), 'overdue': 0, 'week': 0, 'month': 0,
              'undated': sum(1 for d, _ in dated if d is None)}
    for d, _ in dated:
        if d is None:
            continue
        if d < today:
            counts['overdue'] += 1
        elif d <= week_end:
            counts['week'] += 1
        if today <= d <= month_end:
            counts['month'] += 1

    def keep(d):
        if show == 'all':
            return True
        if d is None:
            return False
        return {'overdue': d < today, 'week': today <= d <= week_end, 'month': today <= d <= month_end}[show]

    rows = [(d, j) for d, j in dated if keep(d)]
    order = {name: i for i, name in enumerate(catalog.CATEGORY_NAMES)}
    far = datetime.date.max
    if sort == 'soonest':
        rows.sort(key=lambda r: (r[0] is None, r[0] or far, r[1].job_ref))
    elif sort == 'latest':
        rows.sort(key=lambda r: (r[0] is None, -(r[0].toordinal()) if r[0] else 0, r[1].job_ref))
    else:
        rows.sort(key=lambda r: (order.get(r[1].category, 99), r[0] is None, r[0] or far, r[1].job_ref))
    return {'items': [j for _, j in rows], 'counts': counts}
