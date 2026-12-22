"""The layered button menu: four buttons on /start, each opens a sub-menu in place."""
import pytest

from botapp import admin
from core import access
from tests.harness import Chat, callbacks, labels, make_app


@pytest.fixture
def chat(session, world):
    app, bot = make_app()
    admin.add_member(9101, 'Mo')
    return Chat(app, bot, 9101, 'Mo')


def test_start_welcomes_by_name_and_asks_the_question(chat):
    out = chat.say('/start')
    text = out[1]
    assert 'Welcome, <b>Mo</b>' in text
    assert 'Building &amp; Facilities Management' in text
    assert 'Maintenance schedules and building defects, in one place.' in text
    assert text.rstrip().endswith('What would you like to look at today?')
    assert [l.split(' ', 1)[-1] for l in labels(out)] == ['Maintenance', 'Defects', 'Schedule', 'Others']


def test_submenus_open_in_the_same_message(chat):
    chat.say('/start')
    out = chat.tap('m:maint')
    assert out[3] is True                                   # edited in place, not a new message
    assert 'm:maint:service' in callbacks(out) and 'm:home' in callbacks(out)   # Back = Home at this level


def test_maintenance_leads_to_service_then_a_dashboard_or_each_trade(chat):
    chat.say('/start'); chat.tap('m:maint')
    assert {'m:maint:service', 'm:maint:mine'} <= set(callbacks(chat.last()))
    assert 'm:maint:pending' not in callbacks(chat.last())            # the Outstanding button is gone
    out = chat.tap('m:maint:service')
    cbs = callbacks(out)
    assert 'm:svc:all' in cbs
    assert {'m:svc:acmv', 'm:svc:lift', 'm:svc:landscaping'} <= set(cbs)
    assert not {'m:svc:electrical', 'm:svc:fire', 'm:svc:plumbing'} & set(cbs)      # switched off: hidden
    assert 'm:maint' in cbs                                  # Back goes to Maintenance
    result = chat.tap('m:svc:acmv')
    assert 'ACMV' in result[1] and callbacks(result) == ['m:maint:service', 'm:home']


def test_every_result_has_only_back_and_home(chat):
    chat.say('/start')
    for tap, back in [('m:svc:all', 'm:maint:service'), ('m:maint:pending', 'm:maint'),
                      ('m:maint:mine', 'm:maint'), ('m:def:list', 'm:def'), ('m:def:mine', 'm:def'),
                      ('m:sch:today', 'm:sch'), ('m:sch:week', 'm:sch'), ('m:sch:month', 'm:sch'),
                      ('m:sch:overdue', 'm:sch'), ('m:oth:me', 'm:oth'), ('m:oth:help', 'm:oth')]:       # the removed Overdue button still works (as 7 days)
        assert callbacks(chat.tap(tap)) == [back, 'm:home'], tap


def test_home_returns_to_the_main_menu(chat):
    chat.say('/start'); chat.tap('m:def')
    assert callbacks(chat.tap('m:home')) == ['m:maint', 'm:def', 'm:sch', 'm:oth']


def test_defects_and_schedule_menus_offer_the_guided_flows(chat):
    chat.say('/start')
    assert 'menu:report' in callbacks(chat.tap('m:def'))
    assert 'menu:events' in callbacks(chat.tap('m:sch'))


def test_access_button_is_for_master_control_only(chat):
    chat.say('/start')
    assert 'm:oth:access' not in callbacks(chat.tap('m:oth'))
    admin.add_member(9102, 'Boss', tier='master_control')
    boss = Chat(chat.app, chat.bot, 9102, 'Boss')
    boss.say('/start')
    assert 'm:oth:access' in callbacks(boss.tap('m:oth'))
    assert 'Access' in boss.tap('m:oth:access')[1]


def test_a_stranger_gets_no_menu(session, world):
    app, bot = make_app()
    out = Chat(app, bot, 9199, 'Nobody').say('/start')
    assert 'm:maint' not in callbacks(out)


def test_menu_command_and_home_inside_a_guided_flow(chat):
    chat.say('/report')
    out = chat.tap('m:home')                                 # Home mid-flow drops the draft
    assert callbacks(out) == ['m:maint', 'm:def', 'm:sch', 'm:oth']
    assert callbacks(chat.say('/menu')) == ['m:maint', 'm:def', 'm:sch', 'm:oth']
