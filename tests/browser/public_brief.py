"""Run against the built Vercel site with every request fulfilled from dist/."""
import json
import os
from pathlib import Path
import shutil
import unittest
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright


DIST = Path(__file__).resolve().parents[2] / 'dist'
URL = 'https://triguard.test/'


class PublicBrief(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (DIST / 'index.html').is_file():
            raise RuntimeError('Run python scripts/build_public_statistics.py first')
        manager = sync_playwright().start()
        cls.addClassCleanup(manager.stop)
        chrome = os.environ.get('TRIGUARD_CHROME') or shutil.which('google-chrome')
        cls.browser = manager.chromium.launch(executable_path=chrome)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.errors = []
        self.page = self.browser.new_page(locale='ko-KR', has_touch=True)
        self.addCleanup(self.page.close)
        self.page.on('pageerror', lambda e: self.errors.append(str(e)))
        self.page.route('**/*', self.serve)

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def serve(self, route):
        uri = urlsplit(route.request.url)
        target = (DIST / (uri.path.lstrip('/') or 'index.html')).resolve()
        if uri.hostname != 'triguard.test' or not target.is_relative_to(DIST) or not target.is_file():
            self.errors.append(route.request.url)
            route.abort()
        else:
            route.fulfill(path=target)

    def test_keyboard_and_pointer_agree_for_all_provinces(self):
        page = self.page
        page.goto(URL)
        expect(page.locator('#briefTitle')).to_have_text('경남 지방청 분석')
        expect(page.locator('.health b')).to_have_text('76.6%')
        expect(page.locator('#officeList button:visible')).to_have_count(4)
        expect(page.locator('#archiveTable tbody tr')).to_have_count(14)
        provinces = page.locator('.province')
        expect(provinces).to_have_count(17)
        for shape in provinces.all():
            name = shape.get_attribute('data-province')
            shape.press('Enter')
            expect(page.locator('#province')).to_have_value(name)
            dot = page.locator('.leader circle').last.bounding_box()
            page.mouse.click(dot['x'] + dot['width']/2, dot['y'] + dot['height']/2)
            self.assertEqual(page.locator('#province').input_value(), name)
        page.locator('[data-province="전라남도"]').press('Space')
        expect(page.locator('.province.selected')).to_have_count(2)
        page.locator('[data-office="광주전남"]').click()
        expect(page.locator('#province')).to_have_value('전라남도')

    def test_split_office_link_tabs_and_local_print(self):
        page = self.page
        page.goto(URL)
        page.locator('#toggleRanks').click()
        expect(page.locator('#officeList button:visible')).to_have_count(14)
        page.locator('[data-office="경기북부"]').click()
        page.locator('#year').select_option('2019')
        page.locator('#tab-analysis').click()
        link = page.locator('#shareURL').input_value()
        self.assertEqual(parse_qs(urlsplit(link).query)['office'], ['경기북부'])
        page.goto(link)
        page.reload()
        expect(page.locator('#panel-analysis')).to_be_visible()
        expect(page.locator('#year')).to_have_value('2019')
        expect(page.locator('#briefOffice')).to_have_value('경기북부')
        expect(page.locator('.donut strong')).to_have_text('38.73')
        page.locator('#briefReport').click()
        report = page.locator('#reportPreview')
        expect(report).to_contain_text('선택한 지방청은 경기북부')
        expect(report).to_contain_text('경인 지방청')
        page.emulate_media(media='print')
        expect(report).to_be_visible()
        expect(page.locator('header')).to_be_hidden()
        expect(page.locator('#brief')).to_be_hidden()
        expect(page.locator('#printHere')).to_be_hidden()
        page.emulate_media(media='screen')
        page.locator('#briefOffice').select_option('경인')
        expect(report).to_be_hidden()
        expect(page.locator('.donut strong')).to_have_text('38.41')
        page.goto(URL + '?region=강원도&office=경기북부#csv-recheck')
        expect(page.locator('#briefOffice')).to_have_value('강원')
        self.assertEqual(urlsplit(page.url).fragment, 'csv-recheck')
        page.locator('#pairExample').click()
        expect(page.locator('#pairResult')).to_be_visible()

    def test_mobile_menu_rank_and_narrow_widths(self):
        page = self.page
        page.goto(URL)
        page.set_viewport_size({'width':390,'height':844})
        page.locator('#menuToggle').tap()
        expect(page.locator('#navigation')).to_be_visible()
        page.keyboard.press('Escape')
        expect(page.locator('#menuToggle')).to_be_focused()
        expect(page.locator('#navigation')).to_be_hidden()
        page.locator('#toggleRanks').tap()
        page.locator('[data-office="강원영동"]').tap()
        expect(page.locator('#briefTitle')).to_have_text('강원영동 지방청 분석')
        expect(page.locator('#briefTitle')).to_be_in_viewport()
        expect(page.locator('#mapLabel')).to_contain_text('강원영동')
        for width in [320, 360, 390, 430, 700, 768, 850, 860, 1024, 1280, 1600]:
            page.set_viewport_size({'width':width,'height':900})
            self.assertEqual(page.evaluate('document.documentElement.scrollWidth'),width)
            box = page.locator('#mapLabel').bounding_box()
            self.assertLessEqual(box['x'] + box['width'], width + 1)

    def test_invalid_archive_retry_preserves_selected_province(self):
        page = self.page
        archive = json.loads((DIST/'data/research_scores.json').read_text(encoding='utf-8'))
        archive['regions'][0]['통합Risk'] = None
        page.route('**/data/research_scores.json',lambda r: r.fulfill(json=archive),times=1)
        page.goto(URL)
        expect(page.locator('#scoreRetry')).to_be_visible()
        expect(page.locator('.donut')).to_have_count(0)
        page.locator('#province').select_option('제주특별자치도')
        page.locator('#scoreRetry').click()
        expect(page.locator('#mapLabel')).to_contain_text('점검 2순위')
        expect(page.locator('.donut strong')).to_have_text('43.34')
        expect(page.locator('#scoreRetry')).to_be_hidden()


if __name__ == '__main__':
    unittest.main()
