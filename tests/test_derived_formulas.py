import math

import pytest

from test_character_updates import m, world, client_as


@pytest.mark.parametrize('dex_modifier,expected', [(-4, 0), (-3, 0), (-2, 6), (-1, 7.5), (0, 9), (1, 10.5), (7, 19.5)])
def test_speed_formula(monkeypatch, dex_modifier, expected):
    monkeypatch.setattr(m, 'resolve_attribute_formula', lambda: 'test')
    monkeypatch.setattr(m, 'compute_attribute_modifiers', lambda *args: {'dex': dex_modifier, 'wis': 99})
    attributes = m.CharacterAttributes(strength=4, dexterity=4, constitution=4,
        intelligence=4, wisdom=4, charisma=4)
    result = m.compute_character_derived_stats(m.User(character_class='control'), m.CharacterStats(), attributes)
    assert result['speed'] == expected


@pytest.mark.parametrize('class_name,multiplier', list(m.CLASS_MOD_KI.items()))
@pytest.mark.parametrize('wisdom', [0, 4, 10, 150])
def test_ki_uses_base_wisdom_and_derived_mastery(monkeypatch, class_name, multiplier, wisdom):
    monkeypatch.setattr(m, 'resolve_attribute_formula', lambda: 'test')
    monkeypatch.setattr(m, 'compute_attribute_modifiers', lambda *args: {'dex': 0, 'wis': 999})
    attributes = m.CharacterAttributes(strength=4, dexterity=4, constitution=4,
        intelligence=4, wisdom=wisdom, charisma=4, mastery=99)
    result = m.compute_character_derived_stats(m.User(character_class=class_name), m.CharacterStats(), attributes)
    expected = math.floor((m.mastery_from_attributes(attributes) + math.sqrt(wisdom)) * multiplier)
    assert result['ki_max'] == expected


def test_removed_formula_fields_are_not_editable_or_recomputed(world):
    client = client_as(world['master'])
    base = f"/api/lobby/{world['lobby']}/character/{world['player']}/formulas"
    with m.app.app_context():
        stats = m.ensure_character_stats(world['player'])
        stats.mana_max = 42
        stats.reason = 73
        for key in ('mana', 'reason'):
            m.upsert_character_formula(world['lobby'], world['player'], key, '999')
        m.db.session.commit()
        results, errors = m.recompute_character_formulas(world['lobby'], world['player'])
        assert not results and not errors
        assert stats.mana_max == 42 and stats.reason == 73
    response = client.get(base)
    assert response.status_code == 200
    assert 'mana' not in response.json['formulas']
    assert 'reason' not in response.json['formulas']
    for key in ('mana', 'reason'):
        assert client.post(base + '/set', json={'field_key': key, 'formula': '999'}).status_code == 400
    html = client.get('/Lobby').get_data(as_text=True)
    assert 'data-formula-key="mana"' not in html
    assert 'data-formula-key="reason"' not in html
    assert 'data-health-input="reason"' in html
