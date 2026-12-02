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
        self._cw: dict[str, float] = {}

    def _char(self, c: str) -> float:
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

    def char(self, c: str) -> float:
        v = self._cw.get(c)
        if v is None:
            v = self._cw[c] = self._char(c)
        return v

    def plain(self, s: str) -> float:
        cw = self._cw
        total = 0.0
        for c in s:
            v = cw.get(c)
            if v is None:
                v = self.char(c)
            total += v
        return total

    def code(self, code: str) -> float:
        up = code[1:2].upper()
        if "[" in code:
            if up == "I":
                return 32 + 4  # ไอคอน
            if up in ("N", "P"):
                return self.name_w * 0.6 * self.ts
            if up == "V":
                return 3 * 0.5 * self.fs
        if up == "G":
            return 2 * 0.5 * self.fs
        return 0.0

    def width(self, s: str) -> float:
        if "\\" not in s:
            return self.plain(s)
        total = 0.0
        pos = 0
        for mm in CODE_RE.finditer(s):
            total += self.plain(s[pos:mm.start()]) + self.code(mm.group(0))
            pos = mm.end()
        return total + self.plain(s[pos:])


# ------------------------------------------------------------------ ตัดบรรทัด
PREFER_SPACE = 0.7


def wrap(line: str, max_w: float, m: Metrics) -> list[str]:
    """ตัดบรรทัดแบบ greedy ตามความกว้าง (คิดความกว้างทีละชิ้น ไม่วัดทั้งบรรทัดซ้ำ)"""
    if m.width(line) <= max_w:
        return [line]
    max_w = max(max_w, 1.0)
    out: list[str] = []
    parts: list[tuple[str, float]] = []  # ชิ้นในบรรทัดปัจจุบัน (ข้อความ, ความกว้าง)
    cur_w = 0.0

    def flush(upto: int):
        nonlocal parts, cur_w
        head = "".join(p for p, _ in parts[:upto]).rstrip()
        if head:
            out.append(head)
        parts = parts[upto:]
        while parts and parts[0][0] == " ":
            parts.pop(0)
        cur_w = sum(w for _, w in parts)

    for t in tokens(line):
        if t == " ":
            if parts:
                sw = m.char(" ")
                parts.append((" ", sw))
                cur_w += sw
            continue
        tw = m.width(t)
        trail = parts[-1][1] if parts and parts[-1][0] == " " else 0.0
        if parts and cur_w - trail + tw > max_w:
            # ถ้ามีช่องว่างในบรรทัดที่ยาวพอ ตัดที่ช่องว่างแทน (ภาษาไทยเว้นวรรคระหว่างประโยค)
            sp = max((i for i, (p, _) in enumerate(parts[:-1]) if p == " " and i > 0), default=-1)
            if sp > 0:
                before = sum(w for _, w in parts[:sp])
                after = sum(w for _, w in parts[sp + 1:])
                if before >= max_w * PREFER_SPACE and after + tw <= max_w:
                    flush(sp)
                else:
                    flush(len(parts))
            else:
                flush(len(parts))
        parts.append((t, tw))
        cur_w += tw
        # ชิ้นเดียวยาวเกินบรรทัด -> ตัดทีละกลุ่มอักษร
        while len(parts) == 1 and cur_w > max_w and len(parts[0][0]) > 1:
            head, rest = _hard_cut(parts[0][0], max_w, m)
            out.append(head)
            parts = [(rest, m.width(rest))] if rest else []
            cur_w = parts[0][1] if parts else 0.0
    if parts:
        flush(len(parts))
    return out or [""]


def _hard_cut(s: str, max_w: float, m: Metrics) -> tuple[str, str]:
    """ตัดชิ้นที่ยาวเกินบรรทัด ณ จุดสุดท้ายที่ยังพอดี (ไม่ตัดกลางกลุ่มอักษรไทย/โค้ดควบคุม)"""
    units = []  # หน่วยที่ห้ามแยก: โค้ดควบคุม หรือกลุ่มอักษร
    i = 0
    n = len(s)
    while i < n:
        mm = CODE_RE.match(s, i) if s[i] == "\\" else None
        if mm:
            j = mm.end()
        else:
            j = i + 1
            while j < n and not _cluster_ok(s, j):
                j += 1
        units.append(s[i:j])
        i = j
    w = 0.0
    k = 0
    for k, u in enumerate(units):
        uw = m.width(u)
        if w + uw > max_w and k > 0:
            break
        w += uw
    else:
        k = len(units)
    k = max(k, 1)
    return "".join(units[:k]), "".join(units[k:])


def fit_lines(text: str, max_w: float, m: Metrics) -> list[str]:
    lines = []
    for ln in text.split("\n"):
        lines.extend(wrap(ln, max_w, m))
    return lines


def fit_message(text: str, max_w: float, max_lines: int, m: Metrics, reflow=True) -> list[list[str]]:
    """คืนรายการกล่องข้อความ แต่ละกล่องเป็นรายการบรรทัด"""
    lines = fit_lines(text, max_w, m)
    if reflow and max_lines > 0 and len(lines) > max_lines and "\n" in text:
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
            # อ่านเฉพาะปลั๊กอินที่เปิดใช้ แยกทีละตัว (กันเอาค่า "Font Size" ของปลั๊กอินเมนู/ป๊อปอัปอื่นมาใช้)
            for mm in re.finditer(r'\{"name":"([^"]+)","status":true,"description":"(?:[^"\\]|\\.)*","parameters":\{([^{}]*)\}', src):
                name, params = mm.group(1), mm.group(2)
                if re.search(r"CoreEngine|Community_Basic|ScreenResolution|Resolution", name, re.I):
                    m2 = re.search(r'"(?:Screen Width|screenWidth)"\s*:\s*"(\d+)"', params)
                    if m2 and 300 <= int(m2.group(1)) <= 4000:
                        d["screen_w"] = int(m2.group(1))
                if re.search(r"Message", name, re.I):
                    m2 = re.search(r'"Font Size"\s*:\s*"(\d+)"', params)
                    if m2 and 14 <= int(m2.group(1)) <= 48:
                        d["font_size"] = int(m2.group(1))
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
