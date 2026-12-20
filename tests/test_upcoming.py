"""Telegram overview of everything not done: sortable by date, filterable, paged."""
import asyncio
import datetime
from types import SimpleNamespace

import pytest
from telegram.error import BadRequest

from botapp import ui
from botapp.handlers import browse
from core import equipment
from core.fm import formatters
from core.models import Defect, DefectComment, MajorMaintenance, MaintenanceJob
from core.services import maintenance_service as ms
from tests.harness import Chat, callbacks, labels, make_app
from botapp import admin

TODAY = datetime.date(2026, 12, 3)
D = datetime.timedelta


def _job(session, ref, due, trade='acmv', **kw):
    t = equipment.get_by_key_or_name(trade)
    j = MaintenanceJob(job_ref=ref, category=t.name, equipment_type_id=t.id, description=f'Task {ref}',
                       location='Roof', estimated_completion=due, **kw)
    session.add(j); session.flush()
    return j


@pytest.fixture
def clean(session, world):
    DefectComment.query.delete(); MaintenanceJob.query.delete(); Defect.query.delete(); session.flush()
    equipment.load_catalog()


def refs(data):
    return [j.job_ref for j in data['items']]


def test_soonest_puts_the_earliest_date_first_then_the_nearest_and_undated_last(session, clean):
    _job(session, 'LATER', TODAY + D(days=40)); _job(session, 'NODATE', None)
    _job(session, 'SOON', TODAY + D(days=2)); _job(session, 'OLD', TODAY - D(days=9)); _job(session, 'LATE1', TODAY - D(days=1))
    assert refs(ms.upcoming('soonest', 'all', TODAY)) == ['OLD', 'LATE1', 'SOON', 'LATER', 'NODATE']


def test_latest_reverses_the_dates_and_keeps_undated_last(session, clean):
    _job(session, 'A', TODAY + D(days=40)); _job(session, 'B', TODAY - D(days=9)); _job(session, 'C', None)
    _job(session, 'D', TODAY + D(days=2))
    assert refs(ms.upcoming('latest', 'all', TODAY)) == ['A', 'D', 'B', 'C']


def test_by_trade_groups_in_catalog_order_with_soonest_inside_each(session, clean):
    _job(session, 'L2', TODAY + D(days=5), 'lift'); _job(session, 'A2', TODAY + D(days=9), 'acmv')
    _job(session, 'L1', TODAY + D(days=1), 'lift'); _job(session, 'A1', TODAY + D(days=3), 'acmv')
    _job(session, 'G1', TODAY + D(days=2), 'landscaping', zone=1)
    assert refs(ms.upcoming('trade', 'all', TODAY)) == ['A1', 'A2', 'L1', 'L2', 'G1']          # ACMV, Lift, Landscaping


@pytest.mark.parametrize('offset, week, month', [
    (-1, False, False), (0, True, True), (6, True, True),
    (7, False, True), (29, False, True), (30, False, False)])
def test_filter_boundaries(session, clean, offset, week, month):
    _job(session, 'EDGE', TODAY + D(days=offset))
    assert ('EDGE' in refs(ms.upcoming('soonest', 'week', TODAY))) is week
    assert ('EDGE' in refs(ms.upcoming('soonest', 'month', TODAY))) is month
    assert 'EDGE' in refs(ms.upcoming('soonest', 'all', TODAY))


def test_counts_cover_everything_not_done_whatever_the_filter(session, clean):
    _job(session, 'O1', TODAY - D(days=2)); _job(session, 'O2', TODAY - D(days=1)); _job(session, 'W1', TODAY + D(days=3))
    _job(session, 'M1', TODAY + D(days=20)); _job(session, 'N1', None)
    c = ms.upcoming('soonest', 'week', TODAY)['counts']
    assert c == {'total': 5, 'week': 1, 'month': 2, 'undated': 1}               # past items count in the total only
    with pytest.raises(ms.MaintenanceError):
        ms.upcoming('soonest', 'overdue', TODAY)                                 # the filter is gone


def test_done_switched_off_and_major_are_excluded(session, clean):
    _job(session, 'DONE', TODAY, done=True)
    _job(session, 'FIRE', TODAY, 'fire')                       # switched off by migration 0011
    session.add(MajorMaintenance(ref='MAJ-U', title='Big project', starts_at=datetime.datetime(2026, 12, 4, 9)))
    _job(session, 'KEEP', TODAY)
    out = ms.upcoming('soonest', 'all', TODAY)
    assert refs(out) == ['KEEP'] and out['counts']['total'] == 1


def test_bad_sort_or_filter_is_refused(session, clean):
    with pytest.raises(ms.MaintenanceError):
        ms.upcoming('sideways', 'all')
    with pytest.raises(ms.MaintenanceError):
        ms.upcoming('soonest', 'never')


# --- paging + text ---------------------------------------------------------------
def test_paging_clamps_and_every_page_fits_in_a_telegram_message(session, clean):
    today = datetime.date.today()
    for i in range(200):
        j = _job(session, f'P-{i:03d}', today + D(days=i), 'landscaping', zone=2, frequency='Half-yearly')
        j.description = 'A very long description of the work to be carried out ' * 3
        j.location = 'Podium garden level 3 near the east stair core'
    text, pages, page = browse._render_upcoming('s', 'a', 0)
    assert pages == 25 and page == 0 and len(text) < 4000
    assert browse._render_upcoming('s', 'a', 999)[2] == 24                      # beyond the end: the last page
    assert browse._render_upcoming('s', 'a', -5)[2] == 0
    assert max(len(browse._render_upcoming('s', 'a', p)[0]) for p in range(pages)) < 4000


def test_message_shows_icons_relative_dates_and_details(session, clean):
    from core.models import Building
    b = Building(name='Block 2', address=''); session.add(b); session.flush()
    _job(session, 'LATE', TODAY - D(days=3), building_id=b.id, frequency='Monthly')
    _job(session, 'SOON', TODAY + D(days=1), 'landscaping', zone=3)
    _job(session, 'FAR', TODAY + D(days=30), 'lift')
    data = ms.upcoming('soonest', 'all', TODAY)
    text = formatters.upcoming_message(data['items'], data['counts'], 'soonest', 'all', 0, 1, TODAY)
    assert 'overdue' not in text.lower() and '🔴' not in text and 'tomorrow' in text and 'in 30 days' in text
    assert 'Block 2' in text and 'Zone 3' in text and 'Monthly' in text and 'LATE' in text
    assert '1 this week · 3 not done' in text
    grouped = formatters.upcoming_message(ms.upcoming('trade', 'all', TODAY)['items'], data['counts'], 'trade', 'all', 0, 1, TODAY)
    assert grouped.index('ACMV') < grouped.index('Lift') < grouped.index('Landscaping')


def test_empty_states(session, clean):
    for show, phrase in (('all', 'Nothing is outstanding'), ('week', '7 days'), ('month', '30 days')):
        data = ms.upcoming('soonest', show, TODAY)
        assert phrase in formatters.upcoming_message([], data['counts'], 'soonest', show, 0, 1, TODAY)


# --- through the real bot -----------------------------------------------------------
@pytest.fixture
def chat(session, clean):
    app, bot = make_app()
    admin.add_member(9501, 'Mo')
    return Chat(app, bot, 9501, 'Mo')


def test_the_maintenance_menu_and_upcoming_command(session, chat):
    today = datetime.date.today()
    _job(session, 'LATE', today - D(days=2)); _job(session, 'SOON', today + D(days=2))
    chat.say('/start')
    assert 'm:up:s:a:0' in callbacks(chat.tap('m:maint'))
    out = chat.tap('m:up:s:a:0')
    assert 'Upcoming maintenance' in out[1] and out[1].index('Task LATE') < out[1].index('Task SOON')
    assert {'m:maint', 'm:home'} <= set(callbacks(out))
    assert 'Task SOON' in chat.say('/upcoming')[1]


def test_tapping_sort_cycles_and_filters_apply_and_paging_works(session, chat):
    today = datetime.date.today()
    for i in range(20):
        _job(session, f'Q-{i:02d}', today + D(days=i))
    first = chat.say('/upcoming')
    assert 'Sorted: <b>Soonest first</b>' in first[1] and 'page 1 of 3' in first[1]
    assert 'm:up:l:a:0' in callbacks(first)                                          # sort cycles to Latest
    latest = chat.tap('m:up:l:a:0')
    assert 'Sorted: <b>Latest first</b>' in latest[1] and latest[1].index('Q-19') < latest[1].index('Q-18')
    assert 'Sorted: <b>By trade</b>' in chat.tap('m:up:t:a:0')[1]
    week = chat.tap('m:up:s:w:0')
    assert 'Showing: <b>This week</b>' in week[1] and 'Q-07' not in week[1] and 'Q-06' in week[1]
    assert any(l.startswith('✔ ') and 'This week' in l for l in labels(week))         # the current filter is marked
    p2 = chat.tap('m:up:s:a:1')
    assert 'page 2 of 3' in p2[1] and 'm:up:s:a:0' in callbacks(p2) and 'm:up:s:a:2' in callbacks(p2)
    p3 = chat.tap('m:up:s:a:2')
    assert 'Next ▶' not in labels(p3) and 'Q-19' in p3[1]
    assert 'Prev' not in ' '.join(labels(first))                                     # no Prev on page 1
    assert callbacks(chat.tap('m:maint')) and chat.tap('m:home')                     # Back and Home still work


def test_tapping_the_screen_already_shown_is_not_an_error():
    async def run():
        class Query:
            async def edit_message_text(self, *a, **k):
                raise BadRequest('Message is not modified: specified new message content and reply markup are exactly the same')
        await ui.reply(SimpleNamespace(callback_query=Query(), effective_chat=None), 'same text')
    asyncio.run(run())                                                               # must not raise

    async def other():
        class Query:
            async def edit_message_text(self, *a, **k):
                raise BadRequest('Message to edit not found')
        await ui.reply(SimpleNamespace(callback_query=Query(), effective_chat=None), 'x')
    with pytest.raises(BadRequest):
        asyncio.run(other())                                                         # real errors still surface


def test_items_show_their_start_and_end_not_a_due_date(session, clean):
    from core.models import MaintenanceJob
    j = _job(session, 'SPAN', TODAY + D(days=2))
    j.starts_at = datetime.datetime(2026, 12, 5, 8, 0); j.ends_at = datetime.datetime(2026, 12, 5, 18, 0); session.flush()
    data = ms.upcoming('soonest', 'all', TODAY)
    text = formatters.upcoming_message(data['items'], data['counts'], 'soonest', 'all', 0, 1, TODAY)
    assert 'Sat 05 Dec 08:00-18:00' in text
    block = formatters._job_block(j)
    assert 'Start: Sat 05 Dec 2026 08:00' in block and 'End: Sat 05 Dec 2026 18:00' in block and 'Due:' not in block


def test_the_removed_overdue_buttons_in_old_messages_still_work(session, chat):
    chat.say('/start')
    assert chat.say('/upcoming')                                    # the command still works
    out = chat.tap('m:up:s:o:0')                                    # an old "Overdue" chip: shows everything
    assert out and 'Upcoming maintenance' in out[1] and 'overdue' not in out[1].lower()
