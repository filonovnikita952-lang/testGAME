"""Regression tests. Run with DRA_DATA_DIR pointing to a disposable directory."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app as m


@pytest.mark.parametrize('total,expected', [(0, 1), (53, 1), (54, 2), (149, 2),
    (150, 3), (293, 3), (294, 4), (485, 4), (486, 5), (9999, 5)])
def test_mastery_boundaries(total, expected):
    attrs = m.CharacterAttributes(strength=total, dexterity=0, constitution=0,
        intelligence=0, wisdom=0, charisma=0, mastery=99)
    assert m.mastery_from_attributes(attrs) == expected


@pytest.fixture
def world():
    with m.app.app_context():
        m.db.drop_all()
        m.db.create_all()
        users = [m.User(email=f'{role}@test.local', nickname=role, password='hash',
                        status='ACTIVE', is_admin=role == 'admin')
                 for role in ('admin', 'master', 'player', 'outsider')]
        m.db.session.add_all(users)
        m.db.session.flush()
        admin, master, player, outsider = users
        lobby = m.Lobby(name='Test', access_key='TEST', admin_id=master.id)
        m.db.session.add(lobby)
        m.db.session.flush()
        for user, role in ((master, 'master'), (player, 'player')):
            m.db.session.add(m.LobbyMember(lobby_id=lobby.id, user_id=user.id, role=role))
        m.db.session.commit()
        ids = {u.nickname: u.id for u in users}
        ids['lobby'] = lobby.id
    return ids


def client_as(uid):
    client = m.app.test_client()
    with client.session_transaction() as session:
        session['user_id'] = uid
    return client


def test_conditions_permissions_validation_and_persistence(world):
    endpoint = f"/api/lobby/{world['lobby']}/character/{world['player']}/conditions"
    for role in ('player', 'outsider'):
        assert client_as(world[role]).post(endpoint, json={'debuffs': 'bad'}).status_code == 403
    for role in ('master', 'admin'):
        client = client_as(world[role])
        response = client.post(endpoint, json={'debuffs': 'Slow', 'diseases': 'Fever'})
        assert response.status_code == 200
        assert response.json['attributes']['diseases'] == 'Fever'
        assert client.post(endpoint, json={'debuffs': 4}).status_code == 400
        assert client.post(endpoint, json={'debuffs': 'x' * 5001}).status_code == 400
        assert client.post(endpoint, json={'mastery': 5}).status_code == 400
    with m.app.app_context():
        attrs = m.ensure_character_attributes(world['player'])
        assert attrs.debuffs == 'Slow' and attrs.diseases == 'Fever'
    assert client_as(world['admin']).post(
        f"/api/lobby/{world['lobby']}/character/{world['outsider']}/conditions",
        json={'debuffs': ''}).status_code == 403
    assert client_as(world['master']).post(endpoint, json={'debuffs': ''}).json['attributes']['debuffs'] == ''


def test_mastery_is_derived_and_cannot_be_set(world):
    client = client_as(world['master'])
    data = {'lobby_id': world['lobby'], 'user_id': world['player'],
            'str': 150, 'dex': 0, 'con': 0, 'int': 0, 'wis': 0, 'cha': 0}
    response = client.post('/api/master/attributes/update', json=data)
    assert response.status_code == 200
    assert response.json['attributes']['mastery'] == 3
    assert client.post('/api/master/attributes/update', json={**data, 'mastery': 5}).status_code == 400
    endpoint = f"/api/lobby/{world['lobby']}/character/{world['player']}/profile"
    assert client.post(endpoint, json={'mastery': 5}).status_code == 400
    with m.app.app_context():
        attrs = m.ensure_character_attributes(world['player'])
        assert attrs.mastery == 3


def test_homepage_eligible_abilities_and_news_removed(world, monkeypatch):
    with m.app.app_context():
        for index in range(1, 7):
            category = m.SkillCategory(name=f'Class {index}', sort_order=index)
            subclass = m.SkillSubclass(name='Sub', category=category)
            branch = m.SkillBranch(name='Branch', subclass=subclass, branch_index=1)
            m.db.session.add(m.SkillDefinition(name=f'Ability {index}', branch=branch,
                level_key='1', description='Description', is_enabled=True))
            m.db.session.add(m.SkillDefinition(name=f'Disabled {index}', branch=branch,
                level_key='2', description='Hidden', is_enabled=False))
        m.db.session.commit()
    client = client_as(world['player'])
    for index in range(5):
        monkeypatch.setattr(m.random, 'randrange', lambda count, i=index: i)
        response = client.get('/')
        assert response.status_code == 200
        assert f'Ability {index + 1}'.encode() in response.data
        assert b'Ability 6' not in response.data and b'Disabled' not in response.data
        assert response.headers['Cache-Control'] == 'no-store'
    assert b'Ability' not in m.app.test_client().get('/').data
    assert client.get('/News').status_code == 404
    assert b'/News' not in response.data


def test_conditions_schema_upgrade_preserves_rows(world):
    with m.app.app_context():
        m.db.session.execute(m.text('DROP TABLE character_attributes'))
        m.db.session.execute(m.text('CREATE TABLE character_attributes (id INTEGER PRIMARY KEY, user_id INTEGER, race VARCHAR(40), mastery INTEGER)'))
        m.db.session.execute(m.text('INSERT INTO character_attributes VALUES (1, :uid, :race, 2)'),
                             {'uid': world['player'], 'race': 'Human'})
        m.db.session.commit()
        m._ensure_character_attributes_columns()
        m._ensure_character_attributes_columns()
        row = m.db.session.execute(m.text('SELECT race, debuffs, diseases FROM character_attributes')).one()
        assert tuple(row) == ('Human', '', '')
