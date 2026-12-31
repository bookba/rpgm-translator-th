"""สร้าง dist/RPGMTranslator.zip สำหรับ GitHub Release

ต้องมีโฟลเดอร์ runtime ของ Windows เตรียมไว้ (ไม่อยู่ใน git):
  --python  Python 3.12 embeddable/nuget สำหรับ Windows x64 (มี pythonw.exe)
  --lib     ไลบรารีตาม tools/lib-requirements.txt ติดตั้งแบบ win_amd64:
            pip install --target lib --platform win_amd64 --python-version 3.12 --only-binary=:all: -r tools/lib-requirements.txt

ใช้: python tools/build_release.py --python path/to/python --lib path/to/lib
ชื่อไฟล์ใน release ต้องเป็น RPGMTranslator.zip และ tag เป็น vX.Y.Z (ตรงกับ VERSION ใน app/server.py)
เพราะ app/updater.py หาไฟล์ชื่อนี้จาก release ล่าสุด
"""
import argparse
import os
import re
import shutil
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOP = "RPGMTranslator"
# เวอร์ชันแยกที่มี 🛡 ตรวจเนื้อหา: โค้ดชุดเดียวกัน ต่างกันที่มี edition.json (ตัวอัปเดตไม่แตะไฟล์นี้)
TOP_CONTENT = "RPGMTranslator_ContentCheck"
SKIP_DIRS = {"__pycache__"}


def add_tree(z, src, arc):
    for dp, dns, fns in os.walk(src):
        dns[:] = [d for d in dns if d not in SKIP_DIRS]
        for fn in fns:
            if fn.endswith(".pyc"):
                continue
            full = os.path.join(dp, fn)
            z.write(full, os.path.join(arc, os.path.relpath(full, src)).replace("\\", "/"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--python", required=True)
    ap.add_argument("--lib", required=True)
    ap.add_argument("--content-check", action="store_true", help="สร้างเวอร์ชันแยกที่มี 🛡 ตรวจเนื้อหาสุ่มเสี่ยง")
    a = ap.parse_args()
    top = TOP_CONTENT if a.content_check else TOP
    ver = re.search(r'^VERSION = "([^"]+)"', open(os.path.join(ROOT, "app", "server.py"), encoding="utf-8").read(), re.M)[1]
    os.makedirs(os.path.join(ROOT, "dist"), exist_ok=True)
    out = os.path.join(ROOT, "dist", top + ".zip")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        add_tree(z, os.path.join(ROOT, "app"), f"{top}/app")
        add_tree(z, a.python, f"{top}/python")
        add_tree(z, a.lib, f"{top}/lib")
        for fn in os.listdir(ROOT):
            if fn.endswith(".bat"):
                z.write(os.path.join(ROOT, fn), f"{top}/{fn}")
        if a.content_check:
            z.writestr(f"{top}/edition.json", '{"content_check": true}\n')
        readme = open(os.path.join(ROOT, "README_TH.txt"), encoding="utf-8-sig").read().replace("\r\n", "\n")
        z.writestr(f"{top}/README_TH.txt", "﻿" + readme.replace("\n", "\r\n"))
    print(f"v{ver} -> {out} ({os.path.getsize(out) / 1048576:.1f} MB)")


if __name__ == "__main__":
    main()
