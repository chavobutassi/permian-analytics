"""EN/ES switch: every page loads it, generators keep it, and the dictionary is well formed."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"


def test_every_page_loads_the_switch():
    pages = list(DOCS.glob("*.html")) + list((DOCS / "reports").glob("*.html"))
    missing = [str(p.relative_to(ROOT)) for p in pages if "i18n.js" not in p.read_text(encoding="utf-8")]
    assert not missing


def test_generators_keep_the_switch():
    assert "i18n.js" in (ROOT / "open_data.py").read_text(encoding="utf-8")
    assert (ROOT / "weekly_report.py").read_text(encoding="utf-8").count("i18n.js") == 2


def test_dictionary_placeholders():
    text = (DOCS / "i18n-es.js").read_text(encoding="utf-8")
    data = json.loads(text[text.index("window.PERMIAN_ES = ") + len("window.PERMIAN_ES = "):].rstrip().rstrip(";"))
    for key, value in data.items():
        slots = len(re.findall("[#@]", key))
        named = [int(i) for i in re.findall(r"\{(\d+)\}", value)]
        plain = len(re.findall("[#@]", re.sub(r"\{\d+\}", "", value)))
        assert all(i < slots for i in named), key
        assert plain + len(set(named)) == slots, key


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_scripts_parse():
    for name in ("i18n.js", "i18n-es.js"):
        subprocess.run(["node", "--check", str(DOCS / name)], check=True)
