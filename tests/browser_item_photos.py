"""Run directly with Playwright and Chromium. Uses a disposable DB and an in-memory Drive."""
from io import BytesIO
import logging
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from flask import Response
from PIL import Image
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server


def run(m, base):
    photos = {}

    def upload(type_id, key, source):
        photos[key] = source.read()

    def download(key):
        return Response(photos[key], mimetype='image/webp') if key in photos else None

    m.app.extensions.update(drive_item_upload=upload, drive_item_photo=download)
    sample = BytesIO()
    image = Image.new('RGB', (480, 320), 'red')
    image.paste('blue', (240, 0, 480, 320))
    image.save(sample, 'PNG')
    file = dict(name='photo.png', mimeType='image/png', buffer=sample.getvalue())
    errors = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path='/usr/bin/chromium', headless=True)

        def lobby(user_id, width):
            page = browser.new_page(viewport=dict(width=width, height=820), has_touch=True)
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.set_default_timeout(5000)
            cookie = m.app.session_interface.get_signing_serializer(m.app).dumps({'user_id': user_id})
            page.context.add_cookies([dict(name='session', value=cookie, url=base)])
            page.route('**/*', lambda route: route.continue_() if route.request.url.startswith(base + '/') else route.abort())
            page.goto(base + '/Lobby')
            return page

        master = lobby(1, 1366)
        master.locator('label[for^="lobby-tab-admin-"]').click()
        create = master.locator('[data-master-create]')
        create.locator('[id^=item_name_]').fill('Фото')
        create.locator('[id^=item_type_]').select_option('other')
        create.locator('[id^=item_w_]').fill('2')
        expect(create.locator('[data-photo-icon]')).to_have_value('0')
        create.locator('[data-photo-file]').set_input_files(file)
        expect(create.locator('canvas')).to_be_visible()
        with master.expect_response('**/item_template/create') as saved:
            create.locator('[data-create-submit]').click()
        assert saved.value.ok, saved.value.text()
        assert Image.open(BytesIO(next(iter(photos.values())))).size == (480, 240)
        master.locator('[data-admin-tab=setting]').click()
        settings = master.locator('[data-master-settings]')
        settings.locator('[data-template-search-id]').fill(str(saved.value.json()['template_id']))
        settings.locator('[data-template-load]').click()
        settings.locator('[data-photo-current]').click()
        expect(settings.locator('canvas')).to_be_visible()
        settings.locator('[data-photo-icon]').select_option('1')
        with master.expect_response('**/item_template/update') as updated:
            settings.locator('[data-template-save]').click()
        assert updated.value.ok, updated.value.text()

        master.set_viewport_size(dict(width=360, height=740))
        master.locator('button[data-view=gear]').tap()
        master.locator('[data-touch-item-picker]').select_option('1')
        editor = master.locator('[data-inventory-root] [data-photo-editor]:has([data-photo-save])')
        editor.locator('[data-photo-file]').set_input_files(file)
        expect(editor.locator('canvas')).to_be_visible()
        editor.locator('[data-photo-zoom]').press('End')
        editor.locator('[data-photo-x]').press('End')
        editor.locator('[data-photo-icon]').select_option('1')
        assert master.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
        editor.locator('[data-photo-save]').tap()
        expect(master.locator('.inventory-item[data-item-id="1"] img')).to_be_visible()
        cropped = Image.open(BytesIO(list(photos.values())[-1]))
        assert cropped.size == (480, 480) and cropped.getpixel((10, 10))[2] > 200

        m.ACTIVE_SHOPS[1] = m.ActiveShop(1, 1, 'hands')
        player = lobby(2, 360)
        player.locator('button[data-view=gear]').tap()
        expect(player.locator('[data-photo-editor]')).to_have_count(0)
        tile = player.locator('.inventory-item[data-item-id="3"]')
        expect(tile.locator('img')).to_be_visible()
        expect(tile).to_have_text('')
        expect(tile).to_have_attribute('aria-label', 'Дуже довга назва предмета для пригод: деталі та переміщення')
        player.wait_for_function('window.LOBBY_INVENTORY_CONTROLLERS[1].shopActive')
        player.evaluate('window.LOBBY_INVENTORY_CONTROLLERS[1].openShopOverlay()')
        shop = player.locator('[data-shop-grid] .inventory-item[data-item-id="1"]')
        expect(shop.locator('img')).to_be_visible()
        shop.press('Enter')
        expect(player.locator('[data-shop-detail-image]')).to_be_visible()
        player.locator('[data-shop-close]').click()

        # Temporary Drive failure must leave a usable text tile, not a broken image.
        backup = photos.copy()
        photos.clear()
        player.reload()
        player.locator('button[data-view=gear]').tap()
        expect(tile.locator('.inventory-item__label')).to_be_visible()
        photos.update(backup)

        editor.locator('[data-photo-icon]').select_option('0')
        editor.locator('[data-photo-save]').tap()
        expect(master.locator('.inventory-item[data-item-id="1"] .inventory-item__label')).to_be_visible()
        player.reload()
        player.locator('button[data-view=gear]').tap()
        expect(tile.locator('img')).to_have_count(0)
        expect(tile.locator('.inventory-item__label')).to_be_visible()
        player.locator('[data-touch-item-picker]').select_option('3')
        player.locator('[data-item-detail-image]').tap()
        expect(player.locator('.photo-viewer')).to_be_visible()
        player.wait_for_function("document.querySelector('.photo-viewer img').naturalWidth === 480")
        assert not errors, errors
        browser.close()


if __name__ == '__main__':
    with TemporaryDirectory(dir='/tmp') as directory:
        os.environ['DRA_DATA_DIR'] = directory
        os.environ.pop('DRA_DRIVE_DIR', None)
        # The application's legacy migration would move these into the test directory.
        if any((root / 'databaseDRA.db').exists() for root in (Path.cwd(), Path(__file__).resolve().parents[1])):
            raise RuntimeError('Use a clean test checkout without a legacy database')
        from mobile_fixture import m
        logging.getLogger('werkzeug').setLevel(logging.ERROR)
        with make_server('127.0.0.1', 0, m.app, threaded=True) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                run(m, f'http://127.0.0.1:{server.server_port}')
                print('Item photo browser checks passed')
            finally:
                server.shutdown()
