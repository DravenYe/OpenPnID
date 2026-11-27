"""The manual has to keep up with the tool. A beginner follows it word for word,
so what it names has to exist, and what the tool shows has to be in it."""
import re
from pathlib import Path

from openpnid.cad_review import KINDS

ROOT = Path(__file__).resolve().parent.parent
MANUAL = (ROOT / "docs/使用说明.html").read_text(encoding="utf-8")
EDITOR = (ROOT / "openpnid/web/index.html").read_text(encoding="utf-8")
REVIEW = (ROOT / "openpnid/web/cad-review.js").read_text(encoding="utf-8")
EIP = (ROOT / "eip/web/index.html").read_text(encoding="utf-8")


def test_every_question_the_list_can_ask_is_explained():
    missing = [label for _, label in KINDS.values() if label not in MANUAL]
    assert not missing, f"说明里没写这些问题：{missing}"


def test_every_button_on_the_editor_is_in_the_manual():
    labels = re.findall(r'<button id="\w+"[^>]*>([^<]+)</button>', EDITOR)
    labels += re.findall(r'<button data-view="\w+"[^>]*>([^<]+)</button>', EDITOR)
    missing = [t.strip() for t in labels if t.strip() not in MANUAL
               and t.strip() not in ("导入 DEXPI…",)]
    assert not missing, f"说明里没写这些按钮：{missing}"


def test_what_the_list_offers_is_in_the_manual():
    for label in ("框选设备", "读映射文件…", "开始重建", "核对标准答案", "回到清单", "导出给工艺专家",
                  "读回核对表", "用候选框", "自己框", "全选", "选同一段", "填给选中的",
                  "选中的看过", "选中的不要", "补一条漏掉的连接", "下载校核记录",
                  "检修对象", "到第一道阀门", "到第二道阀门（双阀）", "只看这次作业要答的"):
        assert label in REVIEW, f"界面上没有“{label}”了，说明要改"
        assert label in MANUAL, f"说明里没写“{label}”"


def test_the_isolation_page_is_in_the_manual():
    for label in ("更换…", "＋邻图", "保存", "另存为…", "作业类型", "检修范围", "导出图 / 清单 / JSON"):
        assert label in EIP, f"隔离模块上没有“{label}”了，说明要改"
        assert label in MANUAL, f"说明里没写“{label}”"


def test_the_pictures_it_shows_are_there():
    for name in re.findall(r'src="(使用说明-图/[^"]+)"', MANUAL):
        assert (ROOT / "docs" / name).exists(), name


def test_it_says_when_it_was_last_changed():
    assert re.search(r"最后更新：\d{4}-\d{2}-\d{2}", MANUAL)
    assert 'id="log"' in MANUAL


def test_it_stays_free_of_internal_names():
    for word in ("AutoCAD", "SmartPlant"):
        assert word not in MANUAL
    # Drawing numbers of the private pilot package look like XX-00-06.
    assert not re.search(r"\b[A-Z]{2}-\d{2}-\d{2}\b", MANUAL)


# --- the English guide, held to the English interface ---------------------------

import json
import shutil
import subprocess

import pytest

GUIDE = (ROOT / "docs/user-guide.html").read_text(encoding="utf-8")


def _english(words: list[str]) -> list[str]:
    """What the page shows for these words in English, through the real translator."""
    if not shutil.which("node"):
        pytest.skip("node is needed to run the page's translator")
    out = subprocess.run(["node", "tests/i18n_translate.mjs"], input=json.dumps(words),
                         capture_output=True, text=True, cwd=ROOT, check=True).stdout
    return json.loads(out)


def _missing_in_guide(words: list[str]) -> list[str]:
    return [en for en in _english(words) if en.strip() not in GUIDE]


def test_every_button_on_the_editor_is_in_the_english_guide():
    labels = re.findall(r'<button id="\w+"[^>]*>([^<]+)</button>', EDITOR)
    labels += re.findall(r'<button data-view="\w+"[^>]*>([^<]+)</button>', EDITOR)
    missing = _missing_in_guide(sorted({t.strip() for t in labels}))
    assert not missing, f"the English guide does not name these buttons: {missing}"


def test_every_question_the_list_can_ask_is_in_the_english_guide():
    missing = _missing_in_guide([label for _, label in KINDS.values()])
    assert not missing, f"the English guide does not explain: {missing}"


def test_the_list_and_the_isolation_page_are_in_the_english_guide():
    words = ["框选设备", "读映射文件…", "开始重建", "核对标准答案", "回到清单", "导出给工艺专家",
             "读回核对表", "用候选框", "自己框", "全选", "选同一段", "填给选中的",
             "选中的看过", "选中的不要", "补一条漏掉的连接", "下载校核记录",
             "检修对象", "到第一道阀门", "到第二道阀门（双阀）", "只看这次作业要答的",
             "更换…", "＋邻图", "保存", "另存为…", "作业类型", "检修范围", "导出图 / 清单 / JSON"]
    missing = _missing_in_guide(words)
    assert not missing, f"the English guide does not name: {missing}"


def test_the_english_guide_shows_pictures_that_are_there():
    names = re.findall(r'src="(user-guide-img/[^"]+)"', GUIDE)
    assert names
    for name in names:
        assert (ROOT / "docs" / name).exists(), name


def test_the_english_guide_says_when_it_was_last_changed_and_has_no_chinese_prose():
    assert re.search(r"Last updated: \d{4}-\d{2}-\d{2}", GUIDE) and 'id="log"' in GUIDE
    body = re.sub(r"<!--.*?-->|<code>.*?</code>|<pre>.*?</pre>", "", GUIDE, flags=re.S)
    chinese = re.findall(r"[一-鿿][^<]{0,20}", body)
    # only the link to the Chinese guide and the name of the language button
    assert set(chinese) <= {"中文版", "中文"}, chinese


def test_the_english_guide_stays_free_of_internal_names():
    for word in ("AutoCAD", "SmartPlant"):
        assert word not in GUIDE
    assert not re.search(r"\b[A-Z]{2}-\d{2}-\d{2}\b", GUIDE)


def test_both_guides_are_served():
    from openpnid import server
    c = server.app.test_client()
    assert c.get("/help").status_code == 200
    r = c.get("/help/en")
    assert r.status_code == 200 and b"OpenPnID User Guide" in r.data
    assert c.get("/help/user-guide-img/editor.jpg").status_code == 200
