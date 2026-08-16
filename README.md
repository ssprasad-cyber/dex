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

## Connect from your phone
1. Make sure the phone is on the **same WiFi network** as the PC.
2. Scan the QR code printed in the terminal, or type the URL shown
   (looks like `http://192.168.x.x:8765`) into your phone's browser.
3. Enter the PIN shown in the terminal.
4. Add it to your home screen (browser menu → "Add to Home Screen") so it opens
   full-screen like an app, with one tap, from then on.

## Motion pointer needs a "secure context" (one-time browser setting)
Phone browsers block motion-sensor access (`deviceorientation`) over plain HTTP for
privacy reasons — everything else in the app works fine over plain HTTP regardless,
but the **Presenter tab's motion pointer specifically won't move** unless the
connection counts as "secure." The simplest, most reliable way to get that:

### Recommended: whitelist the address in Chrome (no server changes needed)
1. On the phone, open Chrome and go to:
   `chrome://flags/#unsafely-treat-insecure-origin-as-secure`
2. In the text box, enter your server's exact address, e.g. `http://192.168.0.104:8765`
   (match the IP:port shown in the server's terminal banner — plain `http`, not `https`).
3. Set the flag dropdown to **Enabled**, tap **Relaunch**.
4. Reopen the DeX Controller page over plain `http://` as usual — the motion pointer
   will now work. (Safari on iPhone has no equivalent flag; iPhone users need the
   HTTPS route below instead.)

### Alternative: run the server over HTTPS
The server also supports `DEX_HTTPS=1`, which generates a self-signed certificate
(once, saved as `cert.pem`/`key.pem` next to `server.py`) and serves over HTTPS. This
works well on Linux/Mac. **On some Windows setups this has been flaky** — the
built-in Python dev server can occasionally hang on the SSL handshake, requiring you
to close the terminal / End Task `python.exe` in Task Manager to recover. If you hit
that, use the Chrome flag method above instead. To try it:
```
pip install cryptography
```
Then, depending on your terminal:
- **PowerShell**: `$env:DEX_HTTPS="1"; python server.py`
- **Command Prompt**: `set DEX_HTTPS=1 && python server.py`
- **Linux/Mac**: `DEX_HTTPS=1 python server.py`

The first time you open the `https://...` URL, the browser shows a "connection not
private" warning — expected for a self-signed cert on your own LAN. Tap
**Advanced → Proceed** (Android/Chrome) or **Show Details → visit this website**
(iPhone/Safari) once; it won't ask again on that phone. On iPhone, the first tap of
"Enable Motion Pointer" also triggers an iOS motion-permission prompt — allow it.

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
