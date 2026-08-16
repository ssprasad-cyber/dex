#!/usr/bin/env bash
cd "$(dirname "$0")"
if [ ! -d venv ]; then
    python3 -m venv venv
    source venv/bin/activate
    pip install -r requirements.txt
else
    source venv/bin/activate
fi

# HTTPS is OFF by default. Everything works over plain HTTP except the
# Presenter tab's motion pointer, which needs a "secure context." The
# recommended fix for that is the Chrome flag trick in README.md (no
# changes needed here). If you'd rather use HTTPS mode instead, uncomment
# the line below.
# export DEX_HTTPS=1

python server.py
