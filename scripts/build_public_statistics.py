"""Package only the descriptive statistics surface for public deployment."""
from pathlib import Path
import base64
import hashlib
import shutil
import json
from validate_public_statistics import validate_project
from export_agency_statistics import generate
from export_research_scores import generate as generate_scores
from public_release_guard import check_static_files, revision, pin_links, verify_release
from source_manifest import generate as generate_manifest
from build_quality_page import bundle

ROOT = Path(__file__).resolve().parents[1]
source = ROOT / 'public-statistics'
output = ROOT / 'dist'
check_static_files(source)
report = validate_project(ROOT)
agencies = generate(ROOT)
scores = generate_scores(ROOT)
changes = generate_manifest(ROOT)
report['agency_contracts'] = [{'source':d['source'], **d['contract']} for d in agencies['datasets']]
report['agency_sources'] = [{'source': d['source'], 'sha256': d['sha256'], 'source_rows': d['source_rows']} for d in agencies['datasets']]
if output.exists():
    shutil.rmtree(output)
shutil.copytree(source, output)
assert {p.name for p in (output / 'data').iterdir()} == {'statistics.json', 'korea_provinces.json'}
(output / 'data' / 'source_changes.json').write_text(json.dumps(changes, ensure_ascii=False, indent=2), encoding='utf-8')
(output / 'data' / 'research_scores.json').write_text(json.dumps(scores, ensure_ascii=False), encoding='utf-8')
(output / 'data' / 'agencies.json').write_text(json.dumps(agencies, ensure_ascii=False), encoding='utf-8')
rev = revision(ROOT)
pin_links(output, rev)
digest = hashlib.sha256((output/'data/research_scores.json').read_bytes()).digest()
geo_digest = hashlib.sha256((output/'data/korea_provinces.json').read_bytes()).digest()
report['revision'] = rev
report['research_snapshot'] = {
    'source_sha256': scores['source_sha256'], 'export_sha256': digest.hex(),
    'rows': len(scores['regions']), 'verification': 'archived regional scores, weighted totals and grades'
}
(output / 'data' / 'validation_report.json').write_text(
    json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
version = {
    'revision': rev,
    'researchIntegrity': 'sha256-' + base64.b64encode(digest).decode('ascii'),
    'boundaryIntegrity': 'sha256-' + base64.b64encode(geo_digest).decode('ascii'),
}
(output/'release-version.js').write_text('const ReleaseVersion = Object.freeze('+json.dumps(version)+');\n',encoding='utf-8')
bundle(output)
manifest = verify_release(output, agencies, rev)
(output/'data/release_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print('Pinned source links and verified release files:',rev)
