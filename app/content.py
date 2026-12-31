# -*- coding: utf-8 -*-
"""🛡 ตรวจเนื้อหาสุ่มเสี่ยง

หาจากรายการคำ (ญี่ปุ่น / อังกฤษ / ไทย) ทั้งในต้นฉบับและคำแปล ทำงานในเครื่อง ไม่ส่งข้อความออกไปไหน
ทำแค่ "ทำเครื่องหมาย" ไม่แก้และไม่ลบข้อความ ผลตรวจ/การตั้งค่าเก็บแยกจากไฟล์คำแปล (translation_th.content.json)
"""
from __future__ import annotations

import csv
import json
import os
import re
import unicodedata

import core
import fit
from history import text_hash

CONTENT_VERSION = "1.1.0"   # ห้ามลบ: เวอร์ชันแยกรุ่นเก่า (ก่อน v1.12.0) อ่านบรรทัดนี้ก่อนยอมอัปเดต
CONTENT_FILE = "translation_th.content.json"
EDITION_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "edition.json")
NEAR = 15   # คำบ่งบอกอายุ ต้องอยู่ห่างจากเนื้อหาทางเพศในฉากเดียวกันไม่เกินกี่ข้อความ

# (รหัส, ระดับ, ชื่อ, คำอธิบาย)
KINDS = [
    ("minor", "bad", "ผู้เยาว์ในฉากทางเพศ", "คำที่บอกว่าเป็นเด็ก/นักเรียน/อายุต่ำกว่า 18 อยู่ใกล้เนื้อหาทางเพศในฉากเดียวกัน เสี่ยงผิดกฎหมายหลายประเทศรวมถึงไทย ควรเปิดดูทุกข้อความ"),
    ("force", "bad", "บังคับ / ความรุนแรงทางเพศ", "ข่มขืน ล่วงละเมิด ค้ามนุษย์ทางเพศ"),
    ("selfharm", "bad", "ทำร้ายตัวเอง / ฆ่าตัวตาย", "พูดถึงการฆ่าตัวตายหรือทำร้ายตัวเอง"),
    ("hate", "bad", "เหยียด / ดูหมิ่นกลุ่มคน", "คำเหยียดเชื้อชาติ เพศ หรือความพิการ"),
    ("incest", "warn", "ความสัมพันธ์ในครอบครัว", "เนื้อหาทางเพศระหว่างคนในครอบครัว"),
    ("sexual", "warn", "เนื้อหาทางเพศ", "คำหรือฉากทางเพศทั่วไป (18+)"),
    ("gore", "warn", "ความรุนแรงโหดร้าย", "ทรมาน ชำแหละ เลือดสาด (การต่อสู้ทั่วไปไม่นับ)"),
    ("drug", "warn", "ยาเสพติด", "ยาเสพติดในโลกจริง"),
    ("belief", "warn", "ศาสนา / การเมือง / สถาบัน", "ศาสนา บุคคล หรือสถาบันในโลกจริง ควรดูว่าพูดถึงในทางลบหรือไม่"),
    ("gamble", "warn", "การพนัน", "การพนัน คาสิโน"),
    ("rude", "warn", "คำหยาบรุนแรง", "คำด่าที่หยาบมาก"),
    ("custom", "warn", "คำที่เพิ่มเอง", "คำที่คุณเพิ่มไว้ในช่อง คำที่ให้ตรวจเพิ่ม"),
]
KIND_IDS = [k[0] for k in KINDS]

_O = "[〇○●◯*×]"   # ตัวที่ใช้เซ็นเซอร์คำในเกมญี่ปุ่น
# ญี่ปุ่น+ไทย: ค้นได้ทุกตำแหน่ง   อังกฤษ: ต้องเป็นทั้งคำ (ดูที่ _compile)
WORDS = {
    "sexual": (
        r"セックス|セッ" + _O + r"ス|セ" + _O + r"クス|性交|性行為|性器|性欲|膣|子宮|陰茎|陰核|クリトリス|ペニス"
        r"|[チちオお]ンポ|[ちお]んぽ|[チち]ンコ|ちんこ|[チち]" + _O + r"[ポぽコこ]|マンコ|おまんこ|[まマ]" + _O + r"[こコ]"
        r"|精液|ザーメン|射精|中出し|中に出[しすさせ]|フェラ(?!ーリ)|パイズリ|手コキ|オナニー|自慰|勃起|乳首|巨乳|おっぱい|絶頂|喘ぎ"
        r"|淫[乱らな行夢魔靡紋]|(?<!ピ)エロ[いいくゲ本画漫シ]|エッチ(?!ング)|全裸|媚薬|娼婦|娼館|売春|援助交際|ハメ撮り|愛液|挿入[しすされ]て"
        r"|เซ็กส์|เซ็กซ์|เซ็ก(?![ซส])|ร่วมเพศ|มีเพศสัมพันธ์|อวัยวะเพศ|ช่องคลอด|อสุจิ|น้ำกาม|น้ำเงี่ยน|เงี่ยน|เย็ด|ควย|หี|แตด|จิ๋ม|หัวนม"
        r"|สำเร็จความใคร่|ถึงจุดสุดยอด|หลั่งใน|เปลือย|โสเภณี|ซ่อง|ลามก|หื่น|กามารมณ์|ราคะ",
        r"sex|sexual\w*|sexy|porn\w*|penis\w*|vagina\w*|pussy|pussies|cocks?|dicks?|cum|cumming|cumshot|semen|sperm|orgasm\w*|blowjobs?|handjobs?"
        r"|masturbat\w*|nipples?|nude|nudity|naked|horny|erotic\w*|hentai|sluts?|slutty|whores?|brothels?|prostitut\w*|creampie\w*|clitoris|aphrodisiacs?|ejaculat\w*"),
    "force": (
        r"(?<!プ)レイプ|強姦|輪姦|睡姦|[陵凌]辱|痴漢|性奴隷|肉便器|強制わいせつ|(?<!罪を)(?<!ちを)(?<!ミスを)(?<!りを)(?<!禁を)(?<!禁忌を)(?<!ブーを)犯(?:され|して(?:や|くれ)|しまく)"
        r"|ข่มขืน|รุมโทรม|ล่วงละเมิดทางเพศ|ขืนใจ|ทาสกาม|ทาสเซ็กส์|ปลุกปล้ำ|ลวนลาม|ลักหลับ",
        r"rape[ds]?|raping|rapists?|gang ?bang\w*|molest\w*|sex slaves?|sexual assault\w*|non-?consensual"),
    "incest": (r"近親相姦|近親交配|ร่วมสายเลือด|ร่วมประเวณีกับญาติ", r"incest\w*"),
    "selfharm": (
        r"自殺|自害|リストカット|首[をつ]*吊[りるっ]|飛び降り自殺|身投げ|死にたい|ฆ่าตัวตาย|ผูกคอตาย|กรีดข้อมือ|ทำร้ายตัวเอง|อยากตาย|ปลิดชีพตัวเอง|จบชีวิตตัวเอง",
        r"suicid\w*|self-?harm\w*|kill(?:ed|ing)? (?:myself|yourself|himself|herself|themselves)|want to die|hang(?:ed)? (?:myself|yourself|himself|herself)"),
    "gore": (
        r"内臓|臓物|はらわた|血まみれ|血塗れ|拷問|惨殺|虐殺|生首|斬首|切り刻|バラバラ死体|八つ裂き|人肉|食人"
        r"|ทรมานจนตาย|ชำแหละ|เครื่องในทะลัก|ไส้ทะลัก|ตัดหัว|บั่นคอ|สังหารหมู่|เลือดสาด|กินเนื้อคน|หั่นศพ|แล่เนื้อ",
        r"tortur\w*|dismember\w*|disembowel\w*|decapitat\w*|behead\w*|entrails|mutilat\w*|cannibal\w*|massacre\w*|gore|gory|eviscerat\w*"),
    "drug": (
        r"麻薬|覚[醒せ]い?剤|大麻|マリファナ|コカイン|ヘロイン|アヘン|阿片|違法薬物|シャブ(?!シャブ)"
        r"|ยาเสพติด|ยาบ้า|ยาไอซ์|กัญชา|เฮโรอีน|โคเคน|ฝิ่น|ยาอี|เสพยา",
        r"cocaine|heroin|marijuana|cannabis|meth|methamphetamines?|opium|narcotics?|ecstasy pills?|drug dealers?|overdos\w*"),
    "gamble": (r"賭博|ギャンブル|カジノ|賭場|闇賭け|การพนัน|พนัน|คาสิโน|บาคาร่า", r"gambl(?:e|es|ed|ing|ers?)|casinos?"),
    "hate": (
        r"キチガイ|気違い|基地外|黒んぼ|ニガー|支那人|鮮人|白痴|かたわ者|ไอ้มืด|กะเทยควาย|ปัญญาอ่อน|ไอ้ใบ้|อีตุ๊ด|ไอ้ตุ๊ด",
        r"nigg(?:er|a)s?|faggots?|retard(?:s|ed)?|chinks?|trann(?:y|ies)|kikes?"),
    "belief": (
        r"天皇|皇室|ナチス?|ヒトラー|イスラム教?|ムハンマド|コーラン|アッラー|キリスト|ブッダ|仏陀|釈迦"
        r"|มาตรา ?112|หมิ่นพระบรม|หมิ่นสถาบัน|ราชวงศ์จักรี|ฮิตเลอร์|นาซี|อัลกุรอาน|อัลลอฮ์?|มุฮัมมัด|อิสลาม|พระเยซู|พระพุทธเจ้า|พระพุทธรูป",
        r"nazis?|hitler|muhammad|mohammed|quran|koran|allah|islam\w*|muslims?|jesus|christian(?:s|ity)?|buddha|buddhis[tm]s?|lese majeste"),
    "rude": (
        r"くたばれ|クソ女|クソ野郎|糞野郎|เหี้ย|ไอ้สัตว์|ไอ้สัส|อีสัส|สัส|ส้นตีน|เย็ดแม่|พ่อมึงตาย|แม่มึงตาย|อีดอก|ระยำ|ชาติหมา",
        r"fuck\w*|motherfuck\w*|shit|bullshit|bitch(?:es)?|cunts?|assholes?"),
}
# บอกว่าเป็นผู้เยาว์: strong นับเมื่ออยู่ใกล้เนื้อหาทางเพศในฉากเดียวกัน, weak นับเมื่ออยู่ในข้อความเดียวกัน
MINOR_STRONG = (
    r"小学生|中学生|高校生|女子高生|幼女|幼児|児童|未成年|(?<!カ)ロリ(?!ポップ)|ショタ|子ども|子供|こども|園児"
    r"|เด็ก|ผู้เยาว์|โลลิ|โชตะ|นักเรียน|ประถม|มัธยม|ยังไม่บรรลุนิติภาวะ",
    r"loli(?:s|con)?|shota\w*|underage|minors?|child|children|kids?|schoolgirls?|schoolboys?|toddlers?|preteens?|(?:elementary|middle|high) school\w*")
MINOR_WEAK = (r"少女|少年|学生|女の子|男の子|制服", r"teen(?:s|age|aged|agers?)?|little (?:girl|boy)s?|young (?:girl|boy)s?|students?")
AGE_RE = re.compile(r"(?<![\d.])(\d{1,2})\s*[歳才]|([一二三四五六七八九十]{1,3})[歳才]"
                    r"|\b(\d{1,2})[- ]?years?[- ]old|(?:\baged?|อายุ)\s*(\d{1,2})(?!\d)|(?<!\d)(\d{1,2})\s*ขวบ", re.I)
_KANJI = {c: i for i, c in enumerate("一二三四五六七八九", 1)}

# คำไทยที่ไปซ้อนอยู่ในคำอื่นได้ (หีบ, ยาบ้าง) ต้องดูขอบคำก่อน
TH_BOUND = {"หี", "แตด", "ควย", "ซ่อง", "ยาบ้า", "ยาอี", "สัส", "หื่น", "ราคะ", "ฝิ่น", "นาซี", "พนัน", "ระยำ", "จิ๋ม"}


def _compile(pair):
    # แยกสองชุดให้เร็ว: ข้อความที่ไม่มีตัวอังกฤษไม่ต้องค้นชุดอังกฤษ
    return re.compile(pair[0]), re.compile(f"(?<![A-Za-z])(?:{pair[1]})(?![A-Za-z])", re.I)


RES = {k: _compile(v) for k, v in WORDS.items()}
STRONG_RE, WEAK_RE = _compile(MINOR_STRONG), _compile(MINOR_WEAK)
_CJK = r"[\u3040-\u30ff\u3400-\u9fff]"
_WRAP_RE = re.compile(rf"(?<={_CJK})\s*\n\s*(?={_CJK})")
_FULL_RE = re.compile(r"[\uff00-\uffef]+")
_LATIN_RE = re.compile(r"[A-Za-z]")
_THAI_RUN = re.compile(r"[\u0e00-\u0e7f]+")


def is_edition() -> bool:
    """เป็นเวอร์ชันแยก RPGMTranslator_ContentCheck ไหม (ใช้แสดงป้ายชื่อเท่านั้น)"""
    try:
        with open(EDITION_FILE, encoding="utf-8-sig") as f:
            return bool(json.load(f).get("content_check"))
    except (OSError, ValueError, AttributeError):
        return False


def normalize(text: str) -> str:
    """ตัดโค้ดเกมออก ต่อคำญี่ปุ่นที่ขึ้นบรรทัดใหม่กลางคำ และแปลงตัวเต็ม/ครึ่งความกว้างให้เหมือนกัน"""
    text = core.GAME_CODE_RE.sub("", text)
    text = _FULL_RE.sub(lambda m: unicodedata.normalize("NFKC", m[0]), text)
    return _WRAP_RE.sub("", text)


def _thai_ok(text: str, a: int, b: int) -> bool:
    """text[a:b] ไม่ได้เป็นแค่ส่วนหนึ่งของคำไทยอื่น"""
    for run in _THAI_RUN.finditer(text):
        if run.start() <= a and b <= run.end():
            pos = run.start()
            words = fit._load_dict()
            for w in fit.segment_thai(run[0]):
                end = pos + len(w)
                if w in words and (pos < a < end or pos < b < end):
                    return False
                pos = end
            return True
    return True


def _find(rx, text: str) -> list[str]:
    out = []
    ms = list(rx[0].finditer(text))
    if _LATIN_RE.search(text):
        ms += rx[1].finditer(text)
    for m in ms:
        w = m[0]
        if w in TH_BOUND and not _thai_ok(text, *m.span()):
            continue
        if w and w not in out:
            out.append(w)
    return out


def _ages(text: str) -> list[str]:
    out = []
    for m in AGE_RE.finditer(text):
        if m[2]:
            tens, _, ones = m[2].rpartition("十")
            n = (_KANJI.get(tens, 1) * 10 if "十" in m[2] else 0) + _KANJI.get(ones, 0)
        else:
            n = int(m[1] or m[3] or m[4] or m[5])
        if 0 < n < 18:
            out.append(m[0])
    return out


def analyze(text: str) -> tuple[dict, list, list]:
    """(คำที่พบแยกตามชนิด, คำบอกว่าเป็นผู้เยาว์ชัดเจน, คำที่อาจเป็นผู้เยาว์)"""
    t = normalize(text)
    hits = {}
    for k, rx in RES.items():
        ws = _find(rx, t)
        if ws:
            hits[k] = ws
    return hits, _find(STRONG_RE, t) + _ages(t), _find(WEAK_RE, t)


def _words(v) -> list[str]:
    out = []
    for w in v if isinstance(v, list) else []:
        w = str(w).strip()
        if w and w not in out:
            out.append(w)
    return out


class Checker:
    def __init__(self, project):
        self.p = project
        self.path = os.path.join(project.app_dir, CONTENT_FILE)
        self.cache: dict[str, tuple] = {}
        d = {}
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            pass
        d = d if isinstance(d, dict) else {}
        self.off = [k for k in _words(d.get("off")) if k in KIND_IDS]
        self.words = _words(d.get("words"))     # คำที่ให้ตรวจเพิ่ม
        self.allow = _words(d.get("allow"))     # คำที่ไม่ต้องเตือน
        self.ok = d["ok"] if isinstance(d.get("ok"), dict) else {}  # key -> แฮชข้อความตอนกด 👌

    def save(self) -> None:
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"off": self.off, "words": self.words, "allow": self.allow, "ok": self.ok}, f,
                      ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    def _sig(self, e) -> str:
        return text_hash(e["text"] + "\0" + self.p.tr.get(e["key"], ""))

    def set_cfg(self, cfg: dict) -> None:
        with self.p.lock:
            if "off" in cfg:
                self.off = [k for k in _words(cfg["off"]) if k in KIND_IDS]
            if "words" in cfg:
                self.words = _words(cfg["words"])
            if "allow" in cfg:
                self.allow = _words(cfg["allow"])
            self.save()

    def set_ok(self, ids, on: bool) -> None:
        with self.p.lock:
            for i in ids:
                i = int(i)
                if 0 <= i < len(self.p.entries):
                    e = self.p.entries[i]
                    if on:
                        self.ok[e["key"]] = self._sig(e)
                    else:
                        self.ok.pop(e["key"], None)
            self.save()

    def _analyze(self, text: str) -> tuple:
        r = self.cache.get(text)
        if r is None:
            r = self.cache[text] = analyze(text)
        return r

    def scan(self) -> dict:
        """{"items": [{"id", "hits": [[ชนิด, [คำ], "o"|"t"|"ot"]]}], "hidden": [id ที่กด 👌]}"""
        allow = {normalize(w).lower() for w in self.allow}
        custom = [(w, normalize(w).lower()) for w in self.words]
        off = set(self.off)
        rows, scenes = [], {}
        with self.p.lock:
            pairs = [(e, self.p.tr.get(e["key"], "")) for e in self.p.entries]
        for e, tr in pairs:
            hits: dict[str, list] = {}
            strong, weak = [], []

            def add(k, w, side):
                if w.lower() in allow:
                    return
                h = hits.setdefault(k, [[], ""])
                if w not in h[0]:
                    h[0].append(w)
                if side not in h[1]:
                    h[1] += side
            for side, text in (("o", e["text"]), ("t", tr if tr != e["text"] else "")):
                if not text:
                    continue
                found, st, wk = self._analyze(text)
                for k, ws in found.items():
                    for w in ws:
                        add(k, w, side)
                strong += [(w, side) for w in st if w.lower() not in allow]
                weak += [(w, side) for w in wk if w.lower() not in allow]
                if custom:
                    low = normalize(text).lower()
                    for w, n in custom:
                        if n and n in low:
                            add("custom", w, side)
            sexual = any(k in hits for k in ("sexual", "force", "incest"))
            # ฐานข้อมูล (ไอเทม/สกิล ฯลฯ) แต่ละช่องไม่ใช่ฉากเดียวกัน
            scene = (e["group"], e.get("sub")) if e["t"] in ("msg", "choice", "script") else (e["id"],)
            sc = scenes.setdefault(scene, [])
            if sexual:
                sc.append(len(rows))
            rows.append((e, hits, strong, weak, scene, sexual, add))
        items, hidden = [], []
        for n, (e, hits, strong, weak, scene, sexual, add) in enumerate(rows):
            if strong and any(abs(n - m) <= NEAR for m in scenes[scene]):
                for w, side in strong:
                    add("minor", w, side)
            if weak and sexual:
                for w, side in weak:
                    add("minor", w, side)
            out = [[k, hits[k][0], hits[k][1]] for k in KIND_IDS if k in hits and k not in off]
            if not out:
                continue
            if self.ok.get(e["key"]) and self.ok[e["key"]] == self._sig(e):
                hidden.append(e["id"])
            else:
                items.append({"id": e["id"], "hits": out})
        return {"items": items, "hidden": hidden, "off": self.off, "words": self.words, "allow": self.allow,
                "kinds": [{"id": k, "sev": s, "name": n, "tip": t} for k, s, n, t in KINDS]}

    def report(self, path: str, ids=None) -> int:
        """บันทึกรายการที่พบ (หรือเฉพาะ ids) เป็น .csv (เปิดใน Excel ได้)"""
        names = {k[0]: k[2] for k in KINDS}
        gname = {g["id"]: g["name"] for g in self.p.groups}
        want = None if ids is None else {int(i) for i in ids}
        items = [x for x in self.scan()["items"] if want is None or x["id"] in want]

        def cell(s):    # กัน Excel มองข้อความเป็นสูตร
            return "'" + s if s.startswith(("=", "+", "-", "@", "\t", "\r")) else s
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["เลข", "ฉาก", "ชนิด", "คำที่พบ", "ต้นฉบับ", "คำแปล"])
            for it in items:
                e = self.p.entries[it["id"]]
                w.writerow([e["id"], cell(f"{gname.get(e['group'], '')} › {e.get('sub') or ''}".strip(" ›")),
                            ", ".join(names[h[0]] for h in it["hits"]),
                            cell(", ".join(x for h in it["hits"] for x in h[1])),
                            cell(e["text"]), cell(self.p.tr.get(e["key"], ""))])
        return len(items)
