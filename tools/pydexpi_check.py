#!/usr/bin/env python
"""用 pyDEXPI 读 Proteus XML，把加载错误和校验结果以 JSON 打到标准输出。

只能在装了 pyDEXPI 的环境（Python >= 3.12）里跑，见 requirements-pydexpi.txt。
不 import openpnid，所以和项目自己的环境互不影响。

    .venv-pydexpi/bin/python tools/pydexpi_check.py out/isolation-demo/rev0.xml
"""
import json
import sys
from pathlib import Path

from pydexpi.loaders import load_xml_file
from pydexpi.loaders.proteus_serializer import ProteusSerializer
from pydexpi.validation import validate


def check(path: Path) -> dict:
    """根元素是 PlantModel 的按 Proteus 读，是 Model 的按 DEXPI 2 原生 XML 读。"""
    native = "<PlantModel" not in path.read_text(encoding="utf-8")[:2000]
    errors: list[dict] = []
    try:
        if native:
            model = load_xml_file(path)
        else:
            serializer = ProteusSerializer()
            model = serializer.load(path.parent, path.name)
            errors = [{"level": e.level.value, "message": e.message[:700]}
                      for e in serializer.get_loading_errors().get_errors()]
    except Exception as e:                      # 读不进来本身就是结果
        return {"file": str(path), "loaded": False, "error": f"{type(e).__name__}: {e}"}
    issues = [{"rule": i.applied_rule_id, "level": str(i.level_of_recommendation),
               "message": i.short_description}
              for i in validate(model)]
    return {"file": str(path), "loaded": True, "native": native, "loading_errors": errors, "issues": issues}


if __name__ == "__main__":
    print(json.dumps([check(Path(a)) for a in sys.argv[1:]], ensure_ascii=False))
