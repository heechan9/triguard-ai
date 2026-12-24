"""Shared expectations for real downloads from the two local browser suites."""
import csv
from decimal import Decimal
from pathlib import Path
import sys

# Allow running either browser script directly from a checkout.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.verify_regional_evidence import PROVINCES, SCORES, ranks, reference


def check_download(test, page, button, *, archived):
    timestamp, expected = reference()
    with page.expect_download(timeout=15000) as event:
        button.click()
    download = event.value
    test.assertEqual(download.suggested_filename, 'triguard-archived-research.csv'
                     if archived else 'triguard_risk_result.csv')
    with download.path().open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream, strict=True)
        headers = reader.fieldnames
        test.assertEqual(len(headers), len(set(headers)))
        test.assertTrue({'지방청', '위험등급', *SCORES} <= set(headers))
        rows = list(reader)
    test.assertCountEqual([r['지방청'] for r in rows], expected.keys())
    for row in rows:
        name = row['지방청']
        test.assertNotIn(None, row, name)
        test.assertNotIn(None, row.values(), name)
        if archived:
            test.assertEqual(row['생성일'], timestamp)
            test.assertEqual(row['자료 구분'], '보관 연구 결과 · 재계산 아님')
        test.assertEqual(row['위험등급'], expected[name]['위험등급'], name)
        for field in SCORES:
            test.assertEqual(Decimal(row[field]), expected[name][field], f'{name} {field}')
