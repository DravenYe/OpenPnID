"""Write learn/units/dexpi_facts.json: what DEXPI 2.0.1 says about the classes the learning
units name, read from the specification by tools/dexpi_spec.py.

The learning page runs without the specification PDF (a local file, not in the repository),
so the facts it shows are this snapshot. tests/test_learn_dexpi.py re-reads the PDF, where it
exists, and fails if the snapshot has drifted from it.

    python tools/make_learn_dexpi_facts.py            # rewrite the snapshot
    python tools/make_learn_dexpi_facts.py --check    # exit 1 if it differs from the PDF
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "learn" / "units" / "dexpi_facts.json"
CLASSES = ["GateValve", "BallValve", "GlobeValve", "SwingCheckValve", "SpringLoadedGlobeSafetyValve",
           "LineBlind", "ActuatingSystem", "OperatedValve", "CheckValve", "SafetyValveOrFitting",
           "PipeFitting", "PersistentIdentifier", "PipingNetworkSegment", "SignalConveyingFunction",
           "Pipe", "PipingConnection", "PipeTee", "MeasuringLineFunction", "SignalLineFunction",
           "SignalConveyingFunctionSource", "SignalConveyingFunctionTarget", "ProcessInstrumentationFunction",
           "ProcessSignalGeneratingFunction", "ActuatingFunction"]
# 规范里"这个属性有没有顺序"：类 -> 属性。段里元件和连接的先后在规范里都是无序的（Ordered: no）
ORDERED = {"PipingNetworkSegment": ["Items", "Connections"]}

_spec = importlib.util.spec_from_file_location("dexpi_spec", ROOT / "tools" / "dexpi_spec.py")
tool = importlib.util.module_from_spec(_spec)
sys.modules["dexpi_spec"] = tool
_spec.loader.exec_module(tool)


def facts() -> dict:
    texts = tool.pages()
    table = tool.entries(texts)
    out = {}
    for name in CLASSES:
        e = table[name]
        rdl = re.search(r"RDL: (\S+)", e["text"])
        definition = tool._definition(e["text"], rdl)
        supers = re.findall(r"Supertypes\n((?:•[^\n]+\n?)+)", e["text"])
        subs = re.findall(r"Subtypes\n((?:•[^\n]+\n?)+)", e["text"])
        flat = " ".join(e["text"].split())
        ordered = {}
        for prop in ORDERED.get(name, []):
            m = re.search(rf"\b{prop} Composition Property .*?Ordered: (\w+)", flat)
            # 属性说明在哪一页起（"Ordered" 可能在下一页，页脚夹在中间）
            page = next(n for n, t in enumerate(texts, 1) if re.search(rf"\n{prop}\nComposition Property", t)
                        and n >= e["page"])
            ordered[prop] = {"ordered": m.group(1) if m else None, "page": page}
        out[name] = {
            "full": e["full"], "page": e["page"], "rdl": rdl.group(1) if rdl else None,
            "definition": None if "规范没有给文字定义" in definition else definition.split("：", 1)[-1].replace("http: //", "http://"),
            "supertypes": [s.strip("• ").strip() for s in supers[-1].strip().splitlines()] if supers else [],
            "subtypes": [s.strip("• ").strip() for s in subs[-1].strip().splitlines()] if subs else [],
            **({"ordered": ordered} if ordered else {}),
        }
    return out


if __name__ == "__main__":
    got = facts()
    if "--check" in sys.argv:
        sys.exit(0 if json.loads(OUT.read_text(encoding="utf-8")) == got else 1)
    OUT.write_text(json.dumps(got, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(got)} 个类写入 {OUT.relative_to(ROOT)}")
