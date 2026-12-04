"""
Clash detection, date recommendation and proposals for preventive maintenance.

The rule (WDOD's): a maintenance item clashes with an operational activity when their TIMES OVERLAP AND
THEY ARE IN THE SAME BUILDING. An operations event that matches no building is site-wide and clashes with
every item. An item with no building clashes only with site-wide events. Also flagged: another not-done
item of the same trade in the same building at the same time (a double booking). Adjacent times (one ends
as the next starts) do not clash.

recommend() finds the next free slots; a proposal records them for WDOD to review. Nothing changes on the
item until a proposal is accepted, and acceptance re-checks the slot at that moment.

Working days and hours come from core.config (placeholders until WDOD confirms them). Times are naive local.
"""

import datetime

from core import config, importer
from core.db import db
from core.models import Building, MaintenanceJob, OperationalEvent, ScheduleProposal
from core.services import maintenance_service
from core.services.edit_service import EditError

HORIZON_DAYS = 180
ALTERNATIVES = 3
_HOUR = datetime.timedelta(hours=1)


class ScheduleError(EditError):
    """A message safe to show the person reviewing."""


def overlaps(a_start, a_end, b_start, b_end):
    return a_start < b_end and b_start < a_end


def job_window(job):
    """(start, end) of an item: its timeline, else start + default duration, else its due date at the start of the day."""
    duration = config.default_duration()
    if job.starts_at and job.ends_at and job.ends_at > job.starts_at:
        return job.starts_at, job.ends_at
    if job.starts_at:
        return job.starts_at, job.starts_at + duration
    if job.ends_at:
        return job.ends_at - duration, job.ends_at
    due = job.due_date
    if due:
        start = datetime.datetime.combine(due, config.work_hours()[0])
        return start, start + duration
    return None


# --- clashes ----------------------------------------------------------------------------------
class _Context:
    """What an item can clash with in [lo, hi), loaded once so a long scan stays fast."""

    def __init__(self, job, lo, hi):
        self.building_names = {b.id: b.name for b in Building.query.all()}
        self.events = OperationalEvent.query.filter(
            OperationalEvent.starts_at < hi, OperationalEvent.ends_at > lo).all()
        self.others = []
        if job.building_id is not None:
            rows = (MaintenanceJob.query
                    .filter(MaintenanceJob.id != (job.id or -1), MaintenanceJob.done.is_(False),
                            MaintenanceJob.category == job.category, MaintenanceJob.building_id == job.building_id,
                            maintenance_service.visible()).all())
            for other in rows:
                window = job_window(other)
                if window and overlaps(window[0], window[1], lo, hi):
                    self.others.append((other, window))


def _clashes(ctx, job, start, end):
    found = []
    for e in ctx.events:
        if not overlaps(start, end, e.starts_at, e.ends_at):
            continue
        site_wide = e.building_id is None
        if site_wide or (job.building_id is not None and e.building_id == job.building_id):
            found.append({'kind': 'operation', 'title': e.title, 'starts_at': e.starts_at.isoformat(),
                          'ends_at': e.ends_at.isoformat(), 'site_wide': site_wide,
                          'building': ctx.building_names.get(e.building_id), 'location': e.location_text})
    for other, (o_start, o_end) in ctx.others:
        if overlaps(start, end, o_start, o_end):
            found.append({'kind': 'double_booking', 'title': f'{other.job_ref}: {other.description}',
                          'starts_at': o_start.isoformat(), 'ends_at': o_end.isoformat(), 'site_wide': False,
                          'building': ctx.building_names.get(job.building_id), 'location': other.location})
    found.sort(key=lambda c: c['starts_at'])
    return found


def clashes_in_window(job, start, end):
    return _clashes(_Context(job, start, end), job, start, end)


def clashes_for(job):
    """{'clashes': [...], 'window': (start, end) | None, 'building_missing': bool} for the item's current dates."""
    window = job_window(job)
    out = {'clashes': [], 'window': window, 'building_missing': job.building_id is None}
    if window is not None:
        out['clashes'] = clashes_in_window(job, *window)
    return out


# --- recommendation -----------------------------------------------------------------------------
def _start_times(day, preferred, duration, work_start, work_end):
    """Candidate start times on `day`, preferred time first, then later hours, then earlier ones."""
    day_start, day_end = datetime.datetime.combine(day, work_start), datetime.datetime.combine(day, work_end)
    if duration > day_end - day_start:                       # a multi-day item: start at the preferred time only
        return [datetime.datetime.combine(day, preferred)]
    times, cur = [], day_start
    while cur + duration <= day_end:
        times.append(cur)
        cur += _HOUR
    pref = datetime.datetime.combine(day, preferred)
    if pref not in times and pref + duration <= day_end:
        times.append(pref)
    times.sort()
    return [t for t in times if t >= pref] + [t for t in times if t < pref]


def recommend(job, count=ALTERNATIVES, today=None):
    """
    The next `count` clash-free slots for an item: same duration, preferred time of day kept where possible,
    working days only, never before today, looking up to HORIZON_DAYS ahead. One slot per day, so the
    alternatives are different days. Also returns why earlier days were skipped.
    """
    today = today or config.today()
    window = job_window(job)
    work_start, work_end = config.work_hours()
    work_days = config.work_days()
    duration = (window[1] - window[0]) if window else config.default_duration()
    preferred = window[0].time() if window and work_start <= window[0].time() < work_end else work_start
    first_day = max(window[0].date() if window else today, today)

    lo = datetime.datetime.combine(first_day, datetime.time())
    ctx = _Context(job, lo, lo + datetime.timedelta(days=HORIZON_DAYS + 2) + duration)
    slots, skipped = [], []
    for offset in range(HORIZON_DAYS):
        day = first_day + datetime.timedelta(days=offset)
        if day.weekday() not in work_days:
            continue
        first_clash = None
        for start in _start_times(day, preferred, duration, work_start, work_end):
            end = start + duration
            clashes = _clashes(ctx, job, start, end)
            if not clashes:
                slots.append({'start': start, 'end': end,
                              'is_current': bool(window and start == window[0] and end == window[1])})
                break
            first_clash = first_clash or clashes[0]
        else:
            if first_clash is not None and len(skipped) < 6:
                where = 'site-wide' if first_clash['site_wide'] else (first_clash['building'] or 'same building')
                skipped.append({'date': day.isoformat(), 'reason': f"{first_clash['title']} ({where})"})
        if len(slots) >= count:
            break
    return {'slots': slots, 'skipped': skipped, 'building_missing': job.building_id is None,
            'window': window, 'duration_hours': duration.total_seconds() / 3600}


# --- proposals -----------------------------------------------------------------------------------
def supersede_pending(job_id):
    """Pending proposals for this item are out of date (its dates or Done tick changed)."""
    (ScheduleProposal.query.filter_by(job_id=job_id, state='pending')
     .update({'state': 'superseded'}, synchronize_session=False))


def create_proposal(job, by_member_id=None, today=None):
    if job.done:
        raise ScheduleError(f'{job.job_ref} is already done.')
    rec = recommend(job, today=today)
    if not rec['slots']:
        raise ScheduleError(f'No free slot was found in the next {HORIZON_DAYS} days. '
                            'Check the operations calendar and the working hours.')
    supersede_pending(job.id)
    proposal = ScheduleProposal(
        job_id=job.id, current_start=job.starts_at, current_end=job.ends_at,
        alternatives=[{'start': s['start'].isoformat(), 'end': s['end'].isoformat()} for s in rec['slots']],
        clashes=clashes_for(job)['clashes'], state='pending', created_by_member_id=by_member_id)
    db.session.add(proposal)
    db.session.flush()
    return proposal


def bulk_recommend(days, by_member_id=None, only_clashing=True, today=None):
    """
    Proposals for every not-done item starting within `days` days that has no pending proposal yet
    (and, by default, only those that clash). Returns counts.
    """
    today = today or config.today()
    horizon = today + datetime.timedelta(days=max(1, int(days)))
    counts = {'created': 0, 'no_clash': 0, 'no_slot': 0, 'already_pending': 0}
    pending = {p.job_id for p in ScheduleProposal.query.filter_by(state='pending').all()}
    jobs = MaintenanceJob.query.filter(MaintenanceJob.done.is_(False), maintenance_service.visible()).all()
    for job in jobs:
        window = job_window(job)
        if window is None or not (today <= window[0].date() <= horizon):
            continue
        if job.id in pending:
            counts['already_pending'] += 1
            continue
        if only_clashing and not clashes_for(job)['clashes']:
            counts['no_clash'] += 1
            continue
        try:
            create_proposal(job, by_member_id, today)
            counts['created'] += 1
        except ScheduleError:
            counts['no_slot'] += 1
    return counts


def accept_proposal(proposal, by_member_id=None, choice=None, start=None):
    """
    Accept a proposal: `choice` = index into its alternatives, or `start` = a custom start time (same
    duration). The slot is re-checked now; a new clash refuses the acceptance with the reason.
    """
    if proposal.state != 'pending':
        raise ScheduleError('This proposal has already been decided.')
    job = proposal.job
    if job.done:
        raise ScheduleError(f'{job.job_ref} is already done.')
    if choice is not None and start is not None:
        raise ScheduleError('Choose a recommended date or give a start time, not both.')
    if choice is not None:
        try:
            alt = proposal.alternatives[int(choice)]
        except (IndexError, ValueError, TypeError):
            raise ScheduleError('That recommended date does not exist.')
        new_start, new_end = datetime.datetime.fromisoformat(alt['start']), datetime.datetime.fromisoformat(alt['end'])
    elif start:
        new_start = importer.parse_datetime(start)
        if new_start is None:
            raise ScheduleError(f'Cannot read the start time "{start}". Use a date and time like 2026-12-10 09:00.')
        window = job_window(job)
        duration = (window[1] - window[0]) if window else config.default_duration()
        new_end = new_start + duration
    else:
        raise ScheduleError('Choose one of the recommended dates, or give a start time.')

    clashes = clashes_in_window(job, new_start, new_end)
    if clashes:
        raise ScheduleError(f'That slot now clashes with {clashes[0]["title"]}. Ask for a new recommendation.')

    job.starts_at, job.ends_at, job.estimated_completion = new_start, new_end, new_end.date()
    supersede_pending(job.id)
    proposal.state = 'accepted'
    proposal.chosen_start, proposal.chosen_end = new_start, new_end
    proposal.decided_by_member_id, proposal.decided_at = by_member_id, datetime.datetime.utcnow()
    db.session.flush()
    return job


def reject_proposal(proposal, by_member_id=None):
    if proposal.state != 'pending':
        raise ScheduleError('This proposal has already been decided.')
    proposal.state = 'rejected'
    proposal.decided_by_member_id, proposal.decided_at = by_member_id, datetime.datetime.utcnow()
    db.session.flush()
    return proposal


def list_proposals(state=None):
    q = ScheduleProposal.query
    if state:
        q = q.filter(ScheduleProposal.state == state)
    return q.order_by(ScheduleProposal.created_at.desc(), ScheduleProposal.id.desc())
