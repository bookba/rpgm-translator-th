@echo off
chcp 65001 >nul
set "PY=%~dp0python\pythonw.exe"
if not exist "%PY%" set "PY=%~dp0..\python\pythonw.exe"
if not exist "%PY%" (
  echo ไม่พบโฟลเดอร์ python ของโปรแกรม ให้แตกไฟล์ zip ใหม่ทั้งหมด
  pause
  exit /b 1
)
start "" "%PY%" -X utf8 "%~dp0app\main.py" %*
