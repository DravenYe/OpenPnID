"""The page's phrase lookup (openpnid/web/i18n.js `phrase`), in Python, for tests:
a whole paragraph must be found in the dictionary, as an exact entry or as a pattern
with {} holes. The page's fallbacks (splitting by sentence, comma) are left out on
purpose: a paragraph that only translates piecemeal comes out as broken English."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EDGE = re.compile(r"^([\s·,，。:：;；()（）\[\]]*)([\s\S]*?)([\s·,，。:：;；()（）\[\]]*)$")
CJK = re.compile(r"[一-鿿]")


def _flat(s):
    return re.sub(r"\s+", " ", s).strip()


def load():
    exact, patterns = {}, []
    for raw, value in json.loads((ROOT / "openpnid/web/i18n-en.json").read_text(encoding="utf-8")).items():
        key = EDGE.match(_flat(raw.replace("\\n", "\n").replace("\\\\", "\\"))).group(2)
        if "{}" not in key:
            exact[key] = value
        else:
            patterns.append((len(key.replace("{}", "")), key.split("{}")))
    patterns.sort(key=lambda p: -p[0])
    return exact, [p for _, p in patterns]


def _holes(parts, text):
    last = parts[-1]
    if not text.startswith(parts[0]) or not text.endswith(last):
        return None
    end, at = len(text) - len(last), len(parts[0])
    for i in range(1, len(parts)):
        nxt = end if i == len(parts) - 1 else text.find(parts[i], at + 1)
        if nxt < 0 or nxt <= at or nxt > end:
            return None
        at = nxt + len(parts[i])
    return True


def found(text, exact, patterns):
    if not CJK.search(text):
        return True
    core = _flat(EDGE.match(text).group(2))
    return core in exact or any(_holes(p, core) for p in patterns)
