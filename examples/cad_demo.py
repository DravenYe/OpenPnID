#!/usr/bin/env python
"""没有智能 P&ID 的工厂，从 CAD 图走到隔离方案。

    PYTHONPATH=. python examples/cad_demo.py

CAD 样本是合成的，见 examples/cad_sample.py。产物写入 out/cad-demo/。
"""
import json
from pathlib import Path

import cad_sample
from eip.dexpi_io import load_drawing
from eip.plan import Plan
from eip.render import write_pdf
from eip.rules import load_rules
from eip.topology import Topology
from openpnid import cad_import, proteus, svg
from openpnid.backfill import apply, read_rows
from openpnid.quality import assess

OUT = Path("out/cad-demo")
SCOPE = "P-101A"


def title(text: str) -> None:
    print(f"\n── {text}")


def main() -> None:
    title("1 样本：一张刻意不干净的 CAD 图和一份阀门表")
    dxf, xlsx = cad_sample.write(OUT)
    found = cad_import.scan(dxf)
    print(f"   图块 {len(found['blocks'])} 种，图层 {len(found['layers'])} 个")

    title("2 第一遍导入：写好映射，看工具认出什么、问什么")
    (OUT / "映射.json").write_text(json.dumps(cad_sample.MAPPING, ensure_ascii=False,
                                              indent=2), encoding="utf-8")
    mapping = cad_import.Mapping(**cad_sample.MAPPING)
    _, first = cad_import.load(dxf, mapping)
    print(f"   符号 {first.symbols}，管段 {first.pipes}，T 接 {first.tees}")
    kinds: dict[str, int] = {}
    for item in first.review:
        kinds[item["kind"]] = kinds.get(item["kind"], 0) + 1
    print(f"   待确认 {len(first.review)} 项：{kinds}")

    title("3 人工校核：回答待确认清单")
    (OUT / "校核.json").write_text(json.dumps(cad_sample.CORRECTIONS, ensure_ascii=False,
                                              indent=2), encoding="utf-8")
    drawing, second = cad_import.load(dxf, mapping, cad_sample.CORRECTIONS)
    print(f"   还剩 {len(second.review)} 项：")
    for item in second.review:
        if item["kind"] != "no_line":
            print(f"   [{item['kind']}] {item['detail'][:60]}")

    title("4 Excel 回填和交叉核对")
    check = apply(drawing, read_rows(xlsx))
    for line in check.text().splitlines():
        print(f"   {line}")

    title("5 体检")
    print("  ", assess(drawing, profile="isolation").verdict)

    title("6 隔离方案")
    xml = proteus.write(drawing, OUT / "U100.xml")
    svg.write(drawing, OUT / "U100.svg")
    rules = load_rules()
    topo = Topology(load_drawing(xml, drawing.drawing_no), rules)
    plan = Plan(topo, rules, topo.find_by_tag(SCOPE), title=f"{SCOPE} 泵检修隔离方案")
    plan.seed_from_algorithm()
    real = [b for b in plan.boundaries if b.originally_connected]
    print("   连得到检修对象的能量源：", "、".join(b.source_label for b in real))
    print("   本来就连不到的：", "、".join(
        b.source_label for b in plan.boundaries if not b.originally_connected))
    print("   候选点：", "、".join(p.tag or p.proteus_id for p in plan.points))
    print(f"   边界 {sum(1 for b in real if b.covered)}/{len(real)} 已切断")
    print("  ", write_pdf(plan, OUT / "方案.pdf"))


if __name__ == "__main__":
    main()
