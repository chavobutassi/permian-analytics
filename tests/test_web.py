"""The dashboard's scripts must at least parse: a syntax error blanks whole sections silently."""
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


@pytest.mark.parametrize("page", sorted(p.name for p in (ROOT / "docs").glob("*.html")))
def test_inline_scripts_parse(page, tmp_path):
    html = (ROOT / "docs" / page).read_text(encoding="utf-8")
    for i, code in enumerate(re.findall(r"<script>(.*?)</script>", html, re.S)):
        _check(code, tmp_path, f"{page}.{i}.js")
