"""
Assignment alerts and due reminders, delivered by the bot itself.

The bot polls the database (every POLL_SECONDS) and, for every defect or scheduled
item assigned to an approved member, sends:

* an **assignment alert** once, when the item is assigned (or reassigned) to them;
* for scheduled items, a **due reminder** once, from the day before the item's date
  (its start, else its due date, else its next job date) while it is not Done.
  An item already past its date gets no reminder: there is no overdue marker.

Each delivery is recorded in bot_notification_log, so nothing is sent twice. The
website API never touches Telegram; assigning there just sets the column and the
bot picks it up within ~30 seconds.

Failure handling: a transient error is retried on later cycles up to MAX_ATTEMPTS;
if the member blocked the bot (Forbidden) it is not retried.
"""

import datetime
import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.error import Forbidden

import datetime as _dt

from sqlalchemy import and_, or_

from core import access, config
from core.db import db, run_db
from core.fm import formatters
from core.models import BotMember, BotNotificationLog, Defect, MaintenanceJob, MajorMaintenance
from core.services import maintenance_service, major_service

logger = logging.getLogger(__name__)

POLL_SECONDS = 30
MAX_ATTEMPTS = 5
BATCH = 20
DUE_GRACE_HOURS = 6      # an assignment alert this recent already told them; hold the reminder back


def _pending_assignments(model, kind, is_open, render):
    """Assignment alerts due for `model` rows that have no delivered/abandoned log row yet."""
    rows = (
        db.session.query(model, BotMember)
        .join(BotMember, BotMember.id == model.assigned_member_id)
        .outerjoin(BotNotificationLog, (BotNotificationLog.kind == kind)
                   & (BotNotificationLog.ref_id == model.id)
                   & (BotNotificationLog.member_id == model.assigned_member_id))
        .filter(BotMember.status == 'approved', is_open,
                (BotNotificationLog.id.is_(None))
                | ((BotNotificationLog.delivered_at.is_(None))
                   & (BotNotificationLog.attempts < MAX_ATTEMPTS)))
    )
    if model is Defect:
        rows = rows.filter(Defect.deleted_at.is_(None))
    rows = rows.order_by(model.id).limit(BATCH).all()
    return [{'kind': kind, 'ref_id': item.id, 'member_id': member.id, 'chat_id': member.telegram_chat_id,
             'text': render(item)} for item, member in rows]


def due_date(job):
    """The date a scheduled item is due for reminding: its start, else its due date, else its next job date."""
    if job.starts_at:
        return job.starts_at.date()
    return job.due_date


def _pending_due(today, now):
    out = []
    jobs = (MaintenanceJob.query
            .join(BotMember, BotMember.id == MaintenanceJob.assigned_member_id)
            .filter(BotMember.status == 'approved', MaintenanceJob.done.is_(False), maintenance_service.visible())
            .all())
    for job in jobs:
        day = due_date(job)
        if day is None or day - _dt.timedelta(days=1) > today or day < today:
            continue                                   # not yet in the day-before window, or already past (no overdue reminder)
        assigned = BotNotificationLog.query.filter_by(
            kind='job', ref_id=job.id, member_id=job.assigned_member_id).first()
        if assigned is None or assigned.delivered_at is None:
            continue                                   # tell them about the assignment first
        if (assigned.last_error != 'baseline'
                and now - assigned.delivered_at < _dt.timedelta(hours=DUE_GRACE_HOURS)):
            continue                                   # the assignment alert was only just sent
        log = BotNotificationLog.query.filter_by(
            kind='job_due', ref_id=job.id, member_id=job.assigned_member_id).first()
        if log is not None and (log.delivered_at is not None or log.attempts >= MAX_ATTEMPTS):
            continue
        out.append({'kind': 'job_due', 'ref_id': job.id, 'member_id': job.assigned_member_id,
                    'chat_id': job.assignee.telegram_chat_id,
                    'text': formatters.job_due_message(job)})
        if len(out) >= BATCH:
            break
    return out


def _pending_major_start(today, now):
    """The day-before reminder for an assigned project that has not started yet (sent once)."""
    out = []
    projects = (MajorMaintenance.query
                .join(BotMember, BotMember.id == MajorMaintenance.assigned_member_id)
                .filter(BotMember.status == 'approved', major_service.phase_filter('upcoming', today)).all())
    for project in projects:
        if project.starts_at.date() - _dt.timedelta(days=1) > today:
            continue
        assigned = BotNotificationLog.query.filter_by(
            kind='major', ref_id=project.id, member_id=project.assigned_member_id).first()
        if assigned is None or assigned.delivered_at is None:
            continue                                   # tell them about the assignment first
        if (assigned.last_error != 'baseline'
                and now - assigned.delivered_at < _dt.timedelta(hours=DUE_GRACE_HOURS)):
            continue
        log = BotNotificationLog.query.filter_by(
            kind='major_start', ref_id=project.id, member_id=project.assigned_member_id).first()
        if log is not None and (log.delivered_at is not None or log.attempts >= MAX_ATTEMPTS):
            continue
        out.append({'kind': 'major_start', 'ref_id': project.id, 'member_id': project.assigned_member_id,
                    'chat_id': project.assignee.telegram_chat_id,
                    'text': formatters.major_start_message(project)})
        if len(out) >= BATCH:
            break
    return out


def collect_pending(today=None, now=None):
    """Render the alerts that are due. Plain dicts out: the session closes after."""
    today = today or config.today()
    now = now or _dt.datetime.utcnow()
    # Defects are open until Completed; scheduled items until ticked done. An item of a trade that is
    # switched off is hidden from Telegram, so it is not announced there either.
    return (_pending_assignments(Defect, 'defect', Defect.status != 'Completed', formatters.defect_assigned_message)
            + _pending_assignments(MaintenanceJob, 'job',
                                   and_(MaintenanceJob.done.is_(False), maintenance_service.visible()),
                                   formatters.job_assigned_message)
            + _pending_assignments(MajorMaintenance, 'major',
                                   or_(major_service.phase_filter('ongoing', today),
                                       major_service.phase_filter('upcoming', today)),
                                   formatters.major_assigned_message)
            + _pending_due(today, now) + _pending_major_start(today, now))


def record_result(kind, ref_id, member_id, ok, error=None, permanent=False):
    log = BotNotificationLog.query.filter_by(kind=kind, ref_id=ref_id, member_id=member_id).first()
    if log is None:
        log = BotNotificationLog(kind=kind, ref_id=ref_id, member_id=member_id, attempts=0)
        db.session.add(log)
    log.attempts += 1
    if ok:
        log.delivered_at = datetime.datetime.utcnow()
        log.last_error = None
    else:
        log.last_error = (error or '')[:500]
        if permanent:
            log.attempts = MAX_ATTEMPTS
    db.session.commit()


def baseline():
    """
    On the very first run with an empty log, mark every existing assignment as already announced.

    Migration 0010 does this for upgraded databases; this covers an empty log on a database that
    already has assignments. Does nothing once the log has any rows.
    """
    if BotNotificationLog.query.first() is not None:
        return 0
    n = 0
    for kind, model in (('defect', Defect), ('job', MaintenanceJob)):
        for item in model.query.filter(model.assigned_member_id.isnot(None)).all():
            db.session.add(BotNotificationLog(
                kind=kind, ref_id=item.id, member_id=item.assigned_member_id, attempts=0,
                delivered_at=datetime.datetime.utcnow(), last_error='baseline'))
            n += 1
    db.session.commit()
    return n


def _keyboard(kind):
    label, data = ('📂 My defects', 'm:def:mine') if kind == 'defect' else ('👤 My jobs', 'm:maint:mine')   # job, major, due
    return InlineKeyboardMarkup([[InlineKeyboardButton(label, callback_data=data),
                                  InlineKeyboardButton('🏠 Home', callback_data='m:home')]])


async def poll(context):
    """JobQueue callback."""
    try:
        pending = await run_db(collect_pending)
    except Exception:
        logger.exception('Could not look for assignment alerts')
        return

    for item in pending:
        key = (item['kind'], item['ref_id'], item['member_id'])
        try:
            await context.bot.send_message(
                chat_id=item['chat_id'], text=item['text'], parse_mode=ParseMode.HTML,
                reply_markup=_keyboard('defect' if item['kind'] == 'defect' else 'job'))
            await run_db(record_result, *key, True)
        except Forbidden as exc:
            await run_db(record_result, *key, False, str(exc), True)
        except Exception as exc:
            logger.warning('Alert %s for %s %s failed: %s', item['kind'], item['ref_id'], item['member_id'], exc)
            await run_db(record_result, *key, False, str(exc))


# ---------------------------------------------------------------------------
# Access notices
# ---------------------------------------------------------------------------
def collect_access_notices():
    """
    Decisions the requester has not been told about (typically made in the
    website) and pending requests master control has not been told about.
    Plain dicts out: the session closes after this returns.
    """
    from botapp.ui import access_decision_keyboard    # keyboards are built by the sender
    out = []
    decided = (BotMember.query
               .filter(BotMember.status.in_(('approved', 'denied', 'revoked')),
                       or_(BotMember.notified_status.is_(None),
                           BotMember.notified_status != BotMember.status))
               .limit(BATCH).all())
    for m in decided:
        out.append({'kind': 'decision', 'member_id': m.id, 'chats': [m.telegram_chat_id],
                    'status': m.status, 'text': formatters.access_decision_notice(m.status)})

    masters = [x.telegram_chat_id for x in access.masters()]
    if masters:
        pending = (BotMember.query.filter_by(status='pending', masters_notified_at=None)
                   .limit(BATCH).all())
        for m in pending:
            out.append({'kind': 'request', 'member_id': m.id, 'chats': masters, 'status': 'pending',
                        'text': formatters.access_request_notice(access.serialize(m))})
    return out


def mark_access_notified(kind, member_id, status):
    m = BotMember.query.get(member_id)
    if m is None:
        return
    if kind == 'decision':
        m.notified_status = status
    else:
        m.masters_notified_at = _dt.datetime.utcnow()
    db.session.commit()


async def poll_access(context):
    """JobQueue callback: deliver access notices the interactive path did not."""
    from botapp.ui import access_decision_keyboard
    try:
        notices = await run_db(collect_access_notices)
    except Exception:
        logger.exception('Could not look for access notices')
        return

    for n in notices:
        delivered = False
        for chat_id in n['chats']:
            try:
                await context.bot.send_message(
                    chat_id=chat_id, text=n['text'], parse_mode=ParseMode.HTML,
                    reply_markup=access_decision_keyboard(n['member_id']) if n['kind'] == 'request' else None)
                delivered = True
            except Forbidden:
                delivered = True        # they blocked the bot; retrying cannot help
            except Exception as exc:
                logger.warning('Access notice for member %s failed: %s', n['member_id'], exc)
        if delivered:
            await run_db(mark_access_notified, n['kind'], n['member_id'], n['status'])
