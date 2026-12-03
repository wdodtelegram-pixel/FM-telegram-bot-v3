"""
Assigning scheduled items and defects to people.

Anyone with approved access can be assigned: an end user (Telegram only) or master
control. The assignee is a `bot_members` row. The older `assigned_technician_id`
(a web `users` row) is kept in step for the BMS web app that shares the database.

Changing the assignee clears the "already alerted" records for the item, so the new
person is told, and so is the same person if they are assigned again later.
"""

from core.db import db
from core.models import BotMember, BotNotificationLog, Defect, MaintenanceJob, MajorMaintenance

_LOG_KINDS = {'defect': ('defect',), 'job': ('job', 'job_due'), 'major': ('major', 'major_start')}
_MODELS = {'defect': Defect, 'job': MaintenanceJob, 'major': MajorMaintenance}


class AssignError(ValueError):
    """A message safe to show the person editing."""


def assignable_members():
    """Everyone who can be given an item: approved members, master control first, then by name."""
    rows = (BotMember.query.filter_by(status='approved')
            .order_by(BotMember.tier.asc(), BotMember.display_name.asc()).all())
    return [{'id': m.id, 'name': m.display_name, 'tier': m.tier, 'username': m.telegram_username}
            for m in rows]


def assign(kind, item, member_id):
    """
    Assign `item` (a Defect, MaintenanceJob or MajorMaintenance) to `member_id`, or unassign with None.
    Returns True when the assignee changed. The caller commits.
    """
    if kind not in _MODELS or not isinstance(item, _MODELS[kind]):
        raise AssignError('Unknown item type.')
    if member_id in (None, '', 0):
        member = None
    else:
        member = BotMember.query.get(int(member_id))
        if member is None or member.status != 'approved':
            raise AssignError('That person is not an approved member.')

    new_id = member.id if member else None
    if item.assigned_member_id == new_id:
        return False
    item.assigned_member_id = new_id
    if hasattr(item, 'assigned_technician_id'):
        item.assigned_technician_id = member.user_id if member else None
    BotNotificationLog.query.filter(
        BotNotificationLog.kind.in_(_LOG_KINDS[kind]), BotNotificationLog.ref_id == item.id
    ).delete(synchronize_session=False)
    db.session.flush()
    return True


def clear_alert_log(kind, item_id):
    BotNotificationLog.query.filter(
        BotNotificationLog.kind.in_(_LOG_KINDS[kind]), BotNotificationLog.ref_id == item_id
    ).delete(synchronize_session=False)
