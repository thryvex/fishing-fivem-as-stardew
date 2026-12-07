@echo off
cd /d "%~dp0"
python "srcot.py" %*
if errorlevel 1 pause
