@echo off
chcp 65001 >nul
rem เปิดในหน้าต่าง Edge/Chrome แทน (ใช้เมื่อหน้าต่างโปรแกรมปกติมีปัญหา)
set RPGMTR_BROWSER=1
set "PY=%~dp0python\pythonw.exe"
if not exist "%PY%" set "PY=%~dp0..\python\pythonw.exe"
start "" "%PY%" -X utf8 "%~dp0app\main.py" %*
