#!/usr/bin/env python
"""Build the methanol rundown example and write DEXPI + SVG."""
from pathlib import Path

from openpnid.demo import methanol_transfer
from openpnid.proteus import write as write_xml
from openpnid.svg import write as write_svg


def main() -> None:
    d = methanol_transfer()
    out = Path("out")
    xml = write_xml(d, out / "methanol-transfer.xml")
    svg = write_svg(d, out / "methanol-transfer.svg")
    print(f"wrote {xml} and {svg}")
    print(f"items={len(d.items)} pipes={len(d.pipes)}")
    print(f"issues={len(d.issues())}")
    for i in d.issues():
        print(f"  [{i['kind']}] {i['detail']}")


if __name__ == "__main__":
    main()
