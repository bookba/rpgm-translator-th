# -*- coding: utf-8 -*-
"""หาคำแปลที่เคลื่อน (คำแปลของข้อความ A ไปอยู่ที่ข้อความ B ถัดไป/ก่อนหน้า ติดกันเป็นช่วง)

ไม่ต้องใช้ AI: เทียบ "ร่องรอย" ที่ต้องตามไปกับคำแปล (โค้ดเกม, ตัวเลข, คำในสมุดคำ, ? ! 「」, ความยาว, จำนวนบรรทัด)
ว่าคำแปลของช่องที่ i+k เข้ากับต้นฉบับ i มากกว่าคำแปลของช่อง i เองหรือไม่ แล้วหาช่วงที่ดีที่สุดด้วย Viterbi
ผลเป็นแค่ "น่าสงสัย" ผู้ใช้เป็นคนกดแก้เอง
"""
from __future__ import annotations

import math
import re
from collections import Counter

MAX_OFF = 3        # หาเคลื่อนได้ไม่เกินกี่ข้อ
SWITCH = 4.0       # โทษของการเปลี่ยนระยะเคลื่อน (มาก = สงสัยยากขึ้น)
MIN_RUN = 3        # ช่วงสั้นกว่านี้ไม่รายงาน
MIN_GAIN = 6.0    # คะแนนรวมต้องดีกว่าไม่เคลื่อนเท่านี้
MIN_HARD = 1       # ต้องมีหลักฐานชัด (โค้ด/ตัวเลข/คำในสมุดคำ/เครื่องหมาย) อย่างน้อยกี่ข้อ

CODE_RE = re.compile(r"\\+[A-Za-z]+\[[^\]\n]*\]|\\+[A-Za-z]+<[^>\n]*>|\\+[{}$.|!><^]|\\+[A-Za-z]{1,2}(?![A-Za-z])|%\d+|<[^<>\n]{1,40}>")
ZW_RE = re.compile(r"[ัิ-ฺ็-๎\s]")
DIGITS = str.maketrans("０１２３４５６７８９๐๑๒๓๔๕๖๗๘๙", "01234567890123456789")
MARKS = (re.compile(r"[?？]"), re.compile(r"[!！]"), re.compile(r"\.\.|…|・・|‥"), re.compile(r"[「『\"“]"),
         re.compile(r"[(（]"), re.compile(r"[♥♡❤♪★☆~～〜]"))


def feat(text: str, terms=()) -> dict:
    """terms: คำไทย (จากสมุดคำ) ที่ต้องอยู่ในคำแปล / ที่พบในคำแปล"""
    codes = Counter(c.lower() for c in CODE_RE.findall(text))
    body = CODE_RE.sub("", text)
    return {"c": codes, "n": Counter(str(int(x)) for x in re.findall(r"[0-9]+", body.translate(DIGITS))),
            "w": frozenset(terms), "m": tuple(bool(p.search(body)) for p in MARKS),
            "l": len(ZW_RE.sub("", body)), "b": text.strip("\n").count("\n"),
            "a": frozenset(x.lower() for x in re.findall(r"[A-Za-z]{2,}", body))}


class Model:
    """ค่าทางสถิติของข้อความทั้งชุด: เครื่องหมาย/โค้ดที่เจอบ่อยเป็นหลักฐานอ่อน ที่เจอน้อยเป็นหลักฐานแรง
    คะแนนเป็น log-likelihood ratio (คู่กันจริง เทียบกับ คู่มั่ว)"""

    def __init__(self, origs: list[dict], trs: list[dict | None]):
        n = max(1, len(origs))
        self.n = n
        self.freq = {f: Counter(x for o in origs for x in o[f]) for f in ("c", "n", "w", "a")}
        self.p = [min(0.95, (1 + sum(o["m"][i] for o in origs)) / (n + 2)) for i in range(len(MARKS))]
        lo = [math.log(o["l"]) for o in origs if o["l"]]
        mean = sum(lo) / len(lo) if lo else 0
        var = sum((x - mean) ** 2 for x in lo) / len(lo) if lo else 0
        r = sorted(math.log(t["l"] / o["l"]) for o, t in zip(origs, trs) if t and o["l"] >= 4 and t["l"])
        if len(r) >= 8:
            self.med = r[len(r) // 2]
            sm = (r[int(len(r) * 0.84)] - r[int(len(r) * 0.16)]) / 2
            self.sm = min(0.6, max(0.3, sm))
        else:
            self.med, self.sm = 0.0, 0.5
        self.sn = math.sqrt(self.sm ** 2 + 2 * var)

    def _rare(self, f: str, x) -> float:
        return min(3.0, max(0.3, math.log((self.n + 2) / (self.freq[f][x] + 1))))

    def score(self, o: dict, t: dict) -> tuple[float, float]:
        """(คะแนนรวม, คะแนนเฉพาะหลักฐานชัด = ไม่นับความยาว/จำนวนบรรทัด)"""
        s = 0.0
        for f in ("c", "n", "w"):
            a, b = o[f], t[f]
            if not a and not b:
                continue
            v = sum(self._rare(f, x) for x in a if x in b)
            v -= 1.5 * sum(1 for x in a if x not in b) + (0.6 if f == "w" else 1.2) * sum(1 for x in b if x not in a)
            s += max(-3.5, min(4.0, v))
        # คำอังกฤษที่คงไว้ในคำแปล ต้องมาจากต้นฉบับข้อเดียวกัน (คำที่หายไป = แปลแล้ว ไม่นับ)
        if t["a"]:
            v = sum(self._rare("a", x) if x in o["a"] else -1.2 for x in t["a"])
            s += max(-3.0, min(4.0, v))
        for a, b, p in zip(o["m"], t["m"], self.p):
            if a and b:
                s += min(2.0, max(0.0, math.log(0.8 / p)))
            elif a:
                s += min(0.0, max(-1.2, math.log(0.3 / (1 - p))))
            elif b:
                s += min(0.0, max(-1.0, math.log(0.35 / (1 - p))))
        hard = s
        if o["l"] and t["l"]:
            # ข้อความสั้นมาก อัตราส่วนความยาวแกว่ง เชื่อได้น้อย
            sm = self.sm + 0.5 / math.sqrt(min(o["l"], t["l"]))
            sn = math.sqrt(self.sn ** 2 + sm ** 2 - self.sm ** 2)
            d = math.log(t["l"] / o["l"]) - self.med
            s += max(-2.5, math.log(sn / sm) - d * d / 2 * (1 / sm ** 2 - 1 / sn ** 2))
        if o["b"] and t["b"]:
            s += 0.4 if o["b"] == t["b"] else 0.0
        return s, hard


def find(origs: list[dict], trs: list[dict | None], model: Model | None = None) -> list[dict]:
    """origs/trs = feat() เรียงตามลำดับเกม (None = ยังไม่แปล)
    คืน [{"a", "b", "k", "gain"}]: คำแปลที่ถูกของข้อ i (a..b) อยู่ที่ช่อง i+k"""
    n = len(origs)
    if n < MIN_RUN:
        return []
    model = model or Model(origs, trs)
    offs = sorted(range(-MAX_OFF, MAX_OFF + 1), key=abs)
    em, hd = [], []
    for i, o in enumerate(origs):
        row, hrow = [], []
        for k in offs:
            j = i + k
            t = trs[j] if 0 <= j < n else None
            s, h = model.score(o, t) if t is not None else (0.0, 0.0)
            # ช่องว่าง/เลยขอบ = ไม่รู้ ไม่ให้ได้เปรียบคู่ที่มีคำแปลจริง
            if t is None and trs[i] is not None:
                s = h = min(0.0, row[0]) if row else 0.0
            row.append(s)
            hrow.append(h)
        em.append(row)
        hd.append(hrow)
    m = len(offs)
    score = [em[0][x] - (SWITCH if x else 0) for x in range(m)]
    back = []
    for i in range(1, n):
        best = max(range(m), key=score.__getitem__)
        new, bk = [], []
        for x in range(m):
            stay, sw = score[x], score[best] - SWITCH
            new.append(em[i][x] + max(stay, sw))
            bk.append(x if stay >= sw else best)
        score = new
        back.append(bk)
    x = max(range(m), key=lambda q: score[q] - (SWITCH if q else 0))
    path = [x]
    for bk in reversed(back):
        x = bk[x]
        path.append(x)
    path.reverse()
    out = []
    i = 0
    while i < n:
        j = i
        while j + 1 < n and path[j + 1] == path[i]:
            j += 1
        x = path[i]
        end = j
        if x:
            # ปลายช่วงที่ต้องไปดึงคำแปลจากข้อนอกช่วง: ถ้าคำแปลนั้นเข้ากับข้อของมันเองอยู่แล้ว อย่าไปแย่งมา
            k = offs[x]
            while k > 0 and i <= j and j + k < n and path[j + k] == 0 and em[j + k][0] >= em[j][x]:
                j -= 1
            while k < 0 and i <= j and i + k >= 0 and path[i + k] == 0 and em[i + k][0] >= em[i][x]:
                i += 1
            gain = sum(em[q][x] - em[q][0] for q in range(i, j + 1))
            hard = sum(1 for q in range(i, j + 1) if hd[q][x] - hd[q][0] >= 1.0)
            if j - i + 1 >= MIN_RUN and gain >= MIN_GAIN and hard >= MIN_HARD:
                out.append({"a": i, "b": j, "k": offs[x], "gain": round(gain, 1)})
        i = end + 1
    return out


def move(trs: list[str], runs) -> dict[int, str]:
    """runs = [(a, b, k)]: ช่อง a..b ใช้คำแปลที่ตอนนี้อยู่ช่อง i+k  คืน {ช่อง: คำแปลใหม่} เฉพาะที่เปลี่ยน
    ช่องที่คำแปลย้ายออกไปแล้วไม่มีอันอื่นมาแทนจะว่าง (รอแปลใหม่) ไม่ปล่อยคำแปลของข้ออื่นค้างไว้"""
    n = len(trs)
    new, taken = {}, set()
    for a, b, k in runs:
        for i in range(max(0, a), min(n - 1, b) + 1):
            j = i + k
            new[i] = trs[j] if 0 <= j < n else ""
            if 0 <= j < n:
                taken.add(j)
    for j in taken:
        new.setdefault(j, "")
    return {i: t for i, t in sorted(new.items()) if t != trs[i]}
