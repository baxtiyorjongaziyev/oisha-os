@echo off
cd /d "%~dp0"
rtk python -m scripts.jb_sms
if errorlevel 1 pause
