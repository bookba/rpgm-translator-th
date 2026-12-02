# -*- coding: utf-8 -*-
"""รองรับเกม RPG Maker MV / MZ (www/data/*.json และ js/plugins/*.js)"""
from __future__ import annotations

import json
import os
import re
import shutil
import time

BACKUP_EXT = ".bak"
MANIFEST = "_manifest.json"

# ตัวอักษรญี่ปุ่น/จีน/เกาหลี -> ใช้ตัดสินว่า string ใน JS เป็นข้อความที่ผู้เล่นเห็น
CJK_RE = re.compile(r"[぀-ヿ㐀-䶿一-鿿가-힯！-ﾟ　-〿]")
LETTER_RE = re.compile(r"[^\W\d_]")

SKIP_DATA = {"Animations.json", "Tilesets.json", "MapInfos.json"}
DB_FIELDS = {
    "Actors.json": ["name", "nickname", "profile"],
    "Classes.json": ["name"],
    "Skills.json": ["name", "description", "message1", "message2"],
    "Items.json": ["name", "description"],
    "Weapons.json": ["name", "description"],
    "Armors.json": ["name", "description"],
    "Enemies.json": ["name"],
    "States.json": ["name", "message1", "message2", "message3", "message4"],
    "Troops.json": [],
}


# ------------------------------------------------------------ การหาเกม

def find_rpg_www(path: str) -> str | None:
    """หาโฟลเดอร์ที่มี data/System.json (MV: www/, MZ: โฟลเดอร์เกม) ลึกไม่เกิน 4 ชั้น"""
    best = None
    base_depth = path.rstrip("\\/").count(os.sep)
    for root, dirs, files in os.walk(path):
        depth = root.count(os.sep) - base_depth
        if depth > 4:
            dirs[:] = []
            continue
        dirs[:] = [d for d in dirs if d not in ("node_modules", "save", "img", "audio", "movies", "locales",
                                                "translation_export") and not d.endswith("_TH")]
        if os.path.basename(root) == "data" and "System.json" in files:
            cand = os.path.dirname(root)
            if best is None or cand.count(os.sep) < best.count(os.sep):
                best = cand
    return best


def looks_like_packed_rpg(path: str) -> bool:
    """เกม RPG Maker MV/MZ ที่ถูกแพ็กรวมไว้ใน exe (มี nw.dll แต่ไม่มี data)"""
    for root, dirs, files in os.walk(path):
        if root.count(os.sep) - path.count(os.sep) > 2:
            dirs[:] = []
        low = {f.lower() for f in files}
        if "nw.dll" in low or "nw_elf.dll" in low:
            return True
    return False


# ------------------------------------------------------------ JS string literals

def js_string_literals(src: str):
    """คืนค่า (start, end, quote, content) ของ string literal ใน JS (ข้าม comment / regex)"""
    i, n = 0, len(src)
    prev = ""  # ตัวอักษรที่ไม่ใช่ช่องว่างตัวก่อนหน้า
    while i < n:
        c = src[i]
        if c in " \t\r\n":
            i += 1
            continue
        if c == "/" and i + 1 < n and src[i + 1] == "/":
            j = src.find("\n", i)
            i = n if j < 0 else j
            continue
        if c == "/" and i + 1 < n and src[i + 1] == "*":
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c == "/" and (prev == "" or prev in "(,=:[!&|?{};+-*%<>~^"):
            # regex literal
            j = i + 1
            in_cls = False
            while j < n and src[j] != "\n":
                if src[j] == "\\":
                    j += 2
                    continue
                if src[j] == "[":
                    in_cls = True
                elif src[j] == "]":
                    in_cls = False
                elif src[j] == "/" and not in_cls:
                    break
                j += 1
            i = j + 1
            prev = "/"
            continue
        if c in "'\"`":
            j = i + 1
            while j < n:
                if src[j] == "\\":
                    j += 2
                    continue
                if src[j] == c:
                    break
                if src[j] == "\n" and c != "`":
                    break
                j += 1
            yield i, j + 1, c, src[i + 1:j]
            i = j + 1
            prev = c
            continue
        prev = c
        i += 1


def js_translatable(src: str, start: int, end: int, quote: str, content: str) -> bool:
    if not CJK_RE.search(content):
        return False
    if quote == "`" and "${" in content:
        return False
    # ข้าม key ของ object เช่น { "ชื่อ": ... }
    before = src[:start].rstrip()[-1:]
    after = src[end:].lstrip()[:1]
    if after == ":" and before in ("{", ","):
        return False
    return True


def js_escape(text: str, quote: str) -> str:
    """แปลงข้อความที่ผู้ใช้แก้ให้เป็นเนื้อ string ใน JS (คงรูป \\n \\C[1] ที่ผู้ใช้พิมพ์ไว้)"""
    out = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            if i + 1 < len(text) and text[i + 1] != "\n":
                out.append(text[i:i + 2])
                i += 2
                continue
            out.append("\\\\")  # \ ตัวเดียวท้ายข้อความ จะไปกินเครื่องหมายคำพูดปิด
            i += 1
            continue
        if quote == "`" and ch == "$" and text[i + 1:i + 2] == "{":
            out.append("\\$")
        elif ch == quote:
            out.append("\\" + quote)
        elif ch == "\n" and quote != "`":
            out.append("\\n")
        elif ch == "\r":
            pass
        else:
            out.append(ch)
        i += 1
    return "".join(out)


# ------------------------------------------------------------ event lists

def iter_event_lists(fname: str, data):
    """คืนค่า (path, list, label) ของรายการคำสั่ง event ทุกอัน"""
    if fname.startswith("Map") and isinstance(data, dict):
        for ei, ev in enumerate(data.get("events") or []):
            if not ev:
                continue
            for pi, page in enumerate(ev.get("pages") or []):
                yield ["events", ei, "pages", pi, "list"], page.get("list") or [], f"EV{ei:03d} {ev.get('name', '')} p{pi + 1}"
    elif fname == "CommonEvents.json":
        for ci, ce in enumerate(data):
            if ce:
                yield [ci, "list"], ce.get("list") or [], f"CE{ci:03d} {ce.get('name', '')}"
    elif is_scenario(fname, data):
        # Saba_SimpleScenario: data/Scenario.json = {ชื่อฉาก: [คำสั่ง event]} บทพูดหลักของเกมอยู่ที่นี่
        for sid, lst in data.items():
            if isinstance(lst, list):
                yield [sid], lst, f"{sid}"
    elif fname == "Troops.json":
        for ti, tr in enumerate(data):
            if not tr:
                continue
            for pi, page in enumerate(tr.get("pages") or []):
                yield [ti, "pages", pi, "list"], page.get("list") or [], f"Troop{ti:03d} p{pi + 1}"


def is_scenario(fname: str, data) -> bool:
    if fname != "Scenario.json" or not isinstance(data, dict):
        return False
    for v in list(data.values())[:20]:
        if isinstance(v, list) and v and isinstance(v[0], dict) and "code" in v[0]:
            return True
    return False


# คำสั่งปลั๊กอิน (356) ที่มีชื่อผู้พูดเป็นข้อความ: แปลชื่อครั้งเดียว ใส่ให้ทุกที่ที่ใช้ชื่อนั้น
PLUGIN_NAME_CMDS = ("Tachie showName ",)


def get_at(tree, path):
    for p in path:
        tree = tree[p]
    return tree


def set_at(tree, path, value):
    for p in path[:-1]:
        tree = tree[p]
    tree[path[-1]] = value


def ok_text(s) -> bool:
    return isinstance(s, str) and s.strip() != "" and bool(LETTER_RE.search(s) or CJK_RE.search(s))


def extract_json(fname: str, data) -> list[dict]:
    entries: list[dict] = []

    def add(loc, text, label):
        entries.append({"loc": loc, "text": text, "label": label})

    # ฐานข้อมูล
    if fname in DB_FIELDS:
        for idx, item in enumerate(data):
            if not item:
                continue
            for f in DB_FIELDS[fname]:
                if ok_text(item.get(f)):
                    add({"t": "field", "path": [idx, f]}, item[f], f"{fname[:-5]} #{idx} {f}")
    if fname == "System.json":
        for f in ("gameTitle", "currencyUnit"):
            if ok_text(data.get(f)):
                add({"t": "field", "path": [f]}, data[f], f"System {f}")
        for f in ("armorTypes", "elements", "equipTypes", "skillTypes", "weaponTypes"):
            for i, s in enumerate(data.get(f) or []):
                if ok_text(s):
                    add({"t": "field", "path": [f, i]}, s, f"System {f}[{i}]")
        terms = data.get("terms") or {}
        for f in ("basic", "commands", "params"):
            for i, s in enumerate(terms.get(f) or []):
                if ok_text(s):
                    add({"t": "field", "path": ["terms", f, i]}, s, f"System terms.{f}[{i}]")
        for k, s in (terms.get("messages") or {}).items():
            if ok_text(s):
                add({"t": "field", "path": ["terms", "messages", k]}, s, f"System terms.messages.{k}")
    if fname.startswith("Map") and isinstance(data, dict) and ok_text(data.get("displayName")):
        add({"t": "field", "path": ["displayName"]}, data["displayName"], "ชื่อแผนที่")

    # คำสั่ง event
    seen_names: set = set()
    for lpath, lst, elabel in iter_event_lists(fname, data):
        k = 0
        face = ""
        while k < len(lst):
            cmd = lst[k]
            code = cmd.get("code")
            params = cmd.get("parameters") or []
            if code == 101:
                face = params[0] if params and isinstance(params[0], str) else ""
                if len(params) > 4 and ok_text(params[4]):  # MZ ชื่อผู้พูด
                    add({"t": "param", "list": lpath, "i": k, "p": 4}, params[4], f"{elabel} ชื่อผู้พูด")
            if code == 356 and params and isinstance(params[0], str):
                for pre in PLUGIN_NAME_CMDS:
                    if params[0].startswith(pre):
                        nm = params[0][len(pre):]
                        if ok_text(nm) and ok_text(re.sub(r"\\[A-Za-z]+\[\d*\]", "", nm)) and (pre, nm) not in seen_names:
                            seen_names.add((pre, nm))
                            add({"t": "plugname", "pre": pre, "name": nm}, nm, f"ชื่อผู้พูด ({pre.strip()})")
            if code in (401, 405):
                j = k
                lines = []
                while j < len(lst) and lst[j].get("code") == code and lst[j].get("indent") == cmd.get("indent"):
                    ln = (lst[j].get("parameters") or [""])[0]
                    lines.append(ln.rstrip("\r") if isinstance(ln, str) else ln)
                    j += 1
                text = "\n".join(lines)
                real = "\n".join(x for x in lines if not (isinstance(x, str) and x.lstrip().startswith("//")))
                if ok_text(text) and ok_text(real):  # กล่องที่มีแต่คอมเมนต์ // ของผู้สร้าง ไม่ต้องแปล
                    who = f" [{face}]" if code == 401 and face else ""
                    add({"t": "msg", "list": lpath, "i": k, "c": j - k, "code": code}, text,
                        f"{elabel}{who}" + (" (ข้อความเลื่อน)" if code == 405 else ""))
                k = j
                continue
            if code == 102 and params and isinstance(params[0], list):
                for ci, s in enumerate(params[0]):
                    if ok_text(s):
                        add({"t": "choice", "list": lpath, "i": k, "ci": ci}, s, f"{elabel} ตัวเลือก {ci + 1}")
            if code in (320, 324, 325) and len(params) > 1 and ok_text(params[1]):
                what = {320: "เปลี่ยนชื่อ", 324: "เปลี่ยนฉายา", 325: "เปลี่ยนโปรไฟล์"}[code]
                add({"t": "param", "list": lpath, "i": k, "p": 1}, params[1], f"{elabel} {what}")
            if code in (355, 655) and params and isinstance(params[0], str):
                line = params[0]
                for s, e, q, content in js_string_literals(line):
                    if js_translatable(line, s, e, q, content):
                        add({"t": "script", "list": lpath, "i": k, "s": s, "e": e, "q": q}, content,
                            f"{elabel} สคริปต์")
            k += 1
    return entries


def apply_json(data, edits: list[tuple[dict, str]], fit_cfg: dict | None = None, stats: dict | None = None,
               fname: str | None = None) -> int:
    """ใส่ข้อความกลับ: แก้ที่ไม่เลื่อน index ก่อน แล้วค่อยแก้ข้อความ (msg) จากท้ายไปหน้า
    fit_cfg: ตั้งค่าจัดข้อความให้พอดีกล่อง (fit.resolve) ถ้าให้มา จะตัดบรรทัด / แบ่งกล่องข้อความใหม่ให้"""
    if fit_cfg and fit_cfg.get("enabled"):
        import fit
    else:
        fit_cfg = None
    if stats is None:
        stats = {}
    stats.setdefault("wrapped", 0)
    stats.setdefault("split", 0)
    applied = 0
    msg_edits = []
    script_edits: dict[tuple, list] = {}
    for loc, new in edits:
        t = loc["t"]
        if t == "field":
            if fit_cfg and loc["path"] and loc["path"][-1] in ("description", "profile"):
                m = fit.Metrics(fit_cfg["font_size"], fit_cfg["outline"])
                try:
                    lines = fit.fit_lines(new, fit_cfg["w_scroll"] * fit.SAFETY, m)
                except Exception:  # noqa: BLE001
                    lines = new.split("\n")
                if len(lines) != len(new.split("\n")):
                    stats["wrapped"] += 1
                new = "\n".join(lines)
            set_at(data, loc["path"], new)
            applied += 1
        elif t == "param":
            lst = get_at(data, loc["list"])
            lst[loc["i"]]["parameters"][loc["p"]] = new
            applied += 1
        elif t == "choice":
            lst = get_at(data, loc["list"])
            cmd = lst[loc["i"]]
            old = cmd["parameters"][0][loc["ci"]]
            cmd["parameters"][0][loc["ci"]] = new
            # คำสั่ง "เมื่อเลือก [xxx]" (402) ต้องเปลี่ยนตาม
            ind = cmd.get("indent")
            for c2 in lst[loc["i"] + 1:]:
                if c2.get("indent") == ind and c2.get("code") == 404:
                    break
                if c2.get("indent") == ind and c2.get("code") == 402 and c2["parameters"][0] == loc["ci"] \
                        and c2["parameters"][1] == old:
                    c2["parameters"][1] = new
            applied += 1
        elif t == "plugname":
            want = loc["pre"] + loc["name"]
            for _lp, lst, _lb in iter_event_lists(fname or "", data):
                for c2 in lst:
                    if c2.get("code") == 356 and (c2.get("parameters") or [None])[0] == want:
                        c2["parameters"][0] = loc["pre"] + new
            applied += 1
        elif t == "script":
            script_edits.setdefault((tuple(loc["list"]), loc["i"]), []).append((loc, new))
        elif t == "msg":
            msg_edits.append((loc, new))
    for (lpath, i), items in script_edits.items():
        cmd = get_at(data, list(lpath))[i]
        line = cmd["parameters"][0]
        for loc, new in sorted(items, key=lambda x: -x[0]["s"]):
            q = loc["q"]
            line = line[:loc["s"]] + q + js_escape(new, q) + q + line[loc["e"]:]
            applied += 1
        cmd["parameters"][0] = line
    # เรียงจาก index มากไปน้อยในแต่ละ list เพื่อไม่ให้ index เลื่อน
    msg_edits.sort(key=lambda x: (json.dumps(x[0]["list"]), -x[0]["i"]))
    for loc, new in msg_edits:
        lst = get_at(data, loc["list"])
        i, c = loc["i"], loc["c"]
        indent = lst[i].get("indent", 0)
        head = lst[i - 1] if i > 0 and lst[i - 1].get("code") == 101 and loc["code"] == 401 else None
        if fit_cfg:
            face = bool(head and head["parameters"] and head["parameters"][0]) if head else False
            try:
                boxes = fit.fit_msg_for(fit_cfg, new, face, scroll=loc["code"] == 405)
            except Exception:  # noqa: BLE001  จัดไม่ได้ ใช้ข้อความตามที่แปลไว้
                stats["fit_errors"] = stats.get("fit_errors", 0) + 1
                boxes = [new.split("\n")]
            if head is None and len(boxes) > 1:  # ไม่รู้หัวกล่อง แบ่งกล่องไม่ได้ เกมจะขึ้นหน้าใหม่เอง
                boxes = [[ln for b in boxes for ln in b]]
            if sum(len(b) for b in boxes) != len(new.split("\n")):
                stats["wrapped"] += 1
        else:
            boxes = [new.split("\n")]
        new_cmds = []
        for bi, lines in enumerate(boxes):
            if bi > 0:
                stats["split"] += 1
                new_cmds.append(json.loads(json.dumps(head)))  # กล่องใหม่ หน้า/ชื่อ/ตำแหน่งเดิม
            new_cmds.extend({"code": loc["code"], "indent": indent, "parameters": [ln]} for ln in lines)
        lst[i:i + c] = new_cmds
        applied += 1
    return applied


def guard_existing(out_dir: str) -> bool:
    """ห้ามดึงข้อความทับโฟลเดอร์ที่แก้/แปลไปแล้ว (กันลากโฟลเดอร์เกมผิดตอนจะใส่กลับ)"""
    if not os.path.isfile(os.path.join(out_dir, MANIFEST)):
        return False
    worked = os.path.isdir(os.path.join(out_dir, "_original_ja")) or os.path.isfile(os.path.join(out_dir, "_cache.json"))
    return bool(worked and os.environ.get("UTT_FORCE_EXPORT") != "1")


# ------------------------------------------------------------ export / import

def src_of(fp: str) -> str:
    return fp + BACKUP_EXT if os.path.isfile(fp + BACKUP_EXT) else fp


def read_text_file(fp: str) -> tuple[str, bool]:
    with open(fp, "rb") as f:
        raw = f.read()
    bom = raw.startswith(b"\xef\xbb\xbf")
    return raw.decode("utf-8-sig"), bom


def list_targets(www: str):
    data_dir = os.path.join(www, "data")
    for f in sorted(os.listdir(data_dir)):
        if f.endswith(".json") and f not in SKIP_DATA:
            yield os.path.join("data", f)
    pdir = os.path.join(www, "js", "plugins")
    if os.path.isdir(pdir):
        for f in sorted(os.listdir(pdir)):
            if f.endswith(".js"):
                yield os.path.join("js", "plugins", f)


def extract_target(www: str, rel: str) -> list[dict]:
    fp = os.path.join(www, rel)
    text, _ = read_text_file(src_of(fp))
    if rel.endswith(".json"):
        data = json.loads(text)
        return extract_json(os.path.basename(rel), data)
    entries = []
    for s, e, q, content in js_string_literals(text):
        if js_translatable(text, s, e, q, content):
            line = text.count("\n", 0, s) + 1
            entries.append({"loc": {"t": "js", "s": s, "e": e, "q": q}, "text": content,
                            "label": f"{os.path.basename(rel)} บรรทัด {line}"})
    return entries


def export_rpg(www: str, game_root: str, out_base: str, log, write_txt, rel_to_txt_name, sha1) -> str:
    game_name = os.path.basename(game_root.rstrip("\\/")) or "game"
    out_dir = os.path.join(out_base, f"texts_{game_name}")
    log("ชนิดเกม: RPG Maker MV/MZ")
    log(f"โฟลเดอร์ข้อมูลเกม: {www}")
    log(f"จะบันทึกข้อความไว้ที่: {out_dir}")
    if guard_existing(out_dir):
        log(f"พบโฟลเดอร์ {os.path.basename(out_dir)} ที่แปลไว้แล้ว -> ใส่คำแปลกลับเข้าเกมให้เลย")
        log("(ถ้าอยากดึงข้อความใหม่จริงๆ ให้ย้ายหรือเปลี่ยนชื่อโฟลเดอร์นั้นก่อน)\n")
        from unity_text_tool import import_texts
        import_texts(out_dir)
        return out_dir
    if os.path.isdir(out_dir) and os.path.isfile(os.path.join(out_dir, MANIFEST)):
        old = out_dir + "_old_" + time.strftime("%Y%m%d_%H%M%S")
        shutil.move(out_dir, old)
        log(f"  มีโฟลเดอร์ข้อความเดิมอยู่แล้ว ย้ายไปเป็น {os.path.basename(old)}")
    os.makedirs(out_dir, exist_ok=True)
    manifest = {"engine": "rpgmaker", "game_root": game_root, "data_dir": www, "files": {}}
    total = 0
    targets = list(list_targets(www))
    for i, rel in enumerate(targets, 1):
        try:
            ents = extract_target(www, rel)
        except Exception as e:  # noqa: BLE001
            log(f"[{i}/{len(targets)}] {rel}: ข้าม (อ่านไม่ได้: {e})")
            continue
        if not ents:
            continue
        for n, e in enumerate(ents, 1):
            e["n"] = n
            e["field"] = e["loc"]["t"]
            e["hint"] = None
        txt_name = rel_to_txt_name(rel)
        write_txt(os.path.join(out_dir, txt_name), ents, rel)
        manifest["files"][txt_name] = {
            "rel": rel,
            "entries": {str(e["n"]): {"loc": e["loc"], "h": sha1(e["text"])} for e in ents},
        }
        total += len(ents)
        log(f"[{i}/{len(targets)}] {rel}: {len(ents)} รายการ -> {txt_name}")
    with open(os.path.join(out_dir, MANIFEST), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    log(f"\nเสร็จแล้ว ดึงข้อความได้ทั้งหมด {total} รายการ จาก {len(manifest['files'])} ไฟล์")
    log(f"แก้ไขไฟล์ .txt ใน {out_dir}")
    log("แล้วลากโฟลเดอร์นั้นกลับมาวางบน DROP_HERE.bat เพื่อใส่กลับเข้าเกม")
    return out_dir


def import_rpg(text_dir: str, manifest: dict, only_files, log, parse_txt, sha1) -> None:
    www = manifest["data_dir"]
    if not os.path.isdir(www):
        raise SystemExit(f"ไม่พบโฟลเดอร์เกม: {www}\n(ถ้าย้ายเกมไป ให้แก้ค่า data_dir ใน {MANIFEST})")
    log(f"ใส่ข้อความกลับเข้าเกม: {www}\n")
    files_changed = 0
    total = 0
    for txt_name, info in manifest["files"].items():
        if only_files and txt_name not in only_files:
            continue
        txt_path = os.path.join(text_dir, txt_name)
        if not os.path.isfile(txt_path):
            continue
        texts = parse_txt(txt_path)
        edits = []
        for key, ent in info["entries"].items():
            n = int(key)
            if n not in texts:
                log(f"  [เตือน] {txt_name}: หาหัวข้อ <<<{n:05d}>>> ไม่เจอ (ใช้ข้อความเดิม)")
                continue
            if sha1(texts[n]) != ent["h"]:
                edits.append((ent["loc"], texts[n]))
        rel = info["rel"]
        fp = os.path.join(www, rel)
        backup = fp + BACKUP_EXT
        if not edits and not os.path.isfile(backup):
            continue
        if not os.path.isfile(backup):
            shutil.copy2(fp, backup)
        if not edits:
            shutil.copy2(backup, fp)
            log(f"{rel}: ไม่มีข้อความที่ถูกแก้ คืนค่าเป็นไฟล์ต้นฉบับ")
            continue
        text, bom = read_text_file(backup)
        if rel.endswith(".json"):
            data = json.loads(text)
            applied = apply_json(data, edits, fname=os.path.basename(rel))
            out = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        else:
            applied = 0
            out = text
            for loc, new in sorted(edits, key=lambda x: -x[0]["s"]):
                q = loc["q"]
                out = out[:loc["s"]] + q + js_escape(new, q) + q + out[loc["e"]:]
                applied += 1
        tmp = fp + ".tmp"
        with open(tmp, "w", encoding="utf-8-sig" if bom else "utf-8", newline="") as f:
            f.write(out)
        os.replace(tmp, fp)
        files_changed += 1
        total += applied
        log(f"{rel}: แก้ {applied} รายการ (ไฟล์เดิมสำรองไว้เป็น {os.path.basename(backup)})")
    log(f"\nเสร็จแล้ว แก้ไข {total} ข้อความ ใน {files_changed} ไฟล์")
