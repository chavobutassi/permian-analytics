from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"


def test_pages_with_sections_load_fold_script():
    pages = [p for p in [*DOCS.glob("*.html"), *DOCS.glob("reports/*.html")]
             if 'class="sec-h"' in p.read_text(encoding="utf-8")]
    assert pages
    assert not [p.name for p in pages if "fold.js" not in p.read_text(encoding="utf-8")]
