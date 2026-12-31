"""แปลด้วย AI ผ่าน API แบบ OpenAI-compatible
- ในเครื่อง: Ollama, LM Studio (ไม่ต้องใช้เน็ต ไม่ต้องมี key)
- ฟรีผ่านเน็ต: Gemini (Google AI Studio), Groq (ต้องใส่ key ของตัวเอง มีโควตาฟรี)
ใช้ร่วมกันทั้ง RPGM Translator และ UnityTextTool (translate.py)
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request

import translate

PROVIDERS = {
    "ollama": {"name": "Ollama (AI ในเครื่อง)", "url": "http://localhost:11434/v1", "key": False,
               "model": "qwen2.5:7b", "batch": 25, "chars": 2000},
    "lmstudio": {"name": "LM Studio (AI ในเครื่อง)", "url": "http://localhost:1234/v1", "key": False,
                 "model": "", "batch": 25, "chars": 2000},
    "gemini": {"name": "Gemini (ฟรีรายวัน ต้องมี key)", "url": "https://generativelanguage.googleapis.com/v1beta/openai",
               "key": True, "model": "gemini-3.5-flash-lite", "batch": 60, "chars": 5000},
    "groq": {"name": "Groq (ฟรี ต้องมี key)", "url": "https://api.groq.com/openai/v1", "key": True,
             "model": "llama-3.3-70b-versatile", "batch": 40, "chars": 3500},
    "custom": {"name": "อื่นๆ (OpenAI-compatible)", "url": "", "key": True, "model": "", "batch": 30, "chars": 3000},
}

PH_RE = re.compile(r"⟦\s*(\d+)\s*⟧")


class Fatal(Exception):
    """ทำต่อไม่ได้ทั้งงาน (ต่อเซิร์ฟเวอร์ไม่ได้, key ผิด, ไม่มีโมเดล, โควตารายวันหมด)"""


class BatchError(Exception):
    """ชุดนี้แปลไม่ได้ ชุดอื่นยังลองได้"""


class RateLimited(Exception):
    def __init__(self, msg, wait=30.0):
        super().__init__(msg)
        self.wait = wait


def resolve(cfg: dict) -> dict:
    """cfg = {"provider", "url", "model", "key"} -> เติมค่าเริ่มต้นของผู้ให้บริการ"""
    prov = cfg.get("provider") or "ollama"
    d = PROVIDERS.get(prov, PROVIDERS["custom"])
    return {"provider": prov, "name": d["name"], "url": (cfg.get("url") or d["url"]).rstrip("/"),
            "model": cfg.get("model") or d["model"], "key": (cfg.get("key") or "").strip(),
            "need_key": d["key"], "batch": d["batch"], "chars": d["chars"]}


def is_local(c: dict) -> bool:
    return any(h in c["url"] for h in ("localhost", "127.0.0.1", "0.0.0.0"))


# ------------------------------------------------------------ HTTP
def _req(c: dict, path: str, body: dict | None = None, timeout: float = 300):
    url = c["url"] + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json", "User-Agent": "RPGM-Translator-TH"}
    if c["key"]:
        headers["Authorization"] = "Bearer " + c["key"]
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", "replace")[:600]
        low = text.lower()
        if e.code == 429:
            if "per day" in low or "perday" in low or "daily" in low or "requests per day" in low:
                raise Fatal(f"โควตาฟรีของ {c['name']} วันนี้หมดแล้ว ลองใหม่พรุ่งนี้ หรือเปลี่ยนโมเดล/ผู้ให้บริการ") from None
            wait = 30.0
            ra = e.headers.get("Retry-After") if e.headers else None
            m = re.search(r"retry(?:\s*in|Delay\"?\s*:\s*\"?)\s*([\d.]+)\s*s", text, re.I)
            try:
                wait = float(ra) if ra else float(m.group(1)) if m else 30.0
            except ValueError:
                pass
            raise RateLimited(f"{c['name']} จำกัดความถี่ (HTTP 429)", min(max(wait, 3), 600)) from None
        if e.code in (401, 403):
            raise Fatal(f"key ของ {c['name']} ใช้ไม่ได้ (HTTP {e.code}) ตรวจ key อีกครั้ง | {text[:200]}") from None
        if e.code == 404:
            m = re.search(r"use (?:models/)?([\w.\-]+) ", text)
            if m and "no longer available" in low:
                raise Fatal(f"Google เลิกให้ใช้โมเดล '{c['model']}' แล้ว เปลี่ยนช่องโมเดลเป็น {m.group(1)} "
                            "(หรือกด 📋 ดึงรายชื่อโมเดล เพื่อเลือกตัวที่ใช้ได้)") from None
            raise Fatal(f"ไม่พบโมเดล '{c['model']}' หรือที่อยู่ {c['url']} ผิด (HTTP 404) | {text[:200]}") from None
        if e.code == 400 and "interactions api" in low:
            raise Fatal(f"'{c['model']}' ไม่ใช่โมเดลสำหรับแปลข้อความ แต่เป็น agent (AI ผู้ช่วยเขียนโปรแกรม/ค้นคว้า) "
                        "ที่ใช้ได้เฉพาะ Interactions API ทำงานช้าและไม่เหมาะกับการแปล "
                        "เลือกโมเดลอื่นแทน เช่น gemini-3.5-flash-lite") from None
        if e.code == 400:
            raise BatchError(f"HTTP 400: {text[:300]}") from None
        raise BatchError(f"เซิร์ฟเวอร์ {c['name']} ขัดข้อง (HTTP {e.code}) | {text[:200]}") from None
    except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
        reason = getattr(e, "reason", e)
        if is_local(c):
            raise Fatal(f"ต่อ {c['name']} ที่ {c['url']} ไม่ได้ ({reason}) เปิดโปรแกรม Ollama / LM Studio "
                        "และโหลดโมเดลไว้หรือยัง") from None
        raise BatchError(f"เชื่อมต่อ {c['name']} ไม่ได้ (เน็ตหลุด?): {reason}") from None


def list_models(cfg: dict) -> list[str]:
    c = resolve(cfg)
    r = _req(c, "/models", None, timeout=20)
    ids = [m.get("id", "") for m in r.get("data", []) if isinstance(m, dict)]
    ids = [i.split("/", 1)[1] if i.startswith("models/") else i for i in ids if i]
    # ตัดตัวที่ไม่ใช่โมเดลแชต/แปล (agent, ภาพ, เสียง, embedding)
    skip = re.compile(r"antigravity|deep-research|embedding|imagen|veo|tts|native-audio|-image|aqa|learnlm", re.I)
    return sorted(i for i in ids if not skip.search(i)) or sorted(ids)


# ------------------------------------------------------------ ป้องกันโค้ดควบคุม
def protect(text: str, codes: list[str]) -> str:
    def rep(m):
        s = m.group(0)
        if not s.strip():
            return s
        codes.append(s)
        return f"⟦{len(codes) - 1}⟧"
    return translate.CODE_RE.sub(rep, text)


def restore(text: str, codes: list[str]) -> tuple[str, list[str]]:
    used = set()

    def rep(m):
        i = int(m.group(1))
        if i < len(codes):
            used.add(i)
            return codes[i]
        return ""
    out = PH_RE.sub(rep, text)
    lost = [codes[i] for i in range(len(codes)) if i not in used]
    return out, lost


SYSTEM = """คุณคือนักแปลเกมมืออาชีพ แปลข้อความจากเกม (RPG Maker / Unity) เป็นภาษาไทยที่เป็นธรรมชาติ อ่านลื่นเหมือนคนไทยเขียน
กฎ:
- แปลทุกบรรทัดใน "lines" ตอบกลับเป็น JSON {"t": [{"i": เลข i ของบรรทัดนั้น, "t": "คำแปล"}, ...]} ครบทุก i ห้ามรวม ห้ามแยก ห้ามข้าม
- คำแปลของแต่ละ i ต้องมาจากข้อความของ i นั้นเท่านั้น ถ้าประโยคยาวต่อกันหลายบรรทัด ห้ามย้ายเนื้อหาไปไว้ที่ i อื่น
- เครื่องหมาย ⟦0⟧ ⟦1⟧ ... คือโค้ดของเกม ต้องคงไว้ทุกตัว ในตำแหน่งที่เหมาะสม ห้ามแปลหรือลบ
- เครื่องหมาย ⟦W1⟧ ⟦W2⟧ ... คือคำนาม (ชื่อคน ชื่อสิ่งของ สถานที่ ฯลฯ) ที่ผู้ใช้แปลเอง ให้ใส่ไว้ในประโยคทั้งก้อน ห้ามแปล ห้ามแก้ ห้ามลบ
  ใช้มันเป็นคำนามในประโยค และวางคำขยายตามไวยากรณ์ไทย เช่น "big ⟦W1⟧" -> "⟦W1⟧ตัวใหญ่"
- คงการขึ้นบรรทัด (\\n) ไว้ใกล้เคียงต้นฉบับ
- ใช้ผู้พูด (who) และบรรทัดก่อนหน้า (context) เพื่อเลือกสรรพนาม/คำลงท้าย (ผม/ฉัน/ข้า, ครับ/ค่ะ) ให้ตรงกับตัวละครอย่างสม่ำเสมอ
- ข้อความเมนู ไอเท็ม สกิล ให้สั้นกระชับแบบเกม
- ถ้าบรรทัดเป็นแค่สัญลักษณ์/ตัวเลข ให้ตอบเหมือนเดิม
- ตอบเฉพาะ JSON ไม่ต้องอธิบาย{extra}{hints}"""


def _parse(content: str, n: int) -> list[str]:
    s = (content or "").strip()
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s)
    s = re.sub(r"<think>.*?</think>", "", s, flags=re.S).strip()   # โมเดลที่คิดก่อนตอบ (qwen3 ฯลฯ)
    try:
        data = json.loads(s)
    except json.JSONDecodeError:
        a, b = s.find("{"), s.rfind("}")
        if a < 0 or b < a:
            a, b = s.find("["), s.rfind("]")
        try:
            data = json.loads(s[a:b + 1])
        except Exception:  # noqa: BLE001
            raise BatchError("AI ตอบกลับไม่ใช่ JSON") from None
    if isinstance(data, dict):
        data = data.get("t") or data.get("translations") or next((v for v in data.values() if isinstance(v, list)), None)
    if not isinstance(data, list):
        raise BatchError("AI ตอบกลับรูปแบบไม่ถูกต้อง")
    if data and all(isinstance(x, dict) and "i" in x for x in data):
        # จับคู่ด้วยเลข i ไม่ใช่ลำดับ: ถ้า AI รวม/แยก/ข้ามบรรทัด คำแปลข้ออื่นต้องไม่เลื่อนตาม
        got: dict[int, str] = {}
        for x in data:
            try:
                i = int(x["i"])
            except (TypeError, ValueError):
                raise BatchError("AI ตอบกลับรูปแบบไม่ถูกต้อง") from None
            if i in got:
                raise BatchError(f"AI ตอบกลับบรรทัด {i} ซ้ำ")
            got[i] = str(x.get("t") or x.get("text") or "")
        if set(got) != set(range(n)):
            raise BatchError(f"AI ตอบกลับไม่ครบบรรทัด ({len(set(got) & set(range(n)))}/{n})")
        return [got[i] for i in range(n)]
    out = [x if isinstance(x, str) else (x.get("t") or x.get("text") or "") if isinstance(x, dict) else str(x)
           for x in data]
    if len(out) != n:
        raise BatchError(f"AI ตอบกลับ {len(out)} บรรทัด แต่ส่งไป {n} บรรทัด")
    return out


# โมเดลที่ไม่รับคำสั่งแบบ system / json mode (จำไว้ต่อโมเดล ไม่ต้องลองผิดซ้ำทุกชุด)
_NO_SYSTEM: set = set()
_NO_JSON: set = set()
SYSTEM_REJECT = ("developer instruction", "system instruction", "system message", "system role",
                 "role 'system'", "role \"system\"", "systeminstruction")


def _chat(c: dict, system: str, user: str) -> dict:
    """เรียก /chat/completions ถ้าโมเดลไม่รับ system prompt ให้รวมเข้าไปในข้อความผู้ใช้แทน
    ถ้าไม่รับ json mode ให้ตัดออก แล้วลองใหม่"""
    key = (c["url"], c["model"])
    for _ in range(3):
        if key in _NO_SYSTEM:
            msgs = [{"role": "user", "content": system + "\n\n---\n\n" + user}]
        else:
            msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        body = {"model": c["model"], "temperature": 0.3, "messages": msgs}
        if key not in _NO_JSON:
            body["response_format"] = {"type": "json_object"}
        try:
            return _req(c, "/chat/completions", body)
        except BatchError as e:
            msg = str(e)
            if "400" not in msg:
                raise
            low = msg.lower()
            if key not in _NO_SYSTEM and any(h in low for h in SYSTEM_REJECT):
                _NO_SYSTEM.add(key)
            elif key not in _NO_JSON:
                _NO_JSON.add(key)  # บางเซิร์ฟเวอร์ไม่รองรับ json mode
            elif key not in _NO_SYSTEM:
                _NO_SYSTEM.add(key)  # 400 อื่นๆ ที่ไม่บอกสาเหตุ ลองแบบไม่มี system อีกครั้ง
            else:
                raise
    raise BatchError(f"{c['name']} ไม่รับคำขอ (HTTP 400)")


def translate_lines(cfg: dict, items: list[dict], glossary=None, context=None, note: str = "",
                    src_lang: str = "auto") -> tuple[list[str], list[list[str]]]:
    """items = [{"text", "who"?}] -> (คำแปล, โค้ดที่หายต่อบรรทัด) ยกเว้น BatchError/RateLimited/Fatal"""
    c = resolve(cfg)
    if c["need_key"] and not c["key"]:
        raise Fatal(f"ยังไม่ได้ใส่ API key ของ {c['name']}")
    if not c["model"]:
        raise Fatal(f"ยังไม่ได้เลือกโมเดลของ {c['name']}")
    # เลข ⟦n⟧ ไม่ซ้ำกันทั้งชุด: ถ้าโค้ดของบรรทัดหนึ่งไปโผล่อีกบรรทัด = AI ตอบเคลื่อน
    codes: list[str] = []
    codes_per, lines = [], []
    for i, it in enumerate(items):
        start = len(codes)
        d = {"i": i, "text": protect(it["text"], codes)}
        if it.get("who"):
            d["who"] = it["who"]
        lines.append(d)
        codes_per.append((start, len(codes)))
    # คำในสมุดคำถูกล็อกเป็น ⟦คำไทย⟧ / แยกออกก่อนส่งแล้ว ไม่ต้องบอกรายการคำให้ AI
    alltext = "\n".join(it["text"] for it in items)
    # glossary = [(คำในวงเล็บ, ชนิดของคำ)] เช่น ("⟦W1⟧", "ชื่อคน ผู้ชาย") บอกเฉพาะชนิด ไม่บอกคำแปล
    hl = [(o, t) for o, t in (glossary or []) if o and t and o in alltext]
    system = SYSTEM.replace("{extra}", ("\n- " + note.strip()) if note.strip() else "").replace(
        "{hints}", ("\nชนิดของคำในวงเล็บ:\n" + "\n".join(f"{o}: {t}" for o, t in hl)) if hl else "")
    payload = {"lines": lines}
    if src_lang and src_lang != "auto":
        payload["source_language"] = src_lang
    if context:
        payload["context"] = [{"src": s, "th": t} for s, t in context[-6:]]
    r = _chat(c, system, json.dumps(payload, ensure_ascii=False))
    try:
        choice = r["choices"][0]
        content = choice["message"].get("content") or ""
    except (KeyError, IndexError, TypeError):
        raise BatchError(f"คำตอบจาก {c['name']} ผิดรูปแบบ: {str(r)[:200]}") from None
    if not content.strip() and choice.get("finish_reason") in ("content_filter", "safety"):
        raise BatchError(f"{c['name']} ปฏิเสธการแปลข้อความชุดนี้ (ตัวกรองเนื้อหา)")
    raw = _parse(content, len(items))
    out, lost = [], []
    for i, (s, (a, b)) in enumerate(zip(raw, codes_per)):
        ids = {int(x) for x in PH_RE.findall(s)}
        if any(x < len(codes) and not a <= x < b for x in ids):
            raise BatchError(f"AI ตอบบรรทัดเคลื่อน (โค้ดของบรรทัดอื่นมาอยู่ที่บรรทัด {i})")
        t, _ = restore(s.replace("\\n", "\n") if "\\n" in s and "\n" not in s else s, codes)
        out.append(t)
        lost.append([codes[x] for x in range(a, b) if x not in ids])
    return out, lost


def translate_robust(cfg: dict, items: list[dict], glossary=None, context=None, note="", src_lang="auto",
                     log=print, cancelled=lambda: False, max_wait_total=3600) -> list[str | None]:
    """แปลแบบไม่ยอมแพ้ง่ายๆ: โดนจำกัดความถี่ = รอแล้วลองใหม่, จำนวนบรรทัดไม่ตรง = แบ่งครึ่ง
    คืนรายการคำแปล (None = แปลไม่ได้) ยกเว้น Fatal"""
    waited = 0.0
    tries = 0
    while True:
        if cancelled():
            return [None] * len(items)
        try:
            out, _lost = translate_lines(cfg, items, glossary, context, note, src_lang)
            return out
        except RateLimited as e:
            if waited + e.wait > max_wait_total:
                raise Fatal(f"{e} ต้องรอนานเกิน {max(1, int(max_wait_total / 60))} นาที") from None
            log(f"    {e} รอ {int(e.wait)} วินาทีแล้วลองใหม่")
            end = time.time() + e.wait
            while time.time() < end and not cancelled():
                time.sleep(1)
            waited += e.wait
        except BatchError as e:
            tries += 1
            if len(items) > 1 and ("บรรทัด" in str(e) or "JSON" in str(e) or "รูปแบบ" in str(e) or tries >= 2):
                h = len(items) // 2
                left = translate_robust(cfg, items[:h], glossary, context, note, src_lang, log, cancelled, max_wait_total)
                ctx2 = list(context or []) + [(it["text"], t) for it, t in zip(items[:h], left) if t]
                right = translate_robust(cfg, items[h:], glossary, ctx2, note, src_lang, log, cancelled, max_wait_total)
                return left + right
            if tries >= 3:
                log(f"    แปลไม่ได้: {e}")
                return [None] * len(items)
            log(f"    {e} ลองใหม่")
            time.sleep(3)


# ------------------------------------------------------------ สลับ API อัตโนมัติ
def usable(cfg: dict) -> str:
    """คืน "" ถ้าใช้ได้ ไม่งั้นคืนเหตุผล"""
    c = resolve(cfg)
    if c["need_key"] and not c["key"]:
        return "ยังไม่ได้ใส่ API key"
    if not c["model"]:
        return "ยังไม่ได้เลือกโมเดล"
    if not c["url"]:
        return "ยังไม่ได้ใส่ที่อยู่ API"
    return ""


def label(cfg: dict) -> str:
    c = resolve(cfg)
    return f"{c['name']} · {c['model'] or '?'}"


class Exhausted(Fatal):
    """API ทุกตัวในลำดับใช้ไม่ได้แล้ว"""


class Failover:
    """แปลด้วย API ตัวแรกในลำดับ ถ้าโควตาหมด / key ใช้ไม่ได้ / ต้องรอนาน / ล้มเหลวติดกัน
    ให้สลับไปตัวถัดไปเอง แล้วแปลชุดเดิมซ้ำ (งานที่แปลแล้วไม่หาย)"""

    def __init__(self, cfgs: list[dict], log=print, on_switch=None, switch_wait: float = 120, max_fail: int = 2):
        self.log = log
        self.on_switch = on_switch or (lambda cfg: None)
        self.cfgs = []
        seen = set()
        for i, cfg in enumerate(cfgs):
            c = resolve(cfg)
            k = (c["url"], c["model"], c["key"])
            if k in seen:
                continue
            why = usable(cfg)
            if why:
                if i:
                    log(f"  (ข้าม API สำรอง {c['name']}: {why})")
                else:
                    self.cfgs.append(cfg)   # ตัวหลักใช้ไม่ได้ ให้ translate_lines บอกเหตุผล แล้วสลับต่อ
                continue
            seen.add(k)
            self.cfgs.append(cfg)
        self.i = 0
        self.fails = 0
        self.switch_wait = switch_wait
        self.max_fail = max_fail
        self.dead: list[tuple[str, str]] = []

    @property
    def cfg(self) -> dict | None:
        return self.cfgs[self.i] if self.i < len(self.cfgs) else None

    @property
    def res(self) -> dict:
        return resolve(self.cfg or {})

    def has_next(self) -> bool:
        return self.i + 1 < len(self.cfgs)

    def switch(self, reason: str) -> None:
        cur = self.cfg
        self.dead.append((label(cur) if cur else "?", reason))
        self.i += 1
        self.fails = 0
        if self.cfg is None:
            raise Exhausted(reason if len(self.dead) < 2 else
                            "API ทุกตัวในลำดับใช้ไม่ได้แล้ว: " + " | ".join(f"{n}: {r}" for n, r in self.dead))
        self.log(f"  🔁 {label(cur)} ใช้ต่อไม่ได้ ({reason})\n  🔁 สลับไปใช้ {label(self.cfg)} แปลต่อ")
        self.on_switch(self.cfg)

    def translate(self, items, glossary=None, context=None, note="", src_lang="auto",
                  cancelled=lambda: False) -> list[str | None]:
        while True:
            if self.cfg is None:
                raise Exhausted("ไม่มี API ที่ใช้ได้")
            wait = self.switch_wait if self.has_next() else 3600
            try:
                out = translate_robust(self.cfg, items, glossary, context, note, src_lang,
                                       log=self.log, cancelled=cancelled, max_wait_total=wait)
            except Fatal as e:
                self.switch(str(e))
                continue
            if cancelled():
                return out
            if items and all(t is None for t in out) and self.has_next():
                self.fails += 1
                if self.fails >= self.max_fail:
                    self.switch(f"แปลไม่ได้ติดกัน {self.fails} ชุด")
                    continue
                # ชุดเดียวพัง (เซิร์ฟเวอร์ล่มชั่วคราว / ตัวกรองเนื้อหา) ลองชุดนี้กับตัวถัดไปครั้งเดียว
                alt = self.cfgs[self.i + 1]
                try:
                    out2 = translate_robust(alt, items, glossary, context, note, src_lang, log=self.log,
                                            cancelled=cancelled, max_wait_total=self.switch_wait)
                except Fatal:
                    return out
                if any(t is not None for t in out2):
                    self.log(f"  ↪ ชุดนี้ใช้ {label(alt)} แปลแทน")
                return [a if a is not None else b for a, b in zip(out2, out)]
            if any(t is not None for t in out):
                self.fails = 0
            return out


def test(cfg: dict) -> str:
    c = resolve(cfg)
    out, _ = translate_lines(cfg, [{"text": "こんにちは、\\C[2]勇者\\C[0]さん！", "who": "村人"}])
    return f"✅ ใช้ได้ · {c['model']}: {out[0]}"
