"""学习模块的服务：无状态，只出题、判对错。"""
from __future__ import annotations

from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

from . import units

WEB = Path(__file__).resolve().parent / "web"
SHARED = Path(__file__).resolve().parent.parent / "openpnid" / "web"
app = Flask(__name__, static_folder=None)


@app.get("/")
def index():
    return send_from_directory(WEB, "index.html")


for _name in ("base.js", "i18n.js", "i18n-en.json", "theme.css"):
    app.add_url_rule(f"/{_name}", _name, (lambda n: lambda: send_from_directory(SHARED, n))(_name))


@app.get("/api/units")
def catalog():
    return jsonify(units.catalog())


@app.get("/api/unit/<unit_id>")
def unit(unit_id):
    body = units.public(unit_id)
    if body is None:
        return jsonify({"error": "没有这个单元"}), 404
    return jsonify(body)


@app.get("/api/unit/<unit_id>/<item_id>.svg")
def picture(unit_id, item_id):
    svg = units.picture(unit_id, item_id)
    if svg is None:
        return jsonify({"error": "没有这道题"}), 404
    return app.response_class(svg, mimetype="image/svg+xml")


@app.get("/api/concept/<concept_id>")
def concept(concept_id):
    body = units.concept_items(concept_id)
    if body is None:
        return jsonify({"error": "没有这个知识点"}), 404
    return jsonify(body)


@app.post("/api/answer")
def answer():
    body = request.get_json(silent=True) or {}
    result = units.check(body.get("unit", ""), body.get("item", ""), body.get("choice", ""))
    if result is None:
        return jsonify({"error": "没有这道题或这个选项"}), 400
    return jsonify(result)


def main() -> None:
    app.run(port=5175, debug=False)


if __name__ == "__main__":
    main()
