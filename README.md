# Phone DeX Controller

Turn an old phone into a wireless trackpad, keyboard, presentation clicker (with a
motion-based laser pointer), media/system remote, app launcher, clipboard bridge, and
on-demand screen mirror for your Windows or Linux PC — **no app to install on the PC
beyond this one script, and no app at all on the phone** (it's just a browser page).

## What you get

**Pad tab** (trackpad + keyboard merged, small switch at the top)
- Trackpad: drag to move, tap to click, double-tap to double-click, long-press to
  start a drag (select text, drag-and-drop — release to drop), two-finger tap to
  right-click, two-finger drag to scroll, pinch to zoom (Ctrl+scroll).
- Keyboard: tap the box and type normally — sent live to the PC, including space/
  backspace/autocorrect, via the browser's real edit events (not a length-guessing
  hack, so it's reliable). Plus Enter/Backspace/Esc/Tab/arrows, hotkeys (Alt+Tab,
  Ctrl+C/V/Z), a numbers/symbols row, and quick phrases — save short snippets and
  send them in one tap; long-press a chip to delete it.

**Presenter tab**
- Big Prev/Next buttons (Left/Right arrow keys) for PowerPoint, Google Slides,
  Keynote, PDF viewers.
- Start Slideshow (F5) / End (Esc), Black Screen (B), and a Toggle Laser button
  (Ctrl+L — PowerPoint's built-in red laser-dot cursor mode during a slideshow).
- **Motion pointer**: tilt the phone like a laser pointer and the PC's real cursor
  tracks the tilt (gyroscope → relative cursor movement). Has its own sensitivity
  slider and a Recenter button. Pair it with Ctrl+L in PowerPoint for an actual
  red laser-dot look.

**Media/System tab**
- Volume, play/pause, next/prev track.
- App launcher: browser, file explorer, terminal, notepad, calculator.
- Clipboard sync: pull the PC's clipboard to your phone, or push your phone's text
  to the PC's clipboard.
- Lock, sleep.

**Screen tab**
- On-demand live mirror of the PC screen; tap anywhere on it to click that spot.
  Only streams while this tab is open, to save bandwidth/battery.

**Security**
- PIN-protected by default — a random 4-digit PIN prints in the server terminal each
  run; your phone enters it once per connection before any control commands work.
- A live latency badge (ms) shows next to the connection status once unlocked.

## Setup (one-time, on the PC)

### Windows
1. Install Python 3.10+ from python.org if you don't have it (check "Add to PATH").
2. Copy this whole `dex-controller` folder anywhere, e.g. `C:\Tools\dex-controller`.
3. Double-click `start_windows.bat`. First run creates a virtual environment and
   installs dependencies automatically.
4. A window opens showing a URL, PIN, and QR code — leave it running.

### Linux
1. Make sure Python 3.10+ and a few system packages pyautogui needs are installed:
   `sudo apt install python3-venv python3-tk scrot xclip`
2. `chmod +x start_linux.sh && ./start_linux.sh`
3. Note: pyautogui needs an X11 session. On Wayland, mouse/keyboard control may not
   work — log into an "Ubuntu on Xorg" style session if your desktop offers one.

To have it start automatically at login instead of launching manually, edit
`dex-controller.service` (fill in your username/path), then:
```
sudo cp dex-controller.service /etc/systemd/system/
sudo systemctl enable --now dex-controller.service
```

## Firewall
On Linux, if `ufw` is active and blocking the port, the server detects this on
startup and offers to fix it for you (runs `sudo ufw allow <port>/tcp` with your
confirmation — you'll be prompted for your password). If it can't detect or fix it
automatically, it prints the exact command to run yourself. On Windows, the OS
usually shows its own "Allow access?" popup the first time a phone connects — accept
that, or see the terminal output for a manual fallback command if it was missed.

## Connect from your phone
1. Make sure the phone is on the **same WiFi network** as the PC.
2. Scan the QR code printed in the terminal, or type the URL shown
   (looks like `http://192.168.x.x:8765`) into your phone's browser.
3. Enter the PIN shown in the terminal.
4. Add it to your home screen (browser menu → "Add to Home Screen") so it opens
   full-screen like an app, with one tap, from then on.

## HTTPS / encrypted traffic (optional but recommended)
By default the server runs over plain HTTP. That's fine for basic use, but everything
you type on the Keyboard tab (including passwords, if you ever use it that way) and
anything pulled/pushed via clipboard sync travels as plaintext — visible to anyone
else on the same WiFi network with a packet sniffer. `DEX_HTTPS=1` fixes this via a
small built-in TLS proxy (`tls_proxy.py`) that encrypts everything, including the
WebSocket traffic the app relies on.

This replaced an earlier approach (handing a cert straight to Flask's dev server),
which could hang indefinitely on some Windows setups — the current design runs the
TLS handshake on its own thread per connection, completely separate from the actual
app server, so a stuck handshake can't freeze anything else and Ctrl+C always works.

To enable it:
```
pip install cryptography
```
Then, depending on your terminal:
- **PowerShell**: `$env:DEX_HTTPS="1"; python server.py`
- **Command Prompt**: `set DEX_HTTPS=1 && python server.py`
- **Linux/Mac**: `DEX_HTTPS=1 python server.py`

The first time you open the `https://...` URL, the browser shows a "connection not
private" warning — expected for a self-signed cert on your own LAN, generated once
and reused (saved as `cert.pem`/`key.pem` next to `server.py` — delete those two
files if you ever want a fresh cert). Tap **Advanced → Proceed** (Android/Chrome) or
**Show Details → visit this website** (iPhone/Safari) once; it won't ask again on
that phone.

## USB connection (optional, no WiFi needed)
True zero-tool USB control isn't possible — some bridge is required. The lightest
option:
1. Install **ADB** on the PC (a small, standard Android tool — one-time, not a
   background app): `sudo apt install android-tools-adb` (Linux) or the platform-tools
   zip (Windows).
2. Enable **USB debugging** on the old phone (Settings → About → tap Build Number 7x
   → Developer Options → USB debugging), plug it in.
3. Run: `adb reverse tcp:8765 tcp:8765`
4. On the phone browser, open `http://localhost:8765` — traffic now tunnels over USB.

## Notes & limits
- Mouse/keyboard control is powered by `pyautogui`, which works on both OSes but on
  Linux requires an X11 (not Wayland) session.
- **PIN**: shown in the terminal on every startup. Fixed PIN: `DEX_PIN=1234 python
  server.py`. Disable entirely (only on a fully trusted network): `DEX_PIN=off
  python server.py`.
- **Clipboard sync on Linux** needs `xclip` (or `xsel`) installed for `pyperclip`
  to work.
- Quick phrases are saved in the phone browser's local storage — specific to that
  phone/browser, persist across reloads.
- To change the port: `DEX_PORT=9000 python server.py`.

## Files
- `server.py` — the whole backend (Flask + WebSocket + input control + screen
  capture + PIN auth + clipboard + app launcher)
- `static/index.html` — the phone-side web app (single file, no build step)
- `start_windows.bat` / `start_linux.sh` — one-click setup + run
- `dex-controller.service` — optional systemd unit for Linux autostart
