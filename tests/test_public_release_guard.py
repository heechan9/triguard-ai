import base64
import copy
from decimal import ROUND_UP, localcontext
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from scripts.export_research_scores import generate
from scripts.public_release_guard import check_source, pin_links, revision, verify_release, REPO_URL
from scripts.verify_regional_evidence import ROOT, grade, ranks, reference, verify_bundle, verify_regional_files


def bind_fixture(root, rev):
    data = root / 'data'
    score = hashlib.sha256((data / 'research_scores.json').read_bytes())
    boundary = hashlib.sha256((data / 'korea_provinces.json').read_bytes())
    version = {
        'revision': rev,
        'researchIntegrity': 'sha256-' + base64.b64encode(score.digest()).decode(),
        'boundaryIntegrity': 'sha256-' + base64.b64encode(boundary.digest()).decode(),
    }
    (root / 'release-version.js').write_text('const ReleaseVersion = Object.freeze('+json.dumps(version)+');')
    report = json.loads((data / 'validation_report.json').read_bytes())
    report['revision'] = rev
    report['research_snapshot']['export_sha256'] = score.hexdigest()
    (data / 'validation_report.json').write_text(json.dumps(report))


def write_regional_fixture(root, rev):
    data = root / 'data'
    data.mkdir(exist_ok=True)
    scores = generate()
    (data / 'research_scores.json').write_text(json.dumps(scores), encoding='utf-8')
    (data / 'validation_report.json').write_text(json.dumps({
        'status': 'passed', 'research_snapshot': {
            'source_sha256': scores['source_sha256'], 'rows': len(scores['regions'])}
    }), encoding='utf-8')
    geo = 'korea_provinces.json'
    (data / geo).write_bytes((ROOT / 'public-statistics/data' / geo).read_bytes())
    bind_fixture(root, rev)
    return scores


class RegionalRelease(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.rev = revision(ROOT)
        self.scores = write_regional_fixture(self.root, self.rev)
        self.data = self.root / 'data'
        (self.data / 'agencies.json').write_text('{}', encoding='utf-8')
        self.path = self.data / 'research_scores.json'

    def write(self, document):
        self.path.write_text(json.dumps(document), encoding='utf-8')

    def test_keyed_matching_allows_reordering_and_preserves_ties(self):
        self.scores['regions'].reverse()
        self.write(self.scores)
        bind_fixture(self.root, self.rev)
        with localcontext() as ctx:
            ctx.rounding = ROUND_UP
            ctx.prec = 4
            verify_regional_files(self.root, self.rev)
        _, rows = reference()
        order = ranks(rows)
        self.assertEqual([order[k] for k in ('광주전남', '인천', '전북')], [3, 3, 5])
        self.assertEqual([grade(v) for v in (34.99, 35, 59.99, 60)], ['정상', '주의', '주의', '위험'])

    def test_readme_summary_matches_archived_counts(self):
        timestamp, rows = reference()
        readme = (ROOT / 'README.md').read_text(encoding='utf-8')
        heading = f'## 📈 보관 연구 결과 ({timestamp[:10]})'
        self.assertIn(heading, readme)
        section = readme.split(heading, 1)[1].split('\n## ', 1)[0]
        labels = ('🔴 위험 (60점 이상)', '🟡 주의 (35점 이상 60점 미만)', '🟢 정상 (35점 미만)')
        for label, name in zip(labels, ('위험', '주의', '정상')):
            n = sum(r['위험등급'] == name for r in rows.values())
            self.assertIn(f'| {label} | {n}개 |', section)
        self.assertIn(f'| 전체 | {len(rows)}개 |', section)

    def test_reject_every_pair_of_swapped_offices_before_rehashing(self):
        from itertools import combinations
        rows = self.scores['regions']
        self.assertEqual(len(rows), 14)
        for left, right in combinations(rows, 2):
            a, b = left['지방청'], right['지방청']
            with self.subTest(left=a, right=b):
                left['지방청'], right['지방청'] = b, a
                self.write(self.scores)
                bind_fixture(self.root, self.rev)
                left['지방청'], right['지방청'] = a, b
                with self.assertRaisesRegex(ValueError, 'Archive mismatch'):
                    verify_release(self.root, {}, self.rev)

    def test_empty_duplicate_unknown_or_missing_rows(self):
        rows = self.scores['regions']
        for changed in ([], rows[1:], rows[:-1]+[rows[0]], [dict(rows[0], 지방청='미확인')]+rows[1:]):
            with self.subTest(count=len(changed)):
                self.write(dict(self.scores, regions=changed))
                with self.assertRaisesRegex(ValueError, 'office'):
                    verify_regional_files(self.root, self.rev)

    def test_weighted_total_grade_and_components_are_independently_checked(self):
        row = self.scores['regions'][0]
        # Offsetting two components preserves both total and grade.
        for change, message in [
            ({'통합Risk': row['통합Risk'] + .01}, 'weighted total'),
            ({'위험등급': '위험'}, 'grade'),
            ({'인력Risk': row['인력Risk'] + 1, '감염병DC': row['감염병DC'] - 1}, 'Archive mismatch'),
            ({'물자Risk': False}, 'invalid'), ({'인력Risk': None}, 'invalid'),
            ({'감염병DC': '86.73'}, 'invalid'), ({'통합Risk': float('nan')}, 'Invalid JSON'),
        ]:
            with self.subTest(change=change):
                altered = copy.deepcopy(self.scores)
                altered['regions'][0].update(change)
                self.write(altered)
                with self.assertRaisesRegex(ValueError, message):
                    verify_regional_files(self.root, self.rev)

    def test_reject_stale_provenance_duplicate_json_keys_or_bad_weights(self):
        for key, value in [('source_sha256', 'a'*64), ('source', 'old.json'),
                           ('generated_at', '2020-01-01'), ('weights', {'인력': 1})]:
            with self.subTest(key=key):
                self.write(dict(self.scores, **{key: value}))
                with self.assertRaisesRegex(ValueError, 'Incorrect'):
                    verify_regional_files(self.root, self.rev)
        self.path.write_text('{"regions":[],' + json.dumps(self.scores)[1:], encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Duplicate JSON key'):
            verify_regional_files(self.root, self.rev)

    def test_reject_stale_report_and_reassigned_boundary_codes(self):
        path = self.data / 'validation_report.json'
        doc = json.loads(path.read_bytes())
        doc['research_snapshot']['source_sha256'] = 'b'*64
        path.write_text(json.dumps(doc))
        with self.assertRaisesRegex(ValueError, 'validation report'):
            verify_regional_files(self.root, self.rev)
        write_regional_fixture(self.root, self.rev)
        path = self.data / 'korea_provinces.json'
        geo = json.loads(path.read_bytes())
        a, b = [f['properties'] for f in geo['features'] if f['properties']['code'] in ('33', '35')]
        a['code'], b['code'] = b['code'], a['code']
        path.write_text(json.dumps(geo))
        with self.assertRaisesRegex(ValueError, 'Province codes'):
            verify_regional_files(self.root, self.rev)

    def test_reject_geometry_exchange_with_names_and_browser_digest_intact(self):
        path = self.data / 'korea_provinces.json'
        geo = json.loads(path.read_bytes())
        a, b = [f for f in geo['features'] if f['properties']['code'] in ('33', '35')]
        a['geometry'], b['geometry'] = b['geometry'], a['geometry']
        path.write_text(json.dumps(geo))
        bind_fixture(self.root, self.rev)
        with self.assertRaisesRegex(ValueError, 'Boundary geometry'):
            verify_release(self.root, {}, self.rev)

    def test_reject_previous_report_or_stale_browser_metadata(self):
        path = self.data / 'validation_report.json'
        for key in ('revision', 'export_sha256'):
            with self.subTest(key=key):
                bind_fixture(self.root, self.rev)
                doc = json.loads(path.read_bytes())
                target = doc if key == 'revision' else doc['research_snapshot']
                target[key] = '0' * len(target[key])
                path.write_text(json.dumps(doc))
                with self.assertRaisesRegex(ValueError, 'validation report'):
                    verify_release(self.root, {}, self.rev)
        bind_fixture(self.root, self.rev)
        path = self.root / 'release-version.js'
        source = path.read_text()
        for key in ('researchIntegrity', 'boundaryIntegrity', 'revision'):
            with self.subTest(key=key):
                index = source.index(f'"{key}": "') + len(f'"{key}": "')
                if key.endswith('Integrity'):
                    index += len('sha256-')
                replacement = '0' if source[index] != '0' else '1'
                path.write_text(source[:index]+replacement+source[index+1:])
                with self.assertRaisesRegex(ValueError, 'Incorrect browser'):
                    verify_release(self.root, {}, self.rev)

    def test_manifest_must_match_head_inventory_and_file_bytes(self):
        path = self.data / 'release_manifest.json'
        manifest = verify_release(self.root, {}, revision(ROOT))
        path.write_text(json.dumps(manifest))
        self.assertEqual(verify_bundle(self.root)['offices'], 14)
        path.write_text(json.dumps(dict(manifest, revision='0'*40)))
        with self.assertRaisesRegex(ValueError, 'revision'):
            verify_bundle(self.root)
        path.write_text(json.dumps(manifest))
        extra = self.root / 'new.js'
        extra.write_text('1')
        with self.assertRaisesRegex(ValueError, 'inventory'):
            verify_bundle(self.root)
        extra.unlink()
        (self.data / 'agencies.json').write_text('{ }')
        with self.assertRaisesRegex(ValueError, 'agencies.json'):
            verify_bundle(self.root)


class SourceContracts(unittest.TestCase):
    def test_count_sources_reject_duplicate_keys_negative_counts_and_bad_width(self):
        name='병무청_현역병 지방청별 입영현황_20241231.csv'
        valid=[['지방청','인원'],['서울','0'],['경북','1,200']]
        self.assertEqual(check_source(name,valid)['structure'],'passed')
        for bad in [[['지방청','인원'],['서울','-1']], valid+[valid[1]], [['지방청','지방청'],['a','1']], valid+[['부산']]]:
            with self.assertRaises(ValueError):check_source(name,bad)

    def test_unknown_metadata_never_becomes_confirmed(self):
        name='질병관리청_통계_지역별.csv'
        rows=[['서울','서울']+['']*67]
        self.assertEqual(check_source(name,rows)['metadata'],'pending')
        with self.assertRaises(ValueError):check_source(name,[rows[0]+['extra']])

    def test_ari_rejects_duplicate_week_and_nonfinite_count(self):
        name='질병관리청_급성호흡기.csv'
        row=['2025','1']+['0']*8+['']
        self.assertEqual(check_source(name,[row])['metadata'],'confirmed')
        pending=['2026','21']+['집계 중']*8+['']
        self.assertEqual(check_source(name,[pending])['pending_cells'],8)
        for rows in [[row,row],[row[:2]+['NaN']+row[3:]],[['2025','54']+row[2:]]]:
            with self.assertRaises(ValueError):check_source(name,rows)

    def test_missing_procurement_column_rejected(self):
        with self.assertRaises(ValueError):
            check_source('방위사업청_국내조달 계약.csv',[['계약체결방법명'],['경쟁']])

class ReleaseEvidence(unittest.TestCase):
    def test_static_release_rejects_python_and_package_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'data').mkdir()
            (root / 'data/agencies.json').write_text('{}')
            for name in ['app.py', 'data/module.PYC', 'example.whl', 'requirements.txt']:
                with self.subTest(path=name):
                    extra = root / name
                    extra.write_text('placeholder')
                    with self.assertRaisesRegex(ValueError, 'static'):
                        verify_release(root, {}, 'a' * 40)
                    extra.unlink()

    def test_static_release_rejects_links_before_copy(self):
        from scripts.public_release_guard import check_static_files

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'sample.csv').write_text('a,b')
            try:
                (root / 'alias.csv').symlink_to('sample.csv')
            except (NotImplementedError, OSError):
                self.skipTest('Symlinks unavailable on this host')
            with self.assertRaisesRegex(ValueError, 'static'):
                check_static_files(root)

    def test_pinned_links_and_tampered_export_even_after_hash_rewrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'data').mkdir();rev='a'*40
            write_regional_fixture(root, rev)
            expected={'datasets':[{'source':'sample.csv','rows':[['서울','1']]}]}
            path=root/'data/agencies.json';path.write_text(json.dumps(expected))
            (root/'app.js').write_text(REPO_URL+'main/data/sample.csv')
            with self.assertRaisesRegex(ValueError,'Mutable'):verify_release(root,expected,rev)
            pin_links(root,rev)
            report=verify_release(root,expected,rev)
            self.assertEqual(report['revision'],rev)
            self.assertIn('data/agencies.json',report['files'])
            changed=copy.deepcopy(expected);changed['datasets'][0]['rows'][0][1]='999'
            path.write_text(json.dumps(changed))
            (root/'data/release_manifest.json').write_text('{}')
            with self.assertRaisesRegex(ValueError,'differs'):verify_release(root,expected,rev)

if __name__=='__main__':unittest.main()
