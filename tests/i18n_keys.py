"""What counts as interface text, for the translation check."""
import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = ("openpnid/web/base.js", "openpnid/web/index.html", "openpnid/web/cad-review.js", "eip/web/index.html",
         "suite/web/index.html", "learn/web/index.html")
CJK = re.compile(r"[一-鿿]")
HOLE = r"\$\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}"


def strip_code_notes(text: str) -> str:
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"(?m)(^|\s)//[^\n]*$", " ", text)


def normalise(run: str) -> str:
    run = re.sub(HOLE, "{}", run)
    return " ".join(run.split()).strip(" ·,，。:：;；()（）[]")


def keys(text: str) -> set[str]:
    """Runs of text between tags and quotes that hold Chinese. A template's
    `${...}` is a hole, written {} in the dictionary; words inside the hole
    are read as text of their own."""
    found = set()
    text = strip_code_notes(text)
    for hole in re.findall(HOLE, text):
        if CJK.search(hole):
            found |= keys(hole[2:-1])
    for chunk in re.split(r'[<>"\'`\n]', re.sub(HOLE, "\x00", text)):
        if CJK.search(chunk):
            key = normalise(chunk.replace("\x00", "{}"))
            if key:
                found.add(key)
    return found


def all_keys() -> set[str]:
    out = set()
    for name in FILES:
        out |= keys((ROOT / name).read_text(encoding="utf-8"))
    return out


# Python modules whose words reach the screen through the API. Their strings
# are read from the syntax tree, so comments and docstrings do not count.
SERVED = ("openpnid/cad_import.py", "openpnid/cad_review.py", "openpnid/cad_truth.py",
          "openpnid/quality.py", "openpnid/model.py", "openpnid/server.py",
          "eip/plan.py", "eip/isolation.py", "eip/server.py", "eip/topology.py",
          "eip/rules.py", "eip/dexpi_io.py", "suite/server.py", "learn/units", "learn/server.py")


def python_keys(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    notes = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                notes.add(id(first.value))
    found, inner = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            inner |= {id(part) for part in node.values}
            run = "".join(part.value if isinstance(part, ast.Constant) else "{}"
                          for part in node.values)
            if CJK.search(run):
                found.add(normalise(run))
    for node in ast.walk(tree):
        if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                and id(node) not in notes | inner and CJK.search(node.value)):
            found.add(normalise(node.value))
    return found - {""}


def served_keys() -> set[str]:
    out = set()
    for name in SERVED:
        path = ROOT / name
        # a directory means every module in it, so a new learning unit is checked without editing this list
        for file in sorted(path.glob("*.py")) if path.is_dir() else [path]:
            out |= python_keys(file)
    return out


def rule_keys() -> set[str]:
    def strings(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for item in value.values():
                yield from strings(item)
        elif isinstance(value, list):
            for item in value:
                yield from strings(item)

    rules = json.loads((ROOT / "eip/rules/hsg253.json").read_text(encoding="utf-8"))
    return {normalise(text) for text in strings(rules) if CJK.search(text)} - {""}


# Chinese the program matches or stores but never shows: words it looks for in
# a legend, patterns over server text, file names, notes inside exported files.
NOT_SHOWN = set((ROOT / "tests/i18n_not_shown.txt").read_text(encoding="utf-8").splitlines())
