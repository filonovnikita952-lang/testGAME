"""Run directly with Playwright and Chromium. Uses a disposable SQLite database."""
import logging
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server


def run(m, base):
    with m.app.app_context():
        category = m.SkillCategory(name='Контроль')
        sub = m.SkillSubclass(name='Коваль', category=category)
        branch = m.SkillBranch(name='Гілка 1', subclass=sub, branch_index=0)
        skill = m.SkillDefinition(name='Основи', branch=branch, level_key='BR', cost_int=2,
                                  requirements=[m.SkillRequirement(req_type='level', req_value='Учень')])
        m.db.session.add(skill)
        m.db.session.commit()
        sid, bid = skill.id, branch.id

    with sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path='/usr/bin/chromium')
        errors = []

        def open_page(uid, width):
            page = browser.new_page(viewport=dict(width=width, height=720), has_touch=True)
            page.set_default_timeout(4000)
            page.on('pageerror', lambda e: errors.append(str(e)))
            cookie = m.app.session_interface.get_signing_serializer(m.app).dumps({'user_id': uid})
            page.context.add_cookies([dict(name='session', value=cookie, url=base)])
            page.goto(base + '/skills')
            return page

        admin = open_page(1, 1440)
        node = admin.locator(f'[data-skill-id="{sid}"]')
        edit = admin.locator('.skill-node-row .skill-edit')
        panel = admin.locator('[data-skill-detail]')
        name = panel.locator('[name=name]')
        edit.click()
        expect(name).to_be_focused()
        expect(name).to_have_value('Основи')
        assert name.bounding_box()['y'] >= admin.locator('.header').bounding_box()['height']
        expect(panel.locator('[type=submit]')).to_be_in_viewport()
        name.fill('Чернетка')
        name.press('Escape')
        expect(edit).to_be_focused()
        expect(node).to_have_text('Основи')
        edit.press('Enter')
        name.fill('Основи Кі-ковальства')
        panel.locator('[name=description]').fill('Кування')
        panel.locator('[name=cost_int]').fill('0')
        panel.locator('[name=is_enabled]').uncheck()
        endpoint = f'**/admin/skills/skills/{sid}'
        admin.route(endpoint, lambda route: route.fulfill(status=403, json={'error': 'forbidden'}), times=1)
        save = panel.locator('[type=submit]')
        save.click()
        expect(panel.locator('[role=alert]')).to_be_visible()
        expect(name).to_have_value('Основи Кі-ковальства')
        with admin.expect_request(endpoint) as request:
            save.click()
        assert 'requirements' not in request.value.post_data_json
        expect(node).to_have_text('Основи Кі-ковальства')
        expect(panel.locator('[data-skill-detail-status]')).to_have_text('Статус: Заблокована')
        expect(panel.locator('dd').nth(1)).to_have_text('0')
        node.hover()
        expect(admin.locator('#skill-tooltip')).to_have_text('Основи Кі-ковальстваКування')
        admin.set_viewport_size(dict(width=320, height=600))
        header = admin.locator('.skill-branch__header')
        header.locator('.skill-edit').tap()
        branch_name = header.locator('input')
        expect(branch_name).to_be_focused()
        branch_name.fill('Ковальство')
        assert admin.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
        branch_name.press('Enter')
        expect(header.locator(':scope > span')).to_have_text('Ковальство')
        edit.tap()
        expect(name).to_be_in_viewport()
        expect(save).to_be_in_viewport()
        assert admin.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
        panel.locator('[data-cancel]').tap()
        expect(admin).to_have_url(base + '/skills')
        expect(admin.locator('[data-skill-admin]')).to_have_attribute('href', '/admin/skills')

        player = open_page(2, 360)
        expect(player.locator('.skill-node').first).to_be_visible()
        expect(player.locator('.skill-edit')).to_have_count(0)
        expect(player.locator('.skill-branch__header')).to_have_text('Ковальство')
        expect(player.locator(f'[data-skill-id="{sid}"]')).to_have_text('Основи Кі-ковальства')
        for path in (f'skills/{sid}', f'branches/{bid}'):
            assert player.request.patch(base + '/admin/skills/' + path, data={'name': 'Edited'}).status == 403
        with m.app.app_context():
            assert m.SkillRequirement.query.filter_by(skill_id=sid).one().req_type == 'level'
        assert not errors, errors
        browser.close()


if __name__ == '__main__':
    with TemporaryDirectory(dir='/tmp') as directory:
        os.environ['DRA_DATA_DIR'] = directory
        os.environ.pop('DRA_DRIVE_DIR', None)
        if any((root / 'databaseDRA.db').exists() for root in (Path.cwd(), Path(__file__).resolve().parents[1])):
            raise RuntimeError('Use a clean test checkout without a legacy database')
        from mobile_fixture import m
        logging.getLogger('werkzeug').setLevel(logging.ERROR)
        with make_server('127.0.0.1', 0, m.app, threaded=True) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                run(m, f'http://127.0.0.1:{server.server_port}')
                print('Inline skill editing passed')
            finally:
                server.shutdown()
