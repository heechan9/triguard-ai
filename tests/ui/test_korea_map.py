"""Regression checks for boundaries and the distinction between offices and provinces."""
import json
import unittest

import pandas as pd

from modules.korea_map import BOUNDARIES, FIELDS, boundaries, office_scores, outline, globe_textures, project
from modules.risk_engine import generate_simulation_data


class KoreaMap(unittest.TestCase):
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

    def test_local_globe_assets_and_pin_projection(self):
        from unittest.mock import patch
        from pathlib import Path
        from tempfile import TemporaryDirectory
        images = globe_textures()
        self.assertEqual(len(images), 2)
        for uri in images:
            self.assertTrue(uri.startswith('data:image/webp;base64,UklGR'))
        for place in boundaries():
            self.assertEqual(project(*place['center']), place['anchor'])
        with TemporaryDirectory() as tmp, patch('modules.korea_map.ASSETS', Path(tmp)):
            self.assertEqual(globe_textures.__wrapped__(), [])
            self.assertEqual(len(boundaries()), 17)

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
