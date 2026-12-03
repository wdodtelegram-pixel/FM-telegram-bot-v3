import datetime

from botapp import notifications as n
from core.models import BotMember, BotNotificationLog, Defect, MaintenanceJob
from core.services import assignment_service as asg

TODAY = datetime.date(2026, 12, 3)
NOW = datetime.datetime(2026, 12, 3, 12, 0)


def _member(session, chat=5001, name='Tina', status='approved', **kw):
    m = BotMember(telegram_chat_id=chat, display_name=name, status=status, tier='end_user', **kw)
    session.add(m); session.flush()
    return m


def _defect(session, world, member=None):
    d = Defect(title='Leak', description='Roof', priority='high', building_id=world['building'].id,
               reporter_id=world['csr'].id)
    session.add(d); session.flush()
    if member:
        asg.assign('defect', d, member.id)
    return d


def _job(session, member=None, ref='NT-1', **kw):
    kw.setdefault('status', 'Yet to Start')
    j = MaintenanceJob(job_ref=ref, category='ACMV', description='Filter', location='L3',
                       maintenance_type='Preventive', **kw)
    session.add(j); session.flush()
    if member:
        asg.assign('job', j, member.id)
    return j


def _for(items, kind, ref):
    return [p for p in items if p['kind'] == kind and p['ref_id'] == ref]


def test_defect_alert_goes_to_an_end_user_with_no_web_account_once(session, world):
    m = _member(session)                                   # Telegram-only: user_id is None
    d = _defect(session, world, m)
    got = _for(n.collect_pending(TODAY, NOW), 'defect', d.id)
    assert len(got) == 1 and got[0]['chat_id'] == 5001 and 'Leak' in got[0]['text']
    n.record_result('defect', d.id, m.id, True)
    assert not _for(n.collect_pending(TODAY, NOW), 'defect', d.id)


def test_scheduled_item_alert_goes_to_the_assignee(session, world):
    m = _member(session)
    j = _job(session, m)
    got = _for(n.collect_pending(TODAY, NOW), 'job', j.id)
    assert len(got) == 1 and 'scheduled item' in got[0]['text'] and 'Filter' in got[0]['text']


def test_unassigned_or_unapproved_gets_no_alert(session, world):
    d = _defect(session, world)                            # nobody assigned
    assert not _for(n.collect_pending(TODAY, NOW), 'defect', d.id)
    m = _member(session, 5002, status='revoked')
    d.assigned_member_id = m.id; session.flush()           # revoked members are not messaged
    assert not _for(n.collect_pending(TODAY, NOW), 'defect', d.id)


def test_failures_retry_then_give_up(session, world):
    m = _member(session)
    d = _defect(session, world, m)
    for _ in range(n.MAX_ATTEMPTS):
        assert _for(n.collect_pending(TODAY, NOW), 'defect', d.id)
        n.record_result('defect', d.id, m.id, False, 'boom')
    assert not _for(n.collect_pending(TODAY, NOW), 'defect', d.id)


def test_blocked_bot_is_not_retried(session, world):
    m = _member(session)
    d = _defect(session, world, m)
    n.record_result('defect', d.id, m.id, False, 'Forbidden', permanent=True)
    assert not _for(n.collect_pending(TODAY, NOW), 'defect', d.id)


def test_reassigning_alerts_the_new_person_and_the_same_person_again(session, world):
    a, b = _member(session), _member(session, 5002, 'Bo')
    d = _defect(session, world, a)
    n.record_result('defect', d.id, a.id, True)
    assert not _for(n.collect_pending(TODAY, NOW), 'defect', d.id)
    asg.assign('defect', d, b.id)
    got = _for(n.collect_pending(TODAY, NOW), 'defect', d.id)
    assert len(got) == 1 and got[0]['chat_id'] == 5002
    n.record_result('defect', d.id, b.id, True)
    asg.assign('defect', d, None); asg.assign('defect', d, b.id)      # unassign, then assign again
    assert _for(n.collect_pending(TODAY, NOW), 'defect', d.id)


def test_due_reminder_comes_the_day_before_after_the_assignment_alert_has_settled(session, world):
    m = _member(session)
    j = _job(session, m, starts_at=datetime.datetime(2026, 12, 4, 9, 0))      # tomorrow
    assert not _for(n.collect_pending(TODAY, NOW), 'job_due', j.id)          # not yet told about the assignment
    n.record_result('job', j.id, m.id, True)
    assert not _for(n.collect_pending(TODAY, NOW), 'job_due', j.id)          # alert was sent seconds ago
    BotNotificationLog.query.filter_by(kind='job', ref_id=j.id).one().delivered_at = NOW - datetime.timedelta(hours=7)
    session.flush()
    got = _for(n.collect_pending(TODAY, NOW), 'job_due', j.id)
    assert len(got) == 1 and 'due soon' in got[0]['text']
    n.record_result('job_due', j.id, m.id, True)
    assert not _for(n.collect_pending(TODAY, NOW), 'job_due', j.id)          # only once


def test_no_reminder_when_not_due_yet_when_completed_or_overdue_is_flagged(session, world):
    m = _member(session)
    late = datetime.timedelta(hours=7)
    far = _job(session, m, 'NT-1', starts_at=datetime.datetime(2026, 12, 20, 9, 0))
    done = _job(session, m, 'NT-2', starts_at=datetime.datetime(2026, 12, 4, 9, 0), status='Completed')
    over = _job(session, m, 'NT-3', starts_at=datetime.datetime(2026, 11, 25, 9, 0))
    for j in (far, over):
        n.record_result('job', j.id, m.id, True)
        BotNotificationLog.query.filter_by(kind='job', ref_id=j.id).one().delivered_at = NOW - late
    session.flush()
    items = n.collect_pending(TODAY, NOW)
    assert not _for(items, 'job_due', far.id) and not _for(items, 'job_due', done.id)
    assert 'Overdue' in _for(items, 'job_due', over.id)[0]['text']


def test_baseline_only_when_log_is_empty(session, world):
    BotNotificationLog.query.delete(); session.flush()
    m = _member(session)
    _defect(session, world, m)
    assert n.baseline() >= 1
    assert n.baseline() == 0
