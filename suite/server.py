"""总入口：外壳页面 + 各模块按前缀挂载。

    python -m suite            # http://127.0.0.1:5170

模块仍是各自完整的 Flask 应用（单独启动照旧可用），这里用 WSGI 挂载把它们
放到 `/m/<id>/` 下。模块页面里的 `/api/...` 靠 `base.js` 自动补上前缀。
"""
from __future__ import annotations

import argparse
from pathlib import Path

from flask import Flask, jsonify, send_from_directory
from werkzeug.middleware.dispatcher import DispatcherMiddleware

from openpnid.paths import docs_dir

ROOT = Path(__file__).resolve().parent.parent
WEB = Path(__file__).resolve().parent / "web"
SHARED = ROOT / "openpnid" / "web"       # 语言文件、前缀脚本，各模块共用
MOUNT = "/m"

# 登记一个模块：id、导航上的名字、一句说明、导入应用的函数。
# 应用延迟导入，一个模块坏了不拖垮导航。
MODULES = [
    {"id": "learn", "name": "学习",
     "about": "用样本图边做边学：读图、确认连接、能量隔离。和右边两个工作模块分开",
     "app": "learn.server:app"},
    {"id": "modeler", "name": "P&ID 编辑器",
     "about": "画标准 DEXPI 2.0.1 的 P&ID，导出 DEXPI / Proteus、图纸和清单；CAD 图可在“导入”里起草（实验性）",
     "app": "openpnid.server:app"},
    {"id": "isolation", "name": "能量隔离",
     "about": "选检修对象，按 HSG 253 算出隔离方案和作业清单",
     "app": "eip.server:app", "boot": "eip.server:boot"},
]


def _resolve(spec: str):
    import importlib
    module, name = spec.split(":")
    return getattr(importlib.import_module(module), name)


shell = Flask(__name__, static_folder=None)


@shell.get("/")
def index():
    return send_from_directory(WEB, "index.html")


@shell.get("/api/modules")
def modules():
    return jsonify([{"id": m["id"], "name": m["name"], "about": m["about"],
                     "url": f"{MOUNT}/{m['id']}/"} for m in MODULES])


# Set by the desktop app's launcher: no terminal to stop the server from, so
# the page gets a quit button. Run from a terminal it stays off.
DESKTOP = {"on": False}


@shell.get("/api/app")
def app_info():
    return jsonify({"desktop": DESKTOP["on"]})


@shell.post("/api/quit")
def quit_app():
    if not DESKTOP["on"]:
        return jsonify({"error": "只有桌面版能从页面退出；在终端里按 Ctrl+C"}), 403
    import os
    import threading
    threading.Timer(0.3, os._exit, args=(0,)).start()
    return jsonify({"ok": True})


@shell.get("/theme.css")
def theme_css():
    return send_from_directory(SHARED, "theme.css")


@shell.get("/base.js")
def base_script():
    return send_from_directory(SHARED, "base.js")


@shell.get("/i18n.js")
def i18n_script():
    return send_from_directory(SHARED, "i18n.js")


@shell.get("/i18n-en.json")
def i18n_words():
    return send_from_directory(SHARED, "i18n-en.json")


@shell.get("/help")
def manual():
    return send_from_directory(docs_dir(), "使用说明.html")


@shell.get("/method")
def method():
    return send_from_directory(docs_dir(), "HSG253-方法论.html")


@shell.get("/使用说明-图/<path:name>")
def manual_picture(name: str):
    return send_from_directory(docs_dir() / "使用说明-图", name)


@shell.get("/help/en")
def manual_en():
    return send_from_directory(docs_dir(), "user-guide.html")


@shell.get("/user-guide-img/<path:name>")
@shell.get("/help/user-guide-img/<path:name>")
def manual_en_picture(name: str):
    return send_from_directory(docs_dir() / "user-guide-img", name)


def create_app():
    """外壳在根上，每个模块在 /m/<id>/ 下。"""
    mounts = {}
    for m in MODULES:
        if m.get("boot"):
            _resolve(m["boot"])()
        mounts[f"{MOUNT}/{m['id']}"] = _resolve(m["app"])
    return DispatcherMiddleware(shell, mounts)


def main(argv: list[str] | None = None, prog: str = "suite", open_default: bool = False) -> None:
    from werkzeug.serving import run_simple
    ap = argparse.ArgumentParser(prog=prog, description=__doc__)
    ap.add_argument("--port", type=int, default=5170)
    ap.add_argument("--host", default="127.0.0.1",
                    help="默认只监听本机。改成 0.0.0.0 会让同网段的人也能打开")
    ap.add_argument("--open", dest="open", action="store_true", default=open_default,
                    help="启动后在浏览器里打开")
    ap.add_argument("--no-open", dest="open", action="store_false",
                    help="不自动打开浏览器")
    args = ap.parse_args(argv)
    url = f"http://{'127.0.0.1' if args.host == '0.0.0.0' else args.host}:{args.port}"
    print(f"OpenPnID → {url}　按 Ctrl+C 退出")
    if args.open:
        import threading
        import webbrowser
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    run_simple(args.host, args.port, create_app(), threaded=True)


def launch(argv: list[str] | None = None) -> None:
    """The `openpnid` command and the desktop app: same as `python -m suite`,
    and the browser opens on its own."""
    main(argv, prog="openpnid", open_default=True)


if __name__ == "__main__":
    main()
