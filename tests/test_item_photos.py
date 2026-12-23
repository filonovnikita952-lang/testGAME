from io import BytesIO
from unittest.mock import Mock

from flask import Response
from PIL import Image

import drive_photos as drive
from test_character_updates import world, client_as, m
from test_hands_inventory import definition, instance


def test_inventory_survives_orphan_and_missing_type(world):
    with m.app.app_context():
        owner = world['player']
        lost = m.ItemInstance(owner_id=owner, template_id=9999, container_i='hands', pos_x=2, pos_y=1)
        m.db.session.add(lost)
        held = instance(owner, definition())
        unknown = m.ItemDefinition(name='Legacy', description='Old', type_id=9999)
        instance(owner, unknown, x=3)
        m.db.session.commit()
        lost_id, held_id = lost.id, held.id
    response = client_as(world['master']).get(f"/api/lobby/{world['lobby']}/inventory/{owner}")
    assert response.status_code == 200
    items = response.json['items']
    assert len(items) == 2 and held_id in {it['id'] for it in items}
    with m.app.app_context():
        assert m.ItemInstance.query.filter_by(id=lost_id).first() is not None


def test_item_access_local_fallback_and_no_drive_proxy(world, monkeypatch, tmp_path):
    monkeypatch.setattr(m.app, 'static_folder', str(tmp_path))
    folder = tmp_path / 'images'
    folder.mkdir()
    Image.new('RGB', (4, 4)).save(folder / 'old.png')
    with m.app.app_context():
        held = instance(world['player'], definition(image_path='/static/images/old.png'))
        m.db.session.commit()
        iid, template_id = held.id, held.template_id
    download = Mock(return_value=Response(b'picture', mimetype='image/webp'))
    monkeypatch.setitem(m.app.extensions, 'drive_item_photo', download)
    url = f"/api/items/{iid}/photo?lobby_id={world['lobby']}&file_id=arbitrary&drive_id=other"
    assert m.app.test_client().get(url).status_code == 401
    outsider = client_as(world['outsider'])
    assert outsider.get(url).status_code == 403
    assert outsider.get('/api/items/arbitrary/photo').status_code == 404
    assert outsider.get('/api/items/99999/photo').status_code == 404
    download.assert_not_called()
    player = client_as(world['player'])
    response = player.get(url)
    assert response.data == b'picture' and response.cache_control.no_store
    download.assert_called_once_with(template_id)
    download.return_value = None
    assert client_as(world['master']).get(url).data == (folder / 'old.png').read_bytes()
    with m.app.app_context():
        item = m.ItemDefinition.query.filter_by(id=template_id).one()
        item.image_path = 'images/../../outside.png'
        m.db.session.commit()
    assert player.get(url).location.endswith('/images/item-placeholder.svg')


def test_shop_visibility_ends_when_shop_closes(world, monkeypatch):
    with m.app.app_context():
        held = instance(world['master'], definition())
        m.db.session.commit()
        url = f"/api/items/{held.id}/photo?lobby_id={world['lobby']}"
    player = client_as(world['player'])
    assert player.get(url).status_code == 403
    shop = m.ActiveShop(world['lobby'], world['master'], 'hands')
    monkeypatch.setitem(m.ACTIVE_SHOPS, world['lobby'], shop)
    assert player.get(url).status_code == 302
    assert client_as(world['outsider']).get(url).status_code == 403
    monkeypatch.delitem(m.ACTIVE_SHOPS, world['lobby'])
    assert player.get(url).status_code == 403


def photo_client(uid):
    client = client_as(uid)
    with client.session_transaction() as session:
        session['item_photo_csrf'] = 'test-token'
    client.environ_base['HTTP_X_ITEM_CSRF'] = 'test-token'
    return client


def picture():
    stream = BytesIO()
    Image.new('RGBA', (1300, 650), '#7690aa').save(stream, 'PNG')
    stream.seek(0)
    return stream, 'item.png'


def test_photo_write_permissions_and_csrf(world, monkeypatch):
    upload = Mock()
    monkeypatch.setitem(m.app.extensions, 'drive_item_upload', upload)
    with m.app.app_context():
        item = definition()
        m.db.session.commit()
        url = f'/api/master/item_template/{item.id}/image'
        data = dict(lobby_id=world['lobby'], template_id=item.id, name='item', show_icon='1')
    for role in ('outsider', 'player'):
        client = photo_client(world[role])
        assert client.get(url, query_string=data).status_code == 403
        for target in (url, '/api/master/item_template/create', '/api/master/item_template/update'):
            assert client.post(target, data=dict(data, image=picture())).status_code == 403
    client = photo_client(world['master'])
    assert client.post(url, data=dict(data, lobby_id=8888)).status_code == 403
    assert client.post(url, data=dict(data, show_icon='nope')).status_code == 400
    for target in (url, '/api/master/item_template/create', '/api/master/item_template/update'):
        response = client.post(target, data=dict(data, image=picture()), headers={'X-Item-CSRF': 'bad'})
        assert response.status_code == 403 and response.json['error'] == 'csrf'
    upload.assert_not_called()


def test_create_and_replace_shared_drive_icon(world, monkeypatch):
    store = Mock()
    monkeypatch.setitem(m.app.extensions, 'drive_item_upload',
                        lambda *args: drive.upload_item_photo(store, *args))
    master = photo_client(world['master'])
    data = dict(lobby_id=world['lobby'], name='item', type='other')
    created = master.post('/api/master/item_template/create', data=dict(data, image=picture()))
    assert created.status_code == 200
    tid = created.json['template_id']
    url = f'/api/master/item_template/{tid}/image'
    folder, first_key, raw = store.upload.call_args.args
    with Image.open(BytesIO(raw)) as saved:
        assert saved.format == 'WEBP' and saved.size == (1024, 512)
    with m.app.app_context():
        template = m.ItemDefinition.query.filter_by(id=tid).one()
        assert not template.show_icon and first_key == 'item-' + template.photo_key
        assert folder == f'type-{template.type_id}'
        for role in ('master', 'player'):
            instance(world[role], template)
        m.db.session.commit()
    admin = photo_client(world['admin'])
    changed = admin.post(url, data=dict(data, image=picture(), show_icon='1', drive_id='arbitrary'))
    assert changed.status_code == 200 and changed.json['show_icon']
    _, second_key, _ = store.upload.call_args.args
    assert second_key != first_key
    download = Mock(return_value=Response(raw, mimetype='image/webp'))
    monkeypatch.setitem(m.app.extensions, 'drive_item_photo', download)
    for role in ('master', 'player'):
        client = client_as(world[role])
        item = client.get(f"/api/lobby/{world['lobby']}/inventory/{world[role]}").json['items'][0]
        assert item['show_icon'] and 'photo_key' not in item
        assert client.get(item['image_path'] + '&original=1&drive_id=arbitrary').data == raw
        download.assert_called_with(second_key[5:])
    update = master.post('/api/master/item_template/update',
                         data=dict(data, template_id=tid, new_id=77, show_icon='0', armor_coverage='["head"]'))
    assert update.status_code == 200
    assert store.upload.call_count == 2
    with m.app.app_context():
        template = m.ItemDefinition.query.filter_by(id=77).one()
        assert not template.show_icon and second_key == 'item-' + template.photo_key
        assert m.ItemInstance.query.filter_by(template_id=77).count() == 2
    replace = master.post('/api/master/item_template/update',
                          data=dict(data, template_id=77, image=picture(), show_icon='1'))
    assert replace.status_code == 200 and store.upload.call_count == 3
    assert master.get('/api/master/item_template/77/image', query_string=data).data == raw
    download.assert_called_with(store.upload.call_args.args[1][5:])


def test_drive_failure_rolls_back_and_offline_icon_toggle(world, monkeypatch):
    with m.app.app_context():
        legacy = definition(image_path='images/old.png')
        m.db.session.commit()
        tid = legacy.id
    master = photo_client(world['master'])
    url = f'/api/master/item_template/{tid}/image'
    data = dict(lobby_id=world['lobby'], show_icon='1')
    monkeypatch.delitem(m.app.extensions, 'drive_item_upload', raising=False)
    assert master.post(url, data=dict(data, image=picture())).json['error'] == 'drive_setup'
    store = Mock()
    monkeypatch.setitem(m.app.extensions, 'drive_item_upload',
                        lambda *args: drive.upload_item_photo(store, *args))
    assert master.post(url, data=dict(data, image=(BytesIO(b'bad'), 'test.png'))).status_code == 400
    store.upload.assert_not_called()
    store.upload.side_effect = drive.ReconnectRequired()
    assert master.post(url, data=dict(data, image=picture())).json['error'] == 'drive_expired'
    with m.app.app_context():
        legacy = m.ItemDefinition.query.filter_by(id=tid).one()
        assert not legacy.show_icon and legacy.photo_key is None and legacy.image_path == 'images/old.png'
    assert master.post(url, data=data).json['show_icon']
    assert master.get(url, query_string=dict(data, original=1)).status_code == 404
    assert master.get(url, query_string=data).location.endswith('item-placeholder.svg')


def test_legacy_schema_and_local_image_survive_upgrade(world):
    with m.app.app_context():
        template = definition(image_path='images/legacy.png')
        m.db.session.commit()
        tid = template.id
        m.db.session.remove()
        for column in ('show_icon', 'photo_key'):
            m.db.session.execute(m.text(f'ALTER TABLE item_definition DROP COLUMN {column}'))
        m.db.session.commit()
        m._ensure_item_definition_columns()
        m._ensure_item_definition_columns()
        upgraded = m.ItemDefinition.query.filter_by(id=tid).one()
        assert upgraded.show_icon is False and upgraded.photo_key is None
        assert upgraded.image_path == 'images/legacy.png'
