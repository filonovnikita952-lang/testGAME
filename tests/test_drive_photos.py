import io
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

from flask import Flask
from PIL import Image
import pytest

import drive_photos as drive


@pytest.fixture
def site(tmp_path, monkeypatch):
    app = Flask(__name__, template_folder='../templates', static_folder=str(tmp_path / 'static'))
    app.config.update(TESTING=True, SECRET_KEY='test' * 12)
    monkeypatch.setenv('DRA_DRIVE_DIR', str(tmp_path))
    monkeypatch.setenv('DRA_DRIVE_ADMIN_ID', '8')
    monkeypatch.setenv('DRA_DRIVE_CREATE_TREE', '1')
    user = SimpleNamespace(id=8, is_admin=True)
    model = Mock()
    model.query.filter_by.return_value.first.return_value = SimpleNamespace(id=4, type_id=7, photo_key=None)
    model.query.filter_by.return_value.first_or_404.return_value = model.query.filter_by.return_value.first.return_value
    model.query.all.return_value = [SimpleNamespace(id=7, name='Armor')]
    mirror = drive.register(app, lambda: user if user.id else None, model, model, model, str, 'unlock')
    client = app.test_client()
    with client.session_transaction() as s:
        s.update(unlock=True, drive_csrf='csrf')
    store = drive.Storage(tmp_path)
    store.write('client.json', {'web': {'client_id': 'test', 'client_secret': 'dummy'}})
    api = Mock()
    monkeypatch.setattr(drive, 'exchange', api)
    return SimpleNamespace(**locals())


PANEL = '/admin/google-drive'


def test_admin_and_csrf(site):
    assert site.client.get(PANEL).status_code == 200
    assert site.client.post(PANEL, data={'action': 'connect'}).status_code == 403
    site.user.is_admin = False
    for url in (PANEL, PANEL + '/items/4', PANEL + '/callback'):
        assert site.client.get(url).status_code == 403
    site.api.assert_not_called()


def test_oauth(site):
    response = site.client.post(PANEL, data=dict(csrf='csrf', action='connect'))
    params = parse_qs(urlsplit(response.location).query)
    assert params['scope'] == [drive.SCOPE]
    assert params['redirect_uri'] == [drive.CALLBACK]
    assert 'dummy' not in response.location
    state = params['state'][0]
    callback = PANEL + '/callback?code=abc&state=' + state
    site.api.return_value = {'refresh_token': 'fake'}
    assert site.client.get(callback).status_code == 302
    assert site.store.read('refresh') == 'fake'
    with site.client.session_transaction() as s:
        s['drive_state'] = state
    assert site.client.get(callback).status_code == 400
    site.api.assert_called_once()


@pytest.mark.parametrize('invalid', ['wrong', 'expired'])
def test_invalid_state(site, invalid):
    site.client.post(PANEL, data=dict(csrf='csrf', action='connect'))
    uid, state, issued, reconnect = site.store.read('state')
    if invalid == 'expired':
        site.store.write('state', [uid, state, issued - 601, reconnect])
    else:
        state = 'wrong'
    assert site.client.get(PANEL + '/callback?code=x&state=' + state).status_code == 400
    site.api.assert_not_called()


def picture():
    stream = io.BytesIO()
    Image.new('RGB', (8, 8)).save(stream, 'PNG')
    stream.seek(0)
    return stream


ACCESS = {'access_token': 'fake'}
PRIVATE = dict(shared=False, ownedByMe=True, trashed=False, mimeType='application/vnd.google-apps.folder')


def test_item(site):
    site.store.write('refresh', 'fake')
    site.api.side_effect = [ACCESS, *[dict(id=x) for x in ('root', 'avatars', 'items', 'armor')]]
    assert site.client.post(PANEL, data=dict(csrf='csrf', action='setup')).status_code == 302
    site.api.side_effect = [ACCESS, PRIVATE, {'id': 'picture'}]
    response = site.client.post(PANEL, data=dict(csrf='csrf', action='item', item_id='4',
                                                image=(picture(), 'x.png')))
    assert response.location == PANEL + '/items/4'
    body = site.api.call_args.args[1]
    assert b'"parents": ["armor"]' in body
    webp = body[body.index(b'RIFF'):].split(b'\r\n--')[0]
    site.api.side_effect = [ACCESS, webp]
    assert site.client.get(response.location).data == webp


def test_avatar(site):
    site.store.write('refresh', 'fake')
    site.store.write('avatars', 'parent')
    path = 'uploads/avatars/user8_' + 'a' * 32 + '.webp'
    file = site.tmp_path / 'static' / path
    file.parent.mkdir(parents=True)
    file.write_bytes(b'original')
    url = site.app.jinja_env.globals['avatar_url']
    with site.app.test_request_context():
        assert url(path) == '/static/' + path
        site.api.side_effect = [ACCESS, dict(PRIVATE, shared=True)]
        site.mirror(path)
        assert url(path) == '/static/' + path
        site.api.side_effect = [ACCESS, PRIVATE, {'id': 'file'}]
        site.mirror(path)
        route = url(path)
    site.api.side_effect = [ACCESS, b'original', ACCESS, b'changed', OSError()]
    assert site.client.get(route).data == b'original'
    for _ in range(2):
        assert site.client.get(route).location == '/static/' + path
    assert file.read_bytes() == b'original'


@pytest.mark.parametrize("role", ["anonymous", "player", "other_admin", "locked"])
def test_protected_routes_do_not_call_google(site, role):
    if role == 'anonymous':
        site.user.id = None
        site.user.is_admin = False
    elif role == 'player':
        site.user.is_admin = False
    elif role == 'other_admin':
        site.user.id = 9
    else:
        with site.client.session_transaction() as session:
            session.pop('unlock')
    for action in ('connect', 'setup', 'bind', 'item', 'reconnect'):
        assert site.client.post(PANEL, data=dict(csrf='csrf', action=action)).status_code == 403
    for path in ('', '/callback?state=fake&code=fake', '/items/4'):
        assert site.client.get(PANEL + path).status_code == 403
    site.api.assert_not_called()


def test_expiry_and_reconnect_same_tree(site):
    from urllib.error import HTTPError
    site.store.write('refresh', 'previous')
    site.store.write('root', 'rootId')
    site.store.write('avatars', 'avatarId')
    site.api.side_effect = HTTPError(drive.TOKEN, 400, 'bad grant', {}, io.BytesIO(b'{"error":"invalid_grant"}'))
    response = site.client.post(PANEL, data=dict(csrf='csrf', action='setup'), follow_redirects=True)
    assert 'Локальні фото збережено' in response.get_data(as_text=True)
    for succeeds in (False, True):
        auth = site.client.post(PANEL, data=dict(csrf='csrf', action='reconnect'))
        state = parse_qs(urlsplit(auth.location).query)['state'][0]
        site.api.side_effect = [dict(refresh_token='new', access_token='fake'), PRIVATE if succeeds else OSError()]
        result = site.client.get(PANEL + '/callback?code=abc&state=' + state)
        assert result.status_code == (302 if succeeds else 502)
        assert site.store.read('refresh') == ('new' if succeeds else 'previous')
        assert site.store.read('avatars') == 'avatarId'
        assert (site.tmp_path / 'expired').exists() != succeeds


def test_bind_checks_hierarchy_without_creating_folders(site):
    site.store.write('refresh', 'previous')
    mapping = {'root': 'r', 'avatars': 'a', 'items': 'i', 'type-7': 't'}
    site.store.write('folders.json', mapping)
    assert site.client.post(PANEL, data=dict(csrf='csrf', action='setup')).status_code == 400
    for parent in ('wrong', 'i'):
        site.api.side_effect = [ACCESS, dict(PRIVATE, name='DRA — фото сайта'),
                                dict(PRIVATE, name='Аватары', parents=['r']),
                                dict(PRIVATE, name='Предметы', parents=['r']),
                                dict(PRIVATE, name='Armor', parents=[parent])]
        result = site.client.post(PANEL, data=dict(csrf='csrf', action='bind'))
        assert result.status_code == (502 if parent == 'wrong' else 302)
        assert (site.tmp_path / 'root').exists() == (parent == 'i')
    assert site.store.read('type-7') == 't'
    for call in site.api.call_args_list:
        if call.args[0] != drive.TOKEN:
            assert len(call.args) == 1 and call.args[0].startswith(drive.FILES + '/')


def test_avatar_does_not_accept_drive_id_or_arbitrary_filename(site):
    for path in ('fileId123', 'not-an-avatar.webp', 'user8_' + 'a' * 32 + '.webp'):
        response = site.client.get('/photos/avatars/' + path + '?id=fileId123')
        assert response.status_code in (302, 404)
    site.api.assert_not_called()


def test_actual_download_uses_only_recorded_id(site):
    site.store.write('refresh', 'previous')
    site.store.write('item-4', ['recorded', drive.digest(b'photo')])
    site.api.side_effect = [ACCESS, b'photo']
    response = site.client.get(PANEL + '/items/4?id=attacker&url=https://example.org')
    assert response.data == b'photo'
    assert site.api.call_args.args == (drive.FILES + '/recorded?alt=media',)
    site.store.write('item-4', ['../arbitrary?alt=media', drive.digest(b'photo')])
    assert site.client.get(PANEL + '/items/4').status_code == 404
    assert site.api.call_count == 2
