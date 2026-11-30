@echo off
title PhoneDrop
cd /d "%~dp0"

rem Prefer the Python launcher so we always get the same, registered Python.
set "PY=python"
where py >nul 2>nul && set "PY=py -3"

%PY% -c "import PIL, pillow_heif, qrcode" >nul 2>nul
if errorlevel 1 (
    echo Installing PhoneDrop requirements, one moment...
    %PY% -m pip install --disable-pip-version-check -r requirements.txt
    if errorlevel 1 (
        echo.
        echo Could not install requirements. See the error above.
        pause
        exit /b 1
    )
)

%PY% phonedrop.py
if errorlevel 1 pause
