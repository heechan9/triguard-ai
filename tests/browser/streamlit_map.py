"""Exercise the real map in Chromium with all non-local requests blocked."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import unittest
from urllib.parse import urlsplit
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]


class LocalMap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        cls.url = f'http://127.0.0.1:{port}/'
        cls.server = subprocess.Popen(
            [sys.executable, '-m', 'streamlit', 'run', 'app.py', '--server.headless=true',
             '--server.address=127.0.0.1', f'--server.port={port}', '--browser.gatherUsageStats=false',
             '--server.fileWatcherType=none'], cwd=ROOT)
        cls.addClassCleanup(cls.server.wait, timeout=15)
        cls.addClassCleanup(cls.server.terminate)
        for _ in range(80):
            if cls.server.poll() is not None:
                raise RuntimeError('Streamlit stopped early')
            try:
                with urlopen(cls.url + '_stcore/health', timeout=1) as response:
                    if response.read() == b'ok':
                        break
            except OSError:
                time.sleep(.25)
        else:
            raise RuntimeError('Streamlit did not start')
        manager = sync_playwright().start()
        cls.addClassCleanup(manager.stop)
        executable = os.environ.get('TRIGUARD_CHROME') or shutil.which('google-chrome')
        cls.browser = manager.chromium.launch(headless=True, executable_path=executable)
        cls.addClassCleanup(cls.browser.close)

    def load(self, width, touch=False):
        page = self.browser.new_page(viewport={'width': width, 'height': 1060}, has_touch=touch,
                                     locale='ko-KR', service_workers='block')
        self.addCleanup(page.close)
        blocked, errors = [], []

        def local_only(route):
            if urlsplit(route.request.url).netloc != urlsplit(self.url).netloc:
                blocked.append(route.request.url)
                route.abort()
            else:
                route.continue_()

        page.route('**/*', local_only)
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(self.url, wait_until='domcontentloaded')
        expect(page.locator('.area')).to_have_count(17, timeout=90000)
        expect(page.locator('.globe')).to_be_visible(timeout=15000)
        expect(page.locator('.locator')).to_be_visible()
        page.locator('.region-view').click()
        expect(page.locator('.shape').first).to_be_visible()
        self.addCleanup(self.assertEqual, errors, [])
        self.addCleanup(self.assertEqual, blocked, [])
        return page

    def test_offline_map_and_keyboard(self):
        page = self.load(1440)
        expect(page.locator('.tg-brand img')).to_be_visible()
        self.assertTrue(page.locator('.tg-brand img').evaluate('img => img.naturalWidth > 0'))
        # Some headless Chromium builds do not actually request the favicon.
        icon_urls = page.locator('link[rel~="icon"]').evaluate_all('els => els.map(e => e.href)')
        self.assertTrue(any(url.startswith('data:image/svg+xml') for url in icon_urls), icon_urls)
        anchors = page.locator('.area').evaluate_all("""items => items.map((g,i) => {
            const path = g.querySelector('path');
            const pin = g.getRootNode().querySelectorAll('.marker circle:not(.halo)')[i];
            return path.isPointInFill(new DOMPoint(pin.cx.baseVal.value, pin.cy.baseVal.value));
        })""")
        self.assertEqual(anchors, [True]*17)
        expect(page.locator('.details strong')).to_have_text('45.29')
        page.locator('.marker[data-label="경기"] text').click()
        expect(page.locator('.details strong')).to_have_text(['38.41', '38.73'])
        page.locator('.area[data-code="32"]').press('Enter')
        expect(page.locator('.details strong')).to_have_text(['38.24', '38.87'])
        page.locator('#province').select_option('38')
        for label, score in [('인력','16.29'), ('감염병','86.73'), ('물자','20.43'), ('통합','45.29')]:
            page.locator('.layers').get_by_role('button', name=label).click()
            expect(page.locator('.details strong')).to_have_text(score)
            expect(page.locator('.details .badge')).to_have_text('통합 주의')
        page.locator('.leaders button').nth(1).click()
        expect(page.locator('.details strong')).to_have_text('43.34')
        page.locator('.marker[data-label="인천"] text').hover()
        expect(page.locator('.tip')).to_contain_text('42.99')
        page.get_by_role('tab', name='점검 명단').click()
        expect(page.get_by_text('이번에 확인할 권역')).to_be_visible()
        page.get_by_role('tab', name='지도').click()
        expect(page.locator('.area')).to_have_count(17)

    def test_globe_shading_controls_and_region_selection(self):
        page = self.load(1440)
        page.locator('.world-view').click()
        page.locator('.expand').click()
        canvas = page.locator('.globe')
        pin = page.locator('.locator')
        expect(pin).to_contain_text('45.29')
        expect(page.locator('.inset')).to_be_visible()
        # Compare pixels from the two display modes without depending on a screenshot file.
        sample = """c=>Array.from(c.getContext('2d').getImageData(
                      Math.floor(c.width*.68), Math.floor(c.height*.7),1,1).data)"""
        def next_frame():
            # The projection and marker update together on the next animation frame.
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(true))))")

        next_frame()
        before = canvas.evaluate(sample)
        self.assertGreater(before[2], before[0])
        page.locator('.textures button').last.click()
        expect(page.locator('.textures button').last).to_have_attribute('aria-pressed', 'true')
        next_frame()
        after = canvas.evaluate(sample)
        self.assertNotEqual(before, after)
        home = pin.bounding_box()['x']
        canvas.press('ArrowRight')
        next_frame()
        expect(pin).to_be_visible()
        self.assertLess(pin.bounding_box()['x'], home)
        page.locator('.camera button').last.click()
        next_frame()
        expect(pin).to_be_visible()
        self.assertAlmostEqual(pin.bounding_box()['x'], home, delta=1)
        page.locator('.camera button').first.click()
        next_frame()
        expect(pin).to_be_visible()
        self.assertLess(pin.bounding_box()['x'], home)
        page.locator('.leader[data-office="경기북부"]').click()
        expect(pin).to_contain_text('38.41 / 38.73')
        pin.click()
        expect(page.locator('.marker.active')).to_have_attribute('data-label', '경기')
        page.locator('.marker[data-label="서울"] text').click()
        page.locator('.world-view').click()
        expect(pin).to_contain_text('38.60')
        expect(page.locator('.textures button').last).to_have_attribute('aria-pressed', 'true')
        page.locator('.inset').click()
        expect(page.locator('.details strong')).to_have_text('38.60')
        expect(canvas).not_to_be_visible()

    def test_situation_board_uses_visible_offices_and_restores_focus(self):
        page = self.load(1440)
        expand = page.locator('.expand')
        expect(page.locator('.leader:visible')).to_have_count(3)
        expand.click()
        wall = page.get_by_role('dialog', name='통합 위험 상황판')
        expect(wall).to_be_visible()
        expect(wall.locator('.source')).to_have_text('공개 통계 · 비실시간')
        expect(wall.locator('.count b')).to_have_text(['14', '0', '13', '1'])
        expect(wall.locator('.leader:visible')).to_have_count(14)
        expect(wall.locator('.column')).to_have_count(14)
        expect(wall.locator('.median')).to_have_text('중앙값 38.92')
        expect(wall.locator('.delta b')).to_have_text('+6.37점')
        expect(wall.locator('.gauge')).to_be_visible()
        wall.locator('.column[data-office="충북"]').click()
        expect(wall.locator('.details strong')).to_have_text('34.13')
        expect(wall.locator('.delta b')).to_have_text('-4.79점')
        expect(wall.locator('.badge')).to_have_text('통합 정상')
        wall.locator('.leader[data-office="경인"]').click()
        expect(wall.locator('.leader[aria-pressed=true]')).to_have_count(2)
        expect(wall.locator('.column[aria-pressed=true]')).to_have_count(2)
        for width, height in [(1280, 720), (1536, 864), (1920, 1080)]:
            page.set_viewport_size({'width': width, 'height': height})
            self.assertTrue(wall.evaluate('e => e.scrollWidth <= e.clientWidth + 1'))
            expect(wall.locator('.leader').last).to_be_in_viewport()
        wall.locator('.layers').get_by_role('button', name='물자').click()
        expect(wall.locator('.median')).to_have_text('중앙값 20.43')
        expect(wall.locator('.leader').first).to_contain_text('경남')
        wall.locator('.layers').get_by_role('button', name='인력').click()
        page.keyboard.press('Escape')
        expect(wall).not_to_be_visible()
        expect(expand).to_be_focused()
        expect(page.locator('.details strong')).to_have_text(['12.44', '13.23'])
        expand.click()
        page.locator('.close').click()
        expect(expand).to_be_focused()
        expect(page.locator('.area')).to_have_count(17)

    def test_touch_narrow_layout_and_combined_office(self):
        page = self.load(390, touch=True)
        page.locator('.world-view').tap()
        page.locator('.textures button').last.tap()
        page.locator('.inset').tap()
        page.locator('.marker[data-label="부산"] text').tap()
        expect(page.locator('.details')).to_contain_text('부산울산')
        page.locator('.marker[data-label="울산"] text').tap()
        expect(page.locator('.details strong')).to_have_text('40.57')
        for width in [320, 360, 390, 768]:
            page.set_viewport_size({'width': width, 'height': 930})
            for selector in ['.atlas', '.map-top', '.legend', '[role=tablist]']:
                box = page.locator(selector).first
                expect(box).to_be_visible()
                self.assertTrue(box.evaluate('el => el.scrollWidth <= el.clientWidth + 1'), (width, selector))
            self.assertEqual(page.locator('.marker').count(), 17)
        page.set_viewport_size({'width':390, 'height':844})
        page.locator('.expand').tap()
        wall = page.locator('.wall')
        expect(wall).to_be_visible()
        page.locator('.leader[data-office="제주"]').tap()
        expect(page.locator('.details strong')).to_have_text('43.34')
        expect(page.locator('.details strong')).to_be_in_viewport()
        page.locator('.close').tap()
        expect(wall).not_to_be_visible()
        expect(page.locator('.details strong')).to_have_text('43.34')


if __name__ == '__main__':
    unittest.main(verbosity=2)
