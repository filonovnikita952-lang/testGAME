import json
from types import SimpleNamespace

import pytest

from test_character_updates import m, world, client_as
from armor_rules import BODY_PARTS, DEFAULT_ARMOR_FORMULA, LEGACY_ARMOR_FORMULA, body_armor_contexts
from race_rules import RACES, normalize_race


@pytest.mark.parametrize('race', list(RACES))
@pytest.mark.parametrize('modifier', [-3, -2, 0, 1, 2])
def test_racial_speed_and_capacity(monkeypatch, race, modifier):
    monkeypatch.setattr(m, 'resolve_attribute_formula', lambda: 'test')
    monkeypatch.setattr(m, 'compute_attribute_modifiers', lambda *args: {'dex': modifier, 'wis': 0})
    monkeypatch.setattr(m, 'compute_attribute_modifier_safe', lambda *args: 0)
    attributes = m.CharacterAttributes(race=race, strength=9, dexterity=9, constitution=9,
        intelligence=9, wisdom=9, charisma=9)
    stats = m.compute_character_derived_stats(m.User(character_class='control'), m.CharacterStats(), attributes)
    assert stats['speed'] == (0 if modifier <= -3 else RACES[race]['speed'] + modifier * 1.5)
    assert m.compute_weight_capacity(attributes) == 10
    assert m.compute_max_carry_weight(attributes) == 30 + RACES[race]['capacity']


def test_race_selection_persists_updates_capacity_and_rejects_unknown(world):
    client = client_as(world['player'])
    endpoint = f"/api/lobby/{world['lobby']}/character/{world['player']}/profile"
    first = client.post(endpoint, json={'race': 'dwarf'})
    assert first.status_code == 200
    assert first.json['attributes']['race'] == 'dwarf'
    first_capacity = first.json['weight']['maximum']
    assert client.post(endpoint, json={'race': 'dwarf'}).json['weight']['maximum'] == first_capacity
    changed = client.post(endpoint, json={'race': 'human'})
    assert first_capacity == changed.json['weight']['maximum'] + 15
    assert client.post(endpoint, json={'race': 'Anything'}).status_code == 400
    assert client_as(world['outsider']).post(endpoint, json={'race':'orc'}).status_code == 403
    with m.app.app_context():
        assert m.ensure_character_attributes(world['player']).race == 'human'
    assert normalize_race('ДВОРФ') == 'dwarf'
    assert normalize_race('Human') == 'human'
    assert normalize_race('Unknown legacy text') == ''


def test_explicit_coverage_overrides_slot_and_chest_belly_are_independent():
    armor = SimpleNamespace(container_i='equip_armor', definition=SimpleNamespace(
        armor_ac=14, armor_weight_class='medium', armor_coverage=json.dumps(['torso', 'left_arm'])))
    contexts = body_armor_contexts([armor], 4, 2)
    values = {key:m.evaluate_stat_formula(DEFAULT_ARMOR_FORMULA, ctx) for key, ctx in contexts.items()}
    assert values['torso'] == values['left_arm'] == 16
    assert values['belly'] == values['right_arm'] == 12
    armor.definition.armor_coverage = '[]'
    assert set(m.evaluate_stat_formula(DEFAULT_ARMOR_FORMULA, ctx) for ctx in body_armor_contexts([armor],4,2).values()) == {12}


def test_coverage_api_and_default_formula_upgrade(world):
    client = client_as(world['master'])
    data = {'lobby_id':world['lobby'],'name':'Vest','type':'armor','armor_ac':13,
        'armor_weight_class':'medium','armor_coverage':['torso','belly','left_arm','right_arm']}
    response = client.post('/api/master/item_template/create', json=data)
    assert response.status_code == 200, response.json
    tid = response.json.get('template_id') or response.json.get('id')
    saved = client.get(f'/api/master/item_template/{tid}',query_string={'lobby_id':world['lobby']}).json['template']
    assert saved['armor_class']['coverage'] == data['armor_coverage']
    changed={**data,'template_id':tid,'armor_coverage':['belly']}
    assert client.post('/api/master/item_template/update',json=changed).status_code == 200
    saved=client.get(f'/api/master/item_template/{tid}',query_string={'lobby_id':world['lobby']}).json['template']
    assert saved['armor_class']['coverage'] == ['belly']
    for bad in [['wings'], {'torso':True}, ['torso', {}]]:
        assert client.post('/api/master/item_template/create',json={**data,'armor_coverage':bad}).status_code == 400
    with m.app.app_context():
        m.upsert_character_formula(world['lobby'],world['player'],'ac_head',LEGACY_ARMOR_FORMULA)
        m.db.session.commit()
    endpoint=f"/api/lobby/{world['lobby']}/character/{world['player']}/armor-class"
    payload=client.get(endpoint).json
    assert payload['values']['head'] == 7
    assert payload['formulas']['head'] == DEFAULT_ARMOR_FORMULA
    result=client.post(endpoint,json={'torso':'19','belly':'12'})
    assert result.json['body_armor']['values']['torso'] == 19
    assert result.json['body_armor']['values']['belly'] == 12


def test_coverage_migration_preserves_old_torso_override_once(world):
    with m.app.app_context():
        m.upsert_character_formula(world['lobby'],world['player'],'ac_torso','18')
        m.db.session.execute(m.text('ALTER TABLE item_definition DROP COLUMN armor_coverage'))
        m.db.session.commit()
        m._ensure_item_definition_columns()
        formulas=m.get_character_formulas(world['lobby'],world['player'])
        assert formulas['ac_belly'] == '18'
        m.upsert_character_formula(world['lobby'],world['player'],'ac_torso','20')
        m.db.session.commit()
        m._ensure_item_definition_columns()
        assert m.get_character_formulas(world['lobby'],world['player'])['ac_belly'] == '18'
