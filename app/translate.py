# -*- coding: utf-8 -*-
"""
แปลไฟล์ .txt ในโฟลเดอร์ texts_... อัตโนมัติด้วย Google Translate (ฟรี)

- แปลเฉพาะข้อความใต้หัวข้อ <<<เลข>>> ไม่แตะหัวข้อ
- โค้ดควบคุม (\\C[2] \\N[1] \\V[3] %1 <...> ฯลฯ) ไม่ถูกส่งไปแปล จึงไม่เสีย
- ชื่อตัวละครแปลครั้งเดียวแล้วเก็บใน _glossary.txt ใช้ชื่อเดียวกันทุกที่ (แก้เองได้)
- ข้อความที่ไม่มีภาษาญี่ปุ่นแล้วจะถูกข้าม -> หยุดกลางคันแล้วลากมาใหม่ก็ทำต่อได้
- เก็บไฟล์ต้นฉบับไว้ใน _original_ja\\ ก่อนแปลครั้งแรก
"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import sys
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

SRC_LANG = "ja"
DST_LANG = "th"
MANIFEST = "_manifest.json"
GLOSSARY = "_glossary.txt"
CACHE = "_cache.json"
ORIG_DIR = "_original_ja"
WRAP_WIDTH = 40       # ความกว้างบรรทัดสูงสุดของบทพูด (ไม่นับสระบน/ล่าง วรรณยุกต์)
BATCH_CHARS = 4500    # จำนวนตัวอักษรต่อการส่งหนึ่งครั้ง (Google รับได้ราว 5000 ต่อข้อความ)
BATCH_ITEMS = 100000  # ไม่จำกัดจำนวนบรรทัด ส่งรวมกันเป็นข้อความเดียวให้ Google เห็นบริบทต่อเนื่อง
JOIN_SEP = "\n[[{}]]\n"
JOIN_RE = re.compile(r"\s*\[\[\s*(\d+)\s*\]\]\s*")
WORKERS = 2

HEADER_RE = re.compile(r"^<<<(\d+)>>>(.*)$")
JP_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff66-\uff9f]")
THAI_RE = re.compile(r"[\u0e00-\u0e7f]")
LETTER_RE = re.compile(r"[^\W\d_]")


def needs_translation(s: str) -> bool:
    """ข้อความนี้ยังต้องแปลไหม (โหมด ja: มีภาษาญี่ปุ่น / โหมด auto: มีตัวอักษรแต่ยังไม่มีภาษาไทย)"""
    if SRC_LANG == "ja":
        return bool(JP_RE.search(s))
    return bool(LETTER_RE.search(s)) and not THAI_RE.search(s)


def looks_structured(header: str, text: str) -> bool:
    """TextAsset ที่เป็นข้อมูล (JSON/XML/CSV) ห้ามส่งไปแปลทั้งก้อน เดี๋ยวโครงสร้างพัง"""
    if "TextAsset" not in header or entry_type(header) == "csv":
        return False
    t = text.lstrip()
    if re.match(r"^[^\n]+\.(png|jpg)\n\s*size\s*:", t, re.I):
        return True  # atlas ของ Spine
    if t[:1] in "{[<":
        return True
    lines = [ln for ln in text.split("\n") if ln.strip()]
    if len(lines) >= 3 and sum(1 for ln in lines if ln.count(",") >= 2 or "\t" in ln) > len(lines) * 0.6:
        return True
    return False
# โค้ดควบคุมของ RPG Maker / YEP / printf ที่ห้ามแปล
CODE_RE = re.compile(
    r"\\+[A-Za-z]+\[[^\]\n]*\]"      # \C[2] \N[1] \V[10] \\C[18]
    r"|\\+[A-Za-z]+<[^>\n]*>"        # \n<ชื่อ> (YEP)
    r"|\\+[{}$.|!><^]"               # \{ \} \$ \. \| \! \> \< \^
    r"|\\+[A-Za-z]{1,2}(?![A-Za-z])"  # \G \FS ฯลฯ
    r"|%\d+|%[sd]"                   # %1 %s
    r"|\{\d+(?::[^{}]*)?\}|\{[A-Za-z_][A-Za-z0-9_.]*\}"  # {0} {name} (C#/Unity)
    r"|<[^<>\n]{1,40}>"              # <WordWrap> และแท็กอื่นๆ
    r"|[A-Za-z0-9_]+/"               # ป้ายภายใน เช่น Police/
    r"|[\u3000 \t]+$|^[\u3000 \t]+"  # ช่องว่างหัว/ท้าย
)
THAI_ZERO_WIDTH = set(chr(c) for c in [0x0E31, *range(0x0E34, 0x0E3B), *range(0x0E47, 0x0E4F)])


def log(msg=""):
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        print(msg.encode("ascii", "replace").decode(), flush=True)


# ------------------------------------------------------------ Google

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"


class RateLimited(Exception):
    pass


def _http(url: str, data: bytes | None = None) -> str:
    req = urllib.request.Request(url, data=data, headers={
        "User-Agent": UA,
        "Accept-Language": "th,en;q=0.8",
        "Content-Type": "application/x-www-form-urlencoded;charset=utf-8",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        if e.code in (429, 503, 403):
            raise RateLimited(e.code) from None
        raise


def _flatten(data, n):
    out = []
    for item in data if isinstance(data, list) else [data]:
        while isinstance(item, list):
            item = item[0] if item else ""
        out.append(item if isinstance(item, str) else "")
    if n == 1 and len(out) != 1:
        out = [out[0]] if out else [""]
    return out


def _single_json(host: str, text: str) -> str:
    url = f"https://{host}/translate_a/single?client=gtx&dt=t&sl={SRC_LANG}&tl={DST_LANG}"
    data = json.loads(_http(url, urllib.parse.urlencode({"q": text}).encode()))
    return "".join(seg[0] for seg in data[0] if seg and seg[0])


def ep_gtx_batch(texts):
    url = f"https://translate.googleapis.com/translate_a/t?client=gtx&sl={SRC_LANG}&tl={DST_LANG}&format=text"
    return _flatten(json.loads(_http(url, urllib.parse.urlencode([("q", t) for t in texts]).encode())), len(texts))


def ep_dict_batch(texts):
    url = f"https://clients5.google.com/translate_a/t?client=dict-chrome-ex&sl={SRC_LANG}&tl={DST_LANG}"
    return _flatten(json.loads(_http(url, urllib.parse.urlencode([("q", t) for t in texts]).encode())), len(texts))


def ep_gtx_single(texts):
    return [_single_json("translate.googleapis.com", t) for t in texts]


def ep_gcom_single(texts):
    return [_single_json("translate.google.com", t) for t in texts]


def ep_mobile(texts):
    out = []
    for t in texts:
        lines = []
        for line in t.split("\n"):
            if not line.strip():
                lines.append(line)
                continue
            url = ("https://translate.google.com/m?" +
                   urllib.parse.urlencode({"sl": SRC_LANG, "tl": DST_LANG, "q": line}))
            page = _http(url)
            m = re.search(r'class="result-container">(.*?)</div>', page, re.S)
            if not m:
                raise ValueError("อ่านผลจากหน้าเว็บไม่ได้")
            lines.append(html.unescape(m.group(1)))
        out.append("\n".join(lines))
    return out


# (ชื่อที่แสดง, ฟังก์ชัน) เรียงจากเร็วไปช้า ถ้าทางไหนโดน Google จำกัด จะสลับไปทางถัดไปเอง
ENDPOINTS = [
    ("Google API (ชุด)", ep_gtx_batch),
    ("Google Chrome-ext (ชุด)", ep_dict_batch),
    ("Google API (ทีละข้อความ)", ep_gtx_single),
    ("translate.google.com", ep_gcom_single),
    ("translate.google.com/m", ep_mobile),
]
COOLDOWN = 15 * 60          # ทางที่โดนจำกัด พักกี่วินาที
_state_lock = threading.Lock()
_blocked_until = [0.0] * len(ENDPOINTS)
_current = [0]
_slow = [False]


def translate_many(texts: list[str]) -> list[str]:
    """แปลหลายข้อความ: สลับเส้นทางเมื่อโดนจำกัด และรอเองจนกว่าจะแปลได้ (ไม่ยอมแพ้)"""
    net_fail = 0
    while True:
        with _state_lock:
            now = time.time()
            order = list(range(_current[0], len(ENDPOINTS))) + list(range(0, _current[0]))
            idx = next((i for i in order if _blocked_until[i] <= now), None)
        if idx is None:
            wait = max(5, min(_blocked_until) - time.time())
            log(f"    Google จำกัดการใช้งานทุกเส้นทาง รอ {int(wait // 60)} นาที {int(wait % 60)} วินาที แล้วจะลองเอง"
                " (ปิดหน้าต่างได้ งานที่แปลแล้วไม่หาย)")
            time.sleep(min(wait, 60))
            continue
        name, fn = ENDPOINTS[idx]
        try:
            if _slow[0]:
                time.sleep(1.0)
            out = fn(texts)
            if len(out) != len(texts) or any(t.strip() and not o for o, t in zip(out, texts)):
                raise ValueError("ได้ผลไม่ครบ")
            with _state_lock:
                if _current[0] != idx:
                    log(f"    ใช้เส้นทาง: {name}")
                _current[0] = idx
            return out
        except RateLimited as e:
            with _state_lock:
                if _blocked_until[idx] <= time.time():
                    log(f"    {name} ถูกจำกัด (HTTP {e}) สลับไปเส้นทางอื่น")
                _blocked_until[idx] = time.time() + COOLDOWN
                _current[0] = (idx + 1) % len(ENDPOINTS)
                _slow[0] = True
        except urllib.error.HTTPError:
            with _state_lock:
                _blocked_until[idx] = time.time() + 60
                _current[0] = (idx + 1) % len(ENDPOINTS)
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            net_fail += 1
            wait = min(10 * net_fail, 120)
            log(f"    เชื่อมต่อไม่ได้ ({e}) ลองใหม่ใน {wait} วินาที")
            time.sleep(wait)
        except Exception:  # noqa: BLE001  ผลแปลก -> ลองเส้นทางถัดไปสักพัก
            with _state_lock:
                _blocked_until[idx] = time.time() + 60
                _current[0] = (idx + 1) % len(ENDPOINTS)


def translate_one(text: str) -> str:
    return translate_many([text])[0]


def join_texts(texts: list[str]) -> str:
    """รวมหลายบรรทัดเป็นข้อความเดียว คั่นด้วย [[เลข]] ให้ Google แปลต่อเนื่องเห็นบริบท"""
    return "".join((JOIN_SEP.format(i) if i else "") + t for i, t in enumerate(texts))


def split_joined(res: str, n: int) -> list[str] | None:
    """แยกผลแปลกลับตามตัวคั่น [[เลข]] ถ้าตัวคั่นหาย/สลับ คืน None"""
    marks = list(JOIN_RE.finditer(res))
    if [int(m.group(1)) for m in marks] != list(range(1, n)):
        return None
    out, pos = [], 0
    for m in marks:
        out.append(res[pos:m.start()].strip())
        pos = m.end()
    out.append(res[pos:].strip())
    return out


def chunk_texts(texts: list[str], limit: int = BATCH_CHARS) -> list[list[str]]:
    chunks, cur, size = [], [], 0
    for t in texts:
        add = len(t) + len(JOIN_SEP) + 2
        if cur and size + add > limit:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(t)
        size += add
    if cur:
        chunks.append(cur)
    return chunks


def translate_context(texts: list[str], call=None) -> list[str]:
    """แปลหลายบรรทัดรวมเป็นข้อความเดียว (มีบริบท) ถ้าแยกกลับไม่ได้ แบ่งครึ่งแล้วลองใหม่ จนเหลือทีละบรรทัด
    call(list[str]) -> list[str] คือฟังก์ชันแปลจริง (ค่าเริ่มต้น translate_many)"""
    call = call or translate_many
    if not texts:
        return []
    if len(texts) == 1:
        return call(texts)
    res = call([join_texts(texts)])[0]
    parts = split_joined(res, len(texts))
    if parts is not None and all(p or not t.strip() for p, t in zip(parts, texts)):
        return parts
    mid = len(texts) // 2
    return translate_context(texts[:mid], call) + translate_context(texts[mid:], call)


# ------------------------------------------------------------ แยกส่วนที่ต้องแปล

def split_parts(text: str, glossary: list[tuple[str, str]]):
    """แยกข้อความเป็นชิ้น: ('t', ข้อความที่ต้องแปล) / ('k', ของที่คงไว้)"""
    parts: list[tuple[str, str]] = []
    # 1) แยกโค้ดควบคุม
    pos = 0
    for m in CODE_RE.finditer(text):
        if m.start() > pos:
            parts.append(("t", text[pos:m.start()]))
        if m.group(0):
            parts.append(("k", m.group(0)))
        pos = m.end()
    if pos < len(text):
        parts.append(("t", text[pos:]))
    # 2) แทนชื่อจากอภิธานศัพท์ (ยาวก่อน)
    if glossary:
        out = []
        for kind, s in parts:
            if kind != "t":
                out.append((kind, s))
                continue
            out.extend(_split_glossary(s, glossary))
        parts = out
    # 3) ชิ้นที่ไม่มีภาษาญี่ปุ่นไม่ต้องแปล
    return [("t", s) if k == "t" and needs_translation(s) else ("k" if k != "g" else "g", s) for k, s in parts]


def _gloss_pat(o: str) -> str:
    """อังกฤษ/ตัวเลข: ไม่สนตัวพิมพ์เล็กใหญ่ และต้องเป็นทั้งคำ (obama ไม่ไปโดน obamacare)"""
    p = re.escape(o)
    if not all(" " <= ch <= "~" for ch in o):
        return p
    if o[0].isalnum():
        p = r"(?<![A-Za-z0-9])" + p
    if o[-1].isalnum():
        p += r"(?![A-Za-z0-9])"
    return "(?i:" + p + ")"


def _split_glossary(s: str, glossary):
    for ja, th in glossary:
        if not ja or not th:
            continue
        m = re.search(_gloss_pat(ja), s)
        if m:
            return (_split_glossary(s[:m.start()], glossary) + [("g", th)]
                    + _split_glossary(s[m.end():], glossary))
    return [("t", s)] if s else []


def join_parts(parts, translated: dict[str, str]) -> str:
    out = []
    for i, (k, s) in enumerate(parts):
        if k == "t":
            # คงช่องว่าง/ขึ้นบรรทัดหัวท้ายของชิ้นเดิม
            lead = s[:len(s) - len(s.lstrip())]
            trail = s[len(s.rstrip()):]
            out.append(lead + translated.get(s.strip(), s.strip()).strip() + trail)
        else:
            out.append(s)
    return "".join(out)


def visual_len(s: str) -> int:
    return sum(1 for c in s if c not in THAI_ZERO_WIDTH)


def wrap_line(line: str, width: int) -> list[str]:
    if visual_len(line) <= width:
        return [line]
    try:  # ตัดคำไทยด้วยพจนานุกรม ไม่ตัดกลางคำ (fit.py + data/words_th.txt)
        import fit
        return fit.wrap(line, width, fit.CharMetrics())
    except Exception:  # noqa: BLE001
        pass
    out = []
    while visual_len(line) > width:
        # หาช่องว่างก่อนถึงความกว้าง
        cut = -1
        w = 0
        for i, c in enumerate(line):
            if c not in THAI_ZERO_WIDTH:
                w += 1
            if w > width:
                break
            if c == " " and i > 0:
                cut = i
        if cut <= 0:
            break  # ไม่มีที่เว้นวรรค ปล่อยไว้
        out.append(line[:cut].rstrip())
        line = line[cut:].lstrip()
    out.append(line)
    return out


# ------------------------------------------------------------ ไฟล์ txt

def read_blocks(fp: str):
    with open(fp, "r", encoding="utf-8-sig", newline="") as f:
        content = f.read().replace("\r\n", "\n")
    lines = content.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    pre, blocks = [], []
    cur = None
    for ln in lines:
        m = HEADER_RE.match(ln)
        if m:
            cur = [ln, []]
            blocks.append(cur)
        elif cur is None:
            pre.append(ln)
        else:
            cur[1].append(ln)
    return pre, [(h, "\n".join(b)) for h, b in blocks]


def write_blocks(fp: str, pre, blocks):
    out = "\n".join(pre) + "\n"
    for h, t in blocks:
        out += h + "\n" + t + "\n"
    tmp = fp + ".tmp"
    with open(tmp, "w", encoding="utf-8-sig", newline="\n") as f:
        f.write(out)
    os.replace(tmp, fp)


def entry_type(header: str) -> str:
    m = re.search(r"::\s*(\w+)", header)
    return m.group(1) if m else ""


# ------------------------------------------------------------ main

def load_glossary(d: str) -> list[tuple[str, str]]:
    fp = os.path.join(d, GLOSSARY)
    g = []
    if os.path.isfile(fp):
        with open(fp, "r", encoding="utf-8-sig") as f:
            for ln in f:
                ln = ln.rstrip("\r\n")
                if not ln or ln.startswith("#") or "=" not in ln:
                    continue
                ja, th = ln.split("=", 1)
                if ja.strip() and th.strip():
                    g.append((ja.strip(), th.strip()))
    g.sort(key=lambda x: -len(x[0]))
    return g


def build_glossary(d: str, files: list[str], cache: dict) -> None:
    """สร้าง _glossary.txt จากชื่อตัวละคร (Actors name/nickname และ SetName ในสคริปต์)"""
    fp = os.path.join(d, GLOSSARY)
    if os.path.isfile(fp):
        return
    names = []
    for f in files:
        _, blocks = read_blocks(os.path.join(d, f))
        for h, t in blocks:
            if re.search(r"Actors #\d+ (name|nickname)", h) or ("สคริปต์" in h and len(t) <= 12):
                for piece in re.split(r"[/／]", t):
                    piece = piece.strip()
                    if JP_RE.search(piece) and 2 <= len(piece) <= 12 and "\n" not in piece and piece not in names:
                        names.append(piece)
    if not names:
        return
    log(f"แปลชื่อตัวละคร {len(names)} ชื่อ เพื่อใช้ให้ตรงกันทุกที่...")
    todo = [n for n in names if n not in cache]
    for i in range(0, len(todo), BATCH_ITEMS):
        chunk = todo[i:i + BATCH_ITEMS]
        for s, tr in zip(chunk, translate_many(chunk)):
            cache[s] = tr
    with open(fp, "w", encoding="utf-8-sig", newline="\r\n") as f:
        f.write("# อภิธานศัพท์: ญี่ปุ่น=ไทย  (แก้ชื่อภาษาไทยได้ตามใจ บรรทัดละ 1 คำ)\n")
        f.write("# คำเหล่านี้จะถูกแทนด้วยคำไทยที่กำหนดเสมอ ไม่ส่งไปแปล\n")
        f.write("# ถ้าแก้ไฟล์นี้หลังแปลไปแล้ว ให้ลบไฟล์ .txt ที่แปลแล้ว คัดลอกจาก _original_ja กลับมา แล้วแปลใหม่\n")
        for n in names:
            f.write(f"{n}={cache.get(n, n)}\n")
    log(f"  บันทึกชื่อไว้ใน {GLOSSARY}")


SETTINGS_FILE = "translate_settings.json"
SETTINGS_TEMPLATE = {
    "engine": "google",
    "_engine_help": "google = Google ฟรี | llm = AI (ตั้งค่าใน llm ด้านล่าง)",
    "llm": {"provider": "ollama", "url": "", "model": "qwen2.5:7b", "key": ""},
    "_llm_help": ("provider: ollama (ในเครื่อง, model เช่น qwen2.5:7b ต้อง ollama pull ก่อน) | "
                  "lmstudio (ในเครื่อง, model = ชื่อโมเดลที่โหลดใน LM Studio) | "
                  "gemini (key จาก aistudio.google.com/apikey, model gemini-3.5-flash-lite) | "
                  "groq (key จาก console.groq.com/keys, model llama-3.3-70b-versatile) · url เว้นว่าง = ค่าเริ่มต้น"),
    "llm_fallback": [],
    "_llm_fallback_help": ("API สำรอง เรียงตามลำดับ สลับให้เองเมื่อตัวหลักโควตาหมด/key ใช้ไม่ได้ เช่น "
                           '[{"provider": "groq", "key": "gsk_..."}, {"provider": "ollama", "model": "qwen2.5:7b"}]'),
    "fallback_google": False,
    "_fallback_google_help": "true = ถ้า AI ทุกตัวใช้ไม่ได้ ให้ใช้ Google แปลส่วนที่เหลือต่อ",
    "note": "",
    "_note_help": "คำสั่งเพิ่มเติมถึง AI เช่น ให้นางเอกพูดลงท้ายค่ะ",
}


def settings_path() -> str:
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), SETTINGS_FILE)


def load_settings() -> dict:
    fp = settings_path()
    if not os.path.isfile(fp):
        try:
            with open(fp, "w", encoding="utf-8") as f:
                json.dump(SETTINGS_TEMPLATE, f, ensure_ascii=False, indent=2)
        except OSError:
            pass
        return dict(SETTINGS_TEMPLATE)
    try:
        with open(fp, encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception as e:  # noqa: BLE001
        log(f"อ่าน {SETTINGS_FILE} ไม่ได้ ({e}) ใช้ Google แทน")
        return dict(SETTINGS_TEMPLATE)


def translate_folder(d: str, src_lang: str = "ja") -> None:
    global SRC_LANG
    SRC_LANG = src_lang
    if not os.path.isfile(os.path.join(d, MANIFEST)):
        raise SystemExit("ลากโฟลเดอร์ texts_... (ที่มีไฟล์ _manifest.json) มาวางครับ")
    files = sorted(f for f in os.listdir(d) if f.endswith(".txt") and not f.startswith("_"))
    # สำรองต้นฉบับ
    od = os.path.join(d, ORIG_DIR)
    if not os.path.isdir(od):
        os.makedirs(od)
        for f in files:
            shutil.copy2(os.path.join(d, f), os.path.join(od, f))
        log(f"สำรองไฟล์ภาษาญี่ปุ่นไว้ใน {ORIG_DIR}\\")
    cache_fp = os.path.join(d, CACHE)
    cache: dict[str, str] = {}
    if os.path.isfile(cache_fp):
        with open(cache_fp, "r", encoding="utf-8") as f:
            cache = json.load(f)

    def save_cache():
        tmp = cache_fp + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False)
        os.replace(tmp, cache_fp)

    settings = load_settings()
    engine = settings.get("engine", "google")
    if engine == "llm":
        import llm
        llm_cfg = settings.get("llm") or {}
        fbs = [c for c in (settings.get("llm_fallback") or []) if isinstance(c, dict) and c.get("provider")]
        fo = llm.Failover([llm_cfg] + fbs, log=log)
        fb_google = bool(settings.get("fallback_google"))
        log(f"แปลด้วย {llm.label(fo.cfg)} (ตั้งค่าใน {SETTINGS_FILE})")
        if len(fo.cfgs) > 1 or fb_google:
            log("ลำดับ API (สลับเองเมื่อโควตาหมด): " + " → ".join(llm.label(c) for c in fo.cfgs)
                + (" → Google" if fb_google else ""))
    else:
        log("แปลด้วย Google (เปลี่ยนเป็น AI ในเครื่อง / Gemini / Groq ได้ที่ " + SETTINGS_FILE + ")")
    build_glossary(d, files, cache)
    save_cache()
    glossary = load_glossary(d)

    # เรียงไฟล์เล็กก่อน จะได้เห็นผลเร็ว
    files.sort(key=lambda f: os.path.getsize(os.path.join(d, f)))
    grand = 0
    t0 = time.time()
    for f in files:
        fp = os.path.join(d, f)
        pre, blocks = read_blocks(fp)
        todo_idx = [i for i, (h, t) in enumerate(blocks) if needs_translation(t) and not looks_structured(h, t)]
        skipped = sum(1 for h, t in blocks if needs_translation(t) and looks_structured(h, t))
        if skipped:
            log(f"{f}: ข้าม {skipped} รายการที่เป็นไฟล์ข้อมูล (JSON/CSV/XML) แก้เองได้ถ้าต้องการ")
        if not todo_idx:
            log(f"{f}: แปลครบแล้ว")
            continue
        log(f"{f}: ต้องแปล {len(todo_idx)} / {len(blocks)} รายการ")
        prepared = {}
        for i in todo_idx:
            h, t = blocks[i]
            typ = entry_type(h)
            src = t.replace("\\n", "\n") if typ in ("js", "script") else t
            prepared[i] = (typ, split_parts(src, glossary))
        pieces = []
        seen = set()
        for i in todo_idx:
            for k, s in prepared[i][1]:
                key = s.strip()
                if k == "t" and key and key not in cache and key not in seen:
                    seen.add(key)
                    pieces.append(key)
        # แบ่งเป็นชุด: แต่ละชุดรวมหลายบรรทัดต่อกันเป็นข้อความเดียว (~4500 ตัวอักษร) ให้ Google เห็นบริบท
        batches = chunk_texts(pieces)
        if engine == "llm":
            batches = []
            for p in pieces:
                if batches and len(batches[-1]) < fo.res["batch"] and sum(map(len, batches[-1])) + len(p) <= fo.res["chars"]:
                    batches[-1].append(p)
                else:
                    batches.append([p])

        def apply_and_save():
            for i in todo_idx:
                typ, parts = prepared[i]
                if any(k == "t" and s.strip() and s.strip() not in cache for k, s in parts):
                    continue  # ยังแปลไม่ครบ รอบหน้าทำต่อ
                res = join_parts(parts, cache)
                if typ == "msg":
                    res = "\n".join(w for ln in res.split("\n") for w in wrap_line(ln, WRAP_WIDTH))
                blocks[i] = (blocks[i][0], res)
            write_blocks(fp, pre, blocks)
            save_cache()

        done = 0
        if engine == "llm":
            ctx: list[tuple[str, str]] = []
            to_google = False
            for bi, batch in enumerate(batches, 1):
                try:
                    result = fo.translate([{"text": p} for p in batch], glossary, ctx,
                                          settings.get("note", ""), SRC_LANG)
                except llm.Fatal as e:
                    apply_and_save()
                    if fb_google:
                        log(f"  🔁 {e}\n  🔁 สลับไปใช้ Google แปลส่วนที่เหลือต่อ")
                        engine = "google"
                        to_google = True
                        break
                    log(f"\n[หยุด] {e}\nงานที่แปลแล้วบันทึกไว้ แก้ปัญหาแล้วรันใหม่จะทำต่อจากเดิม")
                    return
                for p_, tr in zip(batch, result):
                    if tr:
                        cache[p_] = tr
                ctx = (ctx + [(p_, cache[p_]) for p_ in batch if p_ in cache])[-6:]
                done += len(batch)
                if bi % 5 == 0 or bi == len(batches):
                    apply_and_save()
                    log(f"  {done}/{len(pieces)} ชิ้น  ({(time.time() - t0) / 60:.1f} นาที)")
            if not to_google:
                apply_and_save()
                grand += len(todo_idx)
                continue
            # Google แปลชิ้นที่เหลือของไฟล์นี้ต่อ (ไฟล์ถัดไปใช้ Google ทั้งหมด)
            pieces = [p for p in pieces if p not in cache]
            batches = chunk_texts(pieces)
            done = 0
        with ThreadPoolExecutor(WORKERS) as ex:
            for bi, (batch, result) in enumerate(zip(batches, ex.map(translate_context, batches)), 1):
                for s, tr in zip(batch, result):
                    if tr:
                        cache[s] = tr
                done += len(batch)
                if bi % 10 == 0 or bi == len(batches):
                    apply_and_save()
                    el = time.time() - t0
                    log(f"  {done}/{len(pieces)} ชิ้น  ({el / 60:.1f} นาที)")
        apply_and_save()
        grand += len(todo_idx)
    log(f"\nแปลเสร็จแล้ว {grand} รายการ ใช้เวลา {(time.time() - t0) / 60:.1f} นาที")
    log("ลองเปิดไฟล์ .txt ตรวจดู แล้วลากโฟลเดอร์นี้ไปวางบน DROP_HERE.bat เพื่อใส่กลับเข้าเกม")


def main() -> int:
    log("=== แปลอัตโนมัติด้วย Google Translate (ญี่ปุ่น -> ไทย) ===")
    args = [a for a in sys.argv[1:] if a.strip()]
    if not args:
        log("ลากโฟลเดอร์ texts_... มาวางในหน้าต่างนี้ แล้วกด Enter:")
        try:
            args = [input("> ").strip().strip('"')]
        except EOFError:
            return 1
    p = os.path.abspath(args[0].strip('"'))
    if os.path.isfile(p):
        p = os.path.dirname(p)
    try:
        translate_folder(p)
        return 0
    except SystemExit as e:
        log(f"\n[ผิดพลาด] {e}")
    except KeyboardInterrupt:
        log("\nหยุดแล้ว งานที่แปลไปแล้วถูกบันทึกไว้ ลากโฟลเดอร์มาวางใหม่เพื่อทำต่อ")
    except Exception as e:  # noqa: BLE001
        import traceback
        log(f"\n[ผิดพลาด] {e}\n{traceback.format_exc()}")
        log("งานที่แปลไปแล้วถูกบันทึกไว้ ลากโฟลเดอร์มาวางใหม่เพื่อทำต่อ")
    return 1


if __name__ == "__main__":
    sys.exit(main())
