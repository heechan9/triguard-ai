"""Regression checks for boundaries and the distinction between offices and provinces."""
from io import BytesIO
from decimal import Decimal
import json
import unittest

import pandas as pd

from modules.korea_map import (BOUNDARIES, FIELDS, annual_counts, boundaries, office_scores,
                               outline, previous_scores, source_periods)
from modules.review_queue import regional_template
from modules.risk_engine import generate_simulation_data
from modules.preprocess import SIDO_TO_JIBANG_MAP
from scripts.export_web_data import build_snapshot
from scripts.verify_regional_evidence import PROVINCES, SCORES, WEIGHTS, reference


class KoreaMap(unittest.TestCase):
    def test_preprocessing_and_map_match_all_reference_jurisdictions(self):
        self.assertEqual({short: list(group) for _, short, group in PROVINCES.values()},
                         SIDO_TO_JIBANG_MAP)
        places = {p['code']: (p['name'], p['label'], p['offices']) for p in boundaries()}
        self.assertEqual(places, PROVINCES)

    def test_repository_inputs_still_reproduce_each_archived_office(self):
        # The default checkout is a regression fixture. Do not apply this
        # constraint to user uploads, simulation data or changing the exam year.
        _, expected = reference()
        result = build_snapshot()
        self.assertEqual({k: Decimal(str(v)) for k, v in result['weights'].items()}, WEIGHTS)
        self.assertCountEqual([r['지방청'] for r in result['regions']], expected.keys())
        for row in result['regions']:
            name = row['지방청']
            self.assertEqual(row['위험등급'], expected[name]['위험등급'], name)
            for field in SCORES:
                self.assertEqual(Decimal(str(row[field])), expected[name][field], (name, field))

    def test_all_districts_islands_rings_and_shared_offices(self):
        places = boundaries()
        self.assertEqual(len(places), 17)
        self.assertEqual(len({p['code'] for p in places}), 17)
        self.assertEqual(len({name for p in places for name in p['offices']}), 14)
        by_region = {p['label']: p['offices'] for p in places}
        self.assertEqual(by_region['경기'], ('경인', '경기북부'))
        self.assertEqual(by_region['강원'], ('강원', '강원영동'))
        self.assertEqual(by_region['부산'], by_region['울산'])
        self.assertEqual(by_region['세종'], by_region['대전'])
        source = json.loads(BOUNDARIES.read_text(encoding='utf-8'))
        rings = 0
        for feature in source['features']:
            geo = feature['geometry']
            polygons = geo['coordinates'] if geo['type'] == 'MultiPolygon' else [geo['coordinates']]
            rings += sum(len(poly) for poly in polygons)
        self.assertGreater(rings, 17)
        self.assertEqual(sum(place['path'].count('Z') for place in places), rings)

    def test_periods_and_counts_use_only_known_unambiguous_inputs(self):
        exam = pd.DataFrame([
            ('경남', 2023, 23), ('경남', 2024, 21), ('경남', 2024, 23), ('경남', 2025, 0),
            ('경남', 2022, float('nan')), ('경남', 2021, -1), ('경남', 2020, 2.3),
            ('이름', 2021, 27), ('이름', 2022, 30), ('경기북부', 2024, 4),
        ], columns=['지방청', '연도', '처분인원'])
        pop = pd.DataFrame(columns=['2026년04월_계_총인구수', '2026년04월_남_20~29세'])
        self.assertEqual(source_periods(exam, pop), [('병역판정', '2020–2025년'), ('인구', '2026년 4월')])
        pop.columns = ['2026년05월_계_총인구수', '2026년04월_남_20~29세']
        self.assertEqual(source_periods(exam, pop), [('병역판정', '2020–2025년')])
        self.assertEqual(annual_counts(exam, {'경남','경기북부'}), {'경남': [[2023,23], [2025,0]]})
        self.assertEqual(annual_counts(None, {'경남'}), {})
        self.assertEqual(source_periods(pd.DataFrame(), None), [])

    def test_previous_rounds_are_bounded_validated_and_exclude_outcomes(self):
        names = {'경남','경기북부'}
        template = regional_template([('경남', 0), ('경기북부', 100)])
        self.assertEqual(previous_scores(BytesIO(template), names),
                         {'경남': [[1,0]], '경기북부': [[1,100]]})
        header = '회차,대상ID,점수,결측,확인결과,결과수신회차\n'
        csv = header + ''.join(f'{i},경남,{i},0,1,{i}\n' for i in range(7,0,-1))
        self.assertEqual(previous_scores(BytesIO(csv.encode()), names), {'경남': [[i,i] for i in range(3,8)]})
        for row in ['1,서울,30,,,', '1,경남,101,,,', '1,경남,NaN,,,', '2,경남,3,,,\n2,경남,4,,,']:
            with self.assertRaises(ValueError):
                previous_scores(BytesIO((header + row).encode()), names)

    def test_only_known_offices_and_selected_fields_are_transmitted(self):
        frame = generate_simulation_data()
        frame['private'] = 'unrelated'
        frame.loc[frame['지방청'] == '경인', '통합Risk'] = 33.01
        frame.loc[frame['지방청'] == '경기북부', '통합Risk'] = 56.78
        frame.loc[frame['지방청'] == '부산울산', '지방청'] = '<i>unknown</i>'
        items = office_scores(frame)
        self.assertEqual(len(items), 12)
        self.assertEqual(items['경인']['values'][0], 33.01)
        self.assertEqual(items['경기북부']['values'][0], 56.78)
        self.assertNotIn('unknown', json.dumps(items))
        self.assertNotIn('unrelated', json.dumps(items))
        self.assertNotIn('강원영동', items)

    def test_ambiguous_invalid_and_nonfinite_scores(self):
        data = generate_simulation_data()
        with self.assertRaises(ValueError):
            office_scores(pd.concat([data, data]))
        for key in FIELDS:
            for bad in [float("nan"), float("inf"), -0.01, 100.01]:
                with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                    office_scores(data.assign(**{key: bad}))

    def test_bad_geometry_rejected(self):
        for coords in [[], [[[126, 37]]], [[[0, 0]] * 4]]:
            with self.assertRaises(ValueError):
                outline(dict(type="Polygon", coordinates=coords))


if __name__ == '__main__':
    unittest.main()
