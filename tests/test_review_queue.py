"""Offline checks for fixed-capacity selection and delayed, paired evaluation."""
import csv
from dataclasses import replace
from io import BytesIO, StringIO
from itertools import product
import json
from pathlib import Path
import unittest

from modules.review_queue import (
    FIELDS, MAX_BYTES, MAX_ROWS, Options, compare, csv_bytes, decision_sheet, evidence_bytes,
    export_decisions, matches_evidence, parse_upload, regional_template,
)

SAMPLE = Path(__file__).resolve().parents[1] / 'examples' / 'review_queue.csv'
DEFAULT = Options(10, 2, 12, 4)


def study(*rows):
    return parse_upload(BytesIO(csv_bytes([FIELDS, *rows])))


class ReviewInputs(unittest.TestCase):
    def test_bom_cp949_and_tie_order(self):
        data = csv_bytes([FIELDS, (2, '울산', 100, 1, 0, 4), (1, '제주', 4, 0, '', ''),
                          (1, '광주', '4.000000', 1, 1, 1)])
        for encoding in ['utf-8-sig', 'utf-8', 'cp949']:
            stream = BytesIO(data.decode('utf-8-sig').encode(encoding))
            stream.seek(3)
            parsed = parse_upload(stream)
            self.assertEqual(stream.tell(), 0)
            self.assertEqual(list(parsed.groups), [1, 2])
            self.assertEqual([c.key for c in parsed.groups[1]], ['광주', '제주'])
            self.assertEqual(parsed.feedback, {(1, '광주'): (1, True), (2, '울산'): (4, False)})

    def test_full_original_export_and_roundtrip_have_no_labels(self):
        header = ['지방청', '통합Risk', '위험등급', '인력Risk', '감염병DC', '물자Risk',
                  '입영인원_감소율', '병역판정검사_감소율', '병역면제율', '재신체검사율', '입영_차질률', '인구_보정점수']
        data = csv_bytes([header, ['경남', 45.29, '주의', 16.29, 86.73, 20.43, *range(6)]])
        raw = parse_upload(BytesIO(data))
        self.assertTrue(raw.regional)
        saved = parse_upload(BytesIO(regional_template([('경남', 45.29)])))
        self.assertEqual(raw.groups, saved.groups)
        self.assertFalse(raw.feedback or raw.masks_known)
        result = compare(raw, Options(1, 1, 10, 1))
        self.assertNotIn('reserve', result['summary'])
        self.assertEqual(result['pending'], {1: 1})
        for info in result['summary'].values():
            for key in ['hits', 'missed', 'net', 'over', 'repeated']:
                self.assertIsNone(info[key])
        with self.assertRaises(ValueError):
            regional_template([('=1+1', 10)])

    def test_invalid_fields(self):
        invalid = [
            ('0', '-2', '1000000', '01', '1.0'),
            ('=1+1', '+a', '-abc', '@A', ' A', 'A\n', 'a/b', '\tB', 'a'*65, ''),
            ('nan', 'inf', '-1', '100.000001', '1e0', '0.0000001', '', '=1'),
            ('2', 'yes', ' 1'), ('', 'yes', '2'), ('', '1', '0', '1000000'),
        ]
        for col, bad in enumerate(invalid):
            for value in bad:
                row = [2, 'A', 99, 0, 1, 2]
                row[col] = value
                with self.subTest(row=row), self.assertRaises(ValueError):
                    study(row)

    def test_schema_duplicates_mixed_masks_and_bounds(self):
        row = (1, 'A', 0, 0, '', '')
        for raw in [
            b'x\x00y', b'PK\x03\x04', b'\xff\xff', b' '*20, b'x'*1025, b'x'*(MAX_BYTES+1),
            csv_bytes([FIELDS]), csv_bytes([(*FIELDS, FIELDS[0]), (*row, 1)]),
            csv_bytes([FIELDS, row, row]), csv_bytes([FIELDS, row[:-1]]),
            csv_bytes([FIELDS, row, (2, 'A', 0, '', '', '')]),
            csv_bytes([FIELDS]) + b'1,A,7,0,,"', csv_bytes([FIELDS, (1, 'A\nB', 1, 1, '', '')]),
            csv_bytes([FIELDS, *((n, 'A', 0, 0, '', '') for n in range(1, 502))]),
            csv_bytes([FIELDS, *((1, n, 0, 0, '', '') for n in range(MAX_ROWS+1))]),
        ]:
            buf = BytesIO(raw)
            with self.subTest(size=len(raw)), self.assertRaises(ValueError):
                parse_upload(buf)
            self.assertEqual(buf.tell(), 0)


class ReviewPolicy(unittest.TestCase):
    def setUp(self):
        self.data = parse_upload(BytesIO(SAMPLE.read_bytes()))

    def test_example_and_changed_horizon(self):
        result = compare(self.data, DEFAULT)
        self.assertEqual(result['support'], 18)
        a, b = (result['summary'][k] for k in ('rank', 'reserve'))
        self.assertEqual((a['hits'], b['hits'], b['gained'], b['lost'], b['net']), (9, 12, 6, 3, 3))
        self.assertEqual(a['repeated']['positives'], 6)
        self.assertEqual(a['repeated']['missed'], ['R11', 'R12', 'R15'])
        self.assertEqual(b['repeated']['missed'], ['R09', 'R15'])
        self.assertEqual((a['unique'], result['summary']['rotate']['unique']), (10, 14))
        early = compare(self.data, replace(DEFAULT, cutoff=3))
        self.assertEqual(result['picks'], early['picks'])
        self.assertEqual(early['assessed'], [1, 2])
        self.assertEqual(early['support'], 12)
        self.assertEqual(early['pending'][3], 2)
        self.assertIsNone(early['summary']['rank']['repeated'])
        self.assertIsNone(early['detail']['reserve', 3]['hits'])

    def test_no_results_or_reversed_results_cannot_affect_selection(self):
        old = compare(self.data, DEFAULT)
        flipped = {key: (n, not val) for key, (n, val) in self.data.feedback.items()}
        for feedback in [flipped, {}]:
            current = compare(replace(self.data, feedback=feedback), DEFAULT)
            self.assertEqual(current['picks'], old['picks'])
        self.assertIsNone(current['support'])
        self.assertIsNone(current['summary']['reserve']['net'])

    def test_exhaustive_fixed_capacity_and_quota_backfill(self):
        for masks in product([0, 1], repeat=4):
            population = [(1, str(i), 10-i, m, i % 2, 1) for i, m in enumerate(masks)]
            data = study(*population)
            shuffled = study(*reversed(population))
            for k in range(1, 5):
                for seats in range(1, k+1):
                    opt = Options(k, seats, 5, 1)
                    result = compare(data, opt)
                    self.assertEqual(result['picks'], compare(shuffled, opt)['picks'])
                    for method, ledger in result['picks'].items():
                        selected = ledger[1]
                        self.assertEqual(len(selected), k)
                        self.assertEqual(len(set(selected)), k)
                        missing = sum(masks[int(i)] for i in selected)
                        self.assertEqual(result['detail'][method, 1]['minutes'], k + missing)
                        if method == 'reserve':
                            required = min(seats, sum(masks))
                            self.assertEqual(missing, max(required, k - masks.count(0)))
                        if method in ('sample', 'rotate'):
                            self.assertEqual(selected[:k-seats], [str(i) for i in range(k-seats)])
                        info = result['summary'][method]
                        self.assertEqual(info['hits'] + info['missed'], 2)
                        self.assertEqual(info['hits']-result['summary']['rank']['hits'],
                                         info['gained']-info['lost'])

    def test_each_comparison_needs_two_feasible_plans_in_that_round(self):
        data = study((1, 'A', 9, 1, 0, 1), (1, 'B', 8, 1, 1, 1), (1, 'C', 7, 0, 0, 1),
                     (2, 'A', 9, 0, 0, 2), (2, 'B', 8, 0, 0, 2), (2, 'C', 7, 1, 1, 2))
        result = compare(data, Options(2, 1, 3, 2))
        self.assertEqual(result['summary']['rank']['over'], [1])
        b = result['summary']['reserve']
        self.assertEqual((b['over'], b['gained'], b['lost'], b['common'], b['net']), ([], 1, 1, 1, 1))
        self.assertFalse(result['detail']['reserve', 1]['comparable'])
        short = compare(data, Options(2, 1, 2, 2))
        self.assertEqual(short['picks'], result['picks'])
        self.assertIsNone(short['summary']['reserve']['net'])

    def test_unknown_masks_keep_known_outcomes_but_hold_costs(self):
        data = study((1, 'A', 9, '', 0, 1), (1, 'B', 8, '', 0, 1))
        result = compare(data, Options(1, 1, 2, 1))
        self.assertEqual(result['support'], 0)
        self.assertEqual(result['summary']['rank']['hits'], 0)
        self.assertIsNone(result['detail']['rank', 1]['minutes'])
        self.assertIsNone(result['summary']['rank']['net'])

    def test_last_three_require_continuity_and_shared_positive_ids(self):
        def run(steps):
            rows = [(t, key, score, 0, label, t) for t in steps
                    for key, score, label in [('A', 5, 0), ('B', 4, 1), ('C', 3, int(t != 4)), (str(t), 2, 1)]]
            return compare(study(*rows), Options(1, 1, 1, max(steps)))['summary']['rank']['repeated']
        self.assertIsNone(run([1, 2, 4]))
        self.assertEqual(run([1, 3, 4, 5]), {'rounds': [3, 4, 5], 'positives': 1, 'missed': ['B']})

    def test_invalid_settings(self):
        for kw in [dict(k=17), dict(k=True), dict(seats=0), dict(seats=11), dict(cutoff=2),
                   dict(seed=-1), dict(missing_cost=0), dict(minutes=1.5), dict(normal_cost=False)]:
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                compare(self.data, replace(DEFAULT, **kw))

    def test_export_retains_unselected_and_suppresses_late_results(self):
        opt = replace(DEFAULT, cutoff=3)
        result = compare(self.data, opt)
        sheet = decision_sheet(self.data, opt, result, 'reserve', 3)
        self.assertEqual([r['대상ID'] for r in sheet if r['점수순 대비'] == '추가'], ['R11', 'R12'])
        data = export_decisions(self.data, opt, result, 'reserve').decode('utf-8-sig')
        rows = list(csv.DictReader(StringIO(data)))
        self.assertEqual(len(rows), 48)
        self.assertEqual(sum(bool(r['선정 순번']) for r in rows), 30)
        self.assertEqual([(r['회차'], r['대상ID']) for r in rows if r['확인결과']=='미확인'],
                         [('3', 'R11'), ('3', 'R12')])

    def test_replay_requires_same_source_settings_and_selection_order(self):
        result = compare(self.data, DEFAULT)
        record = evidence_bytes(self.data, DEFAULT, result)
        self.assertEqual(json.loads(record)['input_sha256'], self.data.digest)
        buf = BytesIO(record)
        buf.seek(3)
        self.assertTrue(matches_evidence(buf, record))
        self.assertEqual(buf.tell(), 0)
        for prior in [record+b' ', record[:-1], b'{}', evidence_bytes(replace(self.data, digest='x'), DEFAULT, result),
                      evidence_bytes(self.data, replace(DEFAULT, minutes=13), result)]:
            self.assertFalse(matches_evidence(BytesIO(prior), record))
        result['picks']['rank'][1].reverse()
        self.assertNotEqual(evidence_bytes(self.data, DEFAULT, result), record)


if __name__ == '__main__':
    unittest.main()
