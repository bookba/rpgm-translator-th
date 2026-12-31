# -*- coding: utf-8 -*-
"""โมเดลโปรเจกต์แปลเกม RPG Maker MV/MZ: ดึงข้อความ จัดกลุ่ม เก็บคำแปล ใส่กลับเข้าเกม"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import threading
import time

import fit
import history
import rpgmaker
import shift

PROJECT_FILE = "translation_th.rpgmtr.json"
PROJECT_VERSION = 1

# หมวดของข้อความที่ไม่ใช่บทสนทนา
DB_CATS = {
    "Actors.json": ("actors", "ตัวละคร"),
    "Classes.json": ("classes", "อาชีพ"),
    "Skills.json": ("skills", "สกิล"),
    "Items.json": ("items", "ไอเท็ม"),
    "Weapons.json": ("weapons", "อาวุธ"),
    "Armors.json": ("armors", "ชุดเกราะ"),
    "Enemies.json": ("enemies", "ศัตรู"),
    "States.json": ("states", "สถานะ"),
    "System.json": ("system", "ระบบ / เมนู"),
}
OTHER_CATS = [
    ("actors", "ตัวละคร"), ("classes", "อาชีพ"), ("skills", "สกิล"), ("items", "ไอเท็ม"),
    ("weapons", "อาวุธ"), ("armors", "ชุดเกราะ"), ("enemies", "ศัตรู"), ("states", "สถานะ"),
    ("system", "ระบบ / เมนู"), ("mapnames", "ชื่อแผนที่"),
    ("plugins", "ปลั๊กอิน (js)"),
]
SYSTEM_SUB = {
    "gameTitle": "ชื่อเกม", "currencyUnit": "หน่วยเงิน", "armorTypes": "ชนิดชุดเกราะ",
    "elements": "ธาตุ", "equipTypes": "ช่องสวมใส่", "skillTypes": "ชนิดสกิล", "weaponTypes": "ชนิดอาวุธ",
    "basic": "คำพื้นฐาน (เลเวล HP MP)", "commands": "คำสั่งเมนู", "params": "ค่าสถานะ",
    "messages": "ข้อความระบบ",
}
FIELD_TH = {"name": "ชื่อ", "nickname": "ฉายา", "profile": "โปรไฟล์", "description": "คำอธิบาย",
            "message1": "ข้อความ 1", "message2": "ข้อความ 2", "message3": "ข้อความ 3", "message4": "ข้อความ 4"}
THAI_RE = re.compile(r"[฀-๿]")
# อักษรญี่ปุ่น/จีน/เกาหลี (คานะ คันจิ ฮันกึล) ที่ยังเหลืออยู่ = ยังแปลไม่ครบ
CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff66-\uff9f\uac00-\ud7af]")


def already_thai(text: str) -> bool:
    """ข้อความในไฟล์เกมเป็นภาษาไทยอยู่แล้ว (เช่นแปลเองทับไฟล์เกม) และไม่มีภาษาญี่ปุ่น/จีนเหลือ"""
    return bool(THAI_RE.search(text or "")) and not CJK_RE.search(text)


# โค้ดควบคุมในข้อความเกม (ห้ามแปล) เช่น \N[1] \C[2] \V[3] \I[5] \{ \! \. %1 <WordWrap>
GAME_CODE_RE = re.compile(r"\\+[A-Za-z]+\[[^\]\n]*\]|\\+[A-Za-z]+<[^>\n]*>|\\+[{}$.|!><^]"
                          r"|\\+[A-Za-z]{1,2}(?![A-Za-z])|%\d+|<[^<>\n]{1,40}>")
# เครื่องหมายแทนโค้ดตอน Export ⟦1⟧ (รับแบบที่ AI เขียนเพี้ยนด้วย เช่น ⟦ 1 ⟧ [[1]] 〚1〛)
CODE_PH_RE = re.compile(r"(?:⟦|〚|\[\[)\s*(\d+)\s*(?:⟧|〛|\]\])")
BSL = r"(?:\\+|＼|¥|￥)"


def nothing_to_translate(text: str) -> bool:
    """ข้อความที่มีแต่โค้ดเกม/ตัวเลข/เครื่องหมาย (เช่น \\N[1] หรือ ……！？) ไม่มีคำให้แปล ใช้ต้นฉบับได้เลย"""
    rest = GAME_CODE_RE.sub("", text or "")
    return bool((text or "").strip()) and not re.search(r"[^\W\d_]", rest)


def mask_codes(text: str) -> str:
    """แทนโค้ดควบคุมด้วย ⟦1⟧ ⟦2⟧ ... (นับใหม่ทุกข้อความ) กัน AI แปล/แก้โค้ด"""
    n = 0

    def rep(m):
        nonlocal n
        n += 1
        return f"⟦{n}⟧"
    return GAME_CODE_RE.sub(rep, text)


# คำที่ผู้ใช้กำหนดคำแปลเอง (สมุดคำ 📖) ตอนส่งให้ AI แทนด้วย ⟦คำไทย⟧ ให้คงไว้ทั้งก้อน
# รับแบบที่ AI เขียนวงเล็บเพี้ยนด้วย 〚..〛 [[..]]
TERM_PH_RE = re.compile(r"(?:⟦|〚|\[\[)\s*([^\d\s⟧〛\]][^⟧〛\]\n]{0,60}?)\s*(?:⟧|〛|\]\])")


def _is_ascii(s: str) -> bool:
    return all(" " <= ch <= "~" for ch in s)


def _term_pat(o: str) -> str:
    """อังกฤษ/ตัวเลข: ไม่สนตัวพิมพ์เล็กใหญ่ และต้องเป็นทั้งคำ (obama ไม่ไปโดน obamacare)"""
    p = re.escape(o)
    if not _is_ascii(o):
        return p
    if o[0].isalnum():
        p = r"(?<![A-Za-z0-9])" + p
    if o[-1].isalnum():
        p += r"(?![A-Za-z0-9])"
    return "(?i:" + p + ")"


def glossary_text(items, fmt: str = "txt", note: bool = True) -> tuple[str, int]:
    """สมุดคำเป็นข้อความ คืน (ข้อความ, จำนวนคำ)
    txt = ต้นฉบับ = คำแปล | ชนิดคำ, tsv = วางใน Excel / Google Sheets, csv = ไฟล์ตาราง, json"""
    rows = []
    for g in items:
        o, t, n = [re.sub(r"\s+", " ", str(x or "")).strip() for x in (list(g) + ["", "", ""])[:3]]
        if o:
            rows.append([o, t, n] if note else [o, t])
    if fmt == "json":
        keys = ("original", "translation", "type")
        return json.dumps([dict(zip(keys, r)) for r in rows], ensure_ascii=False, indent=1), len(rows)
    if fmt in ("csv", "tsv"):
        buf = io.StringIO()
        w = csv.writer(buf, delimiter="," if fmt == "csv" else "\t", lineterminator="\r\n")
        w.writerow(["original", "translation", "type"][:3 if note else 2])
        w.writerows(rows)
        return buf.getvalue(), len(rows)
    return "".join(f"{r[0]} = {r[1]}".rstrip() + (f" | {r[2]}" if note and r[2] else "") + "\n" for r in rows), len(rows)


def decode_text(raw: bytes) -> str:
    """ไฟล์ข้อความ: UTF-8, UTF-16 (Excel "Unicode Text") หรือ ANSI ไทย (Excel บันทึกเป็น CSV ธรรมดา)"""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp874", "replace")


def parse_glossary(content: str, fmt: str | None = None) -> tuple[list[list[str]], int]:
    """อ่านสมุดคำจากทุกรูปแบบของ glossary_text คืน ([[ต้นฉบับ, คำแปล, ชนิดคำ]], จำนวนบรรทัดที่อ่านไม่ได้)"""
    s = content.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    lines = [ln for ln in s.split("\n") if ln.strip()]
    if not lines:
        return [], 0
    wrong = ValueError("นี่คือไฟล์ข้อความในเกม ไม่ใช่สมุดคำ ให้ใช้ปุ่ม ⬆ Import ที่แถบด้านบนแทน")
    if any(HEADER_RE.match(ln) for ln in lines):
        raise wrong
    if fmt is None:
        head = [c.strip().lower() for c in re.split(r"[,;\t]", lines[0])]
        if re.match(r"\s*[\[{]\s*[\[{\"\]}]", s):
            fmt = "json"
        elif "\t" in s or "original" in head:
            fmt = "csv"
    rows, skipped = [], 0
    if fmt == "json":
        try:
            data = json.loads(s)
        except ValueError:
            raise ValueError("อ่าน JSON ไม่ได้ ไฟล์อาจไม่ครบ") from None
        if isinstance(data, dict):  # {"obama": "โอบามา"}
            data = [[k, v] for k, v in data.items()]
        for d in data if isinstance(data, list) else []:
            if isinstance(d, dict):
                if "id" in d and "context" in d:
                    raise wrong
                rows.append([d.get("original"), d.get("translation"), d.get("type")])
            elif isinstance(d, list):
                rows.append(d)
            else:
                skipped += 1
    elif fmt == "csv":
        delim = "\t" if "\t" in lines[0] else ";" if ";" in lines[0] and "," not in lines[0] else ","
        table = [r for r in csv.reader(io.StringIO(s), delimiter=delim) if any(c.strip() for c in r)]
        head = [c.strip().lower() for c in table[0]]
        if "original" in head:
            if "id" in head and "context" in head:
                raise wrong
            cols = [head.index(k) if k in head else -1 for k in ("original", "translation", "type")]
            table = [[r[c] if 0 <= c < len(r) else "" for c in cols] for r in table[1:]]
        rows = table
    else:
        for ln in lines:
            m = re.match(r"\s*(.+?)\s+[=＝](?:\s+(.*))?$", ln) or re.match(r"\s*([^=＝]+)[=＝](.*)$", ln)
            if not m:
                skipped += 1
                continue
            t, _, n = (" " + (m.group(2) or "")).partition(" | ")
            rows.append([m.group(1), t, n])
    out = {}
    for r in rows:
        o, t, n = [re.sub(r"\s+", " ", str(x or "")).strip() for x in (list(r) + ["", "", ""])[:3]]
        if o:
            out[o] = [o, t, n]
        else:
            skipped += 1
    return list(out.values()), skipped


class Terms:
    """คำที่กำหนดคำแปลเอง: หาในต้นฉบับ, ซ่อนก่อนส่งให้เครื่องแปล, บังคับคำแปลให้ตรง"""

    def __init__(self, pairs):
        pairs = [(o, t) for o, t in pairs if o and t]
        # รหัสแทนคำ ⟦W1⟧ ⟦W2⟧ ... ตามลำดับในสมุดคำ (คำแปลเดียวกัน = รหัสเดียวกัน)
        # AI เห็นแค่รหัส ไม่เห็นว่าคำนั้นแปลว่าอะไร
        self.ph: dict[str, str] = {}
        for _, t in pairs:
            if t not in self.ph:
                self.ph[t] = f"W{len(self.ph) + 1}"
        self.by_ph = {v: k for k, v in self.ph.items()}
        self.pairs = sorted(pairs, key=lambda x: -len(x[0]))
        self.th = {self._k(o): t for o, t in self.pairs}
        self.th_set = {t for _, t in self.pairs}
        self.re = re.compile("|".join(_term_pat(o) for o, _ in self.pairs)) if self.pairs else None

    @staticmethod
    def _k(o: str) -> str:
        return o.lower() if _is_ascii(o) else o

    def __bool__(self):
        return bool(self.pairs)

    def find(self, text: str) -> list[tuple[str, str]]:
        """คำที่อยู่ในข้อความ [(ต้นฉบับ, ไทย)] ไม่ซ้ำ"""
        if not self.re or not text:
            return []
        out = {}
        for m in self.re.finditer(text):
            k = self._k(m.group(0))
            o = next((o for o, _ in self.pairs if self._k(o) == k), m.group(0))
            out.setdefault(o, self.th[k])
        return list(out.items())

    def mask(self, text: str) -> str:
        """オバマが来た -> ⟦W1⟧が来た (AI ไม่เห็นคำแปล ต้องคงรหัสไว้ทั้งก้อน)"""
        if not self.re or not text:
            return text
        return self.re.sub(lambda m: "⟦" + self.ph[self.th[self._k(m.group(0))]] + "⟧", text)

    def used_ph(self, text: str) -> list[str]:
        """รหัส ⟦Wn⟧ ที่อยู่ในข้อความที่ซ่อนคำแล้ว"""
        return [p for p in dict.fromkeys(re.findall(r"⟦(W\d+)⟧", text or "")) if p in self.by_ph]

    def fill(self, text: str) -> str | None:
        """ข้อความที่มีแต่คำที่กำหนดไว้ (+โค้ด/เครื่องหมาย) แปลได้เลยไม่ต้องส่งเครื่องแปล"""
        if not self.re or not text or not self.re.search(text):
            return None
        rest = GAME_CODE_RE.sub("", self.re.sub("", text))
        if re.search(r"[^\W\d_]", rest):
            return None
        return self.re.sub(lambda m: self.th[self._k(m.group(0))], text)

    def fix(self, orig: str, tr: str, old: dict | None = None) -> tuple[str, list[tuple[str, str]]]:
        """บังคับคำแปลของคำที่กำหนดไว้: ถอด ⟦..⟧, เปลี่ยนคำแปลเก่า (old {ต้นฉบับ: ไทยเดิม}) เป็นคำใหม่,
        คำต้นฉบับที่ AI ปล่อยไว้ไม่แปล -> คำไทย  คืน (คำแปล, คำที่ยังไม่ตรง)"""
        if not tr:
            return tr, []

        def unbr(m):
            s = m.group(1).strip()
            if s.upper() in self.by_ph:
                return self.by_ph[s.upper()]
            if s in self.th_set:
                return s
            if self._k(s) in self.th:
                return self.th[self._k(s)]
            return m.group(0)
        tr = TERM_PH_RE.sub(unbr, tr)
        miss = []
        for o, t in self.find(orig):
            if t in tr:
                continue
            ot = (old or {}).get(o)
            if ot and ot != t and ot in tr:
                tr = tr.replace(ot, t)
                continue
            # AI ทิ้งวงเล็บ เหลือแค่ W1
            bare = re.compile(r"(?<![A-Za-z0-9])" + self.ph[t] + r"(?![0-9])", re.I)
            if bare.search(tr):
                tr = bare.sub(lambda _m: t, tr)
                continue
            # คำต้นฉบับ (หรือคำอื่นในสมุดที่แปลเหมือนกัน เช่น オバマ/Obama) ค้างอยู่ในคำแปล -> คำไทย
            hit = False
            for o2, t2 in self.pairs:
                if t2 == t and re.search(_term_pat(o2), tr):
                    tr = re.sub(_term_pat(o2), lambda _m: t, tr)
                    hit = True
            if not hit:
                miss.append((o, t))
        return tr, miss


def code_key(c: str) -> str:
    # \n[1] กับ \N[1] ในเกมใช้แทนกันได้ (RPG Maker ไม่สนตัวพิมพ์เล็ก/ใหญ่)
    return c.lower() if c.startswith("\\") else c


def restore_codes(orig: str, tr: str) -> tuple[str, list[str]]:
    """ใส่โค้ดของต้นฉบับกลับ: ⟦n⟧ -> โค้ดตัวที่ n และซ่อมโค้ดที่ AI ทำเพี้ยน
    (หาย backslash, backslash กลายเป็น ＼/¥, วงเล็บเต็มความกว้าง) คืน (คำแปล, โค้ดที่ยังหาย)"""
    codes = GAME_CODE_RE.findall(orig)
    if codes and CODE_PH_RE.search(tr):
        tr = CODE_PH_RE.sub(lambda m: codes[int(m.group(1)) - 1] if 0 < int(m.group(1)) <= len(codes) else "", tr)
    have = [code_key(c) for c in GAME_CODE_RE.findall(tr)]
    missing = []
    for c in codes:
        k = code_key(c)
        if k in have:
            have.remove(k)
            continue
        m = re.fullmatch(r"\\+([A-Za-z]+)\[([^\]]*)\]", c)
        fixed = False
        if m:
            pat = re.compile(rf"(?:{BSL})?{re.escape(m.group(1))}\s*[\[［]\s*{re.escape(m.group(2))}\s*[\]］]", re.I)
            for mm in pat.finditer(tr):
                if code_key(mm.group(0)) != k:  # ตัวที่ถูกอยู่แล้วนับไปแล้ว
                    tr = tr[:mm.start()] + c + tr[mm.end():]
                    fixed = True
                    break
        elif c.startswith("\\") and len(c.lstrip("\\")) == 1:
            mm = re.search(rf"(?:＼|¥|￥){re.escape(c.lstrip(chr(92)))}", tr)
            if mm:
                tr = tr[:mm.start()] + c + tr[mm.end():]
                fixed = True
        if not fixed:
            missing.append(c)
    return tr, missing


# ---------------------------------------------------------------- ตรวจ/ซ่อมคำแปล (🩺 ตรวจคำแปล)
# บรรทัดขยะที่ AI ชอบติดมา: หัว <<<12>>>, ``` ของ code block
JUNK_LINE_RE = re.compile(r"^\s*(?:<<<\s*\d*[^>\n]*>{0,3}|>>>|```[\w-]*)\s*$", re.M)
# \ ที่ไม่ได้เป็นโค้ดเกม (เช่น "\ " หรือ "\ก") เกมจะกลืน \ ทิ้ง/อาจกินตัวถัดไป
STRAY_BSL_RE = re.compile(r"(?<!\\)\\(?![A-Za-z{}$.|!><^\\])")


def _edge_codes(orig: str) -> tuple[list[str], list[str]]:
    """โค้ดที่อยู่ติดหัวข้อความ (เช่น \\C[2] ก่อนคำแรก) และท้ายข้อความ (\\C[0] \\! \\| ปิดท้าย)"""
    head, tail = [], []
    pos = 0
    for m in GAME_CODE_RE.finditer(orig):
        if orig[pos:m.start()].strip():
            break
        head.append(m.group(0))
        pos = m.end()
    if pos >= len(orig.rstrip()):  # ทั้งข้อความมีแต่โค้ด
        return head, []
    end = len(orig.rstrip())
    for m in reversed(list(GAME_CODE_RE.finditer(orig))):
        if orig[m.end():end].strip() or m.start() < pos:
            break
        tail.insert(0, m.group(0))
        end = m.start()
    return head, tail


def auto_fix(orig: str, tr: str, terms: "Terms | None" = None, kind: str = "msg") -> tuple[str, list[str]]:
    """ซ่อมคำแปลเท่าที่ทำได้โดยไม่ต้องแปลใหม่ คืน (คำแปลใหม่, โค้ดที่ยังหาย)
    1) ⟦n⟧ -> โค้ดเกม, โค้ดที่ AI ทำเพี้ยน (＼N[1], N[1], \\N［1］) -> ของเดิม
    2) ⟦W1⟧ (คำในสมุดคำ) -> คำไทย  3) ลบบรรทัดขยะ <<<12>>> / ```
    4) โค้ดที่หายซึ่งในต้นฉบับอยู่หัว/ท้ายข้อความ -> ใส่กลับหัว/ท้าย  5) ลบ \\ ที่ไม่ใช่โค้ด"""
    if not tr:
        return tr, []
    new = tr
    if JUNK_LINE_RE.search(new):
        cleaned = re.sub(r"\n{2,}", "\n", JUNK_LINE_RE.sub("", new)).strip("\n")
        if cleaned.strip():
            new = cleaned
    new, missing = restore_codes(orig, new)
    if terms:
        new, _ = terms.fix(orig, new)
    # ⟦n⟧ ที่เกินจำนวนโค้ดของต้นฉบับ = ขยะ
    new = CODE_PH_RE.sub("", new) if not GAME_CODE_RE.search(orig) else new
    if missing:
        head, tail = _edge_codes(orig)
        h, t = list(head), list(tail)
        pre, post, still = "", "", []
        for c in missing:
            if c in h:
                h.remove(c)
                pre += c
            elif c in t:
                t.remove(c)
                post += c
            else:
                still.append(c)
        if pre or post:  # missing เรียงตามต้นฉบับอยู่แล้ว
            new, missing = restore_codes(orig, pre + new + post)
    if kind not in ("script", "js"):
        new = STRAY_BSL_RE.sub("", new)
    return new, missing


HEADER_RE = re.compile(r"^\s*<<<\s*(\d+)\s*(?:\|[^>\n]*)?>>>[ \t]*(.*)$")
PARTIAL_HEADER_RE = re.compile(r"^\s*<<<\s*\d*\s*(?:\|[^>\n]*)?>{0,2}\s*$")


def sha1(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def loc_key(rel: str, loc: dict) -> str:
    return rel.replace("\\", "/") + "|" + json.dumps(loc, sort_keys=True, ensure_ascii=False)


def raw_text(e: dict) -> str:
    """ข้อความเดิมในไฟล์เกม (e["text"] คือต้นฉบับที่ใช้แปล ซึ่งผู้ใช้อาจแก้ไว้ ✏️)"""
    return e.get("raw", e["text"])


def read_json(fp):
    text, _ = rpgmaker.read_text_file(fp)
    return json.loads(text)


# ------------------------------------------------------------ ผู้พูด / สรรพนามประจำตัวละคร
VOICE_FIELDS = ("self", "you", "end", "note")
NO_SPEAKER = "*"  # กุญแจของบทพูดที่ไม่มีชื่อผู้พูด (บทบรรยาย / ความคิดตัวเอก)
_CODE_IN_NAME = re.compile(r"\\+[A-Za-z]+\[[^\]\n]*\]|\\+[A-Za-z]+<[^>\n]*>|\\+[{}$.|!><^]")
_NAME_PUNCT = re.compile(r"[。、！？!?…「」『』（）()，,.\"“”]")


def who(e: dict) -> str:
    """ชื่อผู้พูดของข้อความ (ใช้เป็นกุญแจของสรรพนาม) เช่น "アリス" หรือ "Actor1 0" (รูปหน้า + ลำดับ)"""
    sp = e.get("speaker") or ""
    return sp[1:-1] if sp.startswith("[") and sp.endswith("]") else sp


def voice_key(e: dict) -> str:
    """กุญแจสรรพนามของบทพูด: ชื่อผู้พูด หรือ NO_SPEAKER ถ้าเป็นบทพูดที่ไม่มีชื่อ (ข้อความอื่นๆ = "")"""
    return (who(e) or NO_SPEAKER) if e.get("t") == "msg" else ""


def clean_voices(v) -> dict:
    out = {}
    if isinstance(v, dict):
        for k, d in v.items():
            if not isinstance(k, str) or not k.strip() or not isinstance(d, dict):
                continue
            d2 = {f: str(d.get(f) or "").strip()[:200] for f in VOICE_FIELDS}
            if any(d2.values()):
                out[k.strip()] = d2
    return out


def voice_rules(voices: dict, whos, en: bool = False) -> str:
    """คำสั่งเรื่องสรรพนามของผู้พูดที่อยู่ในชุดข้อความนี้ (ค่าเริ่มต้น AI ปรับตามฉากได้)"""
    seen, rows = set(), []
    for w in whos:
        if not w or w in seen or w not in voices:
            continue
        seen.add(w)
        d = voices[w]
        label = (("Lines with no speaker name (narration / the protagonist's thoughts)" if en
                  else "บรรทัดที่ไม่มีชื่อผู้พูด (บทบรรยาย / ความคิดของตัวเอก)") if w == NO_SPEAKER else w)
        if en:
            parts = [f'refers to self as "{d["self"]}"' if d["self"] else "",
                     f'calls the listener "{d["you"]}"' if d["you"] else "",
                     f'ends sentences with "{d["end"]}"' if d["end"] else "",
                     d["note"]]
        else:
            parts = [f'แทนตัวเองว่า "{d["self"]}"' if d["self"] else "",
                     f'เรียกคนที่คุยด้วยว่า "{d["you"]}"' if d["you"] else "",
                     f'คำลงท้าย "{d["end"]}"' if d["end"] else "",
                     d["note"]]
        rows.append(f"- {label}: " + " · ".join(x for x in parts if x))
    if not rows:
        return ""
    if en:
        head = ("Default Thai pronouns per speaker (match the item's speaker). Use them consistently as the default, "
                "but you may change them when the scene calls for it, e.g. anger, a fight or a violent scene "
                "(แก / กู / มึง), or more polite words toward someone of higher status:")
    else:
        head = ("สรรพนามประจำตัวละคร (ดูจากชื่อผู้พูด) ให้ใช้ตามนี้เป็นค่าเริ่มต้นอย่างสม่ำเสมอ "
                "แต่เปลี่ยนได้เมื่อฉากต้องการ เช่น โกรธ ทะเลาะ ฉากรุนแรง อาจใช้ แก / กู / มึง "
                "หรือพูดกับคนที่สูงกว่าอาจสุภาพขึ้น:")
    return head + "\n" + "\n".join(rows)


def decrypt_rpg_image(raw: bytes, key_hex: str) -> bytes:
    """ไฟล์รูป .rpgmvp / .png_ ของ MV/MZ: ตัดหัว 16 ไบต์ แล้ว XOR 16 ไบต์แรกด้วยคีย์ใน System.json"""
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return raw
    body = bytearray(raw[16:])
    try:
        key = bytes.fromhex(key_hex)
    except ValueError:
        key = b""
    if len(key) >= 16:
        for i in range(16):
            body[i] ^= key[i]
    else:  # ไม่มีคีย์: หัว PNG เหมือนกันทุกไฟล์ ใส่กลับเองได้
        body[:16] = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    return bytes(body)


class Project:
    def __init__(self, path: str):
        path = os.path.abspath(path)
        if os.path.isfile(path):
            path = os.path.dirname(path)
        www = rpgmaker.find_rpg_www(path)
        if not www:
            if rpgmaker.looks_like_packed_rpg(path):
                raise ValueError("เกมนี้ถูกแพ็กรวมไว้ในไฟล์ .exe ต้องแตกไฟล์ออกมาก่อน "
                                 "(ให้มีโฟลเดอร์ www\\data หรือ data) แล้วลากโฟลเดอร์ที่แตกแล้วมาวาง")
            if any(f.lower().endswith((".rgss3a", ".rgss2a", ".rgssad")) for f in os.listdir(path)) or \
                    os.path.isdir(os.path.join(path, "Data")) and any(
                        f.lower().endswith((".rvdata2", ".rvdata", ".rxdata")) for f in os.listdir(os.path.join(path, "Data"))):
                raise ValueError("นี่คือเกม RPG Maker VX / VX Ace / XP ตอนนี้โปรแกรมรองรับเฉพาะ MV และ MZ")
            raise ValueError("ไม่พบไฟล์เกม RPG Maker MV/MZ ในโฟลเดอร์นี้ (ต้องมี data\\System.json)")
        self.root = path
        self.www = www
        self.app_dir = os.path.dirname(www) if os.path.basename(www).lower() == "www" else www
        self.engine = "MZ" if os.path.isfile(os.path.join(www, "js", "rmmz_core.js")) else "MV"
        self.lock = threading.RLock()
        self.entries: list[dict] = []
        self.groups: list[dict] = []
        self.tr: dict[str, str] = {}      # key -> คำแปล
        self.memory: dict[str, str] = {}  # ข้อความต้นฉบับ -> คำแปล (ใช้เติมให้ข้อความที่ซ้ำกัน)
        self.title = ""
        self.glossary: list[list[str]] = []  # [ต้นฉบับ, ไทย, หมายเหตุ] ชื่อตัวละคร/คำเฉพาะ
        self.fit_user: dict = {}  # ตั้งค่าจัดข้อความให้พอดีกล่อง (ปรับเอง)
        self.check_ok: dict[str, str] = {}  # key -> คำแปลที่ผู้ใช้กด "ไม่เป็นไร" ใน 🩺 ตรวจคำแปล
        # ผู้พูด -> {"self": แทนตัวเอง, "you": เรียกคนฟัง, "end": คำลงท้าย, "note": นิสัย/วิธีพูด}
        self.voices: dict[str, dict] = {}
        # ต้นฉบับที่ผู้ใช้แก้ ✏️ key -> {"o": ในเกม, "x": ที่แก้, "t": เวลา, "tr": คำแปลตอนที่แก้}
        self.src_edit: dict[str, dict] = {}
        # ข้อความที่ Export ล่าสุด {เลข: แฮชของตำแหน่ง+ต้นฉบับ} ถ้าเลขเปลี่ยน (เกม/โปรแกรมอัปเดต) Import จะหาข้อที่ถูกให้
        self.exports: dict[str, str] = {}
        self.load_errors: list[str] = []
        self._extract()
        self._load()
        self._apply_src_edits()
        self.history = history.History(os.path.join(self.app_dir, history.HISTORY_FILE),
                                       {e["key"]: raw_text(e) for e in self.entries})

    # ------------------------------------------------------------ ดึงข้อความ
    @property
    def project_path(self) -> str:
        return os.path.join(self.app_dir, PROJECT_FILE)

    def _extract(self) -> None:
        data_dir = os.path.join(self.www, "data")
        map_names = {}
        map_order = {}
        try:
            infos = read_json(rpgmaker.src_of(os.path.join(data_dir, "MapInfos.json")))
            for mi in infos:
                if mi:
                    map_names[mi["id"]] = mi.get("name") or ""
                    map_order[mi["id"]] = mi.get("order", mi["id"])
        except Exception:  # noqa: BLE001
            pass
        try:
            sysd = read_json(rpgmaker.src_of(os.path.join(data_dir, "System.json")))
            self.title = sysd.get("gameTitle") or ""
        except Exception:  # noqa: BLE001
            pass
        if not self.title:
            self.title = os.path.basename(self.root.rstrip("\\/"))

        groups: dict[str, dict] = {}

        def group(gid, kind, name, order, cat=None):
            if gid not in groups:
                groups[gid] = {"id": gid, "kind": kind, "name": name, "order": order, "cat": cat, "subs": []}
            return groups[gid]

        for rel in rpgmaker.list_targets(self.www):
            fname = os.path.basename(rel)
            fp = os.path.join(self.www, rel)
            try:
                if rel.endswith(".json"):
                    data = read_json(rpgmaker.src_of(fp))
                    ents = rpgmaker.extract_json(fname, data)
                else:
                    data = None
                    ents = rpgmaker.extract_target(self.www, rel)
            except Exception as e:  # noqa: BLE001
                self.load_errors.append(f"{rel}: {e}")
                continue
            # ลำดับของรายการคำสั่ง event + คอมเมนต์ (ใช้บอกฉาก) + ข้อมูลหน้าคน
            list_meta = {}
            if data is not None:
                for lidx, (lpath, lst, elabel) in enumerate(rpgmaker.iter_event_lists(fname, data)):
                    list_meta[json.dumps(lpath)] = (lidx, elabel, lst)
            m = re.match(r"Map(\d+)\.json$", fname)
            for e in ents:
                loc = e["loc"]
                t = loc["t"]
                key = loc_key(rel, loc)
                ent = {"key": key, "file": rel, "t": t, "text": e["text"], "label": e["label"],
                       "speaker": "", "ctx": "", "sort": (0, 0, 0)}
                lp = json.dumps(loc["list"]) if "list" in loc else None
                meta = list_meta.get(lp) if lp else None
                if meta:
                    lidx, elabel, lst = meta
                    ent["sort"] = (1, lidx, loc["i"])
                    ent["sub"] = elabel
                    ent["ctx"] = self._context(lst, loc["i"])
                    if t == "msg" and loc.get("code") == 401:
                        ent["speaker"] = self._speaker(lst, loc["i"])
                        hd = lst[loc["i"] - 1] if loc["i"] > 0 else {}
                        ent["face"] = bool(hd.get("code") == 101 and (hd.get("parameters") or [""])[0])
                        if ent["face"]:
                            hp = hd["parameters"]
                            ent["fimg"] = [hp[0], hp[1] if len(hp) > 1 and isinstance(hp[1], int) else 0]
                # จัดหมวด
                if m and t != "field":
                    mid = int(m.group(1))
                    nm = map_names.get(mid, "")
                    g = group(f"map{mid:03d}", "map", f"{mid:03d} {nm}".strip(), (0, map_order.get(mid, mid)))
                elif m:
                    g = group("mapnames", "other", "ชื่อแผนที่", (9, 9), "mapnames")
                    ent["label"] = f"แผนที่ {int(m.group(1)):03d} {map_names.get(int(m.group(1)), '')}"
                elif fname == "CommonEvents.json":
                    g = group("ce", "ce", "เหตุการณ์ส่วนกลาง (Common Events)", (1, 0))
                elif fname == "Scenario.json":
                    g = group("scenario", "ce", "บทสนทนาหลัก (Scenario.json)", (0, -1))
                    if t == "plugname":
                        ent["sub"] = "ชื่อผู้พูด (แปลครั้งเดียว ใช้ทุกฉาก)"
                        ent["sort"] = (0, 0, 0)
                elif fname == "Troops.json":
                    g = group("troops", "troop", "ฉากต่อสู้ (Troops)", (2, 0))
                elif fname in DB_CATS:
                    cid, cname = DB_CATS[fname]
                    g = group(cid, "other", cname, (9, list(DB_CATS).index(fname)), cid)
                    ent["label"] = self._db_label(fname, loc, data, e["label"])
                    if fname == "System.json":
                        p0 = loc["path"][0]
                        ent["sub"] = SYSTEM_SUB.get(loc["path"][1] if p0 == "terms" else p0, p0)
                    elif loc["path"][1] in FIELD_TH:
                        ent["sub"] = FIELD_TH[loc["path"][1]]
                        ent["sort"] = (2, list(FIELD_TH).index(loc["path"][1]), loc["path"][0])
                else:
                    g = group("plugins", "other", "ปลั๊กอิน (js)", (9, 99), "plugins")
                    ent["sub"] = fname
                ent["group"] = g["id"]
                self.entries.append(ent)
        # เรียงตามลำดับเกม
        order = {gid: g["order"] for gid, g in groups.items()}
        self.entries.sort(key=lambda e: (order[e["group"]], e["group"], e["file"], e["sort"]))
        for i, e in enumerate(self.entries):
            e["id"] = i
            del e["sort"]
        # sub groups (event) สำหรับแถบซ้าย
        for e in self.entries:
            g = groups[e["group"]]
            sub = e.get("sub") or ""
            if not g["subs"] or g["subs"][-1]["name"] != sub:
                g["subs"].append({"name": sub, "first": e["id"], "count": 0})
            g["subs"][-1]["count"] += 1
        self.groups = sorted(groups.values(), key=lambda g: g["order"])
        for g in self.groups:
            g.pop("order", None)
        self.by_key = {e["key"]: e for e in self.entries}
        self._assign_speakers()

    # ------------------------------------------------------------ ผู้พูด
    def _assign_speakers(self) -> None:
        """หาชื่อผู้พูดของบทพูดให้ครบที่สุด: ช่องชื่อ (MZ/ปลั๊กอิน), รหัส N[n] -> ชื่อตัวละคร,
        【ชื่อ】 / ชื่อ「 / บรรทัดแรกที่เป็นแค่ชื่อ ในข้อความ ถ้าไม่เจอใช้รูปหน้า [Actor1 0]"""
        actors = {}
        for e in self.entries:
            if e["group"] == "actors" and e["key"].endswith('"name"], "t": "field"}'):
                try:
                    actors[int(json.loads(e["key"].split("|", 1)[1])["path"][0])] = e["text"]
                except Exception:  # noqa: BLE001
                    pass

        def clean(n: str) -> str:
            n = re.sub(r"\\+[Nn]\[(\d+)\]", lambda m: actors.get(int(m.group(1)), m.group(0)), n or "")
            if re.search(r"\\+[A-Za-z]+\[", n) and re.fullmatch(r"(?:\s|\\+[A-Za-z]+\[[^\]\n]*\])*", n):
                return ""
            n = re.sub(r"\\+[NnPp]\[(\d+)\]", lambda m: m.group(0).lstrip("\\"), n)  # \N[9] ที่ไม่รู้ชื่อ -> N[9]
            n = _CODE_IN_NAME.sub("", n).strip().strip("　").rstrip("：:").strip()
            if not n or len(n) > 24 or not re.search(r"[^\W\d_]", n) or _NAME_PUNCT.search(n):
                return ""
            return n

        code = r"(?:\\+[A-Za-z]+\[[^\]\n]*\])"
        re_br = re.compile(r"^\s*" + code + r"*\s*[【\[]((?:" + code + r"|[^】\]\n]){1,24})[】\]]")
        re_q = re.compile(r"^\s*((?:" + code + r"|[^\s「『（(：:\\]){1,24})\s*[「『]")
        for e in self.entries:
            if e["t"] != "msg" or '"code": 401' not in e["key"]:
                continue
            sp = e["speaker"]
            name = clean(sp) if sp and not sp.startswith("[") else ""
            if not name:
                lines = e["text"].split("\n")
                first = lines[0]
                m = re_br.match(first)
                if not m:
                    m = re_q.match(first)
                    # ชื่อ「...」 ต้องเป็นทั้งกล่อง (กันประโยคอย่าง 今日は「魔法」の日)
                    tail = _CODE_IN_NAME.sub("", e["text"]).rstrip()
                    if m and ("」" in tail or "』" in tail) and not tail.endswith(("」", "』")):
                        m = None
                if m:
                    name = clean(m.group(1))
                elif len(lines) >= 2 and (re.search(r"\\+[Cc]\[\d+\]|\\+[Nn]\[\d+\]", first)
                                          or first.rstrip().endswith(("：", ":"))
                                          or re.match(r"\s*(?:\\+[A-Za-z]+\[[^\]\n]*\])*\s*[「『（(\"“]", lines[1])):
                    name = clean(first)
            if name:
                e["speaker"] = name

    def speakers(self) -> list[dict]:
        """รายชื่อผู้พูดในเกม เรียงตามจำนวนบท พร้อมตัวอย่างบทพูดและรูปหน้าที่ใช้บ่อยสุด"""
        st: dict[str, dict] = {}
        for e in self.entries:
            if e["t"] != "msg":
                continue
            w = who(e) or NO_SPEAKER
            d = st.setdefault(w, {"who": w, "n": 0, "done": 0, "samples": [], "faces": {}, "first": e["id"]})
            d["n"] += 1
            if self.tr.get(e["key"]):
                d["done"] += 1
            if len(d["samples"]) < 3 and len(e["text"]) > 4:
                d["samples"].append(e["text"][:120])
            if e.get("fimg"):
                fk = f"{e['fimg'][0]}|{e['fimg'][1]}"
                d["faces"][fk] = d["faces"].get(fk, 0) + 1
        out = []
        for d in st.values():
            faces = d.pop("faces")
            if faces:
                f, i = max(faces, key=faces.get).rsplit("|", 1)
                d["face"] = [f, int(i)]
            d["face_only"] = d["who"] != (self.entries[d["first"]]["speaker"] or NO_SPEAKER)
            out.append(d)
        out.sort(key=lambda d: (d["who"] != NO_SPEAKER, d["face_only"], -d["n"]))
        return out

    def voice_ids(self, whos, only_translated: bool = True) -> list[int]:
        ws = set(whos)
        return [e["id"] for e in self.entries if voice_key(e) in ws
                and (self.tr.get(e["key"]) or not only_translated)]

    def face_png(self, name: str) -> bytes | None:
        if not name or re.search(r"[\\/:]|\.\.", name):
            return None
        d = os.path.join(self.www, "img", "faces")
        key = ""
        try:
            key = read_json(rpgmaker.src_of(os.path.join(self.www, "data", "System.json"))).get("encryptionKey") or ""
        except Exception:  # noqa: BLE001
            pass
        for ext in (".png", ".rpgmvp", ".png_"):
            fp = os.path.join(d, name + ext)
            if os.path.isfile(fp):
                with open(fp, "rb") as f:
                    return decrypt_rpg_image(f.read(), key)
        return None

    @staticmethod
    def _speaker(lst, i) -> str:
        j = i - 1
        while j >= 0 and lst[j].get("code") in (0,):
            j -= 1
        if j >= 0 and lst[j].get("code") == 101:
            p = lst[j].get("parameters") or []
            name = p[4] if len(p) > 4 and isinstance(p[4], str) else ""
            # Saba_Tachie: ชื่อผู้พูดอยู่ในคำสั่งปลั๊กอินก่อนกล่องข้อความ
            for k in range(j - 1, max(-1, j - 10), -1):
                c = lst[k]
                if c.get("code") in (101, 401):
                    break
                p0 = (c.get("parameters") or [""])[0]
                if c.get("code") == 356 and isinstance(p0, str):
                    if p0.startswith("Tachie showName "):
                        name = name or p0[len("Tachie showName "):]
                        break
                    if p0.startswith("Tachie hideName"):
                        break
            face = p[0] if p and isinstance(p[0], str) else ""
            if name:
                return name
            if face:
                return f"[{face}{'' if len(p) < 2 else ' ' + str(p[1])}]"
        return ""

    @staticmethod
    def _context(lst, i) -> str:
        """คอมเมนต์ (108/408) ที่อยู่ก่อนหน้าข้อความ ใช้เป็นหัวข้อฉาก"""
        j = i - 1
        steps = 0
        while j >= 0 and steps < 3:
            c = lst[j].get("code")
            if c == 408:
                j -= 1
                continue
            if c == 108:
                lines = [(lst[j].get("parameters") or [""])[0]]
                k = j + 1
                while k < len(lst) and lst[k].get("code") == 408:
                    lines.append((lst[k].get("parameters") or [""])[0])
                    k += 1
                return "\n".join(str(x) for x in lines)[:200]
            if c in (401, 405, 102, 402, 403, 404):
                return ""
            j -= 1
            steps += 1
        return ""

    @staticmethod
    def _db_label(fname, loc, data, fallback) -> str:
        path = loc["path"]
        if fname == "System.json":
            return fallback.replace("System ", "")
        try:
            item = data[path[0]]
            name = item.get("name") or ""
            return f"#{path[0]} {name}" if path[1] != "name" else f"#{path[0]}"
        except Exception:  # noqa: BLE001
            return fallback

    # ------------------------------------------------------------ คำแปล
    def _load(self) -> None:
        if os.path.isfile(self.project_path):
            try:
                with open(self.project_path, encoding="utf-8") as f:
                    pdata = json.load(f)
                self.glossary = [list(g)[:3] + [""] * (3 - len(g)) for g in pdata.get("glossary", []) if g and g[0]]
                self.fit_user = pdata.get("fit") or {}
                self.check_ok = {k: v for k, v in (pdata.get("check_ok") or {}).items() if isinstance(v, str)}
                self.voices = clean_voices(pdata.get("voices"))
                self.exports = {k: v for k, v in (pdata.get("exports") or {}).items() if isinstance(v, str)}
                self.src_edit = {k: r for k, r in (pdata.get("src_edit") or {}).items()
                                 if isinstance(r, dict) and isinstance(r.get("o"), str) and isinstance(r.get("x"), str)}
                stale = []
                for key, (orig, tr) in pdata.get("tr", {}).items():
                    if tr:
                        self.memory.setdefault(orig, tr)
                    e = self.by_key.get(key)
                    if e and e["text"] == orig:
                        self.tr[key] = tr
                    else:
                        stale.append((orig, tr))
                # ข้อความที่ตำแหน่งเปลี่ยน (เกมอัปเดต) -> จับคู่ด้วยต้นฉบับ
                if stale:
                    for e in self.entries:
                        if e["key"] not in self.tr and e["text"] in self.memory:
                            self.tr[e["key"]] = self.memory[e["text"]]
            except Exception as ex:  # noqa: BLE001
                self.load_errors.append(f"อ่านไฟล์โปรเจกต์ไม่ได้: {ex}")
        elif self._has_any_backup():
            n = self.recover_from_game()
            if n:
                self.recovered = n
                self.save()
        n = self.mark_already_thai()
        if n:
            self.already_thai = n
        if n or getattr(self, "no_words", 0):
            self.save()

    def _apply_src_edits(self) -> None:
        """ใส่ต้นฉบับที่เคยแก้กลับเข้า entries (อันที่ไม่ตรงกับเกมตอนนี้ยังเก็บไว้ในไฟล์โปรเจกต์)"""
        by_raw: dict[str, list[dict]] = {}
        if self.src_edit:
            for e in self.entries:
                by_raw.setdefault(e["text"], []).append(e)
        for key, r in list(self.src_edit.items()):
            e = self.by_key.get(key)
            if not e or raw_text(e) != r["o"]:
                # ข้อความย้ายตำแหน่ง (เกมอัปเดต) -> ย้ายตามถ้ารู้แน่ว่าเป็นอันไหน
                cand = [x for x in by_raw.get(r["o"], []) if x["key"] not in self.src_edit]
                if len(cand) != 1:
                    continue
                e = cand[0]
                self.src_edit[e["key"]] = self.src_edit.pop(key)
            e["raw"], e["text"] = r["o"], r["x"]

    def set_source(self, i: int, text: str) -> dict:
        """แก้ต้นฉบับที่ใช้แปล (ไฟล์เกมไม่เปลี่ยน) ว่าง / เหมือนในเกม = คืนต้นฉบับเดิม"""
        with self.lock:
            e = self.entries[i]
            k, raw = e["key"], raw_text(e)
            text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
            if not text.strip() or text == raw:
                if "raw" in e:
                    e["text"] = e.pop("raw")
                    del self.src_edit[k]
                    self.check_ok.pop(k, None)
            elif text != e["text"]:
                e["raw"], e["text"] = raw, text
                self.src_edit[k] = {"o": raw, "x": text, "t": int(time.time()), "tr": self.tr.get(k, "")}
                self.check_ok.pop(k, None)
            return {"id": i, "o": e["text"], **self._src_info(e)}

    def _src_info(self, e: dict) -> dict:
        """ro = ต้นฉบับในเกม, rt = เวลาที่แก้, rv = คำแปลตอนที่แก้ (ถ้ายังเหมือนเดิม = ยังไม่ได้แปลใหม่)"""
        if "raw" not in e:
            return {}
        r = self.src_edit[e["key"]]
        return {"ro": e["raw"], "rt": r.get("t") or 0, "rv": r.get("tr") or ""}

    def mark_already_thai(self) -> int:
        """ต้นฉบับที่เป็นไทยอยู่แล้ว -> นับว่าแปลแล้ว (คำแปล = ต้นฉบับ) จะได้ไม่ถูกเลือกไปแปล/ส่งออกซ้ำ
        ตอนใส่ลงเกมข้ามให้เอง เพราะคำแปลเท่ากับต้นฉบับ"""
        n = 0
        with self.lock:
            for e in self.entries:
                if e["key"] in self.src_edit:
                    continue
                if not self.tr.get(e["key"]) and already_thai(e["text"]):
                    self.tr[e["key"]] = e["text"]
                    n += 1
                elif not self.tr.get(e["key"]) and nothing_to_translate(e["text"]):
                    self.tr[e["key"]] = e["text"]
                    self.no_words = getattr(self, "no_words", 0) + 1
        return n

    def _has_any_backup(self) -> bool:
        for f in os.listdir(os.path.join(self.www, "data")):
            if f.endswith(rpgmaker.BACKUP_EXT):
                return True
        return False

    def recover_from_game(self) -> int:
        """เกมที่เคยแปลด้วยโปรแกรมเดิม (มีไฟล์ .bak): ดึงคำแปลจากไฟล์เกมปัจจุบันกลับมา"""
        by_file: dict[str, list[dict]] = {}
        for e in self.entries:
            by_file.setdefault(e["file"], []).append(e)
        n = 0
        for rel, ents in by_file.items():
            fp = os.path.join(self.www, rel)
            if not os.path.isfile(fp + rpgmaker.BACKUP_EXT) or not rel.endswith(".json"):
                continue
            try:
                cur = rpgmaker.extract_json(os.path.basename(rel), read_json(fp))
                orig = rpgmaker.extract_json(os.path.basename(rel), read_json(fp + rpgmaker.BACKUP_EXT))
            except Exception:  # noqa: BLE001
                continue
            for kinds in (("field", "param", "choice", "msg"), ("script",)):
                a = [x for x in orig if x["loc"]["t"] in kinds]
                b = [x for x in cur if x["loc"]["t"] in kinds]
                if len(a) != len(b) or any(x["loc"]["t"] != y["loc"]["t"] for x, y in zip(a, b)):
                    continue
                for x, y in zip(a, b):
                    if x["text"] != y["text"]:
                        key = loc_key(rel, x["loc"])
                        if key in self.by_key:
                            self.tr[key] = y["text"]
                            n += 1
        return n

    def save(self) -> None:
        with self.lock:
            out = {"version": PROJECT_VERSION, "game": self.title, "saved": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "glossary": self.glossary, "fit": self.fit_user,
                   "check_ok": {k: v for k, v in self.check_ok.items() if self.tr.get(k) == v},
                   "voices": self.voices, "src_edit": self.src_edit, "exports": self.exports,
                   "tr": {k: [raw_text(self.by_key[k]), v] for k, v in self.tr.items() if k in self.by_key and v}}
            tmp = self.project_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(out, f, ensure_ascii=False, indent=0)
            os.replace(tmp, self.project_path)
            if hasattr(self, "history"):    # ตอนเปิดเกม (_load) ยังไม่มีประวัติ
                self.history.flush()

    def check_ok_ids(self) -> list[int]:
        """ข้อความที่ผู้ใช้บอกว่าคำเตือนไม่เป็นไร (ถ้าคำแปลเปลี่ยนหลังจากนั้น จะเตือนใหม่)"""
        return [self.by_key[k]["id"] for k, v in self.check_ok.items() if k in self.by_key and self.tr.get(k) == v]

    def set_check_ok(self, ids, on: bool = True) -> None:
        with self.lock:
            for i in ids:
                i = int(i)
                if not (0 <= i < len(self.entries)):
                    continue
                k = self.entries[i]["key"]
                if on and self.tr.get(k):
                    self.check_ok[k] = self.tr[k]
                else:
                    self.check_ok.pop(k, None)

    def set_tr(self, changes: dict, src="edit") -> int:
        """changes: {id: คำแปล}  src: ที่มาของคำแปล (เก็บในประวัติ) เป็นข้อความเดียว หรือ {id: ที่มา}"""
        n = 0
        with self.lock:
            for sid, tr in changes.items():
                i = int(sid)
                if not (0 <= i < len(self.entries)):
                    continue
                e = self.entries[i]
                tr = (tr or "").replace("\r\n", "\n").replace("\r", "\n")
                if tr.strip() == "":
                    tr = ""
                s = src if isinstance(src, str) else str(src.get(str(sid)) or "edit")
                self.history.record(e["key"], self.tr.get(e["key"], ""), tr, s)
                if not tr:
                    self.tr.pop(e["key"], None)
                else:
                    self.tr[e["key"]] = tr
                n += 1
        return n

    def info(self) -> dict:
        return {
            "title": self.title, "root": self.root, "www": self.www, "engine": self.engine,
            "groups": self.groups, "other_cats": OTHER_CATS, "errors": self.load_errors,
            "recovered": getattr(self, "recovered", 0),
            "already_thai": getattr(self, "already_thai", 0),
            "no_words": getattr(self, "no_words", 0),
            "glossary": self.glossary,
            "check_ok": self.check_ok_ids(),
            "voices": self.voices,
            "fit": self.fit_cfg(), "fit_widths": fit.width_table(),
            "entries": [{"id": e["id"], "g": e["group"], "t": e["t"], "s": e.get("sub", ""), "l": e["label"],
                         "sp": e["speaker"], "c": e["ctx"], "o": e["text"], "tr": self.tr.get(e["key"], ""), **self._src_info(e),
                         **({"f": 1} if e.get("face") else {}), **({"sc": 1} if '"code": 405' in e["key"] or '"code":405' in e["key"] else {})}
                        for e in self.entries],
        }

    # ------------------------------------------------------------ จัดข้อความให้พอดีกล่อง
    def fit_cfg(self) -> dict:
        return fit.resolve(self.www, self.fit_user)

    def fit_preview(self, i: int, text: str) -> list[list[str]]:
        e = self.entries[i]
        cfg = self.fit_cfg()
        if e["t"] != "msg":
            return [text.split("\n")]
        loc = json.loads(e["key"].split("|", 1)[1])
        face = bool(e.get("face"))
        return fit.fit_msg_for(cfg, text, face, scroll=loc.get("code") == 405)

    # ------------------------------------------------------------ ชื่อตัวละคร
    def glossary_pairs(self) -> list[tuple[str, str]]:
        """คู่ (ต้นฉบับ, ไทย) สำหรับเครื่องแปล: ที่ผู้ใช้ตั้งไว้ก่อน แล้วตามด้วยชื่อตัวละครที่แปลในหมวดตัวละคร"""
        out = {}
        for o, t, *_ in self.glossary:
            if o and t:
                out[o] = t
        for e in self.entries:
            if e["group"] == "actors" and e["key"].endswith('"name"], "t": "field"}') and self.tr.get(e["key"]) \
                    and len(raw_text(e)) >= 2 and "/" not in raw_text(e):
                out.setdefault(raw_text(e), self.tr[e["key"]])
        return sorted(out.items(), key=lambda x: -len(x[0]))

    def terms(self) -> Terms:
        # ลำดับตามสมุดคำ ให้รหัส ⟦W1⟧ ⟦W2⟧ คงที่ (ตอน Export กับ Import ตรงกัน)
        order = {g[0]: i for i, g in enumerate(self.glossary)}
        return Terms(sorted(self.glossary_pairs(), key=lambda x: order.get(x[0], 10 ** 6)))

    def term_hints(self, terms: Terms | None = None) -> list[tuple[str, str]]:
        """[(⟦Wn⟧, ชนิดของคำ)] ส่งให้ AI รู้ว่ารหัสนั้นเป็นคำแบบไหน (ไม่บอกคำต้นฉบับหรือคำแปล)"""
        terms = terms or self.terms()
        out = {}
        for o, t, n in self.glossary:
            if t and n and t in terms.ph:
                out.setdefault("⟦" + terms.ph[t] + "⟧", n)
        return list(out.items())

    def enforce_terms(self, old: dict | None = None, ids=None) -> tuple[dict, list[int]]:
        """ใช้คำที่กำหนดไว้กับคำแปลที่มีอยู่ทั้งเกม: เติมข้อความที่มีแต่คำนั้น, แก้คำแปลเก่าเป็นคำใหม่,
        คำต้นฉบับที่ค้างอยู่ในคำแปล -> คำไทย  คืน (การเปลี่ยนแปลง {id: คำแปล}, id ที่ยังไม่ตรงต้องแปลใหม่)"""
        terms = self.terms()
        changes, miss = {}, []
        if not terms:
            return changes, miss
        ents = self.entries if ids is None else [self.entries[i] for i in ids if 0 <= i < len(self.entries)]
        for e in ents:
            if not terms.re.search(e["text"]):
                continue
            tr = self.tr.get(e["key"], "")
            if not tr:
                f = terms.fill(e["text"])
                if f is not None:
                    changes[e["id"]] = f
                continue
            new, m = terms.fix(e["text"], tr, old)
            if m:
                # ข้อความที่มีแต่คำในสมุดคำ (เช่นช่องชื่อ) รู้คำแปลแน่นอน ใส่ให้เลย ไม่ต้องแปลใหม่
                f = terms.fill(e["text"])
                if f is not None:
                    new, m = f, []
            if new != tr:
                changes[e["id"]] = new
            if m:
                miss.append(e["id"])
        return changes, miss

    def fill_terms(self, ents) -> tuple[dict, set]:
        """ข้อความที่มีแต่คำในสมุดคำ / ชื่อตัวละครที่แปลไว้: ไม่ต้องส่งให้ AI
        คืน ({id: คำแปล} ของช่องที่ยังว่าง, id ทั้งหมดที่ไม่ต้องส่ง)"""
        terms = self.terms()
        new, skip = {}, set()
        for e in ents:
            f = terms.fill(e["text"])
            if f is None:
                continue
            tr = self.tr.get(e["key"], "")
            if not tr:
                new[e["id"]] = f
            elif any(t not in tr for _, t in terms.find(e["text"])):
                continue  # คำแปลเดิมไม่ตรงสมุดคำ ยังต้องแก้
            skip.add(e["id"])
        return new, skip

    def term_stats(self) -> dict:
        """ต่อคำ: ใช้กี่ข้อความ, คำแปลที่ยังไม่ตรงกี่ข้อความ"""
        terms = self.terms()
        st = {}
        if not terms:
            return st
        for e in self.entries:
            found = terms.find(e["text"])
            if not found:
                continue
            tr = self.tr.get(e["key"], "")
            for o, t in found:
                d = st.setdefault(o, {"n": 0, "miss": []})
                d["n"] += 1
                if tr and t not in tr:
                    d["miss"].append(e["id"])
        return st

    def glossary_candidates(self) -> list[dict]:
        """เดาชื่อตัวละครจากเกม: ชื่อในฐานข้อมูลตัวละคร ชื่อผู้พูด (MZ) และ 【ชื่อ】 / ชื่อ「 ในบทพูด"""
        found: dict[str, dict] = {}

        def add(name, src):
            name = name.strip().strip("　")
            if not name or len(name) > 20 or not re.search(r"[^\W\d_]", name) or name.startswith("\\"):
                return
            d = found.setdefault(name, {"o": name, "src": src, "n": 0})
            if src == "ตัวละคร" and d["src"] != "ตัวละคร":
                d["src"] = src
        for e in self.entries:
            if e["group"] == "actors" and e["key"].endswith('"name"], "t": "field"}'):
                for part in re.split(r"[/／]", e["text"]):
                    add(part, "ตัวละคร")
            if e["t"] == "param" and "ชื่อผู้พูด" in e["label"]:
                add(e["text"], "ชื่อผู้พูด")
            if e["t"] == "msg":
                first = e["text"].split("\n", 1)[0]
                m = re.match(r"^\s*[【\[]([^】\]\n]{1,16})[】\]]", first)
                if m:
                    add(m.group(1), "【ชื่อ】ในบทพูด")
                m = re.match(r"^([^\s「『（(：:]{1,10})[「『]", first)
                if m:
                    add(m.group(1), "ชื่อ「ในบทพูด")
        texts = [e["text"] for e in self.entries]
        for name, d in found.items():
            d["n"] = sum(1 for t in texts if name in t)
        have = {g[0] for g in self.glossary}
        tr_of = dict(self.glossary_pairs())
        out = [dict(d, th=tr_of.get(d["o"], "")) for d in found.values() if d["o"] not in have and d["n"] > 0]
        out.sort(key=lambda d: (d["src"] != "ตัวละคร", -d["n"]))
        return out[:300]

    # ------------------------------------------------------------ export / import
    def select(self, ids=None, only_untranslated=False) -> list[dict]:
        ents = self.entries if ids is None else [self.entries[i] for i in ids if 0 <= i < len(self.entries)]
        if only_untranslated:
            ents = [e for e in ents if not self.tr.get(e["key"])]
        return ents

    # ------------------------------------------------------------ คำแปลเคลื่อน
    def _shift_seq(self) -> list[int]:
        """ข้อความตามลำดับเกมที่ถูกส่งแปลจริง (ข้ามชื่อในสมุดคำ/โค้ดล้วน/ไทยอยู่แล้ว ที่โปรแกรมใส่ให้เอง)"""
        terms = self.terms()
        return [e["id"] for e in self.entries
                if not nothing_to_translate(e["text"]) and not already_thai(e["text"]) and terms.fill(e["text"]) is None]

    def _shift_feats(self, ids, tr=None):
        terms = self.terms()
        th = re.compile("|".join(re.escape(t) for t in sorted(terms.th_set, key=len, reverse=True))) if terms else None
        o, t = [], []
        for i in ids:
            e = self.entries[i]
            s = (tr or {}).get(i) or self.tr.get(e["key"], "")
            o.append(shift.feat(e["text"], (x for _, x in terms.find(e["text"]))))
            t.append(shift.feat(s, th.findall(s) if th else ()) if s else None)
        return o, t

    def find_shift(self, ids=None, tr: dict | None = None) -> list[dict]:
        """หาช่วงที่คำแปลน่าจะเคลื่อน  ids = ตรวจเฉพาะข้อเหล่านี้ (เรียงตามลำดับ), tr = คำแปลที่ยังไม่บันทึก
        คืน [{"first", "last", "k", "n"}] คำแปลที่ถูกของแต่ละข้ออยู่ถัดไป k ข้อ (ลบ = อยู่ก่อนหน้า)"""
        with self.lock:
            seq = self._shift_seq()
            if ids is not None:
                want = set(ids)
                seq = [i for i in seq if i in want]
            o, t = self._shift_feats(seq, tr)
        return [{"first": seq[r["a"]], "last": seq[r["b"]], "k": r["k"], "n": r["b"] - r["a"] + 1}
                for r in shift.find(o, t)]

    def shift_plan(self, runs) -> dict[int, str]:
        """runs = [(id แรก, id สุดท้าย, k)] คืน {id: คำแปลหลังขยับ} (ยังไม่บันทึก)"""
        seq = self._shift_seq()
        pos = []
        for first, last, k in runs:
            first, last, k = int(first), int(last), int(k)
            ix = [n for n, i in enumerate(seq) if first <= i <= last]
            if not ix or not k:
                raise ValueError("ช่วงข้อความไม่ถูกต้อง")
            pos.append((ix[0], ix[-1], k))
        new = shift.move([self.tr.get(self.entries[i]["key"], "") for i in seq], pos)
        return {seq[n]: t for n, t in new.items()}

    @staticmethod
    def _export_sig(e: dict) -> str:
        return sha1(e["key"] + "\n" + raw_text(e))[:12]

    def export_text(self, ents, fmt: str = "txt", with_tr: bool = False, speaker: bool = True,
                    mask: bool = False) -> str:
        self.exports.update((str(e["id"]), self._export_sig(e)) for e in ents)
        if fmt == "json":
            return json.dumps([{"id": e["id"], "context": self._ctx_line(e), "original": e["text"],
                                "translation": self.tr.get(e["key"], "")} for e in ents],
                              ensure_ascii=False, indent=1)
        if fmt == "csv":
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["id", "context", "original", "translation"])
            for e in ents:
                w.writerow([e["id"], self._ctx_line(e), e["text"], self.tr.get(e["key"], "")])
            return buf.getvalue()
        out = []
        terms = self.terms()
        for e in ents:
            text = self.tr.get(e["key"]) if with_tr and self.tr.get(e["key"]) else e["text"]
            if text == e["text"]:
                # คำที่กำหนดคำแปลเอง -> ⟦W1⟧ ให้ AI คงไว้ (Import ถอดวงเล็บให้เอง)
                text = terms.mask(text)
                if mask:
                    text = mask_codes(text)
            sp = who(e) if speaker else ""
            sp = re.sub(r"[<>|\n]", "", sp).strip()
            out.append(f"<<<{e['id']}|{sp}>>>" if sp else f"<<<{e['id']}>>>")
            out.append(text)
        return "\n".join(out) + "\n"

    def _ctx_line(self, e) -> str:
        parts = [e["label"]]
        if e["speaker"]:
            parts.append("ผู้พูด " + e["speaker"])
        return " | ".join(parts)

    def import_text(self, content: str, fmt: str | None = None) -> dict:
        content = content.replace("\r\n", "\n").replace("\r", "\n").lstrip("﻿")
        if fmt is None:
            s = content.lstrip()
            if any(HEADER_RE.match(ln) for ln in content.split("\n")):
                fmt = "txt"
            elif s.startswith("[") or s.startswith("{"):
                fmt = "json"
            else:
                fmt = "csv"
        pairs: dict[int, str] = {}
        cut_off = False
        if fmt == "json":
            data = json.loads(content)
            if isinstance(data, dict):
                data = [{"id": k, "translation": v} for k, v in data.items()]
            for row in data:
                tr = row.get("translation") or row.get("th") or row.get("text") or ""
                pairs[int(row["id"])] = tr
        elif fmt == "csv":
            rows = list(csv.reader(io.StringIO(content)))
            head = [h.strip().lower() for h in rows[0]] if rows else []
            ti = head.index("translation") if "translation" in head else (3 if len(head) > 3 else len(head) - 1)
            ii = head.index("id") if "id" in head else 0
            for r in rows[1:]:
                if len(r) > max(ii, ti) and r[ii].strip().isdigit():
                    pairs[int(r[ii])] = r[ti]
        else:
            cur = None
            buf: list[str] = []
            for line in content.split("\n"):
                if line.strip().startswith("```"):
                    continue
                if PARTIAL_HEADER_RE.match(line) and not HEADER_RE.match(line):
                    # หัวข้อ <<<เลข ที่ขาดกลางคัน (คำตอบ AI ถูกตัด) ห้ามติดไปกับคำแปลของข้อก่อน
                    cut_off = True
                    continue
                m = HEADER_RE.match(line)
                if m:
                    if cur is not None:
                        pairs[cur] = "\n".join(buf)
                    cur = int(m.group(1))
                    buf = [m.group(2)] if m.group(2).strip() else []
                elif cur is not None:
                    buf.append(line)
            if cur is not None:
                pairs[cur] = "\n".join(buf)
        # เลขข้อเปลี่ยนไปตั้งแต่ตอน Export (เกม/โปรแกรมอัปเดต) -> หาข้อเดิมจากแฮช ไม่ใส่ผิดช่อง
        moved = gone = 0
        if any(self.exports.get(str(i), "") not in ("", self._export_sig(self.entries[i]))
               if 0 <= i < len(self.entries) else str(i) in self.exports for i in pairs):
            by_sig = {self._export_sig(e): e["id"] for e in self.entries}
            fixed: dict[int, str] = {}
            for i, tr in pairs.items():
                sig = self.exports.get(str(i))
                j = by_sig.get(sig) if sig else i
                if j is None:
                    gone += 1
                    continue
                moved += j != i
                fixed[j] = tr
            pairs = fixed
        changed = {}
        skipped_same = 0
        code_lost: list[int] = []
        term_miss: list[int] = []
        terms = self.terms()
        for i, tr in pairs.items():
            if not (0 <= i < len(self.entries)):
                continue
            tr = tr.strip("\n")
            e = self.entries[i]
            # ตัดบรรทัดว่างท้ายที่ AI ชอบเติม แต่คงบรรทัดว่างกลางข้อความ
            if not tr.strip():
                continue
            tr, lost = restore_codes(e["text"], tr)
            if lost:
                code_lost.append(i)
            tr, tm = terms.fix(e["text"], tr)
            if tm:
                term_miss.append(i)
            if tr == e["text"]:
                skipped_same += 1
                continue
            changed[i] = tr
        self.set_tr(changed, "import")
        self.save()
        return {"count": len(changed), "found": len(pairs), "same": skipped_same, "cut_off": cut_off,
                "ids": sorted(pairs), "moved": moved, "gone": gone,
                "shift": self.find_shift(changed) if changed else [],
                "code_lost": [i for i in code_lost if i in changed],
                "term_miss": [i for i in term_miss if i in changed],
                "changed": {str(k): v for k, v in changed.items()}}

    def import_texts_folder(self, d: str) -> dict:
        """นำเข้าคำแปลจากโฟลเดอร์ texts_ ของโปรแกรมเดิม (DROP_HERE.bat)"""
        with open(os.path.join(d, "_manifest.json"), encoding="utf-8") as f:
            man = json.load(f)
        changed = {}
        for txt_name, info in man.get("files", {}).items():
            fp = os.path.join(d, txt_name)
            if not os.path.isfile(fp):
                continue
            texts = parse_blocks(fp)
            rel = info["rel"]
            for n, ent in info["entries"].items():
                t = texts.get(int(n))
                if t is None or sha1(t) == ent["h"]:
                    continue
                e = self.by_key.get(loc_key(rel, ent["loc"]))
                if e and t != e["text"]:
                    changed[e["id"]] = t
        self.set_tr(changed, "import")
        self.save()
        return {"count": len(changed), "changed": {str(k): v for k, v in changed.items()}}

    # ------------------------------------------------------------ ใส่กลับเข้าเกม
    def apply_to_game(self, log) -> dict:
        by_file: dict[str, list] = {}
        for e in self.entries:
            tr = self.tr.get(e["key"])
            by_file.setdefault(e["file"], [])
            if tr and tr != raw_text(e):
                loc = json.loads(e["key"].split("|", 1)[1])
                by_file[e["file"]].append((loc, tr))
        files_changed = total = 0
        fcfg = self.fit_cfg()
        fstats: dict = {}
        for rel, edits in by_file.items():
            fp = os.path.join(self.www, rel)
            backup = fp + rpgmaker.BACKUP_EXT
            if not edits:
                if os.path.isfile(backup):
                    shutil.copy2(backup, fp)
                    log(f"{rel}: ไม่มีคำแปล ใช้ไฟล์ต้นฉบับ")
                continue
            if not os.path.isfile(backup):
                shutil.copy2(fp, backup)
            text, bom = rpgmaker.read_text_file(backup)
            if rel.endswith(".json"):
                data = json.loads(text)
                applied = rpgmaker.apply_json(data, edits, fcfg, fstats, os.path.basename(rel))
                out = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
            else:
                applied = 0
                out = text
                for loc, new in sorted(edits, key=lambda x: -x[0]["s"]):
                    q = loc["q"]
                    out = out[:loc["s"]] + q + rpgmaker.js_escape(new, q) + q + out[loc["e"]:]
                    applied += 1
            tmp = fp + ".tmp"
            with open(tmp, "w", encoding="utf-8-sig" if bom else "utf-8", newline="") as f:
                f.write(out)
            os.replace(tmp, fp)
            files_changed += 1
            total += applied
            log(f"{rel}: ใส่คำแปล {applied} รายการ")
        if fcfg.get("enabled") and (fstats.get("wrapped") or fstats.get("split")):
            log(f"จัดข้อความให้พอดีกล่อง: ตัดบรรทัดใหม่ {fstats.get('wrapped', 0)} ข้อความ, "
                f"เพิ่มกล่องข้อความ {fstats.get('split', 0)} กล่อง (คำแปลในโปรแกรมไม่เปลี่ยน)")
        log(f"เสร็จแล้ว ใส่คำแปล {total} ข้อความ ใน {files_changed} ไฟล์ (ไฟล์ต้นฉบับสำรองไว้เป็น .bak)")
        if any(THAI_RE.search(v or "") for v in self.tr.values()):
            try:
                self.install_thai_fix(log)
            except Exception as ex:  # noqa: BLE001
                log(f"⚠ ใส่ฟอนต์ไทยไม่สำเร็จ: {ex}")
        return {"files": files_changed, "count": total}

    # ------------------------------------------------------------ ฟอนต์ไทยในเกม
    def install_thai_fix(self, log) -> None:
        """ใส่ฟอนต์ไทย + ปลั๊กอินแก้สระ/วรรณยุกต์ลอยหรือเลยขอบ (MV วาดทีละตัวอักษร)"""
        src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gamefix")
        pjs = os.path.join(self.www, "js", "plugins.js")
        if not os.path.isfile(pjs):
            log("ไม่พบ js/plugins.js ข้ามการใส่ฟอนต์ไทย")
            return
        os.makedirs(os.path.join(self.www, "fonts"), exist_ok=True)
        os.makedirs(os.path.join(self.www, "js", "plugins"), exist_ok=True)
        shutil.copy2(os.path.join(src, "RPGMTR_Thai.ttf"), os.path.join(self.www, "fonts", "RPGMTR_Thai.ttf"))
        shutil.copy2(os.path.join(src, "OFL.txt"), os.path.join(self.www, "fonts", "RPGMTR_Thai_OFL.txt"))
        shutil.copy2(os.path.join(src, "RPGMTR_ThaiFix.js"), os.path.join(self.www, "js", "plugins", "RPGMTR_ThaiFix.js"))
        backup = pjs + rpgmaker.BACKUP_EXT
        if not os.path.isfile(backup):
            shutil.copy2(pjs, backup)
        text, bom = rpgmaker.read_text_file(pjs)
        text = re.sub(r',?\s*\{"name":"RPGMTR_ThaiFix"[^\n]*?\}(?=\s*[,\]])', "", text)
        end = text.rfind("]")
        if end < 0:
            raise ValueError("รูปแบบ plugins.js ไม่ถูกต้อง")
        head = text[:end].rstrip()
        entry = ('{"name":"RPGMTR_ThaiFix","status":true,'
                 '"description":"ฟอนต์ไทย + แก้สระ/วรรณยุกต์ (RPGM Translator TH)","parameters":{}}')
        sep = "" if head.endswith("[") else ","
        text = head + sep + "\n" + entry + "\n" + text[end:]
        tmp = pjs + ".tmp"
        with open(tmp, "w", encoding="utf-8-sig" if bom else "utf-8", newline="") as f:
            f.write(text)
        os.replace(tmp, pjs)
        log("ใส่ฟอนต์ไทย (Noto Sans Thai) + ปลั๊กอิน RPGMTR_ThaiFix แล้ว: สระ/วรรณยุกต์ไม่ลอย ไม่เลยขอบกล่องข้อความ")

    def restore_original(self, log) -> int:
        n = 0
        for root, _dirs, files in os.walk(self.www):
            for f in files:
                if f.endswith(rpgmaker.BACKUP_EXT):
                    fp = os.path.join(root, f)
                    shutil.copy2(fp, fp[:-len(rpgmaker.BACKUP_EXT)])
                    n += 1
        for rel in (("fonts", "RPGMTR_Thai.ttf"), ("fonts", "RPGMTR_Thai_OFL.txt"), ("js", "plugins", "RPGMTR_ThaiFix.js")):
            fp = os.path.join(self.www, *rel)
            if os.path.isfile(fp):
                os.remove(fp)
        log(f"คืนค่าไฟล์ต้นฉบับ {n} ไฟล์")
        return n


def parse_blocks(fp: str) -> dict[int, str]:
    with open(fp, "r", encoding="utf-8-sig", newline="") as f:
        lines = f.read().replace("\r\n", "\n").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    out: dict[int, str] = {}
    cur = None
    buf: list[str] = []
    for line in lines:
        m = re.match(r"^<<<(\d+)>>>", line)
        if m:
            if cur is not None:
                out[cur] = "\n".join(buf)
            cur = int(m.group(1))
            buf = []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out[cur] = "\n".join(buf)
    return out
