@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
title RPGM Translator (debug)
set "PY=%~dp0python\python.exe"
if not exist "%PY%" set "PY=%~dp0..\python\python.exe"
echo ใช้เมื่อโปรแกรมเปิดไม่ขึ้น: หน้าต่างนี้จะแสดงข้อผิดพลาด
echo.
"%PY%" -X utf8 "%~dp0app\main.py" %*
echo.
pause
