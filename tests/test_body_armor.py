from types import SimpleNamespace

import pytest
from sqlalchemy import text, inspect

from test_character_updates import m, world, client_as
from armor_rules import BODY_PARTS, DEFAULT_ARMOR_FORMULA, body_armor_contexts


def item(slot, base=None, weight='light', **legacy):
    return SimpleNamespace(container_i=slot, definition=SimpleNamespace(
        armor_ac=base, armor_weight_class=weight, **legacy))


def values(items, dex=2, mastery=1):
    return {part: m.evaluate_stat_formula(DEFAULT_ARMOR_FORMULA, context)
            for part, context in body_armor_contexts(items, dex, mastery).items()}


@pytest.mark.parametrize('dex', [-3, 0, 4])
def test_unarmored(dex):
    assert set(values([], dex=dex).values()) == {8 + dex}


@pytest.mark.parametrize('weight,dex,mastery,expected', [
    ('light', 4, 1, 16), ('light', -3, 1, 9),
    ('medium', 4, 2, 14), ('medium', 1, 5, 13), ('medium', -3, 2, 9),
    ('heavy', 4, 5, 12), ('heavy', -3, 1, 12)])
def test_weight_class(weight, dex, mastery, expected):
    result = values([item('equip_head', 12, weight)], dex, mastery)
    assert result['head'] == expected
    assert result['torso'] == 8 + dex


@pytest.mark.parametrize('slot,parts', [('equip_head', {'head'}), ('equip_armor', {'torso', 'belly'}),
    ('equip_shirt', {'left_arm', 'right_arm'}),
    ('equip_pants', {'left_leg', 'right_leg'}), ('equip_boots', {'left_leg', 'right_leg'})])
def test_slot_coverage_and_unrelated_body_parts(slot, parts):
    result = values([item(slot, 20, 'heavy')])
    assert {part for part, value in result.items() if value == 20} == parts


def test_highest_effective_armor_and_shield_bonus():
    result = values([item('equip_pants', 15, 'heavy'), item('equip_boots', 13, 'light'),
                     item('equip_shield', 2), item('equip_shield', 3)], dex=4)
    assert result['left_leg'] == result['right_leg'] == 20  # 13 + 4 + 3
    assert result['head'] == result['torso'] == 15


def test_inventory_items_and_legacy_values_do_not_supply_ac():
    result = values([item('inv_main', 100), item('hands', 200),
                     item('equip_head', armor_class_min=99, armor_class_max=100)])
    assert set(result.values()) == {10}


def test_formula_permissions_and_atomic_validation(world):
    endpoint = f"/api/lobby/{world['lobby']}/character/{world['player']}/armor-class"
    for role in ('player', 'outsider'):
        assert client_as(world[role]).post(endpoint, json={'head': '99'}).status_code == 403
    player = client_as(world['player'])
    result = player.get(endpoint)
    assert result.status_code == 200
    assert set(result.json) == {'values'}
    for role in ('master', 'admin'):
        client = client_as(world[role])
        response = client.post(endpoint, json={'head': '17', 'torso': '18'})
        assert response.status_code == 200
        assert response.json['body_armor']['values']['head'] == 17
        for expression in ('1 / 0', '__import__("os")', 'DexMod ** 9999', 'Armor + Unknown', '1e999', 'x' * 1001):
            assert client.post(endpoint, json={'head': '100', 'torso': expression}).status_code == 400
            assert client.get(endpoint).json['values']['head'] == 17
        assert client.get(endpoint).json['formulas']['torso'] == '18'
    assert player.get(endpoint).json == {'values': {'head': 17, 'torso': 18,
        'belly': 7, 'left_arm': 7, 'right_arm': 7, 'left_leg': 7, 'right_leg': 7}}
    assert client_as(world['master']).post(endpoint, json={'head': ''}).json['body_armor']['values']['head'] == 7
    assert client_as(world['outsider']).get(endpoint).status_code == 403


def test_equipment_and_attribute_changes_recalculate(world):
    with m.app.app_context():
        kind = m.ItemType(name='head', stackable=False)
        definition = m.ItemDefinition(name='Helmet', description='Test', item_type=kind,
            armor_ac=12, armor_weight_class='medium', armor_class_min=90, armor_class_max=99)
        instance = m.ItemInstance(owner_id=world['player'], lobby_id=world['lobby'],
            definition=definition, container_i='equip_head', pos_x=1, pos_y=1)
        m.db.session.add(instance)
        attributes = m.ensure_character_attributes(world['player'])
        attributes.dexterity = 49  # modifier +4; total mastery = 2
        m.db.session.commit()
        player = m.db.session.get(m.User, world['player'])
        result = m.build_body_armor_payload(player.id, world['lobby'], player)
        assert result['values']['head'] == 14
        assert 'formulas' not in result
        instance.container_i = 'hands'
        m.db.session.commit()
        assert m.build_body_armor_payload(player.id, world['lobby'], player)['values']['head'] == 12
        attributes.dexterity = 4
        m.db.session.commit()
        assert m.build_body_armor_payload(player.id, world['lobby'], player)['values']['head'] == 7
        assert definition.armor_class_min == 90 and definition.armor_class_max == 99


def test_template_create_read_update_and_legacy_fields(world):
    client = client_as(world['master'])
    data = {'lobby_id': world['lobby'], 'name': 'Helmet', 'type': 'head',
            'armor_ac': 13, 'armor_weight_class': 'medium',
            'armor_class_part': 'head', 'armor_class_min': 3, 'armor_class_max': 7}
    response = client.post('/api/master/item_template/create', json=data)
    assert response.status_code == 200, response.json
    template_id = response.json.get('template_id') or response.json.get('id')
    assert template_id, response.json
    endpoint = f'/api/master/item_template/{template_id}'
    template = client.get(endpoint, query_string={'lobby_id': world['lobby']}).json
    template = template.get('template', template)
    assert template['armor_class']['ac'] == 13
    assert template['armor_class']['min'] == 3 and template['armor_class']['max'] == 7
    changed = {**data, 'template_id': template_id, 'armor_ac': 16, 'armor_weight_class': 'heavy'}
    assert client.post('/api/master/item_template/update', json=changed).status_code == 200
    template = client.get(endpoint, query_string={'lobby_id': world['lobby']}).json['template']
    assert template['armor_class']['ac'] == 16
    assert template['armor_class']['weight_class'] == 'heavy'
    assert template['armor_class']['min'] == 3 and template['armor_class']['max'] == 7
    legacy_update = {key: value for key, value in changed.items() if key not in {'armor_ac', 'armor_weight_class'}}
    assert client.post('/api/master/item_template/update', json=legacy_update).status_code == 200
    template = client.get(endpoint, query_string={'lobby_id': world['lobby']}).json['template']
    assert template['armor_class']['ac'] == 16
    for key, bad in [('armor_ac', -1), ('armor_ac', 1.5), ('armor_ac', True), ('armor_ac', 10000),
                     ('armor_weight_class', 'other'), ('armor_weight_class', [])]:
        assert client.post('/api/master/item_template/create', json={**data, key: bad}).status_code == 400


def test_schema_upgrade_is_additive_and_idempotent(world):
    with m.app.app_context():
        m.db.session.execute(text('ALTER TABLE item_definition DROP COLUMN armor_ac'))
        m.db.session.execute(text('ALTER TABLE item_definition DROP COLUMN armor_weight_class'))
        m.db.session.commit()
        m._ensure_item_definition_columns()
        m._ensure_item_definition_columns()
        columns = {column['name'] for column in inspect(m.db.engine).get_columns('item_definition')}
        assert {'armor_ac', 'armor_weight_class', 'armor_class_min', 'armor_class_max'} <= columns


def test_inventory_move_and_attribute_api_recalculate_ac(world):
    with m.app.app_context():
        definition = m.ItemDefinition(name='Heavy helmet', description='Test',
            item_type=m.ItemType(name='head'), armor_ac=18, armor_weight_class='heavy')
        instance = m.ItemInstance(owner_id=world['player'], lobby_id=world['lobby'],
            definition=definition, container_i='hands', pos_x=1, pos_y=1)
        m.db.session.add(instance)
        m.db.session.commit()
        iid, version = instance.id, instance.version
    player = client_as(world['player'])
    endpoint = f"/api/lobby/{world['lobby']}/inventory/{world['player']}"
    initial = player.get(endpoint)
    assert initial.status_code == 200
    assert initial.json['body_armor'] == {'values': dict.fromkeys(BODY_PARTS, 7)}
    moved = player.post('/api/inventory/move', json={'item_id': iid, 'version': version,
        'container_id': 'equip_head', 'pos_x': 1, 'pos_y': 1, 'rotated': 0})
    assert moved.status_code == 200, moved.json
    assert player.get(endpoint).json['body_armor']['values']['head'] == 18
    changed = client_as(world['master']).post('/api/master/attributes/update', json={
        'lobby_id': world['lobby'], 'user_id': world['player'], 'dex': 49})
    assert changed.status_code == 200
    assert changed.json['body_armor']['values']['head'] == 18
    assert changed.json['body_armor']['values']['left_arm'] == 12
    assert 'formulas' in changed.json['body_armor']
    assert 'formulas' not in player.get(endpoint).json['body_armor']


def test_invalid_legacy_custom_formula_falls_back_without_leaking(world):
    with m.app.app_context():
        m.upsert_character_formula(world['lobby'], world['player'], 'ac_head', '1 / 0')
        m.db.session.commit()
    endpoint = f"/api/lobby/{world['lobby']}/character/{world['player']}/armor-class"
    result = client_as(world['player']).get(endpoint)
    assert result.json['values']['head'] == 7
    assert set(result.json) == {'values'}
    result = client_as(world['master']).get(endpoint)
    assert 'head' in result.json['errors']
