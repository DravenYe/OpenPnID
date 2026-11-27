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
