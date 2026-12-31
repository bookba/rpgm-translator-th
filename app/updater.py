# -*- coding: utf-8 -*-
"""อัปเดตโปรแกรมอัตโนมัติจากโค้ดบน GitHub (ไม่ต้องสร้าง release)

1) check(): อ่าน VERSION ใน app/server.py ของ branch main ว่าใหม่กว่าเวอร์ชันนี้ไหม
2) download(): โหลดโค้ด main เป็น zip (~0.5 MB) แตกเฉพาะ app/ .bat README_TH.txt ไว้ใน _update/files
   (python/ กับ lib/ ไม่อยู่ใน git ถ้าต้องเปลี่ยน เพิ่ม RUNTIME แล้วโปรแกรมจะบอกให้โหลด zip เต็มแทน)
3) apply(): เขียน _update/apply.bat ที่รอโปรแกรมปิด -> คัดลอกไฟล์ใหม่ทับ -> เปิดโปรแกรมใหม่
ไฟล์ของผู้ใช้ (settings.json, คำแปลในโฟลเดอร์เกม, webview_data) ไม่อยู่ในโค้ด จึงไม่ถูกทับ
"""
from __future__ import annotations

import json
import os
import re
import shutil
import ssl
import subprocess
import time
import urllib.request
import zipfile

REPO = "bookba/rpgm-translator-th"
BRANCH = "main"
# เพิ่มเลขนี้เมื่อ python/ หรือ lib/ เปลี่ยน (อัปเดตจากโค้ดอย่างเดียวไม่พอ ต้องโหลด zip เต็ม)
RUNTIME = 1
HERE = os.path.dirname(os.path.abspath(__file__))
TOOL_DIR = os.path.dirname(HERE)
UPD = os.path.join(TOOL_DIR, "_update")
UA = {"User-Agent": "RPGMTranslatorTH-updater"}
FULL_PAGE = f"https://github.com/{REPO}/releases/latest"
# ไฟล์/โฟลเดอร์ในโค้ดที่ติดตั้งลงเครื่อง (ไม่เอา tools/, README.md, .gitignore)
INSTALL = ("app/", "RPGM_Translator.bat", "RPGM_Translator_browser.bat", "RPGM_Translator_debug.bat", "README_TH.txt")


def vtuple(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:4]) or (0,)


def _get(url: str, timeout=15):
    req = urllib.request.Request(url, headers=UA)
    return urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context())


def _text(url: str, timeout=10) -> str:
    with _get(url, timeout) as r:
        return r.read().decode("utf-8", "replace")


def check(current: str, content: str | None = None) -> dict:
    """ดูเลขเวอร์ชันในโค้ดล่าสุดบน GitHub (app/server.py) ไม่ต้องสร้าง release
    content: เลขเวอร์ชันของ 🛡 ตรวจเนื้อหา (เฉพาะเวอร์ชันแยก) ถ้าโค้ดล่าสุดไม่มีระบบนี้จะไม่อัปเดตทับ"""
    commits = []
    try:  # ใช้ commit ล่าสุดโดยตรง (raw ของ branch ถูกแคชไว้หลายนาที)
        with _get(f"https://api.github.com/repos/{REPO}/commits?sha={BRANCH}&per_page=15", 10) as r:
            commits = json.loads(r.read().decode("utf-8"))
    except Exception:  # noqa: BLE001  ติดโควตา API -> ใช้ branch แทน
        pass
    ref = commits[0]["sha"] if commits else BRANCH
    try:
        srv = _text(f"https://raw.githubusercontent.com/{REPO}/{ref}/app/server.py")
        upd = _text(f"https://raw.githubusercontent.com/{REPO}/{ref}/app/updater.py")
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "msg": f"ตรวจหาอัปเดตไม่ได้: {e}", "current": current}
    m = re.search(r'^VERSION = "([^"]+)"', srv, re.M)
    latest = m.group(1) if m else "0"
    m = re.search(r"^RUNTIME = (\d+)", upd, re.M)
    runtime = int(m.group(1)) if m else RUNTIME
    notes = "\n\n".join(c["commit"]["message"].split("\n\nCo-Authored-By")[0].strip() for c in commits
                         if vtuple(c["commit"]["message"].split(":")[0]) > vtuple(current))[:4000]
    newer = vtuple(latest) > vtuple(current)
    if content:
        try:
            m = re.search(r'^CONTENT_VERSION = "([^"]+)"',
                          _text(f"https://raw.githubusercontent.com/{REPO}/{ref}/app/content.py"), re.M)
        except Exception as e:  # noqa: BLE001
            if getattr(e, "code", None) != 404:
                return {"ok": False, "msg": f"ตรวจหาอัปเดตไม่ได้: {e}", "current": current}
            m = None
        newer = bool(m) and (vtuple(latest), vtuple(m[1])) > (vtuple(current), vtuple(content))
        current += f" + 🛡 {content}"
        latest = f"{latest} + 🛡 {m[1]}" if m else current
    full = newer and runtime > RUNTIME
    return {"ok": True, "current": current, "latest": latest, "available": newer and not full,
            "need_full": full, "notes": notes, "url": f"https://codeload.github.com/{REPO}/zip/{ref}", "size": 0, "page": FULL_PAGE}


def download(url: str, progress=None) -> str:
    """โหลดโค้ดล่าสุด แตกเฉพาะไฟล์โปรแกรมไว้ใน _update/files คืนเวอร์ชันที่อ่านจากไฟล์ใหม่"""
    if not url.startswith(f"https://codeload.github.com/{REPO}/zip/"):
        raise ValueError("ที่อยู่ไฟล์อัปเดตไม่ถูกต้อง")
    shutil.rmtree(UPD, ignore_errors=True)
    os.makedirs(UPD, exist_ok=True)
    zpath = os.path.join(UPD, "dl.zip")
    with _get(url, 60) as r, open(zpath, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if progress:
                progress(got, total)
    files = os.path.join(UPD, "files")
    root = os.path.realpath(files)
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
        top = names[0].split("/")[0] + "/" if names else ""
        if top + "app/server.py" not in names:
            raise ValueError("ไฟล์อัปเดตไม่ใช่ RPGM Translator")
        for n in names:
            rel = n[len(top):]
            if not n.startswith(top) or n.endswith("/") or not rel.startswith(INSTALL):
                continue
            dest = os.path.realpath(os.path.join(files, rel))
            if not dest.startswith(root + os.sep):
                continue  # กันไฟล์ที่พยายามเขียนออกนอกโฟลเดอร์
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            data = z.read(n)
            if rel.endswith((".bat", ".txt")) and b"\r\n" not in data:
                data = data.replace(b"\n", b"\r\n")  # Windows ต้องการ CRLF
            with open(dest, "wb") as out:
                out.write(data)
    os.remove(zpath)
    ver = "?"
    try:
        with open(os.path.join(files, "app", "server.py"), encoding="utf-8") as f:
            m = re.search(r'^VERSION = "([^"]+)"', f.read(), re.M)
            ver = m.group(1) if m else "?"
    except OSError:
        pass
    with open(os.path.join(UPD, "ready.json"), "w", encoding="utf-8") as f:
        json.dump({"version": ver, "time": time.time()}, f)
    return ver


def apply(pid: int) -> None:
    """เปิดตัวคัดลอกไฟล์ (รอโปรแกรมนี้ปิดก่อน) แล้วผู้เรียกต้องปิดโปรแกรมทันที"""
    if not os.path.isfile(os.path.join(UPD, "ready.json")):
        raise ValueError("ยังไม่ได้โหลดอัปเดต")
    bat = os.path.join(UPD, "apply.bat")
    with open(bat, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(f"""@echo off
chcp 65001 >nul
title RPGM Translator - กำลังอัปเดต
echo กำลังอัปเดต RPGM Translator TH รอสักครู่...
set /a n=0
:wait
tasklist /FI "PID eq {pid}" 2>nul | find "{pid}" >nul
if not errorlevel 1 (
  set /a n+=1
  if %n% GEQ 30 goto copy
  timeout /t 1 /nobreak >nul
  goto wait
)
:copy
robocopy "%~dp0files" "%~dp0.." /E /R:3 /W:1 /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 (
  echo คัดลอกไฟล์ไม่สำเร็จ ให้แตกไฟล์ zip ใหม่เองจาก GitHub
  pause
)
start "" "%~dp0..\\RPGM_Translator.bat"
exit
""")
    flags = 0
    if os.name == "nt":
        flags = subprocess.CREATE_NEW_CONSOLE | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(["cmd", "/c", bat], cwd=UPD, creationflags=flags, close_fds=True)


def cleanup_later() -> None:
    """เปิดโปรแกรมหลังอัปเดตแล้ว ลบโฟลเดอร์ _update ทิ้ง (ถ้าไม่ได้โหลดค้างไว้)"""
    if not os.path.isdir(UPD) or not os.path.isfile(os.path.join(UPD, "apply.bat")):
        return

    def run():
        time.sleep(8)
        shutil.rmtree(UPD, ignore_errors=True)
    import threading
    threading.Thread(target=run, daemon=True).start()
