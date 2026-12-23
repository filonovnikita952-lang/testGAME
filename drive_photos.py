"""Optional private Google Drive mirror. No Google SDK or public links."""
import hashlib
from http.client import HTTPException
import io
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPRedirectHandler, Request
import warnings

from flask import abort, redirect, render_template, request, Response, session, url_for
from PIL import Image, ImageOps

CALLBACK = 'https://sanya1825.pythonanywhere.com/admin/google-drive/callback'
SCOPE = 'https://www.googleapis.com/auth/drive.file'
FILES = 'https://www.googleapis.com/drive/v3/files'
TOKEN = 'https://oauth2.googleapis.com/token'
LIMIT = 2 * 1024 * 1024


class ReconnectRequired(ValueError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def exchange(url, data=None, token=None, mime='application/json', binary=False):
    headers = {'Content-Type': mime}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    with build_opener(NoRedirect).open(Request(url, data, headers), timeout=8) as response:
        body = response.read(LIMIT + 1)
    if len(body) > LIMIT:
        raise ValueError
    return body if binary else json.loads(body)


def identifier(value):
    if not re.fullmatch('[a-zA-Z0-9_-]{1,200}', value):
        raise ValueError
    return value


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Storage:
    def __init__(self, directory):
        self.path = Path(directory).resolve()

    def read(self, key):
        return json.loads((self.path / key).read_text())

    def write(self, key, value, exclusive=False):
        with tempfile.NamedTemporaryFile(dir=self.path, mode='w', delete=False) as f:
            json.dump(value, f)
        try:
            if exclusive:
                os.link(f.name, self.path / key)
            else:
                os.replace(f.name, self.path / key)
        finally:
            Path(f.name).unlink(missing_ok=True)

    def grant(self, **fields):
        client = self.read('client.json')['web']
        fields.update(client_id=client['client_id'], client_secret=client['client_secret'])
        result = exchange(TOKEN, urlencode(fields).encode(), mime='application/x-www-form-urlencoded')
        if result.get('scope', SCOPE) != SCOPE:
            raise ValueError
        return result

    def access(self):
        if (self.path / 'expired').exists():
            raise ReconnectRequired
        try:
            return self.grant(grant_type='refresh_token', refresh_token=self.read('refresh'))['access_token']
        except HTTPError as error:
            if error.code == 400 and json.loads(error.read(8192)).get('error') == 'invalid_grant':
                self.write('expired', True)
                raise ReconnectRequired from None
            raise

    def private_folder(self, folder_id, token):
        info = exchange(FILES + '/' + identifier(folder_id)
                        + '?fields=shared,trashed,mimeType,ownedByMe,parents,name', token=token)
        if (info.get('shared') is not False or info.get('trashed') is not False
                or not info.get('ownedByMe') or info.get('mimeType') != 'application/vnd.google-apps.folder'):
            raise ValueError
        return info

    def bind_existing(self, types):
        # Only references already granted to this app (e.g. with Picker).
        mapping = self.read('folders.json')
        expected = {'root': ('DRA — фото сайта', None), 'avatars': ('Аватары', 'root'),
                    'items': ('Предметы', 'root')}
        expected.update({f'type-{kind.id}': (None, 'items') for kind in types})
        if set(mapping) != set(expected) or len(set(mapping.values())) != len(mapping):
            raise ValueError
        token = self.access()
        for key, (name, parent) in expected.items():
            info = self.private_folder(mapping[key], token)
            if name and info.get('name') != name:
                raise ValueError
            if parent and info.get('parents') != [mapping[parent]]:
                raise ValueError
            if (self.path / key).exists() and self.read(key) != mapping[key]:
                raise ValueError
        for key, value in mapping.items():
            if not (self.path / key).exists():
                self.write(key, value, exclusive=True)

    def setup(self, types):
        token = self.access()
        def folder(key, name, parent=None):
            if not (self.path / key).exists():
                meta = dict(name=name, mimeType='application/vnd.google-apps.folder')
                if parent:
                    meta['parents'] = [parent]
                result = exchange(FILES, json.dumps(meta).encode(), token)
                self.write(key, identifier(result['id']), exclusive=True)
            return self.read(key)

        root = folder('root', 'DRA — фото сайта (приложение)')
        folder('avatars', 'Аватары', root)
        items = folder('items', 'Предметы', root)
        for item_type in types:
            folder(f'type-{item_type.id}', item_type.name, items)

    def upload(self, folder, key, data):
        parent = identifier(self.read(folder))
        token = self.access()
        self.private_folder(parent, token)
        boundary = secrets.token_hex(24)
        meta = dict(name=secrets.token_hex(16) + '.webp', parents=[parent])
        body = (f'--{boundary}\r\nContent-Type: application/json\r\n\r\n{json.dumps(meta)}\r\n'
                f'--{boundary}\r\nContent-Type: image/webp\r\n\r\n').encode()
        body += data + f'\r\n--{boundary}--\r\n'.encode()
        result = exchange('https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart',
                          body, token, 'multipart/related; boundary=' + boundary)
        self.write(key, [identifier(result['id']), digest(data)])

    def download(self, key):
        file_id, expected = self.read(key)
        data = exchange(FILES + '/' + identifier(file_id) + '?alt=media', token=self.access(), binary=True)
        if digest(data) != expected:
            raise ValueError
        return Response(data, mimetype='image/webp', headers={
            'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})


class ItemPhotoError(Exception):
    def __init__(self, code, status):
        self.code = code
        self.status = status
        super().__init__(code)


def upload_item_photo(store, type_id, key, source):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(source.stream, formats=['JPEG', 'PNG', 'WEBP']) as image:
                if image.width * image.height > 4_000_000:
                    raise ItemPhotoError('invalid_image', 400)
                image = ImageOps.exif_transpose(image)
                image.thumbnail((1024, 1024))
                output = io.BytesIO()
                image.convert('RGBA').save(output, 'WEBP', quality=88)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ItemPhotoError('invalid_image', 400) from None
    if output.tell() > LIMIT:
        raise ItemPhotoError('invalid_image', 400)
    try:
        store.upload(f'type-{type_id}', f'item-{key}', output.getvalue())
    except ReconnectRequired:
        raise ItemPhotoError('drive_expired', 503) from None
    except FileNotFoundError:
        raise ItemPhotoError('drive_setup', 503) from None
    except (HTTPException, OSError, ValueError, KeyError, TypeError):
        raise ItemPhotoError('drive_failed', 502) from None


def register(app, current_user, User, ItemDefinition, ItemType, normalize, unlock_key):
    directory = os.getenv('DRA_DRIVE_DIR')
    if not directory:
        return lambda path: None
    store = Storage(directory)
    allow_create = os.getenv('DRA_DRIVE_CREATE_TREE') == '1'
    if (len(app.secret_key) < 32 or not Path(directory).is_absolute()
            or store.path.stat().st_mode & 0o077
            or Path(app.root_path).resolve() in [store.path, *store.path.parents]):
        raise RuntimeError('Check SECRET_KEY and private DRA_DRIVE_DIR outside project')
    app.config.update(SESSION_COOKIE_SECURE=True, SESSION_COOKIE_SAMESITE='Lax')

    def admin():
        user = current_user()
        if (not user or not user.is_admin or str(user.id) != os.getenv('DRA_DRIVE_ADMIN_ID')
                or not session.get(unlock_key)):
            abort(403)
        return user.id

    @app.context_processor
    def drive_context():
        return {'drive_csrf': lambda: session.setdefault('drive_csrf', secrets.token_urlsafe())}

    @app.before_request
    def protect():
        if request.method == 'POST' and request.endpoint in {
                'drive_panel', 'update_profile_avatar', 'remove_profile_avatar'}:
            csrf = session.get('drive_csrf')
            if not csrf or not secrets.compare_digest(csrf.encode(), request.form.get('csrf', '').encode()):
                abort(403)

    @app.after_request
    def privacy(response):
        if request.path.startswith('/admin/google-drive'):
            response.headers.update({'Referrer-Policy': 'no-referrer', 'Cache-Control': 'no-store',
                                     'X-Frame-Options': 'DENY'})
        return response

    @app.route('/admin/google-drive', methods=['GET', 'POST'])
    def drive_panel():
        uid = admin()
        if request.method == 'GET':
            return render_template('drive.html', connected=(store.path / 'refresh').exists(),
                                   expired=(store.path / 'expired').exists(), allow_create=allow_create)
        action = request.form.get('action')
        try:
            connected = (store.path / 'refresh').exists()
            if action == ('reconnect' if connected else 'connect'):
                client = store.read('client.json')['web']
                state = secrets.token_urlsafe(32)
                store.write('state', [uid, state, time.time(), connected])
                session['drive_state'] = state
                return redirect('https://accounts.google.com/o/oauth2/v2/auth?' + urlencode(dict(
                    client_id=client['client_id'], redirect_uri=CALLBACK, response_type='code',
                    scope=SCOPE, access_type='offline', prompt='consent', state=state)))
            if action == 'bind':
                store.bind_existing(ItemType.query.all())
            elif action == 'setup' and allow_create and not (store.path / 'folders.json').exists():
                store.setup(ItemType.query.all())
            elif action == 'item':
                item = ItemDefinition.query.filter_by(id=request.form.get('item_id', type=int)).first()
                if not item:
                    return 'Предмет не найден', 404
                upload_item_photo(store, item.type_id, item.photo_key or item.id, request.files['image'])
                return redirect(url_for('drive_item', item_id=item.id))
            else:
                return 'Недоступно', 400
        except ItemPhotoError as error:
            if error.code == 'drive_expired':
                return redirect(url_for('drive_panel'))
            return 'Перевірте файл і доступ до папки типу на Диску.', error.status
        except ReconnectRequired:
            return redirect(url_for('drive_panel'))
        except (HTTPException, OSError, ValueError, KeyError, TypeError, Image.DecompressionBombError, Image.DecompressionBombWarning):
            return 'Проверьте подключение, папки и формат файла', 502
        return redirect(url_for('drive_panel'))

    @app.get('/admin/google-drive/callback')
    def drive_callback():
        uid = admin()
        expected = session.pop('drive_state', None)
        if not expected or not secrets.compare_digest(expected.encode(), request.args.get('state', '').encode()):
            abort(400)
        try:
            owner, state, issued, reconnect = store.read('state')
            if owner != uid or state != expected or not 0 <= time.time() - issued <= 600:
                abort(400)
            (store.path / 'state').unlink()
        except (OSError, ValueError):
            abort(400)
        if request.args.get('error') or not request.args.get('code'):
            abort(400)
        try:
            grant = store.grant(grant_type='authorization_code', code=request.args['code'], redirect_uri=CALLBACK)
            if not grant.get('refresh_token'):
                raise ValueError
            if reconnect and (store.path / 'root').exists():
                store.private_folder(store.read('root'), grant['access_token'])
            store.write('refresh', grant['refresh_token'], exclusive=not reconnect)
            (store.path / 'expired').unlink(missing_ok=True)
        except (HTTPException, OSError, ValueError, KeyError, TypeError):
            return 'Не удалось подключить Google Drive. Проверьте выбор прежнего аккаунта и повторите подключение.', 502
        return redirect(url_for('drive_panel'))

    @app.get('/admin/google-drive/items/<int:item_id>')
    def drive_item(item_id):
        admin()
        item = ItemDefinition.query.filter_by(id=item_id).first_or_404()
        try:
            return store.download(f'item-{item.photo_key or item.id}')
        except ReconnectRequired:
            return redirect(url_for('drive_panel'))
        except (HTTPException, OSError, ValueError, KeyError, TypeError):
            abort(404)

    def item_photo(item_id):
        try:
            return store.download(f'item-{item_id}')
        except (HTTPException, OSError, ValueError, KeyError, TypeError):
            return None

    app.extensions['drive_item_photo'] = item_photo
    app.extensions['drive_item_upload'] = lambda type_id, key, source: upload_item_photo(
        store, type_id, key, source
    )

    def avatar_key(path):
        return 'avatar-' + digest(path.encode())

    @app.template_global()
    def avatar_url(path):
        local = normalize(path)
        if (store.path / avatar_key(local)).is_file():
            return url_for('drive_avatar', name=Path(local).name)
        return url_for('static', filename=local)

    @app.get('/photos/avatars/<name>')
    def drive_avatar(name):
        if not re.fullmatch(r'user[0-9]+_[a-f0-9]{32}\.webp', name):
            abort(404)
        path = 'uploads/avatars/' + name
        User.query.filter_by(userImage=path).first_or_404()
        try:
            return store.download(avatar_key(path))
        except (HTTPException, OSError, ValueError, KeyError, TypeError):
            return redirect(url_for('static', filename=path))

    def mirror(path):
        try:
            store.upload('avatars', avatar_key(path), (Path(app.static_folder) / path).read_bytes())
        except (HTTPException, OSError, ValueError, KeyError, TypeError):
            app.logger.warning('Drive mirror unavailable; avatar saved locally')
    return mirror
