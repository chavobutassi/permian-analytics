"""The dashboard's scripts must at least parse: a syntax error blanks whole sections silently."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node not installed")


def _check(code: str, tmp_path: Path, name: str):
    f = tmp_path / name
    f.write_text(code, encoding="utf-8")
    r = subprocess.run([NODE, "--check", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("js", sorted(p.name for p in (ROOT / "docs").glob("*.js")))
def test_js_files_parse(js, tmp_path):
    _check((ROOT / "docs" / js).read_text(encoding="utf-8"), tmp_path, js)


SCRIPT = re.compile(r"<script(?P<attrs>\s[^>]*)?>(?P<code>.*?)</script>", re.S)
PAGES = sorted(p.name for p in (ROOT / "docs").glob("*.html"))


def _inline_scripts(html: str):
    """(kind, code) for every inline script: classic, module or importmap; external ones skipped."""
    for m in SCRIPT.finditer(html):
        attrs = m.group("attrs") or ""
        if re.search(r"\bsrc\s*=", attrs):
            continue
        t = re.search(r"""type\s*=\s*["']?([\w/-]+)""", attrs)
        yield (t.group(1).lower() if t else "classic"), m.group("code")


@pytest.mark.parametrize("page", PAGES)
def test_inline_scripts_parse(page, tmp_path):
    html = (ROOT / "docs" / page).read_text(encoding="utf-8")
    for i, (kind, code) in enumerate(_inline_scripts(html)):
        if kind == "importmap":
            json.loads(code)
        elif kind == "module":
            _check(code, tmp_path, f"{page}.{i}.mjs")
        elif kind in ("classic", "text/javascript"):
            _check(code, tmp_path, f"{page}.{i}.js")


def test_module_scripts_are_covered():
    """The diorama runs in a <script type="module">: make sure the extractor actually sees it."""
    html = (ROOT / "docs" / "diorama.html").read_text(encoding="utf-8")
    assert any(k == "module" for k, _ in _inline_scripts(html))


@pytest.mark.parametrize("page", PAGES)
def test_pages_share_identity(page):
    """All pages load the shared stylesheet and the same eight-item navigation."""
    html = (ROOT / "docs" / page).read_text(encoding="utf-8")
    assert 'href="site.css"' in html
    assert 'class="site-hd"' in html
    nav = re.search(r'<nav class="pagenav">(.*?)</nav>', html, re.S)
    assert nav, "missing page navigation"
    links = re.findall(r'href="([^"]+)"', nav.group(1))
    assert links == ["index.html", "briefing.html", "wells.html", "diorama.html", "compare.html", "basins.html", "environment.html", "well-production.html", "open-data.html", "report.html"]
    assert len(re.findall(r'class="active"', nav.group(1))) == 1
