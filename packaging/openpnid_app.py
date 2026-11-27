"""The desktop app: what the Windows installer and the macOS app start.

The same server as `openpnid` on the command line, with three things a
double-clicked program needs and a terminal command does not:

* started a second time, it opens the browser on the one already running
  instead of failing on the busy port;
* a port some other program holds is skipped for the next free one;
* the start page shows "退出 OpenPnID", since there may be no window to close.

Work is saved under ~/OpenPnID (or OPENPNID_HOME), never inside the app.
"""
from __future__ import annotations

import json
import socket
import sys
import urllib.request
import webbrowser

FIRST_PORT = 5170


def _ours(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/app", timeout=1.5) as r:
            return "desktop" in json.loads(r.read().decode("utf-8"))
    except Exception:
        return False


def _free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def main() -> None:
    for port in range(FIRST_PORT, FIRST_PORT + 20):
        if _free(port):
            break
        if _ours(port):
            webbrowser.open(f"http://127.0.0.1:{port}")
            return
    else:
        sys.exit("OpenPnID: 5170–5189 端口都被占用了")
    from suite import server
    server.DESKTOP["on"] = True
    server.launch(["--port", str(port)])


if __name__ == "__main__":
    main()
