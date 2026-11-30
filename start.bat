@echo off
title PhoneDrop
cd /d "%~dp0"
python phonedrop.py
if errorlevel 1 pause
