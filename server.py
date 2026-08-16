#!/usr/bin/env python3
"""
Phone DeX Controller — Server
==============================
Run this on the PC. No other app needed on Windows/Linux — this single
script is the whole "connector." Your phone needs no app either — it just
opens a browser to the printed URL/QR code.

Quick start:
    pip install -r requirements.txt
    python server.py

Security: a random 4-digit PIN is generated and printed each run — your
phone must enter it once per connection before any control commands work.
Disable with DEX_PIN=off, or fix it with DEX_PIN=1234.

Motion pointer (Presenter tab) needs a browser "secure context." See
README.md for the recommended fix (a one-time Chrome flag, no server
changes) or the optional DEX_HTTPS=1 mode.
"""

import io
import os
import secrets
import socket
import subprocess
import platform
import threading
import webbrowser
from functools import wraps

from flask import Flask, send_from_directory, request
from flask_socketio import SocketIO, emit

import pyautogui
import mss
from PIL import Image

try:
    import pyperclip
    CLIPBOARD_AVAILABLE = True
except ImportError:
    CLIPBOARD_AVAILABLE = False

pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0

# pyautogui's X11 backend (python-xlib) is NOT thread-safe. flask-socketio's
# threading mode dispatches each incoming event on its own thread, so rapid
# events (e.g. a fast trackpad drag firing many "move" events per second) can
# call into Xlib concurrently and corrupt its request/response sequence,
# crashing with errors like "Expected reply for request N, but got M."
# This lock forces all pyautogui calls to happen one at a time.
gui_lock = threading.Lock()

APP_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(APP_DIR, "static")
PORT = int(os.environ.get("DEX_PORT", 8765))
USE_HTTPS = os.environ.get("DEX_HTTPS", "0") == "1"
OS_NAME = platform.system()  # 'Windows' or 'Linux'

app = Flask(__name__, static_folder=STATIC_DIR)
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

screen_w, screen_h = pyautogui.size()

# ============================================================
# Auth (PIN gate)
# ============================================================

_raw_pin = os.environ.get("DEX_PIN")
if _raw_pin is None:
    DEX_PIN = f"{secrets.randbelow(10000):04d}"
    PIN_ENABLED = True
elif _raw_pin.strip().lower() in ("off", "none", ""):
    DEX_PIN = None
    PIN_ENABLED = False
else:
    DEX_PIN = _raw_pin.strip()
    PIN_ENABLED = True

authenticated_sids = set()


def require_auth(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if PIN_ENABLED and request.sid not in authenticated_sids:
            return
        return f(*args, **kwargs)
    return wrapper


@socketio.on("connect")
def handle_connect():
    if not PIN_ENABLED:
        authenticated_sids.add(request.sid)
        emit("auth_ok")
    else:
        emit("auth_required")


@socketio.on("disconnect")
def handle_disconnect():
    authenticated_sids.discard(request.sid)


@socketio.on("auth")
def handle_auth(data):
    if data.get("pin") == DEX_PIN:
        authenticated_sids.add(request.sid)
        emit("auth_ok")
    else:
        emit("auth_fail")


# ============================================================
# Helpers
# ============================================================

def get_local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
    except Exception:
        ip = "127.0.0.1"
    finally:
        s.close()
    return ip


def run_quiet(cmd):
    try:
        subprocess.run(cmd, shell=isinstance(cmd, str),
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        print(f"[warn] command failed: {cmd} -> {e}")


# ============================================================
# Static client
# ============================================================

@app.route("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")


@app.route("/<path:path>")
def static_files(path):
    return send_from_directory(STATIC_DIR, path)


# ============================================================
# Trackpad / mouse
# ============================================================

@socketio.on("move")
@require_auth
def on_move(data):
    dx = data.get("dx", 0) * data.get("sensitivity", 1.5)
    dy = data.get("dy", 0) * data.get("sensitivity", 1.5)
    with gui_lock:
        pyautogui.moveRel(dx, dy, duration=0)


@socketio.on("click")
@require_auth
def on_click(data):
    with gui_lock:
        pyautogui.click(button=data.get("button", "left"))


@socketio.on("double_click")
@require_auth
def on_double_click(data):
    with gui_lock:
        pyautogui.doubleClick()


@socketio.on("scroll")
@require_auth
def on_scroll(data):
    with gui_lock:
        pyautogui.hscroll(int(data.get("dx", 0)))
        pyautogui.scroll(int(data.get("dy", 0)))


@socketio.on("pinch_zoom")
@require_auth
def on_pinch_zoom(data):
    delta = int(data.get("delta", 0))
    if delta == 0:
        return
    with gui_lock:
        pyautogui.keyDown("ctrl")
        pyautogui.scroll(delta)
        pyautogui.keyUp("ctrl")


@socketio.on("drag_start")
@require_auth
def on_drag_start(data):
    with gui_lock:
        pyautogui.mouseDown()


@socketio.on("drag_end")
@require_auth
def on_drag_end(data):
    with gui_lock:
        pyautogui.mouseUp()


@socketio.on("tap_abs")
@require_auth
def on_tap_abs(data):
    """Absolute-position tap, used by the screen-mirror view."""
    x = int(data.get("x", 0) * screen_w)
    y = int(data.get("y", 0) * screen_h)
    with gui_lock:
        pyautogui.moveTo(x, y, duration=0)
        pyautogui.click()


# ============================================================
# Keyboard
# ============================================================

@socketio.on("type_text")
@require_auth
def on_type_text(data):
    with gui_lock:
        pyautogui.typewrite(data.get("text", ""), interval=0)


@socketio.on("key")
@require_auth
def on_key(data):
    key = data.get("key")
    if key:
        with gui_lock:
            pyautogui.press(key)


@socketio.on("hotkey")
@require_auth
def on_hotkey(data):
    keys = data.get("keys", [])
    if keys:
        with gui_lock:
            pyautogui.hotkey(*keys)


# ============================================================
# Media / system / app launcher
# ============================================================

@socketio.on("media")
@require_auth
def on_media(data):
    mapping = {
        "volume_up": "volumeup", "volume_down": "volumedown",
        "mute": "volumemute", "play_pause": "playpause",
        "next": "nexttrack", "prev": "prevtrack",
    }
    key = mapping.get(data.get("action"))
    if key:
        with gui_lock:
            pyautogui.press(key)


@socketio.on("system")
@require_auth
def on_system(data):
    action = data.get("action")
    if action == "lock":
        if OS_NAME == "Windows":
            run_quiet("rundll32.exe user32.dll,LockWorkStation")
        else:
            for cmd in (["loginctl", "lock-session"],
                        ["xdg-screensaver", "lock"],
                        ["gnome-screensaver-command", "-l"]):
                run_quiet(cmd)
    elif action == "sleep":
        if OS_NAME == "Windows":
            run_quiet("rundll32.exe powrprof.dll,SetSuspendState 0,1,0")
        else:
            run_quiet(["systemctl", "suspend"])
    elif action == "esc":
        with gui_lock:
            pyautogui.press("esc")
    elif action == "alt_tab":
        with gui_lock:
            pyautogui.hotkey("alt", "tab")


def launch(app_key):
    try:
        if app_key == "browser":
            webbrowser.open("https://www.google.com")
        elif app_key == "explorer":
            if OS_NAME == "Windows":
                subprocess.Popen(["explorer.exe"])
            else:
                subprocess.Popen(["xdg-open", os.path.expanduser("~")])
        elif app_key == "notepad":
            subprocess.Popen(["notepad.exe"] if OS_NAME == "Windows" else ["gedit"])
        elif app_key == "calculator":
            subprocess.Popen(["calc.exe"] if OS_NAME == "Windows" else ["gnome-calculator"])
        elif app_key == "terminal":
            subprocess.Popen(["cmd.exe"] if OS_NAME == "Windows" else ["x-terminal-emulator"])
    except Exception as e:
        print(f"[warn] launch '{app_key}' failed: {e}")


@socketio.on("launch_app")
@require_auth
def on_launch_app(data):
    launch(data.get("app", ""))


# ============================================================
# Clipboard sync
# ============================================================

@socketio.on("get_clipboard")
@require_auth
def on_get_clipboard():
    text = ""
    if CLIPBOARD_AVAILABLE:
        try:
            text = pyperclip.paste()
        except Exception as e:
            print(f"[warn] clipboard read failed: {e}")
    emit("clipboard_data", {"text": text})


@socketio.on("set_clipboard")
@require_auth
def on_set_clipboard(data):
    if CLIPBOARD_AVAILABLE:
        try:
            pyperclip.copy(data.get("text", ""))
        except Exception as e:
            print(f"[warn] clipboard write failed: {e}")


# ============================================================
# Latency ping (for the connection-quality badge)
# ============================================================

@socketio.on("ping_test")
def on_ping_test(data):
    emit("pong_test", data)


# ============================================================
# Screen mirroring (on-demand, only while the Screen tab is open)
# ============================================================

_streaming = {"on": False}


@socketio.on("stream_start")
@require_auth
def on_stream_start():
    _streaming["on"] = True
    socketio.start_background_task(stream_loop)


@socketio.on("stream_stop")
@require_auth
def on_stream_stop():
    _streaming["on"] = False


def stream_loop():
    with mss.mss() as sct:
        monitor = sct.monitors[1]
        while _streaming["on"]:
            img = sct.grab(monitor)
            pil_img = Image.frombytes("RGB", img.size, img.bgra, "raw", "BGRX")
            pil_img.thumbnail((960, 960))
            buf = io.BytesIO()
            pil_img.save(buf, format="JPEG", quality=55)
            socketio.emit("frame", buf.getvalue())
            socketio.sleep(0.12)  # ~8 fps


# ============================================================
# Optional HTTPS (only needed for the motion pointer if you skip
# the Chrome-flag method described in README.md)
# ============================================================

def ensure_cert():
    cert_path = os.path.join(APP_DIR, "cert.pem")
    key_path = os.path.join(APP_DIR, "key.pem")
    if os.path.exists(cert_path) and os.path.exists(key_path):
        return cert_path, key_path

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    import datetime
    import ipaddress

    print("  Generating a persistent self-signed certificate (first run only)...")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ip = get_local_ip()
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, ip)])
    san_entries = [x509.DNSName("localhost")]
    try:
        san_entries.append(x509.IPAddress(ipaddress.ip_address(ip)))
    except ValueError:
        pass
    san_entries.append(x509.IPAddress(ipaddress.ip_address("127.0.0.1")))

    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.datetime.now(datetime.timezone.utc))
        .not_valid_after(datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=825))
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .sign(key, hashes.SHA256())
    )

    with open(cert_path, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    with open(key_path, "wb") as f:
        f.write(key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        ))
    return cert_path, key_path


# ============================================================
# Startup banner + QR code
# ============================================================

def print_banner():
    ip = get_local_ip()
    scheme = "https" if USE_HTTPS else "http"
    url = f"{scheme}://{ip}:{PORT}"
    print("=" * 50)
    print(f"  DeX Controller server running  ({OS_NAME})")
    print(f"  Open on your phone: {url}")
    if USE_HTTPS:
        print("  (self-signed cert — your phone will warn 'not secure',")
        print("   tap Advanced -> Proceed once. Needed for the laser pointer.)")
    else:
        print("  Motion pointer (Presenter tab) needs a secure context — see")
        print("  README.md for the one-time Chrome flag fix, or run with DEX_HTTPS=1.")
    if PIN_ENABLED:
        print(f"  PIN required: {DEX_PIN}   (set DEX_PIN=off to disable)")
    else:
        print("  PIN: disabled (DEX_PIN=off)")
    if not CLIPBOARD_AVAILABLE:
        print("  Note: clipboard sync disabled — run: pip install pyperclip")
    print("=" * 50)
    try:
        import qrcode
        qr = qrcode.QRCode(border=1)
        qr.add_data(url)
        qr.make()
        qr.print_ascii(invert=True)
    except ImportError:
        print("  (install 'qrcode' package to see a scannable QR code here)")


if __name__ == "__main__":
    print_banner()
    if USE_HTTPS:
        cert_path, key_path = ensure_cert()
        ssl_context = (cert_path, key_path)
    else:
        ssl_context = None
    socketio.run(app, host="0.0.0.0", port=PORT, allow_unsafe_werkzeug=True, ssl_context=ssl_context)
