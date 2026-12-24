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
        expect(page.locator('.hist-reading span')).to_have_text('3회 대비 +2.29점')
        period = page.get_by_role('combobox', name='경남 통합 점수 추이 시점')
        period.press('ArrowUp')
        expect(page.locator('.hist-reading strong')).to_have_text('43.00점')
        expect(page.locator('.hist-reading .missing')).to_have_text('2회 자료 없음')
        period.press('End')
        expect(page.locator('.hist-reading span')).to_have_text('3회 대비 +2.29점')
        expect(page.locator('.details strong')).to_have_text('45.29')
        page.locator('#province').select_option('39')
        expect(page.locator('.hist-head h2')).to_have_text('병역판정 인원 추이')
        page.get_by_text('시뮬레이션 모드', exact=True).click()
        expect(page.locator('.leader')).to_have_count(13, timeout=30000)
        page.locator('.expand').click()
        expect(page.locator('.source')).to_have_text('가상 자료')
        expect(page.locator('.periods')).to_be_empty()
        expect(page.locator('.history')).to_be_hidden()

    def test_touch_history_column_and_period_selection(self):
        page = self.load(390, touch=True)
        period = page.locator('.hist-period option:checked')
        amount = page.locator('.hist-reading strong')
        change = page.locator('.hist-reading span')
        expect(period).to_have_text('2025년')
        expect(amount).to_have_text('14,600명')
        expect(change).to_have_text('전년 대비 +338명')
        # Tap far above a point, not on its small marker.
        plot = page.locator('.timeseries svg')
        previous = page.locator('.timeseries circle').nth(5)
        x = previous.evaluate('e => e.getBoundingClientRect().x + e.getBoundingClientRect().width/2')
        plot.tap(position={'x': x - plot.bounding_box()['x'], 'y': 10})
        expect(period).to_have_text('2024년')
        expect(amount).to_have_text('14,262명')
        expect(change).to_have_text('전년 대비 -1,479명')
        expect(page.locator('.timeseries text.now')).to_have_text('2024')
        page.locator('.expand').tap()
        page.locator('.layers').get_by_role('button', name='인력').tap()
        expect(period).to_have_text('2024년')
        plot.get_by_text('2019', exact=True).tap()
        expect(amount).to_have_text('21,504명')
        expect(change).to_have_text('표시 구간 시작')
        page.locator('.close').tap()
        expect(period).to_have_text('2019년')
        page.locator('#province').select_option('31')
        page.locator('.hist-office').select_option('경기북부')
        expect(period).to_have_text('2025년')
        expect(amount).to_have_text('16,510명')
        expect(change).to_have_text('전년 대비 +237명')

    def test_office_missing_final_csv_round_and_long_labels(self):
        page = self.load(320, touch=True)
        page.get_by_text('이전 통합 점수 연결', exact=True).click()
        csv = ('회차,대상ID,점수,결측,확인결과,결과수신회차\n'
               '999999,제주,44.005,,,\n999996,경남,37.102,,,\n999995,경남,37.104,,,\n'
               '999992,경남,0,,,\n999993,경남,100,,,\n')
        uploader = page.locator('[data-testid=stFileUploader] input[type=file]').first
        uploader.set_input_files(dict(name='history.csv', mimeType='text/csv', buffer=csv.encode()))
        expect(page.locator('.hist-head h2')).to_have_text('통합 점수 추이', timeout=30000)
        plot = page.locator('.timeseries svg')
        expect(plot.locator('circle')).to_have_count(5)
        expect(plot.locator('polyline')).to_have_count(2)
        expect(plot.locator('.break-mark')).to_have_count(2)
        expect(plot).to_have_attribute('aria-label', re.compile('999994회 자료 없음.*999997–999999회 자료 없음'))
        expect(page.locator('.hist-reading strong')).to_have_text('45.29점')
        expect(page.locator('.hist-reading .missing')).to_have_text('999997–999999회 자료 없음')
        plot.locator('.break-mark').first.tap()
        expect(page.locator('.hist-reading .missing')).to_have_text('999994회 자료 없음')
        period = page.locator('.hist-period')
        period.select_option(label='999996회')
        expect(plot.locator('text.now')).to_be_visible()
        expect(page.locator('.hist-reading span')).to_have_text('999995회 대비 0.00점')
        period.select_option(label='999993회')
        expect(page.locator('.hist-reading span')).to_have_text('999992회 대비 +100.00점')
        for width in (320, 360, 390, 768):
            page.set_viewport_size({'width': width, 'height': 844})
            for selector in ('.hist-reading', '.history', '.atlas'):
                self.assertTrue(page.locator(selector).evaluate('e => e.scrollWidth <= e.clientWidth + 1'),
                                (width, selector))
        period.select_option(label='999992회')
        expect(page.locator('.hist-reading strong')).to_have_text('0.00점')
        page.locator('#province').select_option('39')
        expect(page.locator('.hist-reading span')).to_have_text('999999회 대비 -0.67점')
        expect(plot.locator('polyline')).to_have_count(1)
        period.select_option(label='999999회')
        expect(page.locator('.hist-reading .missing')).to_have_text('999992–999998회 자료 없음')
        expect(page.locator('.hist-reading strong')).to_have_text('44.01점')

    def test_no_yearly_delta_across_missing_exam_rows(self):
        page = self.load(1440)
        page.get_by_text('자동 로드 사용', exact=True).click()
        expect(page.locator('.area')).to_have_count(0)
        # Leave a two-year gap in a copy of the exam input.
        rows = next((ROOT / 'data').glob('*병역판정검사*.csv')).read_bytes().splitlines()
        exam = b'\n'.join(row for row in rows if not row.startswith((b'2023,', b'2024,')))
        uploader = page.locator('[data-testid=stSidebar] input[type=file]').first
        uploader.set_input_files(dict(name='exam.csv', mimeType='text/csv', buffer=exam))
        expect(page.locator('.area')).to_have_count(17, timeout=30000)
        page.locator('#province').select_option('38')
        expect(page.locator('.hist-reading strong')).to_have_text('14,600명')
        expect(page.locator('.hist-reading .missing')).to_have_text('2023–2024년 자료 없음')
        expect(page.locator('.timeseries circle')).to_have_count(5)
        expect(page.locator('.timeseries polyline')).to_have_count(1)
        page.locator('.hist-period').select_option(label='2022년')
        expect(page.locator('.hist-reading span')).to_have_text('전년 대비 -372명')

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
