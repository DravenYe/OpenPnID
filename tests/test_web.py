"""The editor page, checked without a browser.

The server's endpoints are tested elsewhere; this is about the page's own
script, which no endpoint test ever runs.
"""
import re
from pathlib import Path

PAGE = Path(__file__).resolve().parent.parent / "openpnid" / "web" / "index.html"


def test_every_element_the_script_touches_exists():
    """`$("x").textContent = ...` on an id the page does not have throws,
    and everything after it in that handler never runs.

    That is what the property panel did from the first commit: showItem set
    the text of `inspKind`, which never existed, so clicking any device,
    valve or pipe threw before the card was drawn and the panel stayed empty.
    Every endpoint test passed, because none of them runs the page.
    """
    s = PAGE.read_text(encoding="utf-8")
    used = set(re.findall(r'\$\("([A-Za-z0-9_-]+)"\)', s))
    used |= set(re.findall(r'getElementById\("([A-Za-z0-9_-]+)"\)', s))
    # static markup and the templates the script writes into innerHTML
    defined = set(re.findall(r'\bid="([A-Za-z0-9_-]+)"', s))
    assert not used - defined, f"脚本用了、页面上没有的元素: {sorted(used - defined)}"
