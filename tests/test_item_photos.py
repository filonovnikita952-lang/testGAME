from unittest.mock import Mock

from flask import Response
from PIL import Image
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
