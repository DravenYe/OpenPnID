"""Every word the interface shows must have an English entry, so a change that
adds Chinese text without a translation fails here instead of on screen."""
import json
import re
import shutil
import subprocess

import pytest

import i18n_keys as words
from eip.server import app as eip_app
from openpnid.cad_review import KINDS
from openpnid.cad_truth import TYPES
from openpnid.catalog import catalog_payload
from openpnid.server import app as editor_app

ROOT = words.ROOT
DICTIONARY = json.loads((ROOT / "openpnid/web/i18n-en.json").read_text(encoding="utf-8"))


def untranslated(found) -> list[str]:
    return sorted(set(found) - set(DICTIONARY) - words.NOT_SHOWN)


def test_page_text_has_english():
    assert not untranslated(words.all_keys())


def test_server_messages_have_english():
    assert not untranslated(words.served_keys())


def test_isolation_rules_have_english():
    assert not untranslated(words.rule_keys())


def test_review_questions_and_truth_types_have_english():
    labels = [label for _, label in KINDS.values()] + list(TYPES.values())
    assert not untranslated(words.normalise(label) for label in labels)


def test_symbol_library_has_english():
    names = [item["label"] for item in catalog_payload()]
    names += [item["group_label"] for item in catalog_payload()]
    assert not untranslated(words.normalise(name) for name in names)


def test_english_has_no_chinese_left():
    assert not [key for key, value in DICTIONARY.items() if words.CJK.search(value)]


def test_translation_keeps_every_hole():
    def holes(text):
        return len(re.findall(r"\{\d*\}", text))

    wrong = [key for key, value in DICTIONARY.items() if holes(key) != holes(value)]
    assert not wrong


def test_both_pages_can_switch_language():
    for page in ("openpnid/web/index.html", "eip/web/index.html"):
        html = (ROOT / page).read_text(encoding="utf-8")
        assert '<script src="/i18n.js"></script>' in html
        assert "data-lang-toggle" in html


@pytest.mark.parametrize("app", [editor_app, eip_app])
def test_both_servers_serve_the_language_files(app):
    client = app.test_client()
    assert client.get("/i18n.js").status_code == 200
    assert client.get("/i18n-en.json").get_json() == DICTIONARY


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_translator_fills_sentence_patterns():
    done = subprocess.run(["node", str(ROOT / "tests/i18n_check.mjs")], cwd=ROOT,
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stdout + done.stderr


def test_only_marked_input_values_are_translated():
    """The editor saves by reading every input's value, so a translated value
    there would write English into the drawing. Only fields a page marks with
    data-i18n-value (a rule's untouched default) may be translated."""
    editor = (ROOT / "openpnid/web/index.html").read_text(encoding="utf-8")
    assert "data-i18n-value" not in editor
    script = (ROOT / "openpnid/web/i18n.js").read_text(encoding="utf-8")
    assert 'hasAttribute?.("data-i18n-value")' in script
