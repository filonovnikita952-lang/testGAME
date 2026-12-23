"""Run with DRA_DATA_DIR set to a disposable database directory."""
import pytest

from test_character_updates import world, client_as, m


def kick(actor, world, member_id, lobby_id=None):
    return client_as(world[actor]).post('/Lobby', data={
        'action': 'kick', 'lobby_id': lobby_id or world['lobby'],
        'member_id': member_id,
    })


def member_id(world, role='player'):
    with m.app.app_context():
        return m.LobbyMember.query.filter_by(
            lobby_id=world['lobby'], user_id=world[role]).one().id


def test_public_profile_is_anonymous_read_only_and_private(world):
    with m.app.app_context():
        account = m.db.session.get(m.User, world['player'])
        account.description = '<script>alert(1)</script>\nPublic description'
        account.userImage = 'uploads/avatars/test.png'
        m.db.session.commit()
    url = f"/profile/{world['player']}"
    client = m.app.test_client()
    response = client.get(url)
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert 'Public description' in page and 'uploads/avatars/test.png' in page
    assert '&lt;script&gt;' in page and '<script>alert(1)</script>' not in page
    assert 'player@test.local' not in page
    assert 'name="description"' not in page and 'name="password"' not in page
    assert client.post(url, data={'description': 'Changed'}).status_code == 405
    assert client.get('/profile/999999').status_code == 404
    own_page = client_as(world['player']).get(url).get_data(as_text=True)
    assert 'Редагувати свій профіль' in own_page
    assert client_as(world['outsider']).get(url).status_code == 200


@pytest.mark.parametrize('actor', ['master', 'admin'])
def test_kick_preserves_inventory_character_and_allows_rejoin(world, actor):
    with m.app.app_context():
        attrs = m.ensure_character_attributes(world['player'])
        attrs.debuffs = 'Slow'
        item_type = m.ItemType(name='Test kick item')
        definition = m.ItemDefinition(name='Keepsake', description='Keep me',
                                      item_type=item_type)
        item = m.ItemInstance(definition=definition, owner_id=world['player'],
                             lobby_id=world['lobby'], container_i='hands',
                             pos_x=0, pos_y=0, amount=2)
        m.db.session.add(item)
        m.db.session.commit()
        item_id = item.id
        attrs_id = attrs.id
    player = client_as(world['player'])
    assert kick(actor, world, member_id(world)).status_code == 302
    with m.app.app_context():
        assert m.LobbyMember.query.filter_by(
            lobby_id=world['lobby'], user_id=world['player']).first() is None
        item = m.db.session.get(m.ItemInstance, item_id)
        assert (item.owner_id, item.container_i, item.amount) == (world['player'], 'hands', 2)
        assert m.db.session.get(m.CharacterAttributes, attrs_id).debuffs == 'Slow'
        assert m.db.session.get(m.User, world['player']) is not None
    for endpoint in ('chat', 'skill-check/status'):
        response = player.get(f"/api/lobby/{world['lobby']}/{endpoint}")
        assert response.status_code == 403
        assert response.json['error'] == 'not_in_lobby'
    assert player.post('/Lobby', data={'action': 'join', 'access_key': 'TEST'}).status_code == 302
    assert player.get(f"/api/lobby/{world['lobby']}/chat").status_code == 200
    with m.app.app_context():
        assert m.db.session.get(m.ItemInstance, item_id).amount == 2
        assert m.db.session.get(m.CharacterAttributes, attrs_id).debuffs == 'Slow'


@pytest.mark.parametrize('actor', ['player', 'outsider'])
def test_regular_users_cannot_kick(world, actor):
    target_id = member_id(world)
    assert kick(actor, world, target_id).status_code == 403
    with m.app.app_context():
        assert m.db.session.get(m.LobbyMember, target_id) is not None


def test_owner_self_and_other_lobby_are_protected(world):
    owner_id = member_id(world, 'master')
    assert kick('admin', world, owner_id).status_code == 302
    assert kick('master', world, owner_id).status_code == 302
    with m.app.app_context():
        other = m.Lobby(name='Other', access_key='OTHER', admin_id=world['admin'])
        m.db.session.add(other)
        m.db.session.flush()
        member = m.LobbyMember(lobby_id=other.id, user_id=world['outsider'])
        m.db.session.add(member)
        m.db.session.commit()
        other_member_id = member.id
    kick('master', world, other_member_id)
    with m.app.app_context():
        assert m.db.session.get(m.LobbyMember, other_member_id) is not None
        assert m.db.session.get(m.LobbyMember, owner_id) is not None


def test_kick_buttons_and_profile_links_follow_permissions(world):
    master_page = client_as(world['master']).get('/Lobby').get_data(as_text=True)
    assert 'data-kick-player' in master_page
    assert f'/profile/{world["player"]}' in master_page
    player_page = client_as(world['player']).get('/Lobby').get_data(as_text=True)
    assert 'data-kick-player' not in player_page


def test_public_profile_without_flask_sqlalchemy_3_helper(world, monkeypatch):
    # Flask-SQLAlchemy 2.5.1 has no SQLAlchemy.get_or_404.
    monkeypatch.delattr(type(m.db), 'get_or_404', raising=False)
    client = client_as(world['master'])
    assert sum(rule.endpoint == 'public_profile' for rule in m.app.url_map.iter_rules()) == 1
    for role in ('player', 'master', 'admin', 'outsider'):
        response = client.get(f"/profile/{world[role]}")
        assert response.status_code == 200
        assert f'<h2>{role}</h2>' in response.get_data(as_text=True)
    assert client.get('/profile/999999').status_code == 404
