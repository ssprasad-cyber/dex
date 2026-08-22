@echo off
cd /d "%~dp0"
if not exist venv (
    python -m venv venv
    call venv\Scripts\activate.bat
    pip install -r requirements.txt
) else (
    call venv\Scripts\activate.bat
)

rem HTTPS is OFF by default. Everything works over plain HTTP, but typed
rem text/clipboard travel unencrypted on the WiFi network. See README.md
rem for how to turn on DEX_HTTPS=1 for encrypted traffic.
rem set DEX_HTTPS=1

python server.py
pause
