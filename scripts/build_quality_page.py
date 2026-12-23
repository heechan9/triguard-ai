"""Build a self-contained offline review page with a hash allowlist for its static scripts."""
import base64
import hashlib
from pathlib import Path
import re


def bundle(root: Path):
    page = (root / 'quality.html').read_text(encoding='utf-8')
    page = re.sub(r'<a [^>]*id="offline"[^>]*>[^<]*</a>', '', page)
    page = re.sub(r'<a [^>]*id="home"[^>]*>.*?</a>', '<b>TriGuard · Offline</b>', page)
    css = (root / 'quality.css').read_text(encoding='utf-8')
    page = page.replace('<link rel="stylesheet" href="quality.css">', '<style>' + css + '</style>')
    hashes = []
    for name in ('release-version', 'statistics-tools', 'quality-core', 'quality-xlsx', 'quality-ui', 'joint-data', 'joint-ui'):
        src = (root / (name + '.js')).read_text(encoding='utf-8')
        tag = f'<script src="{name}.js"></script>'
        if page.count(tag) != 1 or '</script' in src.lower():
            raise ValueError('Unexpected script in offline bundle')
        digest = base64.b64encode(hashlib.sha256(src.encode()).digest()).decode()
        hashes.append(f"'sha256-{digest}'")
        page = page.replace(tag, '<script>' + src + '</script>')
    page = page.replace("script-src 'self'", "script-src " + ' '.join(hashes))
    if '<script src=' in page or '<link rel=' in page:
        raise ValueError('Offline dependency was not embedded')
    (root / 'downloads/triguard-quality.html').write_bytes(page.encode('utf-8'))
