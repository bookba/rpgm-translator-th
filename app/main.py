# -*- coding: utf-8 -*-
"""RPGM Translator TH - เปิดหน้าต่างโปรแกรม

ลำดับการเปิดหน้าต่าง:
  1) หน้าต่างโปรแกรมจริง (pywebview + WebView2 ที่มีใน Windows 10/11)
  2) ถ้าเปิดไม่ได้ ใช้ Microsoft Edge / Chrome แบบหน้าต่างแอป (--app)
  3) ถ้าไม่มีทั้งคู่ เปิดในเบราว์เซอร์ปกติ
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
TOOL_DIR = os.path.dirname(HERE)
sys.path.insert(1, os.path.join(TOOL_DIR, "lib"))  # pywebview และไลบรารีที่ใช้เปิดหน้าต่าง
INSTANCE = os.path.join(TOOL_DIR, ".instance.json")
LOG = os.path.join(TOOL_DIR, "log.txt")


def setup_log():
    # pythonw ไม่มีหน้าต่าง console -> เก็บ log ลงไฟล์
    if sys.stdout is None or os.path.basename(sys.executable).lower() == "pythonw.exe":
        try:
            f = open(LOG, "w", encoding="utf-8", buffering=1)  # noqa: SIM115
            sys.stdout = sys.stderr = f
        except OSError:
            pass


def log(*a):
    try:
        print(time.strftime("%H:%M:%S"), *a, flush=True)
    except Exception:  # noqa: BLE001
        pass


def other_instance(path: str | None) -> bool:
    """ถ้าโปรแกรมเปิดอยู่แล้ว ส่งโฟลเดอร์ไปให้หน้าต่างเดิม แล้วจบ"""
    try:
        with open(INSTANCE, encoding="utf-8") as f:
            inst = json.load(f)
        req = urllib.request.Request(
            f"http://127.0.0.1:{inst['port']}/api/pending", data=json.dumps({"path": path}).encode(),
            headers={"X-Token": inst["token"], "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=2) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def find_browser() -> str | None:
    cands = []
    for env in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            cands += [os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"),
                      os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")]
    for c in cands:
        if os.path.isfile(c):
            return c
    for n in ("msedge", "google-chrome", "chromium", "chromium-browser", "chrome"):
        p = shutil.which(n)
        if p:
            return p
    return None


def run_webview(url: str, server) -> bool:
    """หน้าต่างโปรแกรมจริง คืนค่า False ถ้าเปิดไม่ได้ (จะไปใช้เบราว์เซอร์แทน)"""
    if os.environ.get("RPGMTR_BROWSER") == "1":
        return False
    try:
        import webview
        from webview.dom import DOMEventHandler
    except Exception:  # noqa: BLE001
        log("pywebview import failed:\n" + traceback.format_exc())
        return False
    state = server.STATE
    failed = {"v": False}
    try:
        window = webview.create_window("RPGM Translator TH - โปรแกรมแปลเกม RPG Maker"
                                       + (" [🛡 ตรวจเนื้อหา]" if server.CONTENT_EDITION else ""), url,
                                       width=1360, height=860, min_size=(900, 600), text_select=True)
    except Exception:  # noqa: BLE001
        log("create_window failed:\n" + traceback.format_exc())
        return False
    state["window"] = window
    state["mode"] = "window"

    def on_drop(e):
        try:
            files = (e.get("dataTransfer") or {}).get("files") or []
            paths = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]
            log("drop", paths)
            window.evaluate_js(f"window.nativeDrop && window.nativeDrop({json.dumps(paths, ensure_ascii=False)})")
        except Exception:  # noqa: BLE001
            log("drop failed:\n" + traceback.format_exc())

    def bind(win):
        try:
            win.dom.document.events.dragover += DOMEventHandler(lambda e: None, True, True)
            win.dom.document.events.drop += DOMEventHandler(on_drop, True, True)
        except Exception:  # noqa: BLE001
            log("bind drop failed:\n" + traceback.format_exc())
        # ถ้าหน้าเว็บไม่โหลดใน 25 วินาที (WebView2 มีปัญหา) ปิดแล้วไปใช้เบราว์เซอร์
        t0 = time.time()
        while time.time() - t0 < 25:
            if state.get("hello"):
                return
            time.sleep(0.5)
        log("no hello from webview -> fallback")
        failed["v"] = True
        try:
            win.destroy()
        except Exception:  # noqa: BLE001
            pass

    try:
        kw = {}
        if os.name == "nt":
            kw["gui"] = "edgechromium"
        webview.start(bind, window, private_mode=False,
                      storage_path=os.path.join(TOOL_DIR, "webview_data"), **kw)
    except Exception:  # noqa: BLE001
        log("webview.start failed:\n" + traceback.format_exc())
        failed["v"] = True
    state["window"] = None
    if failed["v"] and not state.get("hello"):
        state["mode"] = "browser"
        return False
    return True


def run_browser(url: str, server) -> None:
    state = server.STATE
    state["mode"] = "browser"
    br = find_browser()
    prof = os.path.join(TOOL_DIR, "browser_profile")
    proc = None
    if br:
        try:
            proc = subprocess.Popen([br, f"--app={url}", f"--user-data-dir={prof}", "--window-size=1360,860",
                                     "--no-first-run", "--no-default-browser-check", "--disable-extensions"])
            log("browser", br)
        except OSError:
            proc = None
    if proc is None:
        import webbrowser
        webbrowser.open(url)
    # อยู่จนกว่าหน้าต่างจะถูกปิด (ไม่มีสัญญาณจากหน้าเว็บเกิน 3 นาที)
    state["last_seen"] = time.time()
    while True:
        time.sleep(2)
        if time.time() - state["last_seen"] > 180:
            break
        if proc is not None and proc.poll() is not None and time.time() - state["last_seen"] > 15:
            break


def main() -> int:
    setup_log()
    args = [a.strip().strip('"') for a in sys.argv[1:] if a.strip()]
    target = args[0] if args else None
    if other_instance(target):
        return 0
    try:
        import updater
        updater.cleanup_later()
    except Exception:  # noqa: BLE001
        pass
    import server
    httpd = server.serve(int(os.environ.get("RPGMTR_PORT", "0")))
    port = httpd.server_address[1]
    token = server.STATE["token"]
    try:
        with open(INSTANCE, "w", encoding="utf-8") as f:
            json.dump({"port": port, "token": token, "pid": os.getpid()}, f)
    except OSError:
        pass
    server.STATE["pending_open"] = target
    url = f"http://127.0.0.1:{port}/?t={token}"
    log("url", url)
    try:
        if not run_webview(url, server):
            run_browser(url, server)
    finally:
        try:
            os.remove(INSTANCE)
        except OSError:
            pass
        httpd.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
