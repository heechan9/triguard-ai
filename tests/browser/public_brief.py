"""Run against the built Vercel site with every request fulfilled from dist/."""
import base64
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import shutil
import unittest
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright
from regional_checks import PROVINCES, check_download, ranks, reference


DIST = Path(__file__).resolve().parents[2] / 'dist'
URL = 'https://triguard.test/'


class PublicBrief(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (DIST / 'index.html').is_file():
            raise RuntimeError('Run python3 scripts/build_public_statistics.py first')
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

    def test_all_archived_scores_contributions_ranks_and_download(self):
        page = self.page
        page.goto(URL)
        _, rows = reference()
        order = ranks(rows)
        table = page.locator('#archiveTable tbody tr')
        expect(table).to_have_count(14)
        cells = table.evaluate_all("rs => rs.map(r => Array.from(r.cells, c => c.textContent))")
        self.assertCountEqual([c[1] for c in cells], rows.keys())
        self.assertEqual([int(c[0]) for c in cells], sorted(order.values()))
        for rank, name, health, staff, supply, total, grade in cells:
            row = rows[name]
            self.assertEqual([rank, total, grade],
                             [str(order[name]), f"{row['통합Risk']:.2f}", row['위험등급']], name)
            for displayed, field, weight in [(health, '감염병DC', '.4'), (staff, '인력Risk', '.4'),
                                             (supply, '물자Risk', '.2')]:
                self.assertEqual(displayed, format(row[field]*Decimal(weight), '.2f'), (name, field))
        check_download(self, page, page.locator('#archiveExport'), archived=True)

    def test_each_province_opens_its_offices_and_report(self):
        page = self.page
        page.goto(URL)
        _, rows = reference()
        order = ranks(rows)
        expect(page.locator('#officeList button')).to_have_count(14)
        for code, (province, _, group) in PROVINCES.items():
            with self.subTest(province=province):
                shape = page.locator(f'.province[data-code="{code}"]')
                expect(shape).to_have_attribute('data-province', province)
                shape.press('Enter')
                expect(page.locator('#province')).to_have_value(province)
                expect(page.locator('#briefOffice option')).to_have_text(list(group))
                for office in group:
                    if len(group) > 1:
                        page.locator('#briefOffice').select_option(office)
                    score = format(rows[office]['통합Risk'], '.2f')
                    expect(page.locator('#mapLabel strong')).to_have_text(office+' 지방청')
                    expect(page.locator('#mapLabel span')).to_have_text(f'점검 {order[office]}순위')
                    expect(page.locator('.donut strong')).to_have_text(score)
                    selected = page.locator('#officeList [aria-pressed="true"]')
                    expect(selected.locator('b')).to_have_text(office)
                    expect(selected.locator('.points')).to_have_text(score+'점')
                    expect(selected.locator('.position')).to_have_text(f'{order[office]:02d}순위')
                    page.locator('#briefReport').click()
                    report = page.locator('#reportBody')
                    expect(report).to_be_visible()
                    if len(group) > 1:
                        expect(report).to_contain_text('선택한 지방청은 '+office+'입니다.')
                    table = report.locator('table').filter(has=page.get_by_role(
                        'columnheader', name='통합 점수', exact=True))
                    expect(table.locator('thead th')).to_have_text(['지방청', '통합 점수', '기존 분류'])
                    cells = table.locator('tbody tr').evaluate_all(
                        "rs => rs.map(r => Array.from(r.cells, c => c.textContent))")
                    self.assertCountEqual([(name, Decimal(value), label) for name, value, label in cells],
                                          [(n, rows[n]['통합Risk'], rows[n]['위험등급']) for n in group])

    def test_office_headers_align_with_names_and_keep_numbers_right_aligned(self):
        page = self.page
        page.goto(URL)
        expect(page.locator('#archiveTable tbody tr')).to_have_count(14)
        for selector, column in [('#statisticsTable', 1), ('#archiveTable tbody', 2)]:
            body = page.locator(selector)
            table = body.locator('xpath=ancestor::table')
            expect(table.locator(f'thead th:nth-child({column})')).to_have_text('지방청')
            for row in (table.locator('thead tr'), body.locator('tr').first):
                expect(row.locator(f'th:nth-child({column})')).to_have_css('text-align', 'left')
                expect(row.locator(f':scope > :nth-child({column+1})')).to_have_css('text-align', 'right')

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
        expect(page.locator('.province[aria-pressed=true]')).to_have_attribute('data-province', '전라남도')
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

    def test_delayed_inputs_refresh_preview_before_print(self):
        page = self.page
        report = page.locator('#reportBody')
        for source, marker in [('research_scores','연구 결과 미로딩'),
                               ('agencies','기관 자료 0/11종 로드'),
                               ('validation_report','확인 필요: 배포 보고서')]:
            with self.subTest(source=source):
                pending = []
                file = source + '.json'
                page.route('**/data/' + file, lambda route: pending.append(route), times=1)
                page.goto(URL, wait_until='domcontentloaded')
                page.locator('#briefReport').click()
                expect(report).to_contain_text(marker)
                self.assertEqual(len(pending), 1)
                pending[0].fulfill(path=DIST / 'data' / file)
                expect(report).not_to_contain_text(marker)
                expect(page.locator('#reportUpdates')).to_contain_text('반영')
                page.wait_for_load_state('networkidle')
                page.evaluate("""() => {
                    window.print = () => { window.printed = document.querySelector('#reportBody').innerHTML };
                    new MutationObserver(() => {window.regenerated = true})
                        .observe(document.querySelector('#reportBody'), {childList:true});
                }""")
                shown = report.inner_html()
                for selector in ('#printHere','#reportPrint'):
                    page.locator(selector).click()
                    self.assertEqual(page.evaluate('window.printed'),shown)
                    self.assertFalse(page.evaluate('Boolean(window.regenerated)'))

    def test_history_restores_link_and_preserves_preview_on_hash_only(self):
        page = self.page
        page.goto(URL+'?region=서울특별시&year=2019&tab=map', wait_until='networkidle')
        page.locator('.intro-links a[href="#brief"]').click()
        page.locator('#province').select_option('경기도')
        page.locator('#briefOffice').select_option('경기북부')
        page.locator('#year').select_option('2024')
        page.locator('#tab-guide').click()
        page.locator('#briefReport').click()
        page.go_back()
        expect(page.locator('#reportPreview')).to_be_hidden()
        expect(page.locator('#province')).to_have_value('서울특별시')
        expect(page.locator('#year')).to_have_value('2019')
        expect(page.locator('#panel-map')).to_be_visible()
        page.go_forward()
        expect(page.locator('#province')).to_have_value('경기도')
        expect(page.locator('#briefOffice')).to_have_value('경기북부')
        expect(page.locator('#year')).to_have_value('2024')
        expect(page.locator('#panel-guide')).to_be_visible()
        self.assertEqual(urlsplit(page.url).query,urlsplit(page.locator('#shareURL').input_value()).query)
        page.locator('#briefReport').click()
        page.locator('a[href="#methods"]').click()
        page.go_back()
        expect(page.locator('#reportPreview')).to_be_visible()

    def test_stale_validation_report_is_withheld_until_retry(self):
        page = self.page
        doc = json.loads((DIST/'data/validation_report.json').read_bytes())
        doc['revision'] = '0'*40
        page.route('**/data/validation_report.json', lambda r: r.fulfill(json=doc), times=1)
        page.goto(URL)
        expect(page.locator('#validationSummary')).to_contain_text('확인할 수 없습니다')
        expect(page.locator('#validationTrace')).not_to_contain_text('배포 전 검사 통과')
        page.locator('#validationRetry').click()
        expect(page.locator('#validationSummary')).to_contain_text('원자료 대조 완료')

    def serve_fixture(self, filename, integrity_key, document):
        # Provide a matching version so this test still exercises the semantic
        # checks *after* fetch integrity succeeds. A reload restores real files.
        raw = json.dumps(document).encode()
        script = (DIST/'release-version.js').read_text(encoding='utf-8')
        version = json.loads(script.split('Object.freeze(', 1)[1].split(');')[0])
        version[integrity_key] = 'sha256-' + base64.b64encode(hashlib.sha256(raw).digest()).decode()
        self.page.route('**/release-version.js', lambda r: r.fulfill(
            content_type='application/javascript', body='const ReleaseVersion = '+json.dumps(version)+';'),
            times=1)
        self.page.route('**/data/'+filename, lambda r: r.fulfill(
            content_type='application/json', body=raw), times=1)

    def test_unknown_or_swapped_map_code_fails_before_selection(self):
        page = self.page
        for bad_code in ['99', '21']:
            geo = json.loads((DIST/'data/korea_provinces.json').read_bytes())
            seoul = next(f for f in geo['features'] if f['properties']['name']=='서울특별시')
            seoul['properties']['code'] = bad_code
            self.serve_fixture('korea_provinces.json', 'boundaryIntegrity', geo)
            page.goto(URL+'?region=서울특별시')
            expect(page.locator('#retry')).to_be_visible()
            expect(page.locator('#province')).to_be_disabled()
            expect(page.locator('#briefReport')).to_be_disabled()
            expect(page.locator('.province')).to_have_count(0)
            page.reload()
            expect(page.locator('#mapLabel')).to_contain_text('서울 지방청')

    def test_exchanged_geometries_fail_before_selection_and_retry_recovers(self):
        page = self.page
        geo = json.loads((DIST/'data/korea_provinces.json').read_bytes())
        a, b = [f for f in geo['features'] if f['properties']['code'] in ('33', '35')]
        a['geometry'], b['geometry'] = b['geometry'], a['geometry']
        page.route('**/data/korea_provinces.json', lambda r: r.fulfill(json=geo), times=1)
        page.goto(URL+'?region=충청북도')
        expect(page.locator('#retry')).to_be_visible()
        expect(page.locator('#province')).to_be_disabled()
        expect(page.locator('#briefReport')).to_be_disabled()
        expect(page.locator('.province')).to_have_count(0)
        page.locator('#retry').click()
        expect(page.locator('#mapLabel')).to_contain_text('충북 지방청')
        expect(page.locator('.province')).to_have_count(17)

    def test_equal_contributions_and_tie_at_fourth_position(self):
        archive = json.loads((DIST/'data/research_scores.json').read_text(encoding='utf-8'))
        rows = sorted(archive['regions'],key=lambda row: -row['통합Risk'])
        for index, row in enumerate(rows):
            value = [50,48,47,46,46,42.994,42.991][index] if index < 7 else 40
            row.update({'인력Risk':value,'감염병DC':value,'물자Risk':value,'통합Risk':value,'위험등급':'주의'})
        page = self.page
        self.serve_fixture('research_scores.json', 'researchIntegrity', archive)
        page.goto(URL)
        expect(page.locator('#officeList button:visible')).to_have_count(5)
        expect(page.locator('.finding')).to_contain_text('감염병·인력 지표가 통합 점수의 각각 40.0%')
        expect(page.locator('.ranking .fine')).to_contain_text('반올림 전')
        self.assertEqual(page.locator('#archiveTable tbody tr td:first-child').all_inner_texts()[:7],
                         ['1','2','3','4','4','6','7'])

    def test_invalid_archive_with_matching_integrity_still_hides_scores(self):
        page = self.page
        archive = json.loads((DIST/'data/research_scores.json').read_text(encoding='utf-8'))
        archive['regions'][0]['통합Risk'] = None
        self.serve_fixture('research_scores.json', 'researchIntegrity', archive)
        page.goto(URL)
        expect(page.locator('#scoreRetry')).to_be_visible()
        expect(page.locator('.donut')).to_have_count(0)
        page.locator('#province').select_option('제주특별자치도')
        page.reload()
        expect(page.locator('#mapLabel')).to_contain_text('점검 2순위')
        expect(page.locator('.donut strong')).to_have_text('43.34')
        expect(page.locator('#scoreRetry')).to_be_hidden()

    def test_swapped_response_hides_scores_from_table_csv_and_report_until_retry(self):
        page = self.page
        archive = json.loads((DIST/'data/research_scores.json').read_bytes())
        for row in archive['regions']:
            row['지방청'] = {'충북': '전북', '전북': '충북'}.get(row['지방청'], row['지방청'])
        page.route('**/data/research_scores.json', lambda r: r.fulfill(json=archive), times=1)
        page.goto(URL+'?region=전라북도')
        expect(page.locator('#scoreRetry')).to_be_visible()
        expect(page.locator('#archiveTable tbody tr')).to_have_count(0)
        expect(page.locator('#officeList button')).to_have_count(0)
        page.locator('#archiveExport').click()
        expect(page.locator('#archiveStatus')).to_contain_text('먼저 불러와')
        expect(page.locator('#archiveDownload')).to_be_hidden()
        page.locator('#briefReport').click()
        expect(page.locator('#reportBody')).to_contain_text('연구 결과 미로딩')
        page.locator('#scoreRetry').click()
        expect(page.locator('#briefTitle')).to_have_text('전북 지방청 분석')
        expect(page.locator('.donut strong')).to_have_text('42.83')
        expect(page.locator('#reportBody')).not_to_contain_text('연구 결과 미로딩')
        expect(page.locator('#reportBody')).to_contain_text('42.83')


if __name__ == '__main__':
    unittest.main()
