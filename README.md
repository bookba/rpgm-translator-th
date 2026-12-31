# RPGM Translator TH

โปรแกรมแปลเกม RPG Maker MV / MZ เป็นภาษาไทย แบบมีหน้าจอ (Windows)

- แก้คำแปลทีละฉาก / ทีละ event, ค้นหา-แทนที่, สมุดคำ (ชื่อ/คำที่กำหนดคำแปลเอง ล็อกไม่ให้ AI แปล ใช้ทั้งเกม)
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
| `app/content.py`, `app/ui/content.js` | 🛡 ตรวจเนื้อหาสุ่มเสี่ยง (ทำงานเฉพาะเวอร์ชันแยกที่มี `edition.json`) |
| `app/updater.py` | ตรวจและติดตั้งอัปเดตจาก GitHub Releases |
| `app/gamefix/` | ฟอนต์ไทยและปลั๊กอินที่ใส่ลงเกม |
| `app/ui/` | หน้าโปรแกรม (HTML/JS/CSS) |

## ออกเวอร์ชันใหม่ (อัปเดตอัตโนมัติ)

โปรแกรมที่ติดตั้งไว้จะอ่าน `VERSION` ใน `app/server.py` ของ branch `main` ทุกครั้งที่เปิด
ถ้าใหม่กว่า จะโหลดโค้ด main (zip ~0.5 MB) มาติดตั้งเฉพาะ `app/`, ไฟล์ .bat และ `README_TH.txt` แล้วเปิดใหม่เอง ไม่ต้องสร้าง release

1. แก้โค้ด แล้วเพิ่ม `VERSION` ใน `app/server.py`
2. commit โดยขึ้นต้นข้อความด้วยเลขเวอร์ชัน เช่น `v1.4.3: ...` (แสดงเป็น "มีอะไรใหม่" ในโปรแกรม)
3. push ขึ้น `main`

ถ้าเปลี่ยน `python/` หรือ `lib/` (ไม่อยู่ใน git) ให้เพิ่ม `RUNTIME` ใน `app/updater.py`
แล้วทำ release แนบ `RPGMTranslator.zip` ชุดเต็ม (`python tools/build_release.py --python ... --lib ...`)
โปรแกรมเก่าจะบอกผู้ใช้ให้โหลดชุดเต็มจากหน้า Releases แทน

## เวอร์ชันแยก 🛡 ตรวจเนื้อหา

โค้ดชุดเดียวกับเวอร์ชันปกติ ต่างกันที่มีไฟล์ `edition.json` (`{"content_check": true}`) ข้างโฟลเดอร์ `app/`
ถ้าไม่มีไฟล์นี้ ปุ่มและ API ของระบบตรวจเนื้อหาจะไม่ทำงาน สร้าง zip ด้วย `tools/build_release.py --content-check`

แก้เฉพาะระบบตรวจเนื้อหา: เพิ่ม `CONTENT_VERSION` ใน `app/content.py` อย่างเดียว (ผู้ใช้เวอร์ชันปกติจะไม่เห็นอัปเดต)

## สัญญาอนุญาตของส่วนที่นำมาใช้

- ฟอนต์ Noto Sans Thai: SIL Open Font License 1.1 (`app/gamefix/OFL.txt`)
- รายการคำไทย `app/data/words_th.txt`: จาก PyThaiNLP, Apache License 2.0
