# -*- coding: utf-8 -*-
"""จัดข้อความให้พอดีกล่องข้อความในเกม

- ตัดคำภาษาไทยด้วยพจนานุกรม (data/words_th.txt จาก PyThaiNLP, Apache-2.0) ไม่ตัดกลางคำ / กลางพยัญชนะ+สระ
- วัดความกว้างเป็นพิกเซลตามฟอนต์ไทยที่ใส่ลงเกม (RPGMTR_Thai) และฟอนต์เกม (mplus-1m: ASCII ครึ่งช่อง, ญี่ปุ่นเต็มช่อง)
- ข้อความที่ยาวเกินกล่อง ตัดบรรทัดใหม่ / บรรทัดเกินจำนวนที่กล่องแสดงได้ แบ่งเป็นกล่องข้อความใหม่
"""
from __future__ import annotations

import json
import math
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")

# ------------------------------------------------------------------ ตัดคำไทย
THAI_CHAR = re.compile(r"[\u0E00-\u0E7F]")
# ตัวที่ต้องติดกับตัวหน้า (สระบน/ล่าง/หลัง วรรณยุกต์ การันต์ ๆ)
FOLLOW = set("\u0E30\u0E31\u0E32\u0E33\u0E34\u0E35\u0E36\u0E37\u0E38\u0E39\u0E3A\u0E45\u0E46"
             "\u0E47\u0E48\u0E49\u0E4A\u0E4B\u0E4C\u0E4D\u0E4E")
LEAD = set("\u0E40\u0E41\u0E42\u0E43\u0E44")  # เ แ โ ใ ไ ต้องติดกับตัวหลัง
ZERO_W = set(chr(c) for c in [0x0E31, *range(0x0E34, 0x0E3B), *range(0x0E47, 0x0E4F)])

_dict: set | None = None
_maxlen = 1


def _load_dict():
    global _dict, _maxlen
    if _dict is not None:
        return _dict
    words = set()
    try:
        with open(os.path.join(DATA, "words_th.txt"), encoding="utf-8") as f:
            for ln in f:
                w = ln.strip()
                if len(w) > 1 and " " not in w:
                    words.add(w)
    except OSError:
        pass
    _dict = words
    _maxlen = max((len(w) for w in words), default=1)
    return words


def _cluster_ok(s: str, i: int) -> bool:
    """ตัดระหว่าง s[i-1] กับ s[i] ได้โดยไม่ทำให้ตัวอักษรแยกจากสระ/วรรณยุกต์"""
    if i <= 0 or i >= len(s):
        return True
    return s[i] not in FOLLOW and s[i - 1] not in LEAD


def segment_thai(s: str) -> list[str]:
    """ตัดคำไทยแบบ maximal matching (คำไม่รู้จักน้อยที่สุด แล้วจำนวนคำน้อยที่สุด)"""
    words = _load_dict()
    n = len(s)
    INF = (1 << 30, 1 << 30)
    best = [INF] * (n + 1)
    prev = [-1] * (n + 1)
    best[0] = (0, 0)
    for i in range(n):
        if best[i] == INF or not _cluster_ok(s, i):
            continue
        unk, cnt = best[i]
        hit = False
        for j in range(min(n, i + _maxlen), i + 1, -1):
            if (j == n or _cluster_ok(s, j)) and s[i:j] in words:
                hit = True
                c = (unk, cnt + 1)
                if c < best[j]:
                    best[j], prev[j] = c, i
        # ไม่รู้จัก: เดินไปหนึ่งกลุ่มอักษร
        j = i + 1
        while j < n and not _cluster_ok(s, j):
            j += 1
        c = (unk + (0 if hit else 1), cnt + 1)
        if c < best[j]:
            best[j], prev[j] = c, i
    if best[n] == INF:
        return [s]
    out, j = [], n
    while j > 0:
        i = prev[j]
        out.append(s[i:j])
        j = i
    out.reverse()
    # รวมชิ้นที่ไม่รู้จักติดกันเป็นชิ้นเดียว (ชื่อเฉพาะ) ถ้าสั้น
    merged = []
    for w in out:
        if merged and w not in words and merged[-1] not in words and len(merged[-1]) + len(w) <= 6:
            merged[-1] += w
        else:
            merged.append(w)
    return merged


# ------------------------------------------------------------------ แบ่ง token (หน่วยที่ห้ามตัดกลาง)
CODE_RE = re.compile(r"\\[A-Za-z]+\[[^\]]*\]|\\[A-Za-z]+<[^>]*>|\\[{}\\$.|!><^]|\\[A-Za-z]+")
NO_BREAK_BEFORE = set("!?.,;:)]}」』）】〉》、。！？…～ー・”’ๆฯ%")
NO_BREAK_AFTER = set("([{「『（【〈《“‘")


def tokens(line: str) -> list[str]:
    """แบ่งบรรทัดเป็นชิ้น แต่ละชิ้นตัดบรรทัดได้ "ก่อน" ชิ้นนั้น ช่องว่างเป็นชิ้นของตัวเอง"""
    raw: list[str] = []
    pos = 0
    for m in CODE_RE.finditer(line):
        raw.extend(_text_tokens(line[pos:m.start()]))
        raw.append(m.group(0))
        pos = m.end()
    raw.extend(_text_tokens(line[pos:]))
    # ติดโค้ดควบคุม/วงเล็บเปิด เข้ากับชิ้นถัดไป, เครื่องหมายปิด/ๆ เข้ากับชิ้นก่อนหน้า
    out: list[str] = []
    carry = ""
    for t in raw:
        if t == " ":
            if carry:
                out.append(carry)
                carry = ""
            out.append(t)
            continue
        if CODE_RE.fullmatch(t) or (len(t) == 1 and t in NO_BREAK_AFTER):
            carry += t
            continue
        t = carry + t
        carry = ""
        if out and out[-1] != " " and t[0] in NO_BREAK_BEFORE:
            out[-1] += t
        else:
            out.append(t)
    if carry:
        if out and out[-1] != " ":
            out[-1] += carry
        else:
            out.append(carry)
    return out


def _text_tokens(s: str) -> list[str]:
    out = []
    for m in re.finditer(r"[\u0E00-\u0E7F]+| |[A-Za-z0-9'\-_]+|.", s):
        t = m.group(0)
        if THAI_CHAR.match(t):
            out.extend(segment_thai(t))
        else:
            out.append(t)
    return out


# ------------------------------------------------------------------ วัดความกว้าง
_widths: dict | None = None


def _load_widths():
    global _widths
    if _widths is None:
        try:
            with open(os.path.join(DATA, "font_widths.json"), encoding="utf-8") as f:
                _widths = json.load(f)["w"]
        except (OSError, ValueError, KeyError):
            _widths = {}
    return _widths


def thai_size(fs: float, outline: float) -> float:
    """ขนาดตัวอักษรไทยที่ปลั๊กอิน RPGMTR_ThaiFix ใช้วาด (ต้องตรงกับ thaiSize ในปลั๊กอิน)"""
    lh = max(36, fs * 1.3)
    t = math.floor((lh - outline) / (1.06 + 0.27))
    return max(round(fs * 0.7), min(fs, t))


class Metrics:
    def __init__(self, font_size=28, outline=4, name_w=6, **_):
        self.fs = font_size
        self.ts = thai_size(font_size, outline)
        self.name_w = name_w  # ความกว้างที่เผื่อให้ \N[n] / \P[n] (จำนวนตัวอักษรไทย)

    def char(self, c: str) -> float:
        if c in ZERO_W:
            return 0.0
        w = _load_widths()
        if THAI_CHAR.match(c):
            return w.get(c, 0.6) * self.ts
        if c in w and c not in " ":
            return w[c] * self.fs
        o = ord(c)
        # ฟอนต์เกม mplus-1m: ASCII / ครึ่งความกว้าง = 0.5, ญี่ปุ่น/เต็มความกว้าง = 1.0
        if o < 0x1100 or 0xFF61 <= o <= 0xFFDC or 0x2000 <= o <= 0x206F:
            return 0.5 * self.fs
        return 1.0 * self.fs

    def width(self, s: str) -> float:
        total = 0.0
        pos = 0
        for m in CODE_RE.finditer(s):
            total += sum(self.char(c) for c in s[pos:m.start()])
            code = m.group(0)
            up = code[1:2].upper()
            if up == "I" and "[" in code:
                total += 32 + 4  # ไอคอน
            elif up in ("N", "P") and "[" in code:
                total += self.name_w * 0.6 * self.ts
            elif up == "V" and "[" in code:
                total += 3 * 0.5 * self.fs
            elif up == "G":
                total += 2 * 0.5 * self.fs
            pos = m.end()
        total += sum(self.char(c) for c in s[pos:])
        return total


# ------------------------------------------------------------------ ตัดบรรทัด
PREFER_SPACE = 0.7


def wrap(line: str, max_w: float, m: Metrics) -> list[str]:
    if m.width(line) <= max_w:
        return [line]
    out: list[str] = []
    cur = ""
    for t in tokens(line):
        if t == " ":
            if cur:
                cur += " "
            continue
        if not cur.strip():
            cand = t
        else:
            cand = cur + t
        if m.width(cand.rstrip()) <= max_w or not cur.strip():
            cur = cand
            # ชิ้นเดียวยาวเกินบรรทัด -> ตัดทีละกลุ่มอักษร
            while m.width(cur) > max_w and len(cur) > 1:
                head, cur = _hard_cut(cur, max_w, m)
                out.append(head)
        else:
            # ภาษาไทยเว้นวรรคระหว่างประโยค: ถ้ามีช่องว่างในบรรทัดที่ยาวพอ ตัดที่ช่องว่างแทนกลางประโยค
            sp = cur.rstrip().rfind(" ")
            if sp > 0 and m.width(cur[:sp]) >= max_w * PREFER_SPACE and m.width(cur[sp + 1:] + t) <= max_w:
                out.append(cur[:sp].rstrip())
                cur = cur[sp + 1:] + t
            else:
                out.append(cur.rstrip())
                cur = t
            while m.width(cur) > max_w and len(cur) > 1:
                head, cur = _hard_cut(cur, max_w, m)
                out.append(head)
    if cur.strip() or not out:
        out.append(cur.rstrip())
    return out


def _hard_cut(s: str, max_w: float, m: Metrics) -> tuple[str, str]:
    best = 0
    for i in range(1, len(s)):
        if not _cluster_ok(s, i) or CODE_RE.match(s, max(0, i - 1)) and s[i - 1] == "\\":
            continue
        if m.width(s[:i]) > max_w:
            break
        best = i
    if best == 0:
        best = 1
        while best < len(s) and not _cluster_ok(s, best):
            best += 1
    return s[:best], s[best:]


def fit_lines(text: str, max_w: float, m: Metrics) -> list[str]:
    lines = []
    for ln in text.split("\n"):
        lines.extend(wrap(ln, max_w, m))
    return lines


def fit_message(text: str, max_w: float, max_lines: int, m: Metrics, reflow=True) -> list[list[str]]:
    """คืนรายการกล่องข้อความ แต่ละกล่องเป็นรายการบรรทัด"""
    lines = fit_lines(text, max_w, m)
    if reflow and len(lines) > max_lines and "\n" in text:
        # ลองต่อบรรทัดเดิมเป็นย่อหน้าเดียวแล้วตัดใหม่ ถ้าทำให้ใช้กล่องน้อยลง
        joined = " ".join(x.strip() for x in text.split("\n") if x.strip())
        alt = fit_lines(joined, max_w, m)
        if math.ceil(len(alt) / max_lines) < math.ceil(len(lines) / max_lines):
            lines = alt
    if max_lines <= 0 or len(lines) <= max_lines:
        return [lines]
    nbox = math.ceil(len(lines) / max_lines)
    per = math.ceil(len(lines) / nbox)  # แบ่งให้แต่ละกล่องพอๆ กัน
    return [lines[i:i + per] for i in range(0, len(lines), per)]


# ------------------------------------------------------------------ ขนาดกล่องข้อความของเกม
DEFAULTS = {
    "mv": {"screen_w": 816, "font_size": 28, "outline": 4, "pad": 18, "face": 168, "lines": 4},
    "mz": {"screen_w": 816, "font_size": 26, "outline": 3, "pad": 12, "face": 164, "lines": 4},
}


def detect(www: str) -> dict:
    """เดาขนาดหน้าจอ/ฟอนต์ของเกม (ปรับเองได้ในตั้งค่า)"""
    is_mz = os.path.isfile(os.path.join(www, "js", "rmmz_core.js"))
    d = dict(DEFAULTS["mz" if is_mz else "mv"])
    d["engine"] = "mz" if is_mz else "mv"
    try:
        with open(os.path.join(www, "data", "System.json"), encoding="utf-8-sig") as f:
            sysd = json.load(f)
        adv = sysd.get("advanced") or {}
        if is_mz:
            d["screen_w"] = int(adv.get("uiAreaWidth") or adv.get("screenWidth") or d["screen_w"])
            if adv.get("fontSize"):
                d["font_size"] = int(adv["fontSize"])
    except (OSError, ValueError, TypeError):
        pass
    if not is_mz:
        try:
            with open(os.path.join(www, "js", "plugins.js"), encoding="utf-8-sig") as f:
                src = f.read()
            for pat in (r'"Screen Width"\s*:\s*"(\d+)"', r'"screenWidth"\s*:\s*"(\d+)"', r'"Box Width"\s*:\s*"(\d+)"'):
                mm = re.search(pat, src)
                if mm:
                    d["screen_w"] = int(mm.group(1))
                    break
            mm = re.search(r'"Font Size"\s*:\s*"(\d+)"', src)
            if mm and 14 <= int(mm.group(1)) <= 48:
                d["font_size"] = int(mm.group(1))
        except OSError:
            pass
    return d


def resolve(www: str, user: dict | None) -> dict:
    d = detect(www)
    d["auto"] = dict(d)
    for k, v in (user or {}).items():
        if v not in (None, "", 0) or k == "enabled":
            d[k] = v
    d.setdefault("enabled", True)
    d["user"] = dict(user or {})
    box = d["screen_w"] - (8 if d["engine"] == "mz" else 0)  # MZ: boxWidth = uiAreaWidth - 8
    inner = box - 2 * d["pad"]
    margin = 4 if d["engine"] == "mz" else 0
    d["w_noface"] = int(d.get("w_noface_user") or (inner - margin))
    d["w_face"] = int(d.get("w_face_user") or (inner - d["face"]))
    d["w_scroll"] = int(d["screen_w"] - 2 * d["pad"])
    return d


SAFETY = 0.96  # เผื่อความต่างของฟอนต์จริง


def fit_msg_for(cfg: dict, text: str, face: bool, scroll=False) -> list[list[str]]:
    m = Metrics(cfg["font_size"], cfg["outline"])
    w = (cfg["w_scroll"] if scroll else cfg["w_face"] if face else cfg["w_noface"]) * SAFETY
    return fit_message(text, w, 0 if scroll else int(cfg["lines"]), m)


def width_table() -> dict:
    """ตารางความกว้างให้หน้าโปรแกรมใช้เตือน (หน่วย em)"""
    return _load_widths()


class CharMetrics(Metrics):
    """นับเป็นจำนวนตัวอักษร (ไม่นับสระบน/ล่าง วรรณยุกต์ และโค้ดควบคุม) ใช้กับเครื่องมือ .bat"""

    def __init__(self):
        super().__init__(1, 0)
        self.ts = 1

    def char(self, c: str) -> float:
        return 0.0 if c in ZERO_W else 1.0

    def width(self, s: str) -> float:
        return sum(self.char(c) for c in CODE_RE.sub("", s))
