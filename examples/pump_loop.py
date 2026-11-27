#!/usr/bin/env python
"""最小智能图：罐 → 球阀 → 往复泵 → 球阀 → 跨页。

验收：写出的 XML 能被 eip 模块当成检修对象 P-101 算出能量源边界。
"""
from pathlib import Path

from openpnid.demo import pump_loop
from openpnid.proteus import write as write_xml
from openpnid.svg import write as write_svg


def main() -> None:
    d = pump_loop()
    out = Path("out")
    xml = write_xml(d, out / "pump-loop.xml")
    svg = write_svg(d, out / "pump-loop.svg")
    print(f"wrote {xml} and {svg}")
    print(f"items={len(d.items)} pipes={len(d.pipes)} issues={d.issues()}")


if __name__ == "__main__":
    main()
