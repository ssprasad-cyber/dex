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

Security: a random 4-digit PIN is generated and printed each run — a phone
enters it once, then is remembered as a trusted device (no PIN needed again
until it explicitly "forgets" itself, or the server restarts). Repeated
wrong PINs trigger a growing lockout per source IP. Disable the PIN with
DEX_PIN=off, or fix it with DEX_PIN=1234.

Traffic is plain HTTP by default — fine for most home networks, but typed
text and clipboard content are visible to anyone else on the same WiFi.
Run with DEX_HTTPS=1 to encrypt everything via a local TLS proxy (see
README.md for details and the one-time browser certificate warning).
"""

import io
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import platform
import threading
import time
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
# Auth (PIN gate, brute-force lockout, trusted-device tokens)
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

# Trusted-device tokens: once a phone enters the correct PIN, it's issued a
# long random token it can present on future connections to skip the PIN
# entirely, until it explicitly "forgets" (or the server restarts, since
# this is intentionally in-memory-only — a restart forgets every device,
# which is a reasonable, simple default).
trusted_tokens = {}  # token -> {"created": ts, "last_used": ts}

# Brute-force lockout, tracked per source IP (not per socket session, since
# a session id resets on every reconnect and would let an attacker bypass a
# per-session limit just by reconnecting). Exponential backoff: lockout
# duration doubles each time the limit is hit again, capped at 1 hour.
MAX_ATTEMPTS = 5
BASE_LOCKOUT_SECONDS = 30
MAX_LOCKOUT_SECONDS = 3600
_failed_attempts = {}  # ip -> {"count": int, "locked_until": ts, "lockout_seconds": int}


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
        # Ask the client to try its saved trusted-device token first; it
        # falls back to showing the PIN screen if it has none or the
        # server says the token's no longer valid.
        emit("auth_check")


@socketio.on("disconnect")
def handle_disconnect():
    authenticated_sids.discard(request.sid)


@socketio.on("auth_token")
def handle_auth_token(data):
    token = (data or {}).get("token")
    if token and token in trusted_tokens:
        trusted_tokens[token]["last_used"] = time.time()
        authenticated_sids.add(request.sid)
        emit("auth_ok", {"token": token})
    else:
        emit("auth_required")


@socketio.on("auth")
def handle_auth(data):
    ip = request.remote_addr or "unknown"
    now = time.time()
    entry = _failed_attempts.get(ip)

    if entry and now < entry["locked_until"]:
        emit("auth_locked", {"seconds": int(entry["locked_until"] - now)})
        return

    if (data or {}).get("pin") == DEX_PIN:
        _failed_attempts.pop(ip, None)
        token = secrets.token_urlsafe(32)
        trusted_tokens[token] = {"created": now, "last_used": now}
        authenticated_sids.add(request.sid)
        emit("auth_ok", {"token": token})
        return

    if entry is None:
        entry = {"count": 0, "locked_until": 0, "lockout_seconds": BASE_LOCKOUT_SECONDS}
    entry["count"] += 1

    if entry["count"] >= MAX_ATTEMPTS:
        entry["locked_until"] = now + entry["lockout_seconds"]
        lockout_seconds = entry["lockout_seconds"]
        entry["lockout_seconds"] = min(entry["lockout_seconds"] * 2, MAX_LOCKOUT_SECONDS)
        entry["count"] = 0
        _failed_attempts[ip] = entry
        emit("auth_locked", {"seconds": lockout_seconds})
    else:
        _failed_attempts[ip] = entry
        emit("auth_fail", {"attempts_left": MAX_ATTEMPTS - entry["count"]})


@socketio.on("forget_device")
def handle_forget_device(data):
    token = (data or {}).get("token")
    if token:
        trusted_tokens.pop(token, None)
    authenticated_sids.discard(request.sid)
    emit("auth_required")


# ------------------------------------------------------------
# Pairing-by-approval: an alternative to typing the PIN. The phone
# requests pairing, the server generates a one-time code and shows it
# ONLY on that phone, and whoever is physically at the PC reads that
# code (over voice, a glance at the screen, etc.) and types it into
# the server's terminal to approve. This proves someone with real
# access to the PC approved the new device, without ever needing to
# know or type the PIN.
# ------------------------------------------------------------

PAIRING_CODE_TTL = 120  # seconds a pairing code stays valid
pending_pairing_requests = {}  # request_id -> {"code": str, "sid": sid, "created": ts}


def _sweep_expired_pairing_requests():
    now = time.time()
    for rid in list(pending_pairing_requests.keys()):
        if now - pending_pairing_requests[rid]["created"] > PAIRING_CODE_TTL:
            pending_pairing_requests.pop(rid, None)


@socketio.on("request_pairing")
def handle_request_pairing(data=None):
    _sweep_expired_pairing_requests()
    code = f"{secrets.randbelow(1000000):06d}"
    req_id = secrets.token_hex(4)
    pending_pairing_requests[req_id] = {"code": code, "sid": request.sid, "created": time.time()}
    emit("pairing_code", {"code": code, "expires_in": PAIRING_CODE_TTL})
    print()
    print("  📱 A phone wants to pair without the PIN.")
    print("  If that's you (or someone you trust), read the code shown on")
    print("  their phone and type it below, then press Enter to approve:")
    print("  > ", end="", flush=True)


@socketio.on("cancel_pairing")
def handle_cancel_pairing(data=None):
    for rid in list(pending_pairing_requests.keys()):
        if pending_pairing_requests[rid]["sid"] == request.sid:
            pending_pairing_requests.pop(rid, None)


def approve_pairing_code(code):
    """Called from the terminal-input listener thread (not a socket handler,
    so no request context — use socketio.emit(..., to=sid) instead of the
    context-bound emit())."""
    _sweep_expired_pairing_requests()
    match_id = None
    for rid, info in pending_pairing_requests.items():
        if info["code"] == code:
            match_id = rid
            break
    if match_id is None:
        print("  ✗ No pending pairing request matches that code (it may have expired).")
        return
    info = pending_pairing_requests.pop(match_id)
    now = time.time()
    token = secrets.token_urlsafe(32)
    trusted_tokens[token] = {"created": now, "last_used": now}
    authenticated_sids.add(info["sid"])
    socketio.emit("auth_ok", {"token": token}, to=info["sid"])
    print("  ✓ Device approved and trusted.")


def stdin_pairing_listener():
    """Runs in a daemon thread so typing pairing-approval codes into the
    terminal doesn't block the server's own event loop."""
    while True:
        try:
            line = input()
        except (EOFError, OSError):
            break
        code = line.strip()
        if code:
            approve_pairing_code(code)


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
# Firewall check (the port/firewall friction from earlier testing)
# ============================================================

def _parse_ufw_allowed_ports(status_output):
    """Extract distinct TCP port numbers ufw already allows, from lines like
    '24800    ALLOW    Anywhere' or '24800/tcp    ALLOW   Anywhere'. Used only
    to *inform* the user of an alternative — never to silently pick one for
    them (see the big caveat printed alongside it)."""
    ports = set()
    for line in status_output.splitlines():
        match = re.match(r"^(\d{2,5})(?:/tcp)?\s+ALLOW\b", line.strip())
        if match:
            port = match.group(1)
            if port != str(PORT):
                ports.add(port)
    return sorted(ports, key=int)


def check_firewall_linux():
    """If ufw is active and doesn't allow our port, offer to fix it — instead
    of a user having to know ufw exists at all, let alone the right command."""
    if not shutil.which("ufw"):
        return  # not installed, nothing to check

    try:
        # Deliberately NOT prefixed with sudo: this is just a read, and most
        # systems require root even to read ufw's status. If that's the case
        # here, we simply can't tell — better to stay silent than to demand
        # a password on every single startup just to check.
        result = subprocess.run(["ufw", "status"], capture_output=True,
                                 text=True, timeout=5)
        status_output = result.stdout + result.stderr
    except (OSError, subprocess.TimeoutExpired):
        return

    if "Status: active" not in status_output:
        return  # firewall not active, or we couldn't read it — nothing to do
    if str(PORT) in status_output:
        return  # already allowed

    print()
    print(f"  ⚠  ufw (firewall) is active and does not allow port {PORT}.")
    print(f"     Your phone won't be able to reach this server until it's allowed.")

    already_open = _parse_ufw_allowed_ports(status_output)
    if already_open:
        print(f"     (ufw already allows: {', '.join(already_open)} — you COULD reuse one")
        print(f"      of those via DEX_PORT=<port>, but only if nothing else is currently")
        print(f"      using it; port number isn't a security control here either way, since")
        print(f"      the PIN/lockout/encryption already do that job. A dedicated port avoids")
        print(f"      colliding with whatever else that port was originally opened for.)")

    cmd = ["sudo", "ufw", "allow", f"{PORT}/tcp"]
    cmd_str = " ".join(cmd)

    if sys.stdin.isatty():
        try:
            answer = input(f"  Run '{cmd_str}' now? [Y/n]: ").strip().lower()
        except (EOFError, OSError):
            answer = "n"
        if answer in ("", "y", "yes"):
            print("  Running (you may be asked for your password)...")
            try:
                result = subprocess.run(cmd, timeout=30)
                if result.returncode == 0:
                    print("  ✓ Firewall rule added.")
                else:
                    print(f"  ✗ Couldn't add it automatically. Run manually: {cmd_str}")
            except (OSError, subprocess.TimeoutExpired):
                print(f"  ✗ Couldn't add it automatically. Run manually: {cmd_str}")
        else:
            print(f"  Skipped. If your phone can't connect, run manually: {cmd_str}")
    else:
        # Not an interactive terminal (e.g. launched from a service/script
        # that redirected stdin) — just tell them, don't block on input().
        print(f"  Run this manually: {cmd_str}")
    print()


def check_firewall_windows():
    """Windows usually shows its own 'Allow access?' popup the first time the
    server accepts a connection. This is just a heads-up + copy-pasteable
    fallback command for when that popup was dismissed or never appeared."""
    print()
    print("  Note: Windows may show a firewall permission popup the first time")
    print("  a phone connects — click 'Allow access' if so. If your phone still")
    print("  can't connect, run this in an Admin PowerShell:")
    print(f'    netsh advfirewall firewall add rule name="DeX Controller" '
          f'dir=in action=allow protocol=TCP localport={PORT}')
    print()


def check_firewall():
    if OS_NAME == "Linux":
        check_firewall_linux()
    elif OS_NAME == "Windows":
        check_firewall_windows()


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
        print("  Traffic is encrypted (self-signed cert via a local TLS proxy).")
        print("  Your phone will warn 'not secure' the first time — that's")
        print("  expected for a self-signed cert on your own LAN. Tap")
        print("  Advanced -> Proceed once and it won't ask again.")
    else:
        print("  Traffic is NOT encrypted — typed text/clipboard are visible")
        print("  to anyone else on this WiFi network. Run with DEX_HTTPS=1 to")
        print("  encrypt it (see README.md).")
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
    check_firewall()
    # Run the firewall check (which may read one line from stdin for the y/n
    # prompt) BEFORE starting the pairing listener thread below — both would
    # otherwise be reading from stdin concurrently, which is a race.
    if PIN_ENABLED:
        threading.Thread(target=stdin_pairing_listener, daemon=True).start()

    if USE_HTTPS:
        cert_path, key_path = ensure_cert()
        internal_port = PORT + 1
        # The Flask/SocketIO app itself never changes behavior here — it just
        # binds to localhost only (unreachable from the network) instead of
        # 0.0.0.0, running the exact same plain-HTTP code path that's already
        # proven stable. A small TLS proxy (tls_proxy.py) listens on the real
        # public port, handles the TLS handshake per-connection on its own
        # thread, and forwards decrypted bytes to this internal port. See
        # tls_proxy.py for why this avoids the earlier Windows hang.
        from tls_proxy import run_tls_proxy
        threading.Thread(
            target=run_tls_proxy,
            args=(PORT, internal_port, cert_path, key_path),
            daemon=True,
        ).start()
        socketio.run(app, host="127.0.0.1", port=internal_port, allow_unsafe_werkzeug=True)
    else:
        socketio.run(app, host="0.0.0.0", port=PORT, allow_unsafe_werkzeug=True)
