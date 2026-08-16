@echo off
cd /d "%~dp0"
if not exist venv (
    python -m venv venv
    call venv\Scripts\activate.bat
    pip install -r requirements.txt
) else (
    call venv\Scripts\activate.bat
)

rem HTTPS is OFF by default. Everything works over plain HTTP except the
rem Presenter tab's motion pointer, which needs a "secure context." The
rem recommended fix for that is the Chrome flag trick in README.md (no
rem changes needed here). If you'd rather use HTTPS mode instead, uncomment
rem the line below.
rem set DEX_HTTPS=1

python server.py
pause
