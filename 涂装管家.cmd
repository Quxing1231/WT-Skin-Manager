@echo off
chcp 65001 >nul
title 涂装管家（不用了就关掉这个窗口）
set "PYTHONUTF8=1"
py "%~dp0程序\server.py"
if %errorlevel% equ 0 exit /b
py "%~dp0程序\diary.py" %errorlevel%
pause
