"""Trade lists in Telegram: six per page, a Filter button (block / level / zone), and the landscaping zone maps."""
import datetime

import pytest

from botapp import admin
from core.fm import levels
from core.models import Building, MaintenanceJob, ZoneLayout
from tests.harness import Chat, callbacks, labels, make_app

PNG = b'\x89PNG\r\n\x1a\n' + b'0' * 40


@pytest.fixture
def chat(session, world):
    app, bot = make_app()
    admin.add_member(9301, 'Mo')
    return Chat(app, bot, 9301, 'Mo')


def _add(session, ref, cat, loc, building=None, zone=None, day=3):
    session.add(MaintenanceJob(job_ref=ref, category=cat, description=f'Task {ref}', location=loc,
                               building_id=building.id if building else None, zone=zone,
                               starts_at=datetime.datetime(2027, 1, day, 9), ends_at=datetime.datetime(2027, 1, day, 12)))
    session.flush()


def test_level_parsing():
    assert levels.level_of('Level 3 Plant Room') == ('l3', 'Level 3')
    assert levels.level_of('Podium Level 1') == ('l1', 'Level 1')
    assert levels.level_of('Basement Plant Room')[1] == 'Basement'
    assert levels.level_of('Roof')[1] == 'Roof'
    assert levels.level_of('') == levels.OTHER and levels.level_of(None) == levels.OTHER
    assert levels.sort_key('bsm') < levels.sort_key('l1') < levels.sort_key('l10') < levels.sort_key('roof') < levels.sort_key('oth')


def test_long_trade_list_is_paged_not_flooded(session, world, chat):
    for i in range(14):
        _add(session, f'ACMV-X{i:02d}', 'ACMV', 'Level 3 Plant Room', world['building'], day=1 + i)
    session.commit()
    out = chat.tap('m:svc:acmv')
    assert out[1].count('<code>ACMV-X') == 6 and 'page 1 of 3' in out[1]
    assert len(out[1]) < 3900                                   # one bubble
    cbs = callbacks(out)
    assert 'm:c:acmv:n:0:1' in cbs and 'm:fm:acmv' in cbs
    page3 = chat.tap('m:c:acmv:n:0:2')
    assert page3[1].count('<code>ACMV-X') == 2 and 'm:c:acmv:n:0:1' in callbacks(page3)
    assert chat.tap('m:c:acmv:n:0:99')[1].count('<code>') == 2     # out-of-range page is clamped


def test_filter_by_block_and_level(session, world, chat):
    b1 = world['building']
    b2 = Building(name='Tower B', address='2 Test Rd'); session.add(b2); session.flush()
    _add(session, 'ACMV-A1', 'ACMV', 'Level 3 Plant Room', b1)
    _add(session, 'ACMV-A2', 'ACMV', 'Roof', b1)
    _add(session, 'ACMV-B1', 'ACMV', 'Level 3 AHU', b2)
    session.commit()
    menu = chat.tap('m:fm:acmv')
    assert {'m:fp:acmv:b', 'm:fp:acmv:l'} <= set(callbacks(menu)) and 'm:fp:acmv:z' not in callbacks(menu)
    blocks = chat.tap('m:fp:acmv:b')
    assert labels(blocks)[:2] == ['Tower A (2)', 'Tower B (1)']
    only_a = chat.tap(f'm:c:acmv:b:{b1.id}:0')
    assert 'ACMV-A1' in only_a[1] and 'ACMV-A2' in only_a[1] and 'ACMV-B1' not in only_a[1]
    assert 'Filtered: Tower A' in only_a[1] and 'm:c:acmv:n:0:0' in callbacks(only_a)
    levels_screen = chat.tap('m:fp:acmv:l')
    assert labels(levels_screen)[:6] == ['Level 1 (0)', 'Level 2 (0)', 'Level 3 (2)', 'Level 4 (0)', 'Level 5 (0)', 'Level 6 (0)']
    assert len([c for c in callbacks(levels_screen) if c.startswith('m:c:acmv:l:')]) == 6
    l3 = chat.tap('m:c:acmv:l:l3:0')
    assert 'ACMV-A1' in l3[1] and 'ACMV-B1' in l3[1] and 'ACMV-A2' not in l3[1]
    empty = chat.tap('m:c:acmv:l:l9:0')
    assert 'Nothing matches' in empty[1]


def test_landscaping_filters_by_zone_and_offers_zone_maps(session, world, chat):
    _add(session, 'LAND-Z1', 'Landscaping', 'Podium Garden', zone=1)
    _add(session, 'LAND-Z2', 'Landscaping', 'Entrance Drive', zone=2)
    session.commit()
    assert 'm:zm' in callbacks(chat.tap('m:svc:landscaping'))
    assert 'm:fp:landscaping:z' in callbacks(chat.tap('m:fm:landscaping'))
    z2 = chat.tap('m:c:landscaping:z:2:0')
    assert 'LAND-Z2' in z2[1] and 'LAND-Z1' not in z2[1] and 'Filtered: Zone 2' in z2[1]


def test_zone_maps_send_the_picture(session, world, chat):
    session.add(ZoneLayout(zone=2, image=PNG, mime='image/png', filename='z2.png'))
    session.commit()
    menu = chat.tap('m:zm')
    assert labels(menu)[:4] == ['🗺 Zone 1 (no map)', '🗺 Zone 2', '🗺 Zone 3 (no map)', '🗺 Zone 4 (no map)']
    photo = chat.tap('m:zi:2')
    assert photo[1].startswith('[photo]') and 'Zone 2' in photo[1] and 'm:zf:2' in callbacks(photo)
    assert chat.tap('m:zf:2')[1].startswith('[file]')
    none = chat.tap('m:zi:1')
    assert 'No layout map' in none[1]
