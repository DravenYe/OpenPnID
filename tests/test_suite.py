"""The suite: one address, each module under its own prefix."""
import re

import pytest
from werkzeug.test import Client

from suite import server

ROOT = server.ROOT


@pytest.fixture(scope="module")
def client():
    return Client(server.create_app())


def test_every_module_is_listed_and_served(client):
    listed = client.get("/api/modules").get_json()
    assert [m["id"] for m in listed] == [m["id"] for m in server.MODULES]
    for m in listed:
        assert client.get(m["url"]).status_code == 200, m["id"]


def test_module_api_works_under_its_prefix(client):
    assert client.get("/m/modeler/api/drawing").status_code == 200
    assert client.get("/m/isolation/api/state").status_code == 200


def test_shared_files_are_served_from_the_root(client):
    for path in ("/base.js", "/i18n.js", "/i18n-en.json", "/help", "/method"):
        assert client.get(path).status_code == 200, path


def test_module_pages_load_the_prefix_script_first():
    for page in ("openpnid/web/index.html", "eip/web/index.html"):
        html = (ROOT / page).read_text(encoding="utf-8")
        assert html.index('src="/base.js"') < html.index('src="/i18n.js"')


def test_pages_do_not_navigate_to_unprefixed_api_paths():
    """`fetch` is patched by base.js; anything else that names /api/ must add
    APP_BASE itself, or it breaks as soon as the page is mounted."""
    for page in ("openpnid/web/index.html", "openpnid/web/cad-review.js", "eip/web/index.html"):
        text = (ROOT / page).read_text(encoding="utf-8")
        for m in re.finditer(r'(href=|location\s*=|window\.open\()\s*["\'`]/api/', text):
            pytest.fail(f"{page}: {m.group(0)}")


def test_every_page_uses_the_shared_theme(client):
    """Colours, buttons and inputs come from one stylesheet; a page that
    redefines them drifts away from the others."""
    assert client.get("/theme.css").status_code == 200
    for page in ("openpnid/web/index.html", "eip/web/index.html", "suite/web/index.html"):
        html = (ROOT / page).read_text(encoding="utf-8")
        assert '<link rel="stylesheet" href="/theme.css">' in html, page
        for token in ("--accent:", "--line:", "--ink:"):
            head = html.split("</style>")[0]
            assert token not in head.replace("var(--accent)", "") or page.startswith("suite"), (page, token)
    from tests.test_i18n import editor_app, eip_app  # both servers serve it standalone too
    for app in (editor_app, eip_app):
        assert app.test_client().get("/theme.css").status_code == 200
