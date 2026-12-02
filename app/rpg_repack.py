# -*- coding: utf-8 -*-
"""
รวมไฟล์เกม RPG Maker MV/MZ ที่แตกออกมา (มี package.json + www) กลับเป็นเกมที่เปิดเล่นได้

ลากโฟลเดอร์เกมมาวางบน REPACK_RPG.bat
  1) ถ้ามีโฟลเดอร์ texts_ชื่อเกม ที่แปลแล้ว จะใส่คำแปลเข้าไฟล์ที่แตกออกมาก่อน
  2) สร้างโฟลเดอร์ ชื่อเกม_TH ข้างโฟลเดอร์เกม:
       ชื่อเกม.exe + ไฟล์ NW.js + package.json + www (ฉบับแปล) + เซฟเดิม
  เกมต้นฉบับไม่ถูกแก้ไข เปิดเล่นฉบับแปลจาก ชื่อเกม_TH\\ชื่อเกม.exe
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import rpgmaker  # noqa: E402

TOOL_DIR = os.path.dirname(HERE)
CACHE_DIR = os.path.join(TOOL_DIR, "nwjs")
# NW.js รุ่นเดียวกับที่ RPG Maker MV 1.6 ใช้ (Node 9.x, 32 บิต) ทำงานกับเกม MV ได้ทุกเกม
# เกม MZ ใช้ JavaScript รุ่นใหม่ (เช่น ??= และ class field) ต้องใช้ NW.js ใหม่กว่า ไม่งั้นขึ้น SyntaxError
RUNTIMES = {
    "mv": ("0.29.4", "win-ia32"),
    "mz": ("0.55.0", "win-x64"),
}


def nw_name(kind: str) -> str:
    ver, flavor = RUNTIMES[kind]
    return f"nwjs-v{ver}-{flavor}"


def nw_urls(kind: str) -> list[str]:
    ver, _ = RUNTIMES[kind]
    name = nw_name(kind)
    return [f"https://dl.nwjs.io/v{ver}/{name}.zip",
            f"https://registry.npmmirror.com/-/binary/nwjs/v{ver}/{name}.zip"]


def is_mz(app_dir: str) -> bool:
    for js in (os.path.join(app_dir, "js"), os.path.join(app_dir, "www", "js")):
        if os.path.isfile(os.path.join(js, "rmmz_core.js")) or os.path.isfile(os.path.join(js, "rmmz_managers.js")):
            return True
    return False


def find_runtime_in_place(app_dir: str) -> str | None:
    """เกมที่แตกไฟล์ไว้แล้วและมี NW.js ของตัวเองอยู่ในโฟลเดอร์เดียวกัน -> คืนชื่อ exe"""
    for d in (app_dir, os.path.dirname(app_dir.rstrip("\\/"))):
        try:
            files = os.listdir(d)
        except OSError:
            continue
        if "nw.dll" in [f.lower() for f in files] and (
                d == app_dir or os.path.basename(app_dir.rstrip("\\/")) == "www"):
            exes = [f for f in files if f.lower().endswith(".exe") and not f.lower().startswith(("notification", "unins"))]
            if exes:
                return os.path.join(d, max(exes, key=lambda f: os.path.getsize(os.path.join(d, f))))
    return None
SKIP_COPY_EXT = (".bak", ".tmp")


def log(msg=""):
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        print(msg.encode("ascii", "replace").decode(), flush=True)


# ------------------------------------------------------------ หาไฟล์

def find_app_dir(root: str) -> str | None:
    """โฟลเดอร์ที่มี package.json และ www/data (ไฟล์ที่แตกออกมา)"""
    www = rpgmaker.find_rpg_www(root)
    if not www:
        return None
    parent = os.path.dirname(www)
    if os.path.basename(www) == "www" and os.path.isfile(os.path.join(parent, "package.json")):
        return parent
    if os.path.isfile(os.path.join(www, "package.json")):  # MZ: package.json อยู่ข้าง data
        return www
    return parent if os.path.basename(www) == "www" else www


def find_original_dir(root: str, app_dir: str) -> tuple[str | None, str | None]:
    """โฟลเดอร์เกมต้นฉบับ (มี nw.dll) และชื่อไฟล์ exe หลัก"""
    best = None
    for r, dirs, files in os.walk(root):
        if r.count(os.sep) - root.count(os.sep) > 3:
            dirs[:] = []
            continue
        if os.path.abspath(r).startswith(os.path.abspath(app_dir)):
            continue
        if r.endswith("_TH"):
            dirs[:] = []
            continue
        low = [f.lower() for f in files]
        if "nw.dll" in low:
            exes = [f for f in files if f.lower().endswith(".exe")]
            if exes:
                exe = max(exes, key=lambda f: os.path.getsize(os.path.join(r, f)))
                best = (r, exe)
                break
    return best if best else (None, None)


# ------------------------------------------------------------ NW.js

def get_nwjs(kind: str = "mv") -> str:
    """คืนโฟลเดอร์ NW.js (ดาวน์โหลดครั้งแรกครั้งเดียว เก็บไว้ในโฟลเดอร์ nwjs ของโปรแกรม)"""
    NW_NAME = nw_name(kind)
    NW_VERSION = RUNTIMES[kind][0]
    NW_URLS = nw_urls(kind)
    target = os.path.join(CACHE_DIR, NW_NAME)
    if os.path.isfile(os.path.join(target, "nw.exe")):
        return target
    os.makedirs(CACHE_DIR, exist_ok=True)
    zpath = os.path.join(CACHE_DIR, NW_NAME + ".zip")
    if not os.path.isfile(zpath):
        last = None
        for url in NW_URLS:
            try:
                log(f"ดาวน์โหลด NW.js {NW_VERSION} (ประมาณ 70 MB ครั้งแรกครั้งเดียว)")
                log(f"  จาก {url}")
                download(url, zpath + ".part")
                os.replace(zpath + ".part", zpath)
                break
            except Exception as e:  # noqa: BLE001
                last = e
                log(f"  ไม่สำเร็จ: {e}")
        else:
            raise SystemExit(
                f"ดาวน์โหลด NW.js ไม่ได้ ({last})\n"
                f"ให้ดาวน์โหลดเองจาก {NW_URLS[0]}\n"
                f"แล้ววางไฟล์ {NW_NAME}.zip ไว้ในโฟลเดอร์ {CACHE_DIR} แล้วลากเกมมาวางใหม่")
    log("แตกไฟล์ NW.js...")
    with zipfile.ZipFile(zpath) as z:
        z.extractall(CACHE_DIR)
    if not os.path.isfile(os.path.join(target, "nw.exe")):
        raise SystemExit(f"ไฟล์ {zpath} ไม่ถูกต้อง ลบทิ้งแล้วลองใหม่")
    return target


def download(url: str, dest: str) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        last = 0.0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if time.time() - last > 1:
                last = time.time()
                pct = f"{got * 100 // total}%" if total else ""
                log(f"  {got // (1 << 20)} MB {pct}")


# ------------------------------------------------------------ คัดลอก

def copy_tree(src: str, dst: str, skip_dirs=()) -> int:
    n = 0
    for r, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if os.path.join(r, d) not in skip_dirs]
        rel = os.path.relpath(r, src)
        out = os.path.join(dst, rel) if rel != "." else dst
        os.makedirs(out, exist_ok=True)
        for f in files:
            if f.endswith(SKIP_COPY_EXT):
                continue
            s = os.path.join(r, f)
            d = os.path.join(out, f)
            if os.path.isfile(d) and os.path.getsize(d) == os.path.getsize(s) \
                    and os.path.getmtime(d) >= os.path.getmtime(s):
                continue
            shutil.copy2(s, d)
            n += 1
    return n


def apply_translation(app_dir: str, game_name: str) -> None:
    """ถ้ามีโฟลเดอร์ texts_ ที่แปลแล้วของเกมนี้ ใส่คำแปลเข้าไฟล์ที่แตกออกมาก่อน"""
    cands = [c for c in os.listdir(TOOL_DIR) if c.startswith("texts_") and "_old_" not in c]
    cands.sort(key=lambda c: (c != f"texts_{game_name}", c))
    for cand in cands:
        d = os.path.join(TOOL_DIR, cand)
        mf = os.path.join(d, "_manifest.json")
        if not (cand.startswith("texts_") and os.path.isfile(mf)):
            continue
        try:
            with open(mf, encoding="utf-8") as f:
                m = json.load(f)
        except Exception:  # noqa: BLE001
            continue
        if m.get("engine") != "rpgmaker":
            continue
        if os.path.normcase(os.path.abspath(os.path.dirname(m["data_dir"]))) not in (
                os.path.normcase(os.path.abspath(app_dir)),) and \
                os.path.normcase(os.path.abspath(m["data_dir"])) != os.path.normcase(os.path.abspath(app_dir)):
            continue
        translated = os.path.isdir(os.path.join(d, "_original_ja")) or os.path.isfile(os.path.join(d, "_cache.json"))
        if not translated:
            continue
        log(f"ใส่คำแปลจาก {cand} เข้าไฟล์เกมก่อน...")
        from unity_text_tool import import_texts
        import_texts(d)
        log("")
        return
    log("(ไม่พบโฟลเดอร์คำแปลของเกมนี้ ใช้ไฟล์ที่แตกออกมาตามที่เป็นอยู่)\n")


def repack(root: str) -> None:
    root = os.path.abspath(root)
    app_dir = find_app_dir(root)
    if not app_dir:
        raise SystemExit("ไม่พบไฟล์เกมที่แตกออกมา (ต้องมีโฟลเดอร์ www\\data หรือ data\\System.json)")
    orig_dir, exe = find_original_dir(root, app_dir)
    game_name = os.path.splitext(exe)[0] if exe else os.path.basename(root.rstrip("\\/"))
    log(f"ไฟล์ที่แตกออกมา: {app_dir}")
    log(f"เกมต้นฉบับ: {os.path.join(orig_dir, exe) if orig_dir else '(ไม่พบ)'}\n")

    apply_translation(app_dir, game_name)

    in_place = find_runtime_in_place(app_dir)
    if in_place:
        # ไฟล์เกมไม่ได้แพ็กไว้ใน exe -> คำแปลถูกใส่ลงเกมเดิมแล้ว เปิดเล่นได้เลย ไม่ต้องสร้าง _TH
        stale = root.rstrip("\\/") + "_TH"
        log("\nเสร็จแล้ว!")
        log("เกมนี้ไม่ได้แพ็กไฟล์ไว้ใน .exe คำแปลจึงถูกใส่ลงในเกมเดิมโดยตรง (ไฟล์เดิมสำรองเป็น .bak)")
        log(f"เปิดเล่นได้ที่: {in_place}")
        if os.path.isdir(stale):
            log(f"(โฟลเดอร์ {os.path.basename(stale)} ที่สร้างไว้ก่อนหน้านี้ใช้ไม่ได้แล้ว ลบทิ้งได้)")
        return

    kind = "mz" if is_mz(app_dir) else "mv"
    nw = get_nwjs(kind)
    log(f"ใช้ NW.js {RUNTIMES[kind][0]} สำหรับเกม {kind.upper()}")
    base = orig_dir if orig_dir else root
    out = os.path.join(os.path.dirname(base.rstrip("\\/")), os.path.basename(base.rstrip("\\/")) + "_TH")
    if os.path.abspath(out).startswith(os.path.abspath(app_dir)):
        out = root.rstrip("\\/") + "_TH"
    log(f"สร้างเกมฉบับแปลที่: {out}")
    os.makedirs(out, exist_ok=True)

    # 1) NW.js runtime
    n = copy_tree(nw, out)
    exe_out = os.path.join(out, (game_name or "Game") + ".exe")
    shutil.copy2(os.path.join(nw, "nw.exe"), exe_out)
    nw_exe_copy = os.path.join(out, "nw.exe")
    if os.path.isfile(nw_exe_copy):
        os.remove(nw_exe_copy)
    log(f"  NW.js: {n} ไฟล์")

    # 2) ไฟล์เกม (package.json + www) จากที่แตกออกมา ไม่เอาไฟล์ runtime เก่า
    runtime_skip = {"locales", "swiftshader"}
    n = 0
    for item in os.listdir(app_dir):
        s = os.path.join(app_dir, item)
        if item in runtime_skip or item.lower().endswith((".pak", ".dat", ".bin", ".dll", ".exe")):
            continue
        if os.path.isdir(s):
            n += copy_tree(s, os.path.join(out, item))
        elif not item.endswith(SKIP_COPY_EXT):
            shutil.copy2(s, os.path.join(out, item))
            n += 1
    log(f"  ไฟล์เกม: {n} ไฟล์")

    # 3) เซฟและไฟล์อื่นๆ ของเกมต้นฉบับ (readme, รูปคู่มือ, www/save)
    if orig_dir:
        n = 0
        for item in os.listdir(orig_dir):
            s = os.path.join(orig_dir, item)
            low = item.lower()
            if low.endswith((".exe", ".dll", ".pak", ".dat", ".bin")) or item in runtime_skip:
                continue
            d = os.path.join(out, item)
            if os.path.isdir(s):
                n += copy_tree(s, d)
            elif not os.path.exists(d):
                shutil.copy2(s, d)
                n += 1
        log(f"  เซฟ/ไฟล์อื่นจากเกมเดิม: {n} ไฟล์")

    # MV: package.json ต้องชี้ไป www/index.html
    pj = os.path.join(out, "package.json")
    if os.path.isfile(pj):
        try:
            with open(pj, encoding="utf-8-sig") as f:
                data = json.load(f)
            if not data.get("name"):
                data["name"] = "rpg-game"
                with open(pj, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception:  # noqa: BLE001
            pass

    log("\nเสร็จแล้ว!")
    log(f"เปิดเล่นฉบับแปลได้ที่: {exe_out}")
    log("(เกมต้นฉบับไม่ถูกแตะ ถ้าแก้คำแปลใหม่ ให้ลากโฟลเดอร์เกมมาวางบน REPACK_RPG.bat อีกครั้ง)")


def main() -> int:
    log("=== รวมไฟล์เกม RPG Maker กลับเป็นเกมที่เล่นได้ ===")
    args = [a for a in sys.argv[1:] if a.strip()]
    if not args:
        log("ลากโฟลเดอร์เกมมาวางในหน้าต่างนี้ แล้วกด Enter:")
        try:
            args = [input("> ").strip().strip('"')]
        except EOFError:
            return 1
    try:
        t = time.time()
        repack(args[0].strip('"'))
        log(f"(ใช้เวลา {time.time() - t:.0f} วินาที)")
        return 0
    except SystemExit as e:
        log(f"\n[ผิดพลาด] {e}")
    except Exception:  # noqa: BLE001
        import traceback
        log("\n[ผิดพลาด]\n" + traceback.format_exc())
    return 1


if __name__ == "__main__":
    sys.exit(main())
