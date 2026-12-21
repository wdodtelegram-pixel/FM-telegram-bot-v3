import pytest

from core import equipment
from core.fm import catalog
from core.models import EquipmentType, MaintenanceJob
from tests.test_api import auth, client, master                       # noqa: F401  (fixtures)


@pytest.fixture(autouse=True)
def restore_catalog():
    """catalog is process-wide state; put it back so tests stay independent."""
    saved = {k: dict(v) for k, v in catalog.CATEGORIES.items()}
    yield
    catalog.CATEGORIES.clear()
    catalog.CATEGORIES.update(saved)
    catalog.CATEGORY_NAMES[:] = [m['name'] for m in catalog.CATEGORIES.values()]
    catalog.KEY_BY_NAME.clear()
    catalog.KEY_BY_NAME.update({m['name']: k for k, m in catalog.CATEGORIES.items()})


def test_seeded_trades_are_acmv_lift_event_and_landscaping_with_the_old_three_disabled(session):
    assert [t.key for t in equipment.list_types()] == ['acmv', 'lift', 'event', 'landscaping']
    old = {t.key: t.active for t in equipment.list_types(include_inactive=True)}
    assert old['electrical'] is old['fire'] is old['plumbing'] is False      # kept, but switched off


def test_load_catalog_refreshes_in_place_and_includes_event(session):
    same_dict = catalog.CATEGORIES
    assert equipment.load_catalog() == 4
    assert same_dict is catalog.CATEGORIES and 'event' in catalog.CATEGORIES
    assert catalog.category_key('Event') == 'event'


def test_add_on_type_appears_in_the_catalog(session):
    equipment.create_type('crane', 'Tower Crane', 'Crane servicing', '🏗')
    equipment.load_catalog()
    assert catalog.CATEGORIES['crane']['name'] == 'Tower Crane'
    assert catalog.resolve_category('crane') == 'Tower Crane'


@pytest.mark.parametrize('key', ['', 'A', '1abc', 'has space', 'x' * 40])
def test_bad_keys_rejected(session, key):
    with pytest.raises(equipment.EquipmentError):
        equipment.create_type(key, 'Whatever')


def test_duplicates_rejected_case_insensitively(session):
    with pytest.raises(equipment.EquipmentError):
        equipment.create_type('ACMV', 'Something')
    with pytest.raises(equipment.EquipmentError):
        equipment.create_type('hvac', 'acmv')


def test_rename_keeps_jobs_in_step(session):
    t = equipment.get_by_key_or_name('plumbing')
    job = MaintenanceJob(job_ref='REN-1', category=t.name, equipment_type_id=t.id, description='x',
                         location='y', maintenance_type='Preventive', status='Yet to Start')
    session.add(job); session.flush()
    equipment.update_type(t.id, name='Plumbing, Water & Sanitary')
    assert MaintenanceJob.query.filter_by(job_ref='REN-1').one().category == 'Plumbing, Water & Sanitary'


def test_disabled_type_leaves_the_catalog_but_not_the_table(session):
    t = equipment.get_by_key_or_name('fire')
    equipment.update_type(t.id, active=False)
    equipment.load_catalog()
    assert 'fire' not in catalog.CATEGORIES
    assert EquipmentType.query.filter_by(key='fire').one().active is False


def test_empty_catalog_never_wipes_the_defaults():
    before = set(catalog.CATEGORIES)
    catalog.replace_categories({})
    assert set(catalog.CATEGORIES) == before


# --- deleting a category -------------------------------------------------------------------------------
def _defect(session, etype):
    from core.models import Defect
    d = Defect(title='Noise', description='loud', priority='low', kind='scheduled', equipment_type_id=etype.id,
               bot_reporter_id=1, reporter_label='Sam')
    session.add(d); session.flush()
    return d


def test_an_unused_type_can_be_deleted_and_leaves_the_catalog(session):
    t = equipment.create_type('crane', 'Tower Crane', emoji='🏗')
    equipment.load_catalog()
    assert 'crane' in catalog.CATEGORIES
    assert equipment.delete_type(t.id) == 'Tower Crane'
    assert EquipmentType.query.filter_by(key='crane').first() is None and 'crane' not in catalog.CATEGORIES


def test_the_event_category_can_be_deleted_once_nothing_uses_it(session):
    MaintenanceJob.query.filter(MaintenanceJob.category == 'Event').delete()
    session.flush()
    equipment.delete_type(equipment.get_by_key_or_name('event').id)
    assert equipment.get_by_key_or_name('event') is None and 'event' not in catalog.CATEGORIES


def test_a_type_in_use_cannot_be_deleted_and_the_message_counts_what_uses_it(session):
    t = equipment.get_by_key_or_name('lift')
    for i in range(2):
        session.add(MaintenanceJob(job_ref=f'DEL-{i}', category=t.name, equipment_type_id=t.id, description='x', location='y'))
    session.flush()
    with pytest.raises(equipment.EquipmentError, match=r'2 scheduled item\(s\) still use it.*Disable it instead'):
        equipment.delete_type(t.id)
    assert equipment.get_by_key_or_name('lift') is not None
    _defect(session, t)
    with pytest.raises(equipment.EquipmentError, match=r'2 scheduled item\(s\) and 1 defect report\(s\)'):
        equipment.delete_type(t.id)


def test_a_defect_report_alone_blocks_deleting_and_so_does_a_soft_deleted_one(session):
    import datetime
    t = equipment.create_type('hoist', 'Hoist')
    d = _defect(session, t)
    with pytest.raises(equipment.EquipmentError, match=r'1 defect report\(s\)'):
        equipment.delete_type(t.id)
    d.deleted_at = datetime.datetime.utcnow(); session.flush()
    with pytest.raises(equipment.EquipmentError, match=r'1 defect report\(s\)'):
        equipment.delete_type(t.id)


def test_deleting_an_unknown_type_is_an_error(session):
    with pytest.raises(equipment.EquipmentError, match='No such'):
        equipment.delete_type(999999)


def test_api_delete_needs_a_master_and_maps_errors(client, master, session):
    assert client.delete('/api/equipment-types/1').status_code == 401
    h = auth(client)
    t = equipment.create_type('crane', 'Tower Crane')
    assert client.delete(f'/api/equipment-types/{t.id}', headers=h).status_code == 204
    assert client.delete(f'/api/equipment-types/{t.id}', headers=h).status_code == 404
    lift = equipment.get_by_key_or_name('lift')
    session.add(MaintenanceJob(job_ref='DEL-9', category=lift.name, equipment_type_id=lift.id, description='x', location='y'))
    session.flush()
    r = client.delete(f'/api/equipment-types/{lift.id}', headers=h)
    assert r.status_code == 400 and '1 scheduled item(s) still use it' in r.get_json()['error']
    listed = client.get('/api/equipment-types', headers=h).get_json()['items']
    assert 'lift' in [i['key'] for i in listed] and 'crane' not in [i['key'] for i in listed]
