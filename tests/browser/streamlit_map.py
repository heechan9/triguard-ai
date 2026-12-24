"""Exercise the real map in Chromium with all non-local requests blocked."""
import os
import re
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
from regional_checks import PROVINCES, check_download, ranks, reference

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

    def test_all_public_offices_map_layers_ranks_and_download(self):
        page = self.load(1440)
        _, rows = reference()
        order = ranks(rows)
        leaders = page.locator('.leaders .leader')
        expect(leaders).to_have_count(len(rows))
        for name, row in rows.items():
            leader = page.locator(f'.leader[data-office="{name}"]')
            expect(leader.locator('i')).to_have_text(f'{order[name]:02d}')
            expect(leader.locator('b')).to_have_text(format(row['통합Risk'], '.2f'))
            expect(leader.locator('.status')).to_have_text(row['위험등급'])
        for label, field in [('통합', '통합Risk'), ('인력', '인력Risk'),
                             ('감염병', '감염병DC'), ('물자', '물자Risk')]:
            page.locator('.layers').get_by_role('button', name=label).click()
            for code, (province, _, group) in PROVINCES.items():
                with self.subTest(province=province, field=field):
                    area = page.locator(f'.area[data-code="{code}"]')
                    values = [format(rows[name][field], '.2f') for name in group]
                    description = ', '.join(f'{name} {value}' for name, value in zip(group, values))
                    expect(area).to_have_attribute('aria-label', f'{province} {label} 점수 · {description}')
                    if label == '통합':
                        area.press('Enter')
                        expect(page.locator('.details strong')).to_have_text(values)
                        expect(page.locator('.details .badge')).to_have_text(
                            [rows[n]['위험등급'] for n in group])
        check_download(self, page, page.get_by_text('결과 CSV 다운로드', exact=True), archived=False)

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
            expect(page.locator('.details .badge')).to_have_text('주의' if label == '통합' else '통합 주의')
        page.locator('.leaders button').nth(1).click()
        expect(page.locator('.details strong')).to_have_text('43.34')
        page.locator('.marker[data-label="인천"] text').hover()
        expect(page.locator('.tip')).to_contain_text('42.99')
        page.get_by_role('tab', name='점검 명단').click()
        expect(page.get_by_text('이번에 확인할 권역')).to_be_visible()
        page.get_by_role('tab', name='지도').click()
        expect(page.locator('.area')).to_have_count(17)

    def test_source_and_history(self):
        page = self.load(1536)
        expect(page.locator('.local time')).to_have_text(re.compile(r'\d{2}:\d{2}:\d{2}'))
        expect(page.locator('.tg-asof')).to_contain_text('2026년 4월')
        expect(page.locator('.tg-asof')).to_contain_text('2019–2025년')
        expect(page.locator('.hist-head h2')).to_have_text('병역판정 인원 추이')
        expect(page.locator('.timeseries svg')).to_have_attribute(
            'aria-label', re.compile(r'경남 .*2019 21,504명.*2025 14,600명'))
        expect(page.locator('.timeseries circle')).to_have_count(7)
        page.locator('.marker[data-label="경기"] text').click()
        expect(page.locator('.hist-office')).to_be_visible()
        page.locator('.hist-office').select_option('경기북부')
        expect(page.locator('.timeseries svg')).to_have_attribute('aria-label', re.compile('^경기북부'))
        page.locator('#province').select_option('38')
        page.get_by_text('이전 통합 점수 연결',exact=True).click()
        uploader = page.locator('[data-testid=stFileUploader] input[type=file]').first
        csv = '회차,대상ID,점수,결측,확인결과,결과수신회차\n3,경남,43,,,\n1,경남,30,,,\n'
        uploader.set_input_files(dict(name='prior.csv', mimeType='text/csv', buffer=csv.encode()))
        expect(page.locator('.hist-head h2')).to_have_text('통합 점수 추이', timeout=30000)
        expect(page.locator('.timeseries svg')).to_have_attribute(
            'aria-label', re.compile(r'경남 .*1회 30.00점, 3회 43.00점, 이번 45.29점'))
        # The missing second round must break the line.
        expect(page.locator('.timeseries polyline')).to_have_count(1)
        self.assertEqual(len(page.locator('.timeseries polyline').get_attribute('points').split()), 2)
        expect(page.locator('.details strong')).to_have_text('45.29')
        page.locator('#province').select_option('39')
        expect(page.locator('.hist-head h2')).to_have_text('병역판정 인원 추이')
        page.get_by_text('시뮬레이션 모드', exact=True).click()
        expect(page.locator('.leader')).to_have_count(13, timeout=30000)
        page.locator('.expand').click()
        expect(page.locator('.source')).to_have_text('가상 자료')
        expect(page.locator('.periods')).to_be_empty()
        expect(page.locator('.history')).to_be_hidden()

    def test_situation_board_uses_visible_offices_and_restores_focus(self):
        page = self.load(1440)
        expand = page.locator('.expand')
        expect(page.locator('.leader:visible i')).to_have_text(['01','02','03','03'])
        expand.click()
        wall = page.get_by_role('dialog', name='권역별 위험 현황')
        expect(wall).to_be_visible()
        expect(wall.locator('.source')).to_have_text('공개 자료 12개 파일 · 수동 갱신')
        expect(wall.locator('.count b')).to_have_text(['14', '0', '13', '1'])
        expect(wall.locator('.leader:visible')).to_have_count(14)
        expect(wall.locator('.periods')).to_contain_text('2026년 4월')
        expect(wall.locator('.delta')).to_contain_text('중앙값 38.92점')
        expect(wall.locator('.delta b')).to_have_text('+6.37점')
        expect(wall.locator('.bands')).to_be_visible()
        wall.locator('.leader[data-office="충북"]').click()
        expect(wall.locator('.details strong')).to_have_text('34.13')
        expect(wall.locator('.delta b')).to_have_text('-4.79점')
        expect(wall.locator('.badge')).to_have_text('정상')
        wall.locator('.leader[data-office="경인"]').click()
        expect(wall.locator('.leader[aria-pressed=true]')).to_have_count(2)
        expect(wall.locator('.hist-office')).to_have_value('경인')
        wall.locator('.leader[data-office="경기북부"]').click()
        expect(wall.locator('.hist-office')).to_have_value('경기북부')
        for width, height in [(1280, 720), (1536, 864), (1920, 1080)]:
            page.set_viewport_size({'width': width, 'height': height})
            self.assertTrue(wall.evaluate('e => e.scrollWidth <= e.clientWidth + 1'))
            self.assertTrue(wall.evaluate('e => e.scrollHeight <= e.clientHeight + 1'), (width,height))
            expect(wall.locator('.leader').last).to_be_in_viewport()
        wall.locator('.leader').first.click()
        wall.locator('.layers').get_by_role('button', name='물자').click()
        expect(wall.locator('.delta')).to_contain_text('중앙값 20.43점')
        wall.locator('.leader[data-office="경인"]').click()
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
        for width in [320, 360, 390, 768]:
            page.set_viewport_size({'width': width, 'height': 844})
            self.assertTrue(wall.evaluate('e => e.scrollWidth <= e.clientWidth + 1'), width)
        page.set_viewport_size({'width':390, 'height':844})
        page.locator('.leader[data-office="제주"]').tap()
        expect(page.locator('.details strong')).to_have_text('43.34')
        expect(page.locator('.details strong')).to_be_in_viewport()
        page.locator('.close').tap()
        expect(wall).not_to_be_visible()
        expect(page.locator('.details strong')).to_have_text('43.34')


if __name__ == '__main__':
    unittest.main(verbosity=2)
