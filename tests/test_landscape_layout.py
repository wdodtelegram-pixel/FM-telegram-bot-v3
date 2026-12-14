"""Landscaping zone layouts and pins."""
import base64
import datetime
import io

import pytest

from core import equipment
from core.models import Defect, DefectComment, LandscapeArea, LandscapePin, MaintenanceJob, ZoneLayout
from core.services import landscape_service as ls, layout_service as lay
from tests.test_api import auth, client, master                       # noqa: F401  (fixtures)

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==')
JPG = b'\xff\xd8\xff\xe0' + b'0' * 64
WEBP = b'RIFF\x24\x00\x00\x00WEBPVP8 ' + b'0' * 20


@pytest.fixture
def clean(session, world):
    DefectComment.query.delete(); LandscapePin.query.delete(); ZoneLayout.query.delete()
    MaintenanceJob.query.delete(); Defect.query.delete(); LandscapeArea.query.delete(); session.flush()
    equipment.load_catalog()


def with_layout(zone=1):
    return lay.set_layout(zone, PNG, 'zone1.png')


# --- layouts ---------------------------------------------------------------------------------------------------
def test_layout_accepts_png_jpg_webp_and_replaces_in_place(session, clean):
    for data, mime in ((PNG, 'image/png'), (JPG, 'image/jpeg'), (WEBP, 'image/webp')):
        assert lay.set_layout(1, data, 'a').mime == mime
    assert ZoneLayout.query.count() == 1
    assert lay.get_layout(1).image == WEBP and lay.get_layout(2) is None


def test_layout_rejects_the_wrong_things(session, clean):
    for data, msg in ((b'', 'empty'), (b'%PDF-1.4 data', 'PNG, JPG or WebP'), (b'GIF89a....', 'PNG, JPG or WebP'),
                      (PNG + b'0' * (5 * 1024 * 1024), 'larger than 5 MB')):
        with pytest.raises(lay.LayoutError, match=msg):
            lay.set_layout(1, data)
    for zone in (0, 5, 'x', None):
        with pytest.raises(lay.LayoutError):
            lay.set_layout(zone, PNG)


def test_the_type_comes_from_the_bytes_not_the_filename(session, clean):
    with pytest.raises(lay.LayoutError):
        lay.set_layout(1, b'<html>not an image</html>', 'map.png')


def test_status_and_deleting_a_layout_removes_its_pins(session, clean):
    with_layout(1); with_layout(3)
    lay.create_pin({'zone': 1, 'x': .1, 'y': .2, 'label': 'A'}); lay.create_pin({'zone': 1, 'x': .3, 'y': .4, 'label': 'B'})
    lay.create_pin({'zone': 3, 'x': .5, 'y': .5, 'label': 'C'})
    st = {z['zone']: z for z in lay.layouts_status()}
    assert [st[z]['has_image'] for z in (1, 2, 3, 4)] == [True, False, True, False] and (st[1]['pin_count'], st[3]['pin_count'], st[2]['pin_count']) == (2, 1, 0)
    assert lay.delete_layout(1) == 2 and lay.delete_layout(2) == 0
    assert LandscapePin.query.count() == 1 and lay.get_layout(1) is None


# --- pins ------------------------------------------------------------------------------------------------------
def test_a_pin_needs_the_layout_a_position_and_a_label(session, clean):
    with pytest.raises(lay.LayoutError, match='Import the layout'):
        lay.create_pin({'zone': 1, 'x': .5, 'y': .5, 'label': 'x'})
    with_layout(1)
    for bad in ({'x': 2, 'y': .5, 'label': 'x'}, {'x': .5, 'y': -1, 'label': 'x'}, {'x': 'a', 'y': .5, 'label': 'x'}, {'y': .5, 'label': 'x'}):
        with pytest.raises(lay.LayoutError):
            lay.create_pin({'zone': 1, **bad})
    with pytest.raises(lay.LayoutError, match='label'):
        lay.create_pin({'zone': 1, 'x': .5, 'y': .5})
    p = lay.create_pin({'zone': 1, 'x': 0, 'y': 1, 'label': '  Broken sprinkler  ', 'note': ' near the gate '})
    assert (p.label, p.note, p.x, p.y, p.job_id, p.area_id) == ('Broken sprinkler', 'near the gate', 0, 1, None, None)


def test_a_pin_can_link_an_existing_item_and_takes_its_description_as_the_label(session, clean):
    with_layout(1)
    area = ls.create_area({'zone': 1, 'name': 'Butterfly Garden', 'week': 1})
    ls.generate_visits((2027, 1), 1, today=datetime.date(2026, 12, 14))
    job = MaintenanceJob.query.one()
    p = lay.create_pin({'zone': 1, 'x': .4, 'y': .6, 'job_id': job.id, 'area_id': area.id})
    assert p.job_id == job.id and p.label == job.description and p.area_id == area.id
    with pytest.raises(lay.LayoutError, match='does not exist'):
        lay.create_pin({'zone': 1, 'x': .4, 'y': .6, 'job_id': 99999})


def test_a_pin_can_create_a_landscaping_item_or_an_event(session, clean):
    with_layout(2)
    area = ls.create_area({'zone': 2, 'name': 'Cooling Tower', 'week': 2})
    p = lay.create_pin({'zone': 2, 'x': .2, 'y': .2, 'area_id': area.id, 'label': 'Dead shrub',
                        'new_item': {'category': 'landscaping', 'description': 'Replace dead shrub',
                                     'starts_at': '2027-01-12 09:00', 'ends_at': '2027-01-12 11:00'}})
    job = p.job
    assert (job.category, job.zone, job.location, job.landscape_area_id) == ('Landscaping', 2, 'Cooling Tower', area.id)
    assert job.description == 'Replace dead shrub' and job.starts_at == datetime.datetime(2027, 1, 12, 9, 0)
    e = lay.create_pin({'zone': 2, 'x': .7, 'y': .7, 'label': 'Tree felling',
                        'new_item': {'category': 'event', 'description': 'Tree felling', 'starts_at': '2027-01-13 09:00', 'ends_at': '2027-01-13 12:00'}})
    assert (e.job.category, e.job.zone, e.job.location) == ('Event', None, 'Tree felling')
    with pytest.raises(lay.LayoutError, match='Landscaping item or an Event'):
        lay.create_pin({'zone': 2, 'x': .1, 'y': .1, 'label': 'x', 'new_item': {'category': 'acmv', 'description': 'x'}})
    n = MaintenanceJob.query.count()
    with pytest.raises(lay.LayoutError):
        lay.create_pin({'zone': 2, 'x': .1, 'y': .1, 'label': 'x', 'new_item': {'category': 'event', 'description': 'x', 'starts_at': 'not a date'}})
    assert MaintenanceJob.query.count() == n


def test_an_area_must_belong_to_the_pins_zone(session, clean):
    with_layout(1)
    other = ls.create_area({'zone': 3, 'name': 'Hillview Link', 'week': 3})
    with pytest.raises(lay.LayoutError, match='zone 3, not zone 1'):
        lay.create_pin({'zone': 1, 'x': .5, 'y': .5, 'label': 'x', 'area_id': other.id})


def test_moving_editing_and_deleting_a_pin(session, clean):
    with_layout(1)
    p = lay.create_pin({'zone': 1, 'x': .1, 'y': .1, 'label': 'A'})
    lay.update_pin(p, {'x': .9, 'y': .8})
    assert (p.x, p.y, p.label) == (.9, .8, 'A')
    lay.update_pin(p, {'label': 'B', 'note': 'n'})
    assert (p.label, p.note) == ('B', 'n')
    for bad in ({'x': 5}, {'label': ' '}):
        with pytest.raises(lay.LayoutError):
            lay.update_pin(p, bad)
    lay.delete_pin(p)
    assert LandscapePin.query.count() == 0


def test_deleting_the_item_or_the_area_keeps_the_pin(session, clean):
    with_layout(1)
    area = ls.create_area({'zone': 1, 'name': 'A', 'week': 1})
    p = lay.create_pin({'zone': 1, 'x': .5, 'y': .5, 'label': 'x', 'area_id': area.id,
                        'new_item': {'category': 'landscaping', 'description': 'd', 'starts_at': '2027-01-12 09:00', 'ends_at': '2027-01-12 10:00'}})
    pid, jid = p.id, p.job_id
    session.commit()
    edit = __import__('core.services.edit_service', fromlist=['x'])
    edit.delete_job(MaintenanceJob.query.get(jid)); ls.delete_area(area); session.commit(); session.expire_all()
    p = LandscapePin.query.get(pid)
    assert p is not None and p.job_id is None and p.area_id is None and p.label == 'x'


# --- API -------------------------------------------------------------------------------------------------------
def png_file(name='z.png', data=PNG):
    return (io.BytesIO(data), name)


def test_api_needs_a_master_token(client, master):
    for method, path in (('get', '/api/landscaping/layouts'), ('put', '/api/landscaping/layouts/1'), ('get', '/api/landscaping/layouts/1/image'),
                         ('delete', '/api/landscaping/layouts/1'), ('get', '/api/landscaping/pins'), ('post', '/api/landscaping/pins'),
                         ('patch', '/api/landscaping/pins/1'), ('delete', '/api/landscaping/pins/1')):
        assert getattr(client, method)(path).status_code == 401, path


def test_api_layout_upload_download_and_errors(client, master, session, clean):
    h = auth(client)
    assert client.get('/api/landscaping/layouts/1/image', headers=h).status_code == 404
    up = client.put('/api/landscaping/layouts/1', headers=h, data={'file': png_file()}, content_type='multipart/form-data')
    assert up.status_code == 200 and up.get_json()['filename'] == 'z.png'
    img = client.get('/api/landscaping/layouts/1/image', headers=h)
    assert img.status_code == 200 and img.mimetype == 'image/png' and img.data == PNG and img.headers['X-Content-Type-Options'] == 'nosniff'
    assert client.put('/api/landscaping/layouts/1', headers=h, data={'file': png_file('x.pdf', b'%PDF-1.4')}, content_type='multipart/form-data').status_code == 400
    assert client.put('/api/landscaping/layouts/1', headers=h, data={}, content_type='multipart/form-data').status_code == 400
    assert client.put('/api/landscaping/layouts/7', headers=h, data={'file': png_file()}, content_type='multipart/form-data').status_code == 400
    assert client.get('/api/landscaping/layouts/9/image', headers=h).status_code == 400
    st = client.get('/api/landscaping/layouts', headers=h).get_json()['zones']
    assert [z['has_image'] for z in st] == [True, False, False, False]
    assert client.delete('/api/landscaping/layouts/1', headers=h).get_json() == {'pins_removed': 0}


def test_api_pin_flow(client, master, session, clean):
    h = auth(client)
    assert client.post('/api/landscaping/pins', headers=h, json={'zone': 1, 'x': .5, 'y': .5, 'label': 'x'}).status_code == 400   # no layout yet
    client.put('/api/landscaping/layouts/1', headers=h, data={'file': png_file()}, content_type='multipart/form-data')
    area = client.post('/api/landscaping/areas', headers=h, json={'zone': 1, 'name': 'Butterfly Garden', 'week': 1}).get_json()
    r = client.post('/api/landscaping/pins', headers=h, json={
        'zone': 1, 'x': 0.25, 'y': 0.75, 'label': 'Sprinkler head', 'area_id': area['id'],
        'new_item': {'category': 'landscaping', 'description': 'Fix sprinkler head', 'starts_at': '2027-01-12 09:00', 'ends_at': '2027-01-12 10:00'}})
    assert r.status_code == 201
    pin = r.get_json()
    assert pin['area']['name'] == 'Butterfly Garden' and pin['item']['category'] == 'Landscaping' and pin['item']['zone'] == 1 and pin['item']['starts_at'].startswith('2027-01-12T09:00')
    listed = client.get('/api/landscaping/pins?zone=1', headers=h).get_json()['items']
    assert [p['id'] for p in listed] == [pin['id']] and client.get('/api/landscaping/pins?zone=2', headers=h).get_json()['items'] == []
    assert client.get('/api/landscaping/pins?zone=9', headers=h).status_code == 400
    moved = client.patch(f"/api/landscaping/pins/{pin['id']}", headers=h, json={'x': 0.5, 'y': 0.5, 'note': 'moved'}).get_json()
    assert (moved['x'], moved['y'], moved['note']) == (0.5, 0.5, 'moved')
    assert client.patch(f"/api/landscaping/pins/{pin['id']}", headers=h, json={'x': 3}).status_code == 400
    assert client.patch('/api/landscaping/pins/9999', headers=h, json={}).status_code == 404
    assert client.delete('/api/landscaping/pins/9999', headers=h).status_code == 404
    assert client.delete(f"/api/landscaping/pins/{pin['id']}", headers=h).status_code == 204
    assert client.get('/api/scheduled?type=landscaping', headers=h).get_json()['total'] == 1           # the item it created stays
