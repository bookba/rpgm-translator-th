# -*- coding: utf-8 -*-
"""ประวัติคำแปล: เก็บคำแปลทุกเวอร์ชันของแต่ละข้อความ ให้ดูและกลับไปใช้อันเก่าได้

ไฟล์ translation_th.history.jsonl ข้างไฟล์โปรเจกต์ ต่อท้ายทีละบรรทัด (ไม่ต้องเขียนใหม่ทั้งไฟล์ทุกครั้งที่พิมพ์)
  {"k": key, "h": แฮชต้นฉบับ, "t": เวลา, "s": ที่มา, "x": คำแปล}   เพิ่มเวอร์ชัน
  {..., "r": 1}                                                    แทนเวอร์ชันล่าสุด (พิมพ์ต่อเนื่อง)
  {"k": key, "h": แฮช, "d": 1}                                     ลบเวอร์ชันล่าสุด
"""
from __future__ import annotations

import hashlib
import json
import os
import time

HISTORY_FILE = "translation_th.history.jsonl"
KEEP = 30            # เก็บต่อข้อความไม่เกินกี่เวอร์ชัน
TYPING_SECONDS = 120  # พิมพ์แก้ต่อเนื่องภายในเวลานี้ นับเป็นเวอร์ชันเดียว


def text_hash(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8", "surrogatepass")).hexdigest()[:12]


class History:
    def __init__(self, path: str, texts: dict[str, str]):
        """texts: {key: ต้นฉบับ} ของเกมตอนนี้"""
        self.path = path
        self.texts = texts
        self.data: dict[str, list[dict]] = {}    # key -> [{"t", "s", "x"}, ...] เก่า -> ใหม่
        self.other: dict[tuple, list[dict]] = {}  # (key, hash) ที่ไม่ตรงกับเกมตอนนี้ (เกมอัปเดต)
        self.pending: list[dict] = []
        self._load()

    @staticmethod
    def _apply(vs: list[dict], r: dict) -> None:
        if (r.get("d") or r.get("r")) and vs:
            vs.pop()
        if not r.get("d"):
            vs.append({"t": r.get("t") or 0, "s": r.get("s") or "", "x": r["x"]})
            del vs[:-KEEP]

    def _load(self) -> None:
        if not os.path.isfile(self.path):
            return
        lines = 0
        raw: dict[tuple, list[dict]] = {}
        try:
            with open(self.path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    lines += 1
                    try:
                        r = json.loads(line)
                        self._apply(raw.setdefault((r["k"], r["h"]), []), r)
                    except (ValueError, KeyError, TypeError, AttributeError):
                        continue    # บรรทัดที่เขียนค้าง (เครื่องดับ) ข้ามไป
        except OSError:
            return    # อ่านประวัติไม่ได้ ต้องยังเปิดเกมได้
        moved: dict[str, list[dict]] = {}
        for (k, h), vs in raw.items():
            if k in self.texts and text_hash(self.texts[k]) == h:
                self.data[k] = vs
            elif vs:
                self.other[(k, h)] = vs
                moved.setdefault(h, vs)
        if moved:
            # ข้อความย้ายตำแหน่ง (เกมอัปเดต) -> จับคู่ด้วยต้นฉบับ
            for k, text in self.texts.items():
                if k not in self.data:
                    vs = moved.get(text_hash(text))
                    if vs:
                        self.data[k] = [dict(v) for v in vs]
                        self._queue_all(k)
        n = sum(map(len, self.data.values())) + sum(map(len, self.other.values()))
        if lines > 2000 and lines > n * 2:
            self._compact()

    def _queue_all(self, k: str) -> None:
        h = text_hash(self.texts[k])
        self.pending.extend({"k": k, "h": h, **v} for v in self.data[k])

    def _compact(self) -> None:
        """เขียนไฟล์ใหม่เฉพาะเวอร์ชันที่ยังเก็บอยู่"""
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                for (k, h), vs in self.other.items():
                    for v in vs:
                        f.write(json.dumps({"k": k, "h": h, **v}, ensure_ascii=False) + "\n")
                for k, vs in self.data.items():
                    h = text_hash(self.texts[k])
                    for v in vs:
                        f.write(json.dumps({"k": k, "h": h, **v}, ensure_ascii=False) + "\n")
            os.replace(tmp, self.path)
            self.pending = []
        except OSError:
            pass

    def record(self, key: str, old: str, new: str, src: str = "edit") -> None:
        if old == new:
            return
        vs = self.data.setdefault(key, [])
        h = text_hash(self.texts[key])

        def put(r):
            r = {"k": key, "h": h, **r}
            self._apply(vs, r)
            self.pending.append(r)
        # คำแปลที่มีก่อนเริ่มเก็บประวัติ (หรือแก้ด้วยโปรแกรมเวอร์ชันเก่า) ไม่รู้เวลา/ที่มา
        if old and (not vs or vs[-1]["x"] != old):
            put({"t": 0, "s": "", "x": old})
        now = int(time.time())
        last = vs[-1] if vs else None
        if src == "edit" and last and last["s"] == "edit" and 0 <= now - last["t"] < TYPING_SECONDS:
            if (vs[-2]["x"] if len(vs) > 1 else "") == new:
                put({"d": 1})       # พิมพ์แล้วแก้กลับเป็นเหมือนเดิม
            else:
                put({"t": now, "s": src, "x": new, "r": 1})
            return
        put({"t": now, "s": src, "x": new})

    def flush(self) -> None:
        if not self.pending:
            return
        try:
            # ขึ้นบรรทัดใหม่ก่อนเสมอ กันไปต่อท้ายบรรทัดที่เขียนค้างจากครั้งก่อน
            with open(self.path, "a", encoding="utf-8") as f:
                f.write("\n" + "\n".join(json.dumps(r, ensure_ascii=False) for r in self.pending) + "\n")
            self.pending = []
        except OSError:
            pass    # เขียนประวัติไม่ได้ ต้องไม่ทำให้บันทึกคำแปลล้มเหลว ลองใหม่ครั้งหน้า

    def versions(self, key: str, current: str) -> list[dict]:
        """ใหม่ -> เก่า โดยอันแรกคือคำแปลที่ใช้อยู่ (ถ้ามี)"""
        vs = [dict(v) for v in self.data.get(key, [])]
        if current and (not vs or vs[-1]["x"] != current):
            vs.append({"t": 0, "s": "", "x": current})
        vs.reverse()
        if vs and vs[0]["x"] == current:
            vs[0]["cur"] = True
        return vs
