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
            const pin = g.getRootNode().querySelectorAll('.marker circle')[i];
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

    def test_touch_narrow_layout_and_combined_office(self):
        page = self.load(390, touch=True)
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


if __name__ == '__main__':
    unittest.main(verbosity=2)
