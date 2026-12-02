# RPGM Translator TH

โปรแกรมแปลเกม RPG Maker MV / MZ เป็นภาษาไทย แบบมีหน้าจอ (Windows)

- แก้คำแปลทีละฉาก / ทีละ event, ค้นหา-แทนที่, สมุดชื่อตัวละคร
- แปลอัตโนมัติด้วย Google, AI ในเครื่อง (Ollama / LM Studio), AI ฟรี (Gemini / Groq) หรือ Claude
- ใส่คำแปลลงเกมพร้อมฟอนต์ไทยและปลั๊กอินแก้สระ/วรรณยุกต์ (RPGMTR_ThaiFix)
- จัดข้อความให้พอดีกล่อง: ตัดคำไทยด้วยพจนานุกรม วัดความกว้างตามฟอนต์จริง แบ่งกล่องข้อความใหม่เมื่อบรรทัดเกิน
- อัปเดตตัวเองจาก GitHub Releases

## ดาวน์โหลด

ไปที่ [Releases](../../releases/latest) โหลด `RPGMTranslator.zip` แตกไฟล์แล้วเปิด `RPGM_Translator.bat`
วิธีใช้อยู่ใน `README_TH.txt` และเมนู ❓ วิธีใช้ ในโปรแกรม

## โครงสร้าง

| ไฟล์ | หน้าที่ |
|---|---|
| `app/main.py` | เปิดเซิร์ฟเวอร์ในเครื่อง + หน้าต่าง (pywebview / WebView2) |
| `app/server.py` | API ของหน้าโปรแกรม, งานเบื้องหลัง, `VERSION` |
| `app/core.py` | โปรเจกต์คำแปล (`translation_th.rpgmtr.json` ในโฟลเดอร์เกม), ใส่คำแปลลงเกม |
| `app/rpgmaker.py` | อ่าน/เขียนไฟล์ data ของ RPG Maker |
| `app/fit.py` | ตัดคำไทย + จัดข้อความให้พอดีกล่อง |
| `app/mt.py`, `app/llm.py`, `app/translate.py` | Google / Claude / AI แบบ OpenAI-compatible |
| `app/updater.py` | ตรวจและติดตั้งอัปเดตจาก GitHub Releases |
| `app/gamefix/` | ฟอนต์ไทยและปลั๊กอินที่ใส่ลงเกม |
| `app/ui/` | หน้าโปรแกรม (HTML/JS/CSS) |

## ออก release ใหม่

1. แก้ `VERSION` ใน `app/server.py`
2. `python tools/build_release.py --python <python-win-x64> --lib <lib>` ได้ `dist/RPGMTranslator.zip`
3. สร้าง release tag `vX.Y.Z` แนบ `RPGMTranslator.zip` (ชื่อนี้เท่านั้น) โปรแกรมที่ติดตั้งไว้จะเห็นอัปเดตเอง

## สัญญาอนุญาตของส่วนที่นำมาใช้

- ฟอนต์ Noto Sans Thai: SIL Open Font License 1.1 (`app/gamefix/OFL.txt`)
- รายการคำไทย `app/data/words_th.txt`: จาก PyThaiNLP, Apache License 2.0
