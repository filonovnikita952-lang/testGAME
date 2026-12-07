import pytest

from test_character_updates import m, world, client_as


def definition(name='Item', kind='other', **kwargs):
    item_type = m.ItemType.query.filter_by(name=kind).first()
    if not item_type:
        item_type = m.ItemType(name=kind, stackable=False)
        m.db.session.add(item_type)
    result = m.ItemDefinition(name=name, description='Test', item_type=item_type, **kwargs)
    m.db.session.add(result)
    return result


def instance(owner, template, container='hands', x=1, y=1):
    result = m.ItemInstance(owner_id=owner, definition=template,
                          container_i=container, pos_x=x, pos_y=y)
    m.db.session.add(result)
    return result


def test_cleanup_deletes_only_retired_items_and_owned_contents(world):
    with m.app.app_context():
        template = definition()
        retired = instance(world['player'], template, 'inv_main')
        m.db.session.flush()
        child = instance(world['player'], template, f'bag:{retired.id}')
        held = instance(world['player'], template)
        equipped = instance(world['player'], definition('Head', 'head'), 'equip_head')
        other_owner = instance(world['master'], template, f'bag:{retired.id}')
        m.db.session.commit()
        kept = [held.id, equipped.id, other_owner.id]
        template_id = template.id
        assert m.purge_retired_main_inventory(m.db, m.ItemInstance) == 2
        assert m.purge_retired_main_inventory(m.db, m.ItemInstance) == 0
        assert sorted(row.id for row in m.ItemInstance.query.all()) == sorted(kept)
        assert m.db.session.get(m.ItemDefinition, template_id) is not None


def test_removed_container_rejected_in_payload_move_and_shop(world):
    with m.app.app_context():
        held = instance(world['player'], definition())
        m.db.session.commit()
        iid, version = held.id, held.version
        assert m.container_size('inv_main') is None
        assert m.shop_container_definition(world['player'], 'inv_main') is None
        assert m.container_size('hands') == (5, 3)
    client = client_as(world['player'])
    response = client.get(f"/api/lobby/{world['lobby']}/inventory/{world['player']}")
    assert response.status_code == 200
    ids = [entry['id'] for entry in response.json['containers']]
    assert 'inv_main' not in ids and 'hands' in ids
    moved = client.post('/api/inventory/move', json={'item_id': iid, 'version': version,
        'container_id': 'inv_main', 'pos_x': 1, 'pos_y': 1})
    assert moved.status_code == 400
    assert 'data-container-id="inv_main"' not in client.get('/Lobby').get_data(as_text=True)


def test_preferred_placement_bags_equipment_then_hands(world):
    with m.app.app_context():
        owner = world['player']
        bag = instance(owner, definition('Bag', 'back', is_cloth=True, bag_width=2, bag_height=2), 'equip_back')
        generic = definition()
        helmet = definition('Helmet', 'head')
        m.db.session.commit()
        assert m.preferred_container_ids(owner)[-1] == 'hands'
        assert 'inv_main' not in m.preferred_container_ids(owner)
        probe = m.PlacementPreview(owner_id=owner, definition=helmet)
        assert m.find_preferred_placement(probe, owner)[0] == f'bag:{bag.id}'
        instance(owner, definition('Full bag', w=2, h=2), f'bag:{bag.id}')
        m.db.session.commit()
        assert m.find_preferred_placement(probe, owner)[0] == 'equip_head'
        instance(owner, helmet, 'equip_head')
        instance(owner, helmet, 'equip_head', 2, 1)
        # Fill the head grid completely to force Hands.
        w, h = m.EQUIPMENT_GRIDS['equip_head']
        m.ItemInstance.query.filter_by(owner_id=owner, container_i='equip_head').delete()
        instance(owner, definition('Full head', 'head', w=w, h=h), 'equip_head')
        m.db.session.commit()
        assert m.find_preferred_placement(probe, owner)[0] == 'hands'
        generic_probe = m.PlacementPreview(owner_id=owner, definition=generic)
        assert m.find_preferred_placement(generic_probe, owner)[0] == 'hands'


def test_issue_to_naked_character_uses_hands_and_no_space_rolls_back(world):
    client = client_as(world['master'])
    data = {'lobby_id': world['lobby'], 'name': 'Issued', 'type': 'other',
            'issue_to': world['player'], 'issue_amount': 1, 'width': 1, 'height': 1}
    response = client.post('/api/master/item_template/create', json=data)
    assert response.status_code == 200, response.json
    with m.app.app_context():
        issued = m.ItemInstance.query.filter_by(owner_id=world['player']).one()
        assert issued.container_i == 'hands'
        issued.definition.w = 5
        issued.definition.h = 3
        m.db.session.commit()
        count = m.ItemInstance.query.count()
    response = client.post('/api/master/item_template/create', json={**data, 'name': 'No room'})
    assert response.status_code == 400
    with m.app.app_context():
        assert m.ItemInstance.query.count() == count
        assert m.ItemDefinition.query.filter_by(name='No room').first() is None


@pytest.mark.parametrize('partial', [False, True])
def test_transfers_choose_real_storage(world, partial):
    with m.app.app_context():
        template = definition()
        if partial:
            template.item_type.stackable = True
            template.max_stack = 10
        held = instance(world['player'], template)
        held.amount = 3 if partial else 1
        m.db.session.commit()
        iid, version = held.id, held.version
    response = client_as(world['player']).post('/api/inventory/transfer', json={
        'item_id': iid, 'recipient_id': world['master'], 'amount': 1,
        'version': version, 'lobby_id': world['lobby']})
    assert response.status_code == 200, response.json
    with m.app.app_context():
        received = m.ItemInstance.query.filter_by(owner_id=world['master']).one()
        assert received.container_i == 'hands'
        if partial:
            assert m.db.session.get(m.ItemInstance, iid).amount == 2


def test_drop_routes_to_master_storage_without_base_inventory(world):
    with m.app.app_context():
        held = instance(world['player'], definition())
        m.db.session.commit()
        iid, version = held.id, held.version
    response = client_as(world['player']).post('/api/inventory/drop', json={'item_id': iid, 'version': version})
    assert response.status_code == 200, response.json
    with m.app.app_context():
        received = m.db.session.get(m.ItemInstance, iid)
        assert received.owner_id == world['master'] and received.container_i == 'hands'


def test_oversized_template_edit_rolls_back_instead_of_hiding_item(world):
    with m.app.app_context():
        template = definition()
        held = instance(world['player'], template)
        m.db.session.commit()
        tid, iid = template.id, held.id
    response = client_as(world['master']).post('/api/master/item_template/update', json={
        'lobby_id': world['lobby'], 'template_id': tid, 'name': 'Too large',
        'type': 'other', 'width': 100, 'height': 100})
    assert response.status_code == 400, response.json
    with m.app.app_context():
        assert m.db.session.get(m.ItemDefinition, tid).w == 1
        assert m.db.session.get(m.ItemInstance, iid).container_i == 'hands'
