#!/usr/bin/env python
"""苯—甲苯二元连续精馏：把教材的工艺描述画成 P&ID。

工艺描述见 openpnid/demo.py:distillation() 的 docstring。演示的是从一段文字
到一张合规图纸的整条路：文字 → 对象与管段 → DEXPI XML + DXF + PDF + SVG。

这张图也是符号库的第一次扩充实践：精馏塔和卧式回流罐原本不在库里，
按 openpnid/symbols/README.md 的流程各加了一个 JSON 文件而已。
"""
from pathlib import Path

from openpnid.demo import distillation
from openpnid.dxf import write as write_dxf
from openpnid.pdf import write as write_pdf
from openpnid.proteus import write as write_xml
from openpnid.svg import write as write_svg


def main() -> None:
    d = distillation()
    out = Path("out")
    for write, ext in ((write_xml, "xml"), (write_svg, "svg"),
                       (write_dxf, "dxf"), (write_pdf, "pdf")):
        print(f"  {write(d, out / f'distillation.{ext}')}")
    print(f"对象 {len(d.items)}　管段 {len(d.pipes)}")
    for issue in d.issues():
        print(f"  待办: {issue['detail']}")


if __name__ == "__main__":
    main()
