#!/usr/bin/env bash
cd "$(dirname "$0")"
if [ ! -d venv ]; then
    python3 -m venv venv
    source venv/bin/activate
    pip install -r requirements.txt
else
    source venv/bin/activate
fi

# HTTPS is OFF by default. Everything works over plain HTTP, but typed
# text/clipboard travel unencrypted on the WiFi network. See README.md
# for how to turn on DEX_HTTPS=1 for encrypted traffic.
# export DEX_HTTPS=1

python server.py
