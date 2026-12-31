# -*- coding: utf-8 -*-
"""เซิร์ฟเวอร์ภายในเครื่อง (127.0.0.1) ที่หน้าจอโปรแกรมคุยด้วย"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import content as content_check
import core
import rpgmaker

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL_DIR = os.path.dirname(HERE)
UI_DIR = os.path.join(HERE, "ui")
SETTINGS = os.path.join(TOOL_DIR, "settings.json")
VERSION = "1.14.0"
IS_WIN = os.name == "nt"
CONTENT_EDITION = content_check.is_edition()  # เวอร์ชันแยก (มี edition.json) ต่างจากปกติแค่ป้ายชื่อ

STATE = {
    "project": None,        # core.Project
    "window": None,         # pywebview window (ถ้ามี)
    "mode": "browser",
    "last_seen": time.time(),
    "pending_open": None,   # path ที่ลากมาวางบนไฟล์ .bat
    "token": __import__("secrets").token_hex(16),  # กันเว็บอื่นเรียก API ของเครื่องเรา
}
JOB = {"running": False, "name": "", "log": [], "progress": [0, 0], "result": None, "error": None, "cancel": False,
       "changes": [], "issues": [], "fatal": None, "active": ""}
JOB_LOCK = threading.Lock()
SETTINGS_LOCK = threading.RLock()
MIME = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
        ".ttf": "font/ttf", ".ico": "image/x-icon"}


# ------------------------------------------------------------ settings

def load_settings() -> dict:
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {}


def llm_cfg(s: dict, provider: str | None = None) -> dict:
    prov = provider or s.get("llm_provider") or "ollama"
    d = dict((s.get("llm") or {}).get(prov) or {})
    d["provider"] = prov
    return d


def llm_chain(s: dict) -> list[dict]:
    """ตัวหลัก + API สำรองตามลำดับที่ตั้งไว้"""
    prim = s.get("llm_provider") or "ollama"
    return [llm_cfg(s, prim)] + [llm_cfg(s, pid) for pid in (s.get("llm_fallback") or []) if pid != prim]


def mask(key: str) -> str:
    return (key[:5] + "•" * 8 + key[-4:]) if len(key) > 12 else ("•" * 8 if key else "")


def save_settings(s: dict) -> None:
    try:
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False, indent=1)
    except OSError:
        pass


def add_recent(p: "core.Project") -> None:
    with SETTINGS_LOCK:
        _add_recent(p)


def _add_recent(p) -> None:
    s = load_settings()
    rec = [r for r in s.get("recent", []) if os.path.normcase(r["path"]) != os.path.normcase(p.root)]
    rec.insert(0, {"path": p.root, "title": p.title, "time": time.strftime("%Y-%m-%d %H:%M")})
    s["recent"] = rec[:12]
    save_settings(s)


# ------------------------------------------------------------ งานเบื้องหลัง

def job_log(msg: str = "") -> None:
    with JOB_LOCK:
        JOB["log"].append(str(msg))
        if len(JOB["log"]) > 3000:
            del JOB["log"][:1000]


def start_job(name: str, fn) -> bool:
    with JOB_LOCK:
        if JOB["running"]:
            return False
        JOB.update(running=True, name=name, log=[], progress=[0, 0], result=None, error=None, cancel=False,
                   changes=[], issues=[], fatal=None, active="")

    def run():
        try:
            res = fn()
            with JOB_LOCK:
                JOB["result"] = res
        except SystemExit as e:
            job_log(f"[ผิดพลาด] {e}")
            with JOB_LOCK:
                JOB["error"] = str(e)
        except Exception as e:  # noqa: BLE001
            job_log("[ผิดพลาด] " + traceback.format_exc())
            with JOB_LOCK:
                JOB["error"] = str(e)
        finally:
            with JOB_LOCK:
                JOB["running"] = False

    threading.Thread(target=run, daemon=True).start()
    return True


def job_apply():
    p: core.Project = STATE["project"]
    job_log("ใส่คำแปลลงไฟล์เกม...")
    res = p.apply_to_game(job_log)
    import rpg_repack
    in_place = rpg_repack.find_runtime_in_place(p.app_dir)
    if in_place:
        job_log("")
        job_log("เกมนี้ไม่ได้แพ็กไฟล์ไว้ใน .exe คำแปลถูกใส่ลงเกมเดิมโดยตรงแล้ว")
        job_log(f"เปิดเล่นได้ที่: {in_place}")
        check_thai_fix(in_place)
        res["play"] = in_place
        return res
    exe = find_th_exe(p)
    has_orig = rpg_repack.find_original_dir(p.root, p.app_dir)[0] is not None
    if has_orig or exe:
        job_log("")
        job_log("เกมนี้เป็นเกมที่แพ็กไว้ใน .exe -> สร้างเกมฉบับแปล (โฟลเดอร์ _TH)")
        res.update(job_repack_inner())
    else:
        job_log("")
        job_log("ไม่พบตัวรันเกม (nw.dll) ในโฟลเดอร์นี้ ถ้าเกมถูกแพ็กไว้ใน exe ให้กด 'สร้างเกมฉบับแปล (_TH)'")
    return res


def find_th_exe(p) -> str | None:
    cands = [p.root.rstrip("\\/") + "_TH"]
    try:
        import rpg_repack
        orig, _exe = rpg_repack.find_original_dir(p.root, p.app_dir)
        if orig:
            cands.insert(0, orig.rstrip("\\/") + "_TH")
    except Exception:  # noqa: BLE001
        pass
    for d in cands:
        if os.path.isdir(d):
            exes = [f for f in os.listdir(d) if f.lower().endswith(".exe") and f.lower() != "nw.exe"
                    and not f.lower().startswith(("notification", "unins", "nwjc", "chromedriver", "payload"))]
            if exes:
                return os.path.join(d, max(exes, key=lambda f: os.path.getsize(os.path.join(d, f))))
    return None


def job_repack_inner():
    import rpg_repack
    p: core.Project = STATE["project"]
    rpg_repack.log = job_log
    rpg_repack.apply_translation = lambda *a, **k: None
    rpg_repack.SKIP_COPY_EXT = (".bak", ".tmp", core.PROJECT_FILE, core.PROJECT_FILE + ".tmp", content_check.CONTENT_FILE)
    rpg_repack.repack(p.root)
    exe = find_th_exe(p) or rpg_repack.find_runtime_in_place(p.app_dir)
    check_thai_fix(exe)
    return {"play": exe}


def check_thai_fix(play):
    """บอกใน log ว่าเกมที่จะเปิดเล่น มีตัวแก้ภาษาไทยจริงไหม"""
    if not play:
        return
    d = play if os.path.isdir(play) else os.path.dirname(play)
    for js in (os.path.join(d, "www", "js"), os.path.join(d, "js")):
        pj = os.path.join(js, "plugins.js")
        if os.path.isfile(pj):
            with open(pj, encoding="utf-8-sig", errors="replace") as f:
                ok = "RPGMTR_ThaiFix" in f.read()
            ok = ok and os.path.isfile(os.path.join(js, "plugins", "RPGMTR_ThaiFix.js"))
            if ok:
                job_log(f"✔ ตัวแก้ภาษาไทยอยู่ในเกมที่จะเปิดแล้ว ({pj}) · เปิดเกมแล้วชื่อหน้าต่างจะมี [TH] ต่อท้าย")
            else:
                job_log(f"⚠ เกมที่จะเปิด ({d}) ยังไม่มีตัวแก้ภาษาไทย RPGMTR_ThaiFix")
            return
    job_log(f"⚠ หา js/plugins.js ของเกมที่จะเปิดไม่เจอ ({d})")


def job_repack():
    p: core.Project = STATE["project"]
    p.apply_to_game(job_log)
    return job_repack_inner()


def scene_name(p, e) -> str:
    g = next((x for x in p.groups if x["id"] == e["group"]), None)
    gname = g["name"] if g else e["group"]
    return f"{gname} › {e.get('sub')}" if e.get("sub") else gname


def job_translate(ids, engine="google", overwrite=False):
    import mt
    import translate
    p: core.Project = STATE["project"]
    translate.SRC_LANG = "auto"
    ents = [p.entries[i] for i in ids if 0 <= i < len(p.entries)]
    if not overwrite:
        ents = [e for e in ents if not p.tr.get(e["key"])]
    ents = [e for e in ents if translate.needs_translation(e["text"])]
    # ชื่อตัวละครที่จำไว้ + ชื่อที่แปลในหมวดตัวละคร ใช้ให้ชื่อตรงกันทุกที่
    gloss = p.glossary_pairs()
    terms = p.terms()
    hints = p.term_hints(terms)
    # ข้อความที่มีแต่คำที่กำหนดคำแปลไว้ (เช่นช่องชื่อ) ใส่คำแปลให้เลย ไม่ต้องส่งเครื่องแปล
    filled = {}
    for e in ents:
        f = terms.fill(e["text"])
        if f is not None:
            filled[e["id"]] = f
    if filled:
        p.set_tr(filled, "gloss")
        p.save()
        with JOB_LOCK:
            JOB["changes"].extend([k, v] for k, v in filled.items())
        ents = [e for e in ents if e["id"] not in filled]
    # แบ่งเป็นฉาก (กลุ่ม + event/หมวดย่อย) ตามลำดับเกม
    scenes: list[tuple[str, list]] = []
    for e in ents:
        sn = scene_name(p, e)
        if not scenes or scenes[-1][0] != sn:
            scenes.append((sn, []))
        scenes[-1][1].append(e)
    cfg = load_settings()
    import llm
    mode = {"engine": engine}

    def on_switch(c):
        with JOB_LOCK:
            JOB["active"] = llm.label(c)

    fo = llm.Failover(llm_chain(cfg), log=job_log, on_switch=on_switch) if engine == "llm" else None
    fb_google = engine == "llm" and bool(cfg.get("fallback_google"))
    lres = fo.res if fo else {}
    eng_name = {"google": "Google", "llm": llm.label(fo.cfg) if fo and fo.cfg else ""}.get(
        engine, cfg.get("claude_model") or "claude-opus-5-5")
    with JOB_LOCK:
        JOB["active"] = eng_name
    job_log(f"แปลด้วย {eng_name}: {len(ents)} ข้อความ ใน {len(scenes)} ฉาก"
            + (f" (ล็อกคำตามสมุดคำ 📖 {len(gloss)} คำ)" if gloss else ""))
    if filled:
        job_log(f"ใส่คำแปลจากสมุดคำ 📖 ให้เลย {len(filled)} ข้อความ (มีแต่คำที่กำหนดไว้)")
    if fo and (len(fo.cfgs) > 1 or fb_google):
        job_log("ลำดับ API (สลับเองเมื่อโควตาหมด): " + " → ".join(llm.label(c) for c in fo.cfgs)
                + (" → Google" if fb_google else ""))
    if not ents:
        job_log("ไม่มีข้อความที่ต้องแปล (แปลไว้หมดแล้ว หรือไม่มีตัวอักษรที่ต้องแปล)")
    JOB["progress"] = [0, len(ents)]
    issues = JOB["issues"]
    usage = {"in": 0, "out": 0}
    client = None
    model = cfg.get("claude_model") or "claude-opus-5-5"
    ccfg = {"note": cfg.get("claude_note", ""), "line_max": cfg.get("line_max", 40), "max_lines": cfg.get("max_lines", 4)}

    def issue(sn, batch, reason):
        with JOB_LOCK:
            issues.append({"scene": sn, "first": batch[0]["id"], "ids": [e["id"] for e in batch],
                           "count": len(batch), "reason": reason})
        job_log(f"  ✗ {sn}: {len(batch)} ข้อความ แปลไม่ได้ — {reason}")

    def enforce(batch, changes, eng_label):
        """บังคับคำที่กำหนดคำแปลเอง ถ้ายังไม่ตรงแจ้งไว้ในรายการปัญหา"""
        bad = []
        for e in batch:
            if e["id"] in changes:
                changes[e["id"]], miss = terms.fix(e["text"], changes[e["id"]])
                if miss:
                    bad.append(e)
        return bad

    def term_issue(sn, bad, eng_label):
        if bad:
            issue(sn, bad, f"{eng_label} ไม่ได้ใช้คำที่คุณกำหนดไว้ในสมุดคำ 📖 (ตรวจด้วยตัวกรอง 'มีคำเตือน')")

    def save(changes):
        p.set_tr(changes, JOB["active"] or eng_name)
        p.save()
        with JOB_LOCK:
            JOB["changes"].extend([k, v] for k, v in changes.items())

    def run_claude(sn, batch, depth=0):
        for e in batch:
            e["speaker_name"] = core.who(e)
            e["kind"] = {"msg": "dialogue", "choice": "choice", "script": "script string", "field": "database/UI",
                         "param": "name", "js": "plugin string"}.get(e["t"], "")
        tries = 0
        sendb = [dict(e, text=terms.mask(e["text"])) for e in batch] if terms else batch
        while True:
            try:
                vr = core.voice_rules(p.voices, [core.voice_key(e) for e in batch], en=True)
                bcfg = dict(ccfg, note=(ccfg["note"].strip() + "\n" + vr).strip()) if vr else ccfg
                out, u = mt.claude_batch(client, model, sendb, sn, hints, bcfg)
                usage["in"] += u["in"]
                usage["out"] += u["out"]
                break
            except mt.BatchError as ex:
                msg = str(ex)
                if "ปฏิเสธ" in msg and len(batch) > 3 and depth < 4:
                    # หาว่าข้อความไหนที่ถูกปฏิเสธ แบ่งครึ่งแล้วลองใหม่ ส่วนที่เหลือยังแปลได้
                    h = len(batch) // 2
                    run_claude(sn, batch[:h], depth + 1)
                    run_claude(sn, batch[h:], depth + 1)
                    return
                if ("429" in msg or "เชื่อมต่อ" in msg or "เซิร์ฟเวอร์" in msg) and tries < 2:
                    tries += 1
                    job_log(f"  ! {msg} — รอ 30 วินาทีแล้วลองใหม่")
                    for _ in range(30):
                        if JOB["cancel"]:
                            break
                        time.sleep(1)
                    continue
                issue(sn, batch, msg)
                JOB["progress"][0] += len(batch)
                return
        got = {}
        lost = [e for e in batch if e["id"] not in out]
        for e in batch:
            if e["id"] in out and out[e["id"]].strip():
                got[e["id"]] = out[e["id"]].replace("\r\n", "\n")
        tbad = enforce(batch, got, "Claude")
        if got:
            save(got)
        term_issue(sn, tbad, "Claude")
        shift_issue(sn, batch, p.find_shift([e["id"] for e in batch if e["id"] in got]))
        if lost and depth < 5:
            # ลองส่งเฉพาะข้อความที่หายไปอีกรอบ
            run_claude(sn, lost, 5)
            JOB["progress"][0] -= len(lost)
        elif lost:
            issue(sn, lost, "Claude ไม่ได้ส่งคำแปลของข้อความเหล่านี้กลับมา")
        bad = [e for e in batch if e["id"] in got and mt.missing_codes(e["text"], got[e["id"]])]
        if bad:
            issue(sn, bad, "แปลแล้วแต่โค้ดควบคุมหาย (ตรวจด้วยตัวกรอง 'มีคำเตือน')")
        JOB["progress"][0] += len(batch)

    llm_ctx = {}

    def shifted(batch, out):
        """ข้อที่คำแปลดูเหมือนเคลื่อนในชุดนี้ (AI รวม/แยกบรรทัดแล้วเลื่อนทั้งแถว)"""
        got = {e["id"]: terms.fix(e["text"], t)[0] for e, t in zip(batch, out) if t}
        return p.find_shift([e["id"] for e in batch], got)

    def shift_issue(sn, batch, runs):
        for r in runs:
            issue(sn, [e for e in batch if r["first"] <= e["id"] <= r["last"]],
                  "คำแปลอาจเคลื่อนไม่ตรงข้อ (กด 🩺 ตรวจคำแปล > ↕ คำแปลเคลื่อน เพื่อดูและแก้)")

    def run_llm(sn, batch):
        items = [{"text": terms.mask(e["text"]), "who": core.who(e)} for e in batch]
        # สรรพนามประจำตัวละครของผู้พูดในชุดนี้ (ค่าเริ่มต้น AI ปรับตามฉากได้)
        vr = core.voice_rules(p.voices, [core.voice_key(e) for e in batch])
        note = "\n".join(x for x in (cfg.get("claude_note", "").strip(), vr) if x)
        try:
            out = fo.translate(items, hints, llm_ctx.get(sn), note, "auto",
                               cancelled=lambda: JOB["cancel"])
            shf = shifted(batch, out)
            if shf and not JOB["cancel"]:
                job_log("  ↕ AI ตอบเคลื่อนไม่ตรงข้อ แบ่งชุดให้เล็กลงแล้วแปลใหม่")
                h = len(items) // 2
                out2 = []
                for part in (items[:h], items[h:]):
                    out2 += fo.translate(part, hints, llm_ctx.get(sn), note, "auto", cancelled=lambda: JOB["cancel"])
                out = [b or a for a, b in zip(out, out2)]
                shf = shifted(batch, out)
        except llm.Fatal as ex:
            if fb_google:
                job_log(f"  🔁 {ex}\n  🔁 สลับไปใช้ Google แปลต่อ")
                mode["engine"] = "google"
                with JOB_LOCK:
                    JOB["active"] = "Google"
                return False
            raise mt.Fatal(str(ex)) from None
        changes, lost = {}, []
        for e, tr in zip(batch, out):
            if tr is None or not tr.strip():
                lost.append(e)
                continue
            tr = tr.replace("\r\n", "\n")
            changes[e["id"]] = tr
        tbad = enforce(batch, changes, "AI")
        if changes:
            save(changes)
            llm_ctx.setdefault(sn, []).extend((terms.mask(e["text"]), changes[e["id"]]) for e in batch if e["id"] in changes)
            llm_ctx[sn] = llm_ctx[sn][-6:]
        term_issue(sn, tbad, fo.res["name"])
        shift_issue(sn, batch, shf)
        if lost and not JOB["cancel"]:
            issue(sn, lost, f"{fo.res['name']} แปลข้อความเหล่านี้ไม่ได้")
        bad = [e for e in batch if e["id"] in changes and mt.missing_codes(e["text"], changes[e["id"]])]
        if bad:
            issue(sn, bad, "แปลแล้วแต่โค้ดควบคุมหาย (ตรวจด้วยตัวกรอง 'มีคำเตือน')")
        JOB["progress"][0] += len(batch)

    def run_google(sn, batch):
        tries = 0
        while True:
            try:
                out = mt.google_batch(batch, gloss)
                break
            except mt.BatchError as ex:
                msg = str(ex)
                if tries < 1 and ("จำกัด" in msg or "เชื่อมต่อ" in msg):
                    tries += 1
                    job_log(f"  ! {msg} — รอ 60 วินาทีแล้วลองใหม่")
                    for _ in range(60):
                        if JOB["cancel"]:
                            break
                        time.sleep(1)
                    continue
                issue(sn, batch, msg)
                JOB["progress"][0] += len(batch)
                if "จำกัด" in msg:
                    raise mt.Fatal("Google จำกัดการใช้งานอยู่ หยุดก่อน ลองใหม่ในอีก 15-60 นาที หรือใช้ Claude แทน") from None
                return
        changes = {}
        for e in batch:
            tr = out.get(e["id"], "")
            if tr.strip():
                changes[e["id"]] = tr
        lost = [e for e in batch if e["id"] not in changes]
        tbad = enforce(batch, changes, "Google")
        if changes:
            save(changes)
        term_issue(sn, tbad, "Google")
        if lost:
            issue(sn, lost, "Google ส่งคำแปลว่างกลับมา")
        JOB["progress"][0] += len(batch)

    try:
        if engine == "claude" and ents:
            client = mt.claude_client(cfg.get("claude_key", ""))
        for si, (sn, sents) in enumerate(scenes):
            if JOB["cancel"]:
                break
            job_log(f"[{si + 1}/{len(scenes)}] {sn} ({len(sents)} ข้อความ)")
            rest = list(sents)
            while rest and not JOB["cancel"]:
                # ทำทีละชุด เพราะเมื่อสลับ API ขนาดชุดเปลี่ยนตามตัวที่ใช้
                eng = mode["engine"]
                if eng == "claude":
                    batch = next(mt.batches(rest))
                    run_claude(sn, batch)
                elif eng == "llm":
                    r = fo.res
                    batch = next(mt.batches(rest, r["batch"], r["chars"]))
                    if run_llm(sn, batch) is False:
                        continue    # สลับไป Google แล้ว แปลชุดเดิมใหม่
                else:
                    batch = next(mt.batches(rest, 100000, 4500))
                    run_google(sn, batch)
                rest = rest[len(batch):]
    except mt.Fatal as ex:
        job_log(f"\n[หยุด] {ex}")
        with JOB_LOCK:
            JOB["fatal"] = str(ex)
        reported = {i for it in issues for i in it["ids"]}
        for sn, sents in scenes:
            left = [e for e in sents if not p.tr.get(e["key"]) and e["id"] not in reported]
            if left:
                with JOB_LOCK:
                    issues.append({"scene": sn, "first": left[0]["id"], "ids": [e["id"] for e in left],
                                   "count": len(left), "reason": "ยังไม่ได้แปล เพราะงานหยุด: " + str(ex)})
    if JOB["cancel"]:
        job_log("หยุดแล้ว (คำแปลที่ได้บันทึกไว้แล้ว)")
    if fo and fo.dead and (fo.cfg is not None or mode["engine"] == "google"):
        job_log("สลับ API ระหว่างงาน: " + " → ".join(n for n, _r in fo.dead) + " → " + (JOB["active"] or "?"))
    if engine == "claude" and usage["in"]:
        price = next(((pi, po) for mid, _n, pi, po in mt.CLAUDE_MODELS if mid == model), (0, 0))
        cost = (usage["in"] * price[0] + usage["out"] * price[1]) / 1e6
        job_log(f"ใช้ token: ขาเข้า {usage['in']:,} ขาออก {usage['out']:,} (ประมาณ ${cost:.2f})")
    n_bad = sum(i["count"] for i in issues)
    ok = len({c[0] for c in JOB["changes"]})
    job_log(f"เสร็จแล้ว แปลได้ {ok}/{len(ents)} ข้อความ"
            + (f" · มีปัญหา {len(issues)} จุด ({n_bad} ข้อความ)" if issues else ""))
    return {"issues": len(issues)}


# ------------------------------------------------------------ dialogs

def pick_dialog(kind: str, start: str = "") -> str | None:
    win = STATE.get("window")
    if win is not None:
        import webview
        try:
            ft = webview.FileDialog
            t = {"folder": ft.FOLDER, "file": ft.OPEN, "save": ft.SAVE}[kind]
        except AttributeError:
            t = {"folder": webview.FOLDER_DIALOG, "file": webview.OPEN_DIALOG, "save": webview.SAVE_DIALOG}[kind]
        kw = {}
        if kind == "file":
            # ต้องเป็นภาษาอังกฤษ: pywebview ไม่รับสระ/วรรณยุกต์ไทยในชื่อชนิดไฟล์ (ValueError เปิดหน้าต่างไม่ขึ้น)
            kw["file_types"] = ("Text files (*.txt;*.csv;*.json)", "All files (*.*)")
        if kind == "save":
            kw["save_filename"] = os.path.basename(start) or "export.txt"
            start = os.path.dirname(start)
        r = win.create_file_dialog(t, directory=start or "", **kw)
        if not r:
            return None
        return r[0] if isinstance(r, (list, tuple)) else r
    if not IS_WIN:
        return None
    if kind == "folder":
        ps = ("Add-Type -AssemblyName System.Windows.Forms;"
              "$o=New-Object System.Windows.Forms.Form -Property @{TopMost=$true};"
              "$d=New-Object System.Windows.Forms.FolderBrowserDialog;"
              "$d.Description='เลือกโฟลเดอร์เกม RPG Maker';$d.ShowNewFolderButton=$false;"
              f"$d.SelectedPath='{start.replace(chr(39), chr(39) * 2)}';"
              "if($d.ShowDialog($o) -eq 'OK'){[Console]::Out.Write($d.SelectedPath)}")
    else:
        cls = "OpenFileDialog" if kind == "file" else "SaveFileDialog"
        fn = os.path.basename(start).replace("'", "''") if kind == "save" else ""
        ps = ("Add-Type -AssemblyName System.Windows.Forms;"
              "$o=New-Object System.Windows.Forms.Form -Property @{TopMost=$true};"
              f"$d=New-Object System.Windows.Forms.{cls};"
              "$d.Filter='Text (*.txt;*.csv;*.json)|*.txt;*.csv;*.json|All files|*.*';"
              f"$d.FileName='{fn}';"
              "if($d.ShowDialog($o) -eq 'OK'){[Console]::Out.Write($d.FileName)}")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command",
                            "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + ps],
                           capture_output=True, timeout=600, creationflags=0x08000000)
        out = r.stdout.decode("utf-8", "replace").strip()
        return out or None
    except Exception:  # noqa: BLE001
        return None


def open_in_os(path: str) -> None:
    if IS_WIN:
        if os.path.isfile(path) and path.lower().endswith(".exe"):
            subprocess.Popen([path], cwd=os.path.dirname(path))
        else:
            os.startfile(path)  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


# ------------------------------------------------------------ HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "RPGMTranslator"

    def log_message(self, *a):  # เงียบ
        pass

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def do_GET(self):  # noqa: N802
        STATE["last_seen"] = time.time()
        u = urllib.parse.urlparse(self.path)
        path = u.path
        if path in ("/", "/index.html"):
            path = "/ui/index.html"
        if path.startswith("/ui/"):
            fp = os.path.normpath(os.path.join(UI_DIR, path[4:]))
            if not fp.startswith(UI_DIR) or not os.path.isfile(fp):
                return self._send(404, b"not found", "text/plain")
            with open(fp, "rb") as f:
                data = f.read()
            return self._send(200, data, MIME.get(os.path.splitext(fp)[1], "application/octet-stream"))
        if path.startswith("/fonts/"):
            fp = os.path.normpath(os.path.join(TOOL_DIR, "fonts", os.path.basename(path)))
            if os.path.isfile(fp):
                with open(fp, "rb") as f:
                    return self._send(200, f.read(), MIME.get(os.path.splitext(fp)[1], "application/octet-stream"))
            return self._send(404, b"", "text/plain")
        if path.startswith("/api/") and self.headers.get("X-Token") != STATE["token"]:
            return self._send(403, b"forbidden", "text/plain")
        if path == "/api/state":
            p = STATE["project"]
            pend = STATE.get("pending_open")
            STATE["pending_open"] = None
            return self._json({"version": VERSION, "edition": CONTENT_EDITION, "mode": STATE["mode"], "recent": load_settings().get("recent", []),
                               "auto_update": load_settings().get("auto_update", True),
                               "loaded": p is not None, "pending_open": pend})
        if path == "/api/project":
            p = STATE["project"]
            if not p:
                return self._json({"error": "ยังไม่ได้เปิดเกม"}, 400)
            with p.lock:
                return self._json(p.info())
        if path == "/api/face":
            p = STATE["project"]
            q = urllib.parse.parse_qs(u.query)
            png = p.face_png((q.get("f") or [""])[0]) if p else None
            if not png:
                return self._send(404, b"", "text/plain")
            return self._send(200, png, "image/png")
        if path == "/api/job":
            q = urllib.parse.parse_qs(u.query)
            since = int((q.get("since") or ["0"])[0])
            cs = int((q.get("cs") or ["0"])[0])
            with JOB_LOCK:
                return self._json({"running": JOB["running"], "name": JOB["name"], "log": JOB["log"][since:],
                                   "changes": JOB["changes"][cs:], "cn": len(JOB["changes"]),
                                   "issues": JOB["issues"], "fatal": JOB["fatal"], "active": JOB["active"],
                                   "n": len(JOB["log"]), "progress": JOB["progress"], "result": JOB["result"],
                                   "error": JOB["error"]})
        return self._send(404, b"not found", "text/plain")

    def do_POST(self):  # noqa: N802
        STATE["last_seen"] = time.time()
        if self.headers.get("X-Token") != STATE["token"]:
            return self._send(403, b"forbidden", "text/plain")
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception:  # noqa: BLE001
            body = {}
        try:
            res = self.route(self.path, body)
        except (ValueError, OSError) as e:
            return self._json({"error": str(e)}, 400)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self._json({"error": f"{type(e).__name__}: {e}"}, 500)
        return self._json(res if res is not None else {"ok": True})

    def route(self, path: str, b: dict):
        if path == "/api/hello":
            STATE["hello"] = True
            return {"ok": True}
        if path == "/api/pending":
            STATE["pending_open"] = b.get("path")
            win = STATE.get("window")
            if win is not None:
                try:
                    win.restore()
                    win.show()
                except Exception:  # noqa: BLE001
                    pass
            return {"ok": True}
        if path == "/api/open":
            target = (b.get("path") or "").strip().strip('"')
            if not target:
                raise ValueError("ยังไม่ได้ระบุโฟลเดอร์")
            if not os.path.exists(target):
                raise ValueError(f"ไม่พบโฟลเดอร์: {target}")
            # ลากโฟลเดอร์ texts_ ของโปรแกรมเดิมมาวาง -> นำเข้าคำแปล
            if os.path.isdir(target) and os.path.isfile(os.path.join(target, "_manifest.json")):
                return self.route("/api/import_path", {"path": target})
            if os.path.isfile(target) and target.lower().endswith((".txt", ".csv", ".json")) and STATE["project"] \
                    and not target.lower().endswith("system.json"):
                return self.route("/api/import_path", {"path": target})
            p = core.Project(target)
            STATE["project"] = p
            add_recent(p)
            return {"ok": True, "title": p.title}
        if path == "/api/close":
            STATE["project"] = None
            return {"ok": True}
        if path == "/api/recent_remove":
            s = load_settings()
            s["recent"] = [r for r in s.get("recent", []) if r["path"] != b.get("path")]
            save_settings(s)
            return {"ok": True}
        p: core.Project = STATE["project"]
        if path == "/api/pick":
            start = b.get("start") or ""
            if not start and p and b.get("kind") != "folder":
                start = p.app_dir
            return {"path": pick_dialog(b.get("kind", "folder"), start)}
        if path == "/api/openpath":
            target = b.get("path") or (p.app_dir if p else TOOL_DIR)
            open_in_os(target)
            return {"ok": True}
        if path == "/api/update_check":
            import updater
            s = load_settings()
            if "auto_update" in b:
                s["auto_update"] = bool(b["auto_update"])
                save_settings(s)
            if not b.get("force") and not s.get("auto_update", True):
                return {"ok": False, "skip": True}
            if b.get("force") or "upd" not in STATE:
                STATE["upd"] = updater.check(VERSION)
            return STATE["upd"]
        if path == "/api/update_download":
            import updater
            url = (STATE.get("upd") or {}).get("url")
            if not url:
                raise ValueError("ยังไม่พบเวอร์ชันใหม่ (กดตรวจหาอัปเดตก่อน)")

            def job_update():
                latest = STATE["upd"].get("latest")
                job_log(f"ดาวน์โหลด RPGM Translator TH v{latest} จาก GitHub ...")
                last = [0.0]

                def prog(got, total):
                    JOB["progress"] = [round(got / 1048576, 1), round(total / 1048576, 1)]
                    if time.time() - last[0] > 2:
                        last[0] = time.time()
                        job_log(f"  {got / 1048576:.1f} / {total / 1048576:.1f} MB")
                ver = updater.download(url, prog)
                job_log(f"โหลดเสร็จ (v{ver}) กด \"🔄 ปิดแล้วเปิดใหม่เพื่ออัปเดต\" "
                        "ไฟล์ตั้งค่าและคำแปลของคุณจะไม่ถูกแตะ")
                return {"update_ready": ver}
            if not start_job("ดาวน์โหลดอัปเดต", job_update):
                raise ValueError("มีงานอื่นกำลังทำอยู่ รอให้เสร็จก่อน")
            return {"started": True}
        if path == "/api/update_apply":
            import updater
            updater.apply(os.getpid())
            try:
                os.remove(os.path.join(TOOL_DIR, ".instance.json"))
            except OSError:
                pass

            def bye():
                win = STATE.get("window")
                if win is not None:
                    try:
                        win.destroy()
                    except Exception:  # noqa: BLE001
                        pass
                time.sleep(0.5)
                os._exit(0)
            threading.Timer(0.8, bye).start()
            return {"ok": True}
        if not p:
            raise ValueError("ยังไม่ได้เปิดเกม")
        if path == "/api/save":
            n = p.set_tr(b.get("changes") or {}, b.get("src") or {})
            p.save()
            return {"saved": n}
        if path == "/api/source":
            # ✏️ แก้ต้นฉบับที่ใช้แปล (text ว่าง = คืนต้นฉบับเดิม)
            i = int(b.get("id", -1))
            if not (0 <= i < len(p.entries)):
                raise ValueError("ไม่พบข้อความ")
            r = p.set_source(i, b.get("text") or "")
            p.save()
            return r
        if path == "/api/history":
            i = int(b.get("id", -1))
            if not (0 <= i < len(p.entries)):
                raise ValueError("ไม่พบข้อความ")
            with p.lock:
                k = p.entries[i]["key"]
                return {"id": i, "versions": p.history.versions(k, p.tr.get(k, ""))}
        if path == "/api/check_ok":
            p.set_check_ok(b.get("ids") or [], bool(b.get("on", True)))
            p.save()
            return {"check_ok": p.check_ok_ids()}
        if path in ("/api/content", "/api/content_report"):
            # 🛡 ตรวจเนื้อหาสุ่มเสี่ยง
            with p.lock:
                chk = getattr(p, "content", None)
                if chk is None:
                    chk = p.content = content_check.Checker(p)
            if path == "/api/content_report":
                d = os.path.join(p.app_dir, "translation_export")
                os.makedirs(d, exist_ok=True)
                fp = os.path.join(d, "content_report.csv")
                return {"count": chk.report(fp, b.get("ids")), "path": fp, "dir": d}
            if "cfg" in b:
                chk.set_cfg(b["cfg"] or {})
            if "ok" in b:
                chk.set_ok(b["ok"] or [], bool(b.get("on", True)))
            return chk.scan()
        if path == "/api/autofix":
            # 🩺 ตรวจคำแปล > ซ่อมอัตโนมัติ: ใส่โค้ดเกมกลับ ลบขยะ ใช้คำในสมุดคำ
            terms = p.terms()
            changes, still = {}, []
            with p.lock:
                for i in b.get("ids") or []:
                    i = int(i)
                    if not (0 <= i < len(p.entries)):
                        continue
                    e = p.entries[i]
                    tr = p.tr.get(e["key"], "")
                    if not tr:
                        continue
                    new, miss = core.auto_fix(e["text"], tr, terms, e["t"])
                    if new != tr and new.strip():
                        changes[i] = new
                    if miss:
                        still.append(i)
                p.set_tr(changes, "autofix")
                p.save()
            return {"changed": {str(k): v for k, v in changes.items()}, "still": still}
        if path == "/api/export":
            ids = b.get("ids")
            fmt = b.get("fmt", "txt")
            # ชื่อ / คำที่มีในสมุดคำล้วนๆ โปรแกรมใส่คำแปลเอง ไม่ส่งไปให้ AI แปลซ้ำ
            with p.lock:
                filled, known = p.fill_terms(p.select(ids))
                if filled:
                    p.set_tr(filled, "gloss")
                    p.save()
            ents = p.select(ids, bool(b.get("only_untranslated")))
            if fmt == "txt":
                ents = [e for e in ents if e["id"] not in known]
            before = dict(p.exports)
            text = p.export_text(ents, fmt, bool(b.get("with_tr")), b.get("speaker", True),
                                 bool(b.get("mask_codes")))
            if p.exports != before:
                p.save()
            out = {"text": text, "count": len(ents), "changed": {str(k): v for k, v in filled.items()}}
            if fmt == "txt":
                # ชนิดของคำที่ซ่อนเป็น ⟦Wn⟧ (สำหรับคำสั่งถึง AI) ไม่มีคำแปล
                terms = p.terms()
                used = set(terms.used_ph(text))
                out["term_ph"] = sorted(used, key=lambda x: int(x[1:]))
                out["term_hints"] = [[ph, n] for ph, n in p.term_hints(terms) if ph.strip("⟦⟧") in used]
            if b.get("save_path"):
                with open(b["save_path"], "w", encoding="utf-8-sig" if fmt == "csv" else "utf-8", newline="") as f:
                    f.write(text)
                out["path"] = b["save_path"]
            return out
        if path == "/api/shift":
            # ↕ คำแปลเคลื่อน: ไม่มี runs = หาช่วงที่น่าสงสัย, มี runs [[แรก, สุดท้าย, k]] = ดูตัวอย่าง / apply = ขยับจริง
            with p.lock:
                if not b.get("runs"):
                    runs = p.find_shift()
                    for r in runs:
                        r["new"] = {str(i): t for i, t in p.shift_plan([(r["first"], r["last"], r["k"])]).items()}
                    return {"runs": runs}
                new = p.shift_plan(b["runs"])
                if b.get("apply"):
                    p.set_tr(new, "shift")
                    p.save()
                return {"new": {str(i): t for i, t in new.items()}}
        if path == "/api/export_default_path":
            d = os.path.join(p.app_dir, "translation_export")
            return {"path": os.path.join(d, b.get("name") or "export.txt"), "dir": d}
        if path == "/api/import":
            return p.import_text(b.get("content") or "", b.get("fmt"))
        if path == "/api/import_path":
            fp = b.get("path") or ""
            if os.path.isdir(fp) and os.path.isfile(os.path.join(fp, "_manifest.json")):
                r = p.import_texts_folder(fp)
                r["kind"] = "texts_folder"
                return r
            with open(fp, "rb") as f:
                raw = f.read()
            ext = os.path.splitext(fp)[1].lower()
            r = p.import_text(raw.decode("utf-8-sig", "replace"), {".csv": "csv", ".json": "json"}.get(ext))
            r["kind"] = "file"
            return r
        if path == "/api/apply":
            if not start_job("ใส่คำแปลลงเกม", job_apply):
                raise ValueError("มีงานอื่นกำลังทำอยู่")
            return {"started": True}
        if path == "/api/repack":
            if not start_job("สร้างเกมฉบับแปล", job_repack):
                raise ValueError("มีงานอื่นกำลังทำอยู่")
            return {"started": True}
        if path == "/api/restore":
            n = p.restore_original(job_log)
            return {"count": n}
        if path in ("/api/google", "/api/translate"):
            ids = b.get("ids")
            if ids is None:
                ids = list(range(len(p.entries)))
            engine = b.get("engine", "google")
            title = {"google": "แปลด้วย Google", "llm": "แปลด้วย AI (Ollama / LM Studio / Gemini / Groq)"}.get(engine, "แปลด้วย Claude")
            if not start_job(title, lambda: job_translate(ids, engine, bool(b.get("overwrite")))):
                raise ValueError("มีงานอื่นกำลังทำอยู่")
            return {"started": True}
        if path == "/api/fit":
            p = STATE["project"]
            if p is None:
                raise ValueError("ยังไม่ได้เปิดเกม")
            if "set" in b:
                u = {}
                for k in ("enabled", "lines", "font_size", "screen_w", "w_face_user", "w_noface_user"):
                    if k in b["set"]:
                        u[k] = b["set"][k]
                p.fit_user = u
                p.save()
            return {"fit": p.fit_cfg()}
        if path == "/api/fit_preview":
            p = STATE["project"]
            if p is None:
                raise ValueError("ยังไม่ได้เปิดเกม")
            return {"boxes": p.fit_preview(int(b["id"]), b.get("text", ""))}
        if path == "/api/glossary":
            if "items" in b:
                items = []
                seen = set()
                for it in b["items"]:
                    o = str(it[0] if isinstance(it, list) else it.get("o", "")).strip()
                    t = str(it[1] if isinstance(it, list) else it.get("th", "")).strip()
                    n = str((it[2] if len(it) > 2 else "") if isinstance(it, list) else it.get("note", "")).strip()
                    if o and o not in seen:
                        seen.add(o)
                        items.append([o, t, n])
                with p.lock:
                    old = {g[0]: g[1] for g in p.glossary if g[1]}
                    p.glossary = items
                    # ชื่อในหมวดตัวละครให้ตรงกับสมุดชื่อด้วย
                    changes = {}
                    gmap = {o: t for o, t, _ in items if t}
                    for e in p.entries:
                        if e["group"] == "actors" and e["key"].endswith('"name"], "t": "field"}') \
                                and e["text"] in gmap and p.tr.get(e["key"]) != gmap[e["text"]]:
                            changes[e["id"]] = gmap[e["text"]]
                    p.set_tr(changes, "gloss")
                    # ใช้คำที่กำหนดไว้กับคำแปลที่มีอยู่แล้วทั้งเกม (คำแปลเก่าของคำนั้น -> คำใหม่)
                    ch2, miss = p.enforce_terms(old)
                    p.set_tr(ch2, "gloss")
                    changes.update(ch2)
                    p.save()
                return {"glossary": p.glossary, "changed": {str(k): v for k, v in changes.items()},
                        "fixed": len(ch2), "miss": miss, "stats": p.term_stats()}
            if b.get("enforce"):
                with p.lock:
                    ch2, miss = p.enforce_terms()
                    p.set_tr(ch2, "gloss")
                    p.save()
                return {"glossary": p.glossary, "changed": {str(k): v for k, v in ch2.items()},
                        "fixed": len(ch2), "miss": miss, "stats": p.term_stats()}
            return {"glossary": p.glossary, "candidates": p.glossary_candidates(), "stats": p.term_stats()}
        if path == "/api/glossary_export":
            # คัดลอก / บันทึกสมุดคำเป็นไฟล์ (รายการตามที่เห็นในหน้าต่าง รวมที่ยังไม่กดบันทึก)
            fmt, fp = b.get("fmt", "txt"), b.get("save_path")
            if fmt == "table":
                fmt = "csv" if fp else "tsv"
            text, n = core.glossary_text(b.get("items") or [], fmt, bool(b.get("note", True)))
            if fp:
                os.makedirs(os.path.dirname(fp) or ".", exist_ok=True)
                with open(fp, "w", encoding="utf-8-sig" if fmt == "csv" else "utf-8", newline="") as f:
                    f.write(text)
            return {"text": text, "count": n, "path": fp}
        if path == "/api/glossary_parse":
            # อ่านสมุดคำจากข้อความที่วาง / ไฟล์ (ยังไม่บันทึก หน้าต่างสมุดคำรวมรายการให้ดูก่อน)
            content, fmt = b.get("content") or "", b.get("fmt")
            if b.get("path"):
                with open(b["path"], "rb") as f:
                    content = core.decode_text(f.read())
                fmt = {".csv": "csv", ".json": "json"}.get(os.path.splitext(b["path"])[1].lower())
            items, skipped = core.parse_glossary(content, fmt)
            return {"items": items, "skipped": skipped}
        if path == "/api/voices":
            if "voices" in b:
                with p.lock:
                    p.voices = core.clean_voices(b["voices"])
                    p.save()
            return {"voices": p.voices, "speakers": p.speakers()}
        if path == "/api/voice_ids":
            return {"ids": p.voice_ids(b.get("who") or [], bool(b.get("only_translated", True)))}
        if path == "/api/translate_one":
            import mt
            import translate
            translate.SRC_LANG = "auto"
            i = int(b.get("id", -1))
            if not (0 <= i < len(p.entries)):
                raise ValueError("ไม่พบข้อความ")
            e = p.entries[i]
            try:
                out = mt.google_batch([e], p.glossary_pairs())
            except mt.BatchError as ex:
                raise ValueError(str(ex)) from None
            tr = out.get(i, "")
            if not tr.strip():
                raise ValueError("Google ส่งคำแปลว่างกลับมา")
            tr, _m = p.terms().fix(e["text"], tr)
            return {"id": i, "tr": tr}
        if path == "/api/mt_settings":
            import mt
            SETTINGS_LOCK.acquire()
            try:
                s = load_settings()
                changed = False
                if "claude_key" in b and b["claude_key"] is not None and "•" not in b["claude_key"]:
                    s["claude_key"] = b["claude_key"].strip()
                    changed = True
                for k in ("claude_model", "claude_note", "line_max", "max_lines", "engine", "llm_provider",
                          "llm_fallback", "fallback_google"):
                    if k in b:
                        s[k] = b[k]
                        changed = True
                if "llm_fallback" in s and not isinstance(s["llm_fallback"], list):
                    s["llm_fallback"] = []
                if b.get("llm_provider"):
                    pd = s.setdefault("llm", {}).setdefault(b["llm_provider"], {})
                    for k in ("url", "model"):
                        if ("llm_" + k) in b:
                            pd[k] = str(b["llm_" + k] or "").strip()
                    lk = b.get("llm_key")
                    if lk is not None and "•" not in lk:
                        pd["key"] = lk.strip()
                    changed = True
                if changed:
                    save_settings(s)
            finally:
                SETTINGS_LOCK.release()
            key = s.get("claude_key", "")
            return {"has_key": bool(key), "key_mask": (key[:7] + "•" * 8 + key[-4:]) if len(key) > 12 else "",
                    "claude_model": s.get("claude_model", "claude-opus-5-5"), "claude_note": s.get("claude_note", ""),
                    "engine": s.get("engine", "google"),
                    "llm_provider": s.get("llm_provider", "ollama"),
                    "llm_fallback": s.get("llm_fallback") or [], "fallback_google": bool(s.get("fallback_google")),
                    "llm": {pid: {"url": (s.get("llm") or {}).get(pid, {}).get("url") or d["url"],
                                  "model": (s.get("llm") or {}).get(pid, {}).get("model") or d["model"],
                                  "key_mask": mask((s.get("llm") or {}).get(pid, {}).get("key", "")),
                                  "need_key": d["key"], "name": d["name"],
                                  "ready": not __import__("llm").usable(llm_cfg(s, pid))}
                            for pid, d in __import__("llm").PROVIDERS.items()},
                    "models": [{"id": m, "name": n, "in": pi, "out": po} for m, n, pi, po in mt.CLAUDE_MODELS]}
        if path in ("/api/llm_models", "/api/llm_test"):
            import llm
            s = load_settings()
            c = llm_cfg(s, b.get("provider"))
            for k in ("url", "model"):
                if b.get(k):
                    c[k] = b[k]
            if b.get("key") and "•" not in b["key"]:
                c["key"] = b["key"]
            try:
                if path == "/api/llm_models":
                    return {"ok": True, "models": llm.list_models(c)}
                return {"ok": True, "msg": llm.test(c)}
            except (llm.Fatal, llm.BatchError, llm.RateLimited) as e:
                return {"ok": False, "msg": str(e), "models": []}
        if path == "/api/test_key":
            import mt
            s = load_settings()
            try:
                return {"ok": True, "msg": mt.test_key(s.get("claude_key", ""), s.get("claude_model", "claude-opus-5-5"))}
            except mt.Fatal as e:
                return {"ok": False, "msg": str(e)}
        if path == "/api/estimate":
            import mt
            import translate
            translate.SRC_LANG = "auto"
            ids = b.get("ids") or []
            ents = [p.entries[i] for i in ids if 0 <= i < len(p.entries)]
            if not b.get("overwrite"):
                ents = [e for e in ents if not p.tr.get(e["key"])]
            ents = [e for e in ents if translate.needs_translation(e["text"])]
            chars = sum(len(e["text"]) for e in ents)
            model = b.get("model") or load_settings().get("claude_model", "claude-opus-5-5")
            return {"count": len(ents), "chars": chars, "cost": mt.estimate_cost(chars, model)}
        if path == "/api/cancel":
            JOB["cancel"] = True
            return {"ok": True}
        if path == "/api/play":
            exe = b.get("path")
            if not exe:
                import rpg_repack
                exe = rpg_repack.find_runtime_in_place(p.app_dir) or find_th_exe(p)
            if not exe:
                raise ValueError("ไม่พบไฟล์ .exe ของเกม")
            open_in_os(exe)
            return {"ok": True, "path": exe}
        raise ValueError(f"ไม่รู้จักคำสั่ง {path}")


def serve(port: int = 0) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd
