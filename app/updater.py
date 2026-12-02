# -*- coding: utf-8 -*-
"""อัปเดตโปรแกรมอัตโนมัติจาก GitHub Releases

1) check(): ถาม GitHub ว่ามี release ใหม่กว่าเวอร์ชันนี้ไหม
2) download(): โหลด RPGMTranslator.zip ของ release นั้น แตกไว้ใน _update/files
3) apply(): เขียน _update/apply.bat ที่รอโปรแกรมปิด -> คัดลอกไฟล์ใหม่ทับ -> เปิดโปรแกรมใหม่
ไฟล์ของผู้ใช้ (settings.json, คำแปลในโฟลเดอร์เกม, webview_data) ไม่อยู่ใน zip จึงไม่ถูกทับ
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
ASSET = "RPGMTranslator.zip"
TOP = "RPGMTranslator/"  # โฟลเดอร์บนสุดใน zip
HERE = os.path.dirname(os.path.abspath(__file__))
TOOL_DIR = os.path.dirname(HERE)
UPD = os.path.join(TOOL_DIR, "_update")
UA = {"User-Agent": "RPGMTranslatorTH-updater", "Accept": "application/vnd.github+json"}


def vtuple(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:4]) or (0,)


def _get(url: str, timeout=15):
    req = urllib.request.Request(url, headers=UA)
    return urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context())


def check(current: str) -> dict:
    try:
        with _get(f"https://api.github.com/repos/{REPO}/releases/latest", 10) as r:
            rel = json.loads(r.read().decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        if "404" in msg:
            msg = "ยังไม่มีเวอร์ชันที่เผยแพร่บน GitHub"
        return {"ok": False, "msg": f"ตรวจหาอัปเดตไม่ได้: {msg}", "current": current}
    tag = rel.get("tag_name") or ""
    asset = next((a for a in rel.get("assets") or [] if a.get("name") == ASSET), None)
    newer = vtuple(tag) > vtuple(current)
    return {"ok": True, "current": current, "latest": tag.lstrip("vV"), "available": bool(newer and asset),
            "notes": (rel.get("body") or "")[:4000], "url": (asset or {}).get("browser_download_url"),
            "size": (asset or {}).get("size", 0), "page": rel.get("html_url")}


def download(url: str, progress=None) -> str:
    """โหลดและแตกไฟล์ไว้ใน _update/files คืนเวอร์ชันที่อ่านจากไฟล์ใหม่"""
    if not url or not url.startswith("https://github.com/"):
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
        if not any(n.startswith(TOP + "app/server.py") for n in names):
            raise ValueError("ไฟล์อัปเดตไม่ใช่ RPGM Translator")
        for n in names:
            if not n.startswith(TOP) or n.endswith("/"):
                continue
            dest = os.path.realpath(os.path.join(files, n[len(TOP):]))
            if not dest.startswith(root + os.sep):
                continue  # กันไฟล์ที่พยายามเขียนออกนอกโฟลเดอร์
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with z.open(n) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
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
