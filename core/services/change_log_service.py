"""
The log of date changes made by accepting a recommended date.

Nothing extra is stored: an accepted proposal already holds the dates before (current_start/current_end) and after
(chosen_start/chosen_end), what the old dates clashed with, who accepted it and when. So acceptances made before this
log existed appear too. Rejected, waiting and superseded proposals are not changes and are not listed.
"""
import datetime

from sqlalchemy.orm import joinedload

from core.models import BotMember, ScheduleProposal


def moved_text(minutes):
    """'+1 day 2 h', '-3 days', '+45 min', 'no change' for a shift of the start time."""
    if minutes == 0:
        return 'no change'
    sign = '+' if minutes > 0 else '-'
    m = abs(minutes)
    days, rest = divmod(m, 1440)
    hours, mins = divmod(rest, 60)
    parts = []
    if days:
        parts.append(f'{days} day{"s" if days != 1 else ""}')
    if hours:
        parts.append(f'{hours} h')
    if mins and not days:
        parts.append(f'{mins} min')
    return sign + ' '.join(parts)


def slot_kind(proposal):
    """'Suggested #n' when the chosen start is one of the recommended slots, else 'Custom time'."""
    chosen = proposal.chosen_start
    for i, alt in enumerate(proposal.alternatives or [], start=1):
        try:
            if chosen is not None and datetime.datetime.fromisoformat(alt['start']) == chosen:
                return f'Suggested #{i}'
        except (KeyError, ValueError, TypeError):
            continue
    return 'Custom time'


def accepted_changes(limit=None):
    """One dict per accepted recommendation, newest first."""
    q = (ScheduleProposal.query.options(joinedload(ScheduleProposal.job))
         .filter(ScheduleProposal.state == 'accepted')
         .order_by(ScheduleProposal.decided_at.desc().nullslast(), ScheduleProposal.id.desc()))
    if limit:
        q = q.limit(limit)
    proposals = q.all()
    member_ids = {p.decided_by_member_id for p in proposals if p.decided_by_member_id}
    names = {m.id: m.display_name for m in BotMember.query.filter(BotMember.id.in_(member_ids)).all()} if member_ids else {}
    rows = []
    for p in proposals:
        job = p.job
        old_start, new_start = p.current_start, p.chosen_start
        minutes = int((new_start - old_start).total_seconds() // 60) if old_start and new_start else None
        rows.append({
            'proposal_id': p.id, 'job_id': job.id, 'job_ref': job.job_ref, 'description': job.description,
            'category': job.category, 'building': job.building.name if job.building else None, 'location': job.location,
            'accepted_at': p.decided_at, 'old_start': old_start, 'old_end': p.current_end,
            'new_start': new_start, 'new_end': p.chosen_end,
            'moved_minutes': minutes, 'moved_by': moved_text(minutes) if minutes is not None else None,
            'clash_avoided': '; '.join(c.get('title', '') for c in (p.clashes or []) if c.get('title')) or None,
            'slot': slot_kind(p), 'accepted_by': names.get(p.decided_by_member_id),
            'done': bool(job.done),
        })
    return rows
