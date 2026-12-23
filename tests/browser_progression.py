"""Run with mobile_fixture.py and a disposable local Flask server on port 5002."""
import os
from pathlib import Path
import sys
from playwright.sync_api import sync_playwright, expect

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
assert Path(os.environ['DRA_DATA_DIR']).resolve().is_relative_to('/tmp')
import app as m

base = 'http://127.0.0.1:5002'
cookie = m.app.session_interface.get_signing_serializer(m.app).dumps({'user_id': 2})
title = 'Основи Кі-ковальства'
description = 'Опис здібності. ' * 12
skills = [dict(name=title if not i else f'Уміння {i}', id=i + 1, level_key=str(i),
               description=description, is_enabled=True, cost_int=17) for i in range(9)]
branches = [dict(name=f'Гілка {i}', skills=skills) for i in range(1, 4)]
tree = dict(categories=[dict(name='Контроль', subclasses=[dict(name='Коваль', branches=branches)])])
with sync_playwright() as driver:
    browser = driver.chromium.launch(executable_path='/usr/bin/chromium', headless=True)
    page = browser.new_page(has_touch=True, reduced_motion='reduce')
    page.context.add_cookies([dict(name='session', value=cookie, url=base)])
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route('**/api/skills/tree', lambda route: route.fulfill(json=tree))
    page.route('**/api/skills/state?*', lambda route: route.fulfill(json=dict(active_skill_ids=[])))
    page.route('**/api/skills/toggle', lambda route: route.fulfill(json=dict(active_skill_ids=[1])))
    page.set_default_timeout(5000)
    for width, height in ((320, 568), (375, 390), (768, 844), (1024, 700), (1440, 900), (2560, 1080)):
        print(width, flush=True)
        page.set_viewport_size(dict(width=width, height=height))
        page.goto(base + '/Lobby')
        expect(page.locator('.lobby-roster')).to_be_visible()
        expect(page.locator('.lobby-column--inventory')).to_be_hidden()
        roster = page.locator('.roster-card').first
        roster.locator('summary').click()
        expect(roster.get_by_text('Профіль', exact=True)).to_be_visible()
        roster.locator('summary').click()
        expect(roster.get_by_text('Профіль', exact=True)).to_be_hidden()
        page.locator('button[data-view=gear]').tap()
        page.locator('[data-touch-item-picker]').select_option('3')
        image = page.locator('[data-item-detail-image]')
        expect(image).to_be_visible()
        page.wait_for_function("document.querySelector('[data-item-detail-image]').naturalWidth > 0")
        image.tap()
        expect(page.locator('.photo-viewer')).to_be_visible()
        page.keyboard.press('Escape')
        expect(page.locator('.photo-viewer')).to_be_hidden()
        for view in ('gear', 'all'):
            page.locator(f'button[data-view={view}]').click()
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), (view, width)
        page.goto(base + '/skills')
        page.get_by_text('Контроль', exact=True).click()
        page.get_by_text('Коваль', exact=True).click()
        node = page.locator('.skill-branch').first.get_by_text(title, exact=True).locator('..')
        node.evaluate("e=>e.scrollIntoView({block:'end'})")
        page.wait_for_timeout(100)
        page.mouse.move(1, 1)
        node.hover()
        tip = page.locator('#skill-tooltip')
        expect(tip).to_be_visible()
        assert tip.text_content() == title + description
        box = tip.bounding_box()
        assert box['x'] >= 0 and box['y'] >= 0 and box['x'] + box['width'] <= width and box['y'] + box['height'] <= height, box
        page.keyboard.press('Escape')
        expect(tip).to_be_hidden()
        page.mouse.move(1, 1)
        node.focus()
        page.keyboard.press('Tab')
        page.keyboard.press('Shift+Tab')
        expect(tip).to_be_visible()
        node.press('Enter')
        expect(page.locator('[data-skill-detail-title]')).to_have_text(title)
        expect(page.locator('[data-skill-detail-list]')).to_contain_text('17')
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), width
        if width == 320:
            node.tap()
            expect(page.locator('[data-skill-detail]')).to_be_focused()
        if width == 1440:
            node.press('Space', delay=1650)
            expect(node).to_have_attribute('aria-pressed', 'true')
    assert not errors, errors
    print('Lobby, photo viewer and progression passed at six widths')
    browser.close()
