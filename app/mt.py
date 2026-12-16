# -*- coding: utf-8 -*-
"""แปลอัตโนมัติด้วย Google หรือ Claude ทีละฉาก พร้อมรายงานปัญหา (ฉากไหน ข้อความไหน เพราะอะไร)"""
from __future__ import annotations

import json
import re
import time
import urllib.error

import translate

CLAUDE_MODELS = [
    ("claude-opus-5-5", "Claude Opus 5.5 (แปลดีที่สุด)", 4.0, 20.0),
    ("claude-sonnet-5-5", "Claude Sonnet 5.5 (เร็ว ราคากลาง)", 2.0, 10.0),
    ("claude-haiku-5-5", "Claude Haiku 5.5 (ถูกที่สุด)", 0.10, 0.50),
]
FALLBACK_OK = {"claude-opus-5-5", "claude-sonnet-5-5"}
CODE_RE = re.compile(r"\\+[A-Za-z]+\[[^\]\n]*\]|\\+[A-Za-z]+<[^>\n]*>|\\+[{}$.|!><^]|%\d+")
BATCH_ITEMS = 60
BATCH_CHARS = 5000


class Fatal(Exception):
    """ปัญหาที่ทำต่อไม่ได้ทั้งงาน (key ผิด เครดิตหมด ฯลฯ)"""


class BatchError(Exception):
    """ชุดนี้แปลไม่ได้ แต่ชุดอื่นยังลองต่อได้"""


def missing_codes(orig: str, tr: str) -> list[str]:
    have = CODE_RE.findall(tr)
    miss = []
    for c in CODE_RE.findall(orig):
        if c in have:
            have.remove(c)
        else:
            miss.append(c)
    return miss


def batches(ents, items=BATCH_ITEMS, max_chars=BATCH_CHARS):
    cur, chars = [], 0
    for e in ents:
        if cur and (len(cur) >= items or chars + len(e["text"]) > max_chars):
            yield cur
            cur, chars = [], 0
        cur.append(e)
        chars += len(e["text"])
    if cur:
        yield cur


# ------------------------------------------------------------ Google

def google_batch(batch, glossary) -> dict[int, str]:
    """ลองทุกเส้นทางของ Google คนละครั้ง ถ้าไม่ได้สักทางให้บอกเหตุผล (ไม่รอไม่จบเหมือนแบบ .bat)"""
    translate.SRC_LANG = "auto"
    parts_of = {e["id"]: translate.split_parts(e["text"], glossary) for e in batch}
    pieces = []
    for parts in parts_of.values():
        for k, s in parts:
            if k == "t" and s.strip() and s.strip() not in pieces:
                pieces.append(s.strip())
    out = []
    if pieces:
        reasons = []
        for name, fn in translate.ENDPOINTS:
            try:
                def call(ts, fn=fn):
                    r = fn(ts)
                    if len(r) != len(ts) or any(t.strip() and not o for o, t in zip(r, ts)):
                        raise ValueError("ได้คำแปลกลับมาไม่ครบ")
                    return r
                # รวมหลายบรรทัดเป็นข้อความเดียวต่อการส่ง ให้ Google เห็นบริบทของบทสนทนา
                out = []
                for ch in translate.chunk_texts(pieces):
                    out.extend(translate.translate_context(ch, call))
                break
            except translate.RateLimited as e:
                reasons.append(f"{name}: ถูก Google จำกัดการใช้งาน (HTTP {e})")
            except urllib.error.HTTPError as e:
                reasons.append(f"{name}: HTTP {e.code}")
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
                raise BatchError(f"เชื่อมต่อ Google ไม่ได้ (เน็ตหลุด/ถูกบล็อก): {getattr(e, 'reason', e)}") from None
            except Exception as e:  # noqa: BLE001
                reasons.append(f"{name}: {e}")
        else:
            limited = all("จำกัด" in r for r in reasons)
            raise BatchError(("Google จำกัดการใช้งานทุกเส้นทาง (แปลเยอะเกินในช่วงนี้)" if limited
                              else "Google แปลไม่สำเร็จ") + " | " + "; ".join(reasons[:3]))
    mp = dict(zip(pieces, out))
    return {i: translate.join_parts(parts, mp) for i, parts in parts_of.items()}


# ------------------------------------------------------------ Claude

SYSTEM = """You translate dialogue and UI text from an RPG Maker game into natural, fluent Thai.

Rules:
- Translate every item. Return exactly one translation per input id, in the "translations" array.
- Keep RPG Maker control codes exactly as they are and in the same place, e.g. \\C[2] \\N[1] \\V[3] \\I[5] \\G \\{ \\} \\! \\. \\| \\> \\< %1 and <tags>. Do not translate or alter them.
- Keep line breaks: dialogue boxes show about {max_lines} lines of roughly {line_max} characters. Insert \\n line breaks so no line is much longer than that (Thai has no spaces, so break between words/phrases).
- Use the speaker and scene for tone and pronouns (ผม/ฉัน/ข้า, ครับ/ค่ะ, etc.) consistently per character.
- Text in ⟦...⟧ is a noun (a person's name, a thing, a place...) the translator already translated into Thai. Keep it exactly as is, brackets included, and never change, translate or drop it. Use it as a noun in the sentence and put modifiers in Thai word order, e.g. "big ⟦สมชาย⟧" -> "⟦สมชาย⟧ตัวใหญ่".
- Short UI terms (menus, items, skills, stats) should be short and game-like.
- If an item is only symbols/numbers/codes, return it unchanged.
{extra}{hints}"""


def claude_client(api_key: str):
    try:
        import anthropic
    except Exception as e:  # noqa: BLE001
        raise Fatal(f"โหลดไลบรารี Claude ไม่ได้: {e}") from None
    if not api_key:
        raise Fatal("ยังไม่ได้ใส่ API key ของ Claude (ขอได้ที่ console.anthropic.com > API Keys)")
    return anthropic.Anthropic(api_key=api_key, max_retries=3, timeout=600.0)


def claude_batch(client, model: str, batch, scene: str, glossary, cfg) -> tuple[dict[int, str], dict]:
    """glossary = [(คำในวงเล็บ, ชนิดของคำ)] เช่น ("⟦สมชาย⟧", "ชื่อคน ผู้ชาย") บอกเฉพาะชนิด ไม่บอกคำแปล"""
    import anthropic
    alltext = "\n".join(e["text"] for e in batch)
    hl = [(o, t) for o, t in (glossary or []) if o and t and o in alltext]
    hints = ("\nWhat the bracketed terms are:\n" + "\n".join(f"{o}: {t}" for o, t in hl)) if hl else ""
    items = [{"id": e["id"], "speaker": e.get("speaker_name") or "", "kind": e.get("kind") or "", "text": e["text"]}
             for e in batch]
    extra = ("Extra instructions from the translator:\n" + cfg["note"].strip() + "\n") if cfg.get("note", "").strip() else ""
    system = (SYSTEM.replace("{max_lines}", str(cfg.get("max_lines", 4))).replace("{line_max}", str(cfg.get("line_max", 40)))
              .replace("{extra}", extra).replace("{hints}", hints))
    user = f"Scene: {scene}\n\nItems (JSON):\n" + json.dumps(items, ensure_ascii=False, indent=0)
    kw = dict(
        model=model, max_tokens=32000,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user}],
        output_config={
            "effort": "medium",
            "format": {"type": "json_schema", "schema": {
                "type": "object",
                "properties": {"translations": {"type": "array", "items": {
                    "type": "object",
                    "properties": {"id": {"type": "integer"}, "text": {"type": "string"}},
                    "required": ["id", "text"], "additionalProperties": False}}},
                "required": ["translations"], "additionalProperties": False}},
        },
    )
    if model in FALLBACK_OK:
        kw["betas"] = ["server-side-fallback-2026-07-01"]
        kw["fallbacks"] = "default"
    try:
        try:
            with client.beta.messages.stream(**kw) as stream:
                msg = stream.get_final_message()
        except anthropic.BadRequestError as e:
            if "fallback" not in _msg(e).lower() or "fallbacks" not in kw:
                raise
            kw.pop("fallbacks")  # บัญชี/โมเดลนี้ใช้ fallback ไม่ได้ -> ส่งใหม่แบบปกติ
            kw.pop("betas")
            with client.beta.messages.stream(**kw) as stream:
                msg = stream.get_final_message()
    except anthropic.AuthenticationError:
        raise Fatal("API key ของ Claude ไม่ถูกต้อง (401) ตรวจสอบ key อีกครั้ง") from None
    except anthropic.PermissionDeniedError as e:
        raise Fatal(f"key นี้ไม่มีสิทธิ์ใช้งาน (403): {_msg(e)}") from None
    except anthropic.NotFoundError as e:
        raise Fatal(f"ไม่พบโมเดล {model} (404): {_msg(e)}") from None
    except anthropic.RateLimitError as e:
        raise BatchError(f"ส่งงานถี่เกินโควตาของ key (429) ลองใหม่อีกครั้งภายหลัง: {_msg(e)}") from None
    except anthropic.BadRequestError as e:
        m = _msg(e)
        if "credit" in m.lower() or "billing" in m.lower():
            raise Fatal(f"เครดิตในบัญชี Claude ไม่พอ: {m}") from None
        raise BatchError(f"คำขอไม่ถูกต้อง (400): {m}") from None
    except anthropic.APIConnectionError as e:
        raise BatchError(f"เชื่อมต่อ Claude ไม่ได้ (เน็ตหลุด/ถูกบล็อก): {e}") from None
    except anthropic.APIStatusError as e:
        raise BatchError(f"เซิร์ฟเวอร์ Claude มีปัญหา (HTTP {e.status_code}): {_msg(e)}") from None
    usage = {"in": getattr(msg.usage, "input_tokens", 0) or 0, "out": getattr(msg.usage, "output_tokens", 0) or 0,
             "cache": getattr(msg.usage, "cache_read_input_tokens", 0) or 0}
    if msg.stop_reason == "refusal":
        det = getattr(msg, "stop_details", None)
        cat = getattr(det, "category", None) if det else None
        raise BatchError(f"Claude ปฏิเสธการแปลฉากนี้ (นโยบายเนื้อหา{': ' + cat if cat else ''}) ลองใช้ Google กับฉากนี้แทน")
    if msg.stop_reason == "max_tokens":
        raise BatchError("คำตอบยาวเกินขีดจำกัด (max_tokens)")
    text = next((b.text for b in msg.content if getattr(b, "type", "") == "text"), "")
    try:
        data = json.loads(text)
        out = {int(t["id"]): t["text"] for t in data["translations"]}
    except Exception:  # noqa: BLE001
        raise BatchError("อ่านคำตอบของ Claude ไม่ได้ (รูปแบบไม่ถูกต้อง)") from None
    return out, usage


def _msg(e) -> str:
    try:
        body = e.body if isinstance(e.body, dict) else {}
        return str((body.get("error") or {}).get("message") or e.message)[:300]
    except Exception:  # noqa: BLE001
        return str(e)[:300]


def test_key(api_key: str, model: str) -> str:
    import anthropic
    client = claude_client(api_key)
    try:
        client.messages.create(model=model, max_tokens=16, messages=[{"role": "user", "content": "Reply with OK"}])
    except anthropic.AuthenticationError:
        raise Fatal("API key ไม่ถูกต้อง") from None
    except anthropic.APIConnectionError as e:
        raise Fatal(f"เชื่อมต่อไม่ได้: {e}") from None
    except anthropic.APIStatusError as e:
        raise Fatal(f"HTTP {e.status_code}: {_msg(e)}") from None
    return "ใช้งานได้"


def estimate_cost(chars: int, model: str) -> float:
    for mid, _n, pin, pout in CLAUDE_MODELS:
        if mid == model:
            tin = chars * 1.3 + (chars / 3000 + 1) * 2500
            tout = chars * 2.2 + (chars / 3000 + 1) * 1500  # ภาษาไทยใช้ token มาก + การคิด
            return (tin * pin + tout * pout) / 1e6
    return 0.0
