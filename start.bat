@echo off
cd /d "%~dp0"
python "src\bot.py" %*
if errorlevel 1 pause
