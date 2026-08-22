# DeX Controller — Issue Backlog

Each block below is written as a ready-to-paste GitHub issue (title, labels, priority,
description, acceptance criteria). Priority tiers:

- **P0** — blocking / security-critical, do first
- **P1** — high value, do soon
- **P2** — solid improvement, not urgent
- **P3** — backlog / decide-when-ready

My recommendations are woven into each item, since a few of these are decisions,
not just tasks.

---

## P0 — Security & Stability

### Issue: PIN has no brute-force protection
**Labels:** `security`, `P0`
**Not on your original list, but found while triaging it — flagging separately.**

Right now the PIN is 4 digits (10,000 combinations) with no rate limit or lockout.
Anyone on the same WiFi who can reach the server can script through all 10,000 guesses
in seconds and get full keyboard/mouse/clipboard control. This matters more than it
would for a toy project because this app has genuine capability (typing, clicking,
launching programs).

**Acceptance criteria**
- Lock out an IP/session after N failed PIN attempts (e.g. 5) for a cooldown period.
- Optionally support longer PINs (6+ digits) or a passphrase.
- Log failed attempts to the terminal so you can see if someone's probing.

---

### Issue: Traffic is unencrypted — typed text/clipboard travel in plaintext
**Labels:** `security`, `P0`
**Related to your item 1 (HTTPS), but reframed** — the original motive for HTTPS was
unlocking motion sensors; now that the joystick replaced motion pointer, that reason
is gone. But there's a *better* reason: everything you type on the Keyboard tab —
including passwords, if someone ever uses it that way — currently travels as
plaintext over WiFi, visible to anyone else on the network with a packet sniffer.
Same for clipboard sync.

**Acceptance criteria**
- Ship a low-friction HTTPS path that doesn't repeat the Windows dev-server hang from
  earlier (investigate `waitress` + a WSGI-to-ASGI bridge, or `hypercorn`, instead of
  Flask's built-in dev server — both are more production-appropriate and better tested
  for this).
- Until then: document the plaintext risk clearly in the README so it's an informed
  tradeoff, not a silent gap.

---

## P1 — High priority

### Issue: Fix the port/firewall problem so it's not a manual user step
**Labels:** `infra`, `onboarding`, `P1`
**Your item 8's last point + item 6.** You're right that "go run `sudo ufw allow
8765`" isn't acceptable for anyone but you. Options, roughly in order of how much I'd
lean toward each:
1. **Detect and offer to fix it.** On startup, check if `ufw` is active; if so and the
   port isn't allowed, print a copy-pasteable command *and* offer to run it via a
   `sudo` prompt from the app itself (with clear consent).
2. **Auto-pick a port that's already open.** Scan a small set of common already-open
   ports as fallback candidates.
3. **Ship an installer** (see the packaging issue below) that requests the firewall
   rule once, at install time, with a real permission dialog — not a raw terminal
   command a user has to trust blindly.

**Acceptance criteria**
- A fresh install on a machine with an active firewall does not require the user to
  know what `ufw`/`firewalld`/Windows Firewall even is.

---

### Issue: Streamline the connection flow (onboarding)
**Labels:** `ux`, `onboarding`, `P1`
**Your item 6.** Right now: run a script → read terminal → scan QR → type PIN → done
(when it works). Every extra step is a place someone drops off — this matters even
more if you're about to make content about it (see the reels decision below).

Ideas, cheapest first:
- **"Add to Home Screen" prompt** baked into the page itself (a PWA manifest — see
  UI redesign issue) so it installs like an app icon after first connect, no repeat
  QR-scanning per session.
- **Remember last server** — if the phone's on the same WiFi and the last-known IP
  responds, skip straight to the PIN screen instead of re-scanning.
- **mDNS/Bonjour local name** (e.g. `dex.local`) instead of a raw IP, so the URL
  doesn't change every time the PC's IP changes (`zeroconf` package on the Python
  side handles this cheaply).
- **One-tap PIN autofill**: since the PIN is shown in the terminal, consider showing
  it as a tap-to-copy element or a second QR code that encodes `url?pin=1234` so
  scanning the code logs straight in (weigh this against the brute-force fix above —
  don't undermine the PIN by making it trivially embeddable if you go this route).

**Acceptance criteria**
- First-time connection: scan → PIN → in, with the auto-lookup happening rather than
  someone hand-typing an IP off a terminal window.
- Reconnecting later is faster than the first time (this is the actual bar to clear).

---

### Decision: Web app vs. native app
**Labels:** `decision`, `P1`
**Your item 3.** My honest read: **stay web-based for now**, and close the gap with a
proper **PWA (Progressive Web App)** — a manifest.json + service worker that makes
"Add to Home Screen" produce a real full-screen app icon with no browser chrome. That
gets you 90% of the "feels native" benefit with zero app-store friction, zero
per-platform build, and it keeps your single biggest differentiator intact: **zero
install on the PC and zero install on the phone.** A native app (Kotlin/Swift or
React Native) is a real commitment — separate codebase, app store review, update
distribution — and right now the bottleneck isn't "the web can't do this," it's
onboarding polish and stability. I'd revisit native only if you hit a hard technical
wall the web genuinely can't do (I don't see one yet — gyroscope, WebSocket, PIN
flow, all fine in a browser).

**Acceptance criteria (if this direction is accepted)**
- Add `manifest.json` + basic service worker for installability.
- Verify "Add to Home Screen" produces a standalone (no URL bar) window on both
  Android Chrome and iOS Safari.

---

## P2 — Solid improvements

### Issue: UI redesign — system-style layout, same features + more
**Labels:** `ui`, `P2`
**Your item 2.** Worth doing, but I'd sequence it *after* the P0/P1 items above —
a prettier UI on top of a shaky connection flow won't fix the thing that actually
loses users. When you get here:
- Consider a proper "home screen" grid (icon-based, like a phone launcher) instead of
  the current tab bar, since you now have 4+ tabs and growing.
- This is also the natural point to add the PWA manifest from the decision above,
  since you're touching the shell anyway.

**Acceptance criteria**
- All existing features (trackpad, keyboard, presenter/joystick, media/system,
  clipboard, screen mirror) present in the new layout.
- Define what "additional features" means concretely before starting — link to the
  brainstorm issue below so this doesn't become an open-ended redesign.

---

### Decision: New repo if going native
**Labels:** `decision`, `P2`
**Your item 4.** Only relevant if the web-vs-native decision above lands on native.
If it does: yes, separate repo (`dex-controller-mobile` or similar) — different build
tooling, different release cadence, and it keeps the web server repo's history clean.
If staying web/PWA: no new repo needed, everything stays here.

---

### Issue: More user customization
**Labels:** `feature`, `P2`
**Your item 5.** Concrete candidates, roughly in order of effort:
- Editable app-launcher shortcuts (user picks which apps show up, not hardcoded).
- Reassignable/custom hotkey buttons (like the quick-phrases feature, but for
  arbitrary key combos).
- Theme/accent color picker.
- Per-device saved sensitivity settings (already local via localStorage — just needs
  a settings panel).

---

## P3 — Backlog / timing decisions

### Decision: When to start making content (reels)
**Labels:** `decision`, `growth`, `P3`
**Your item 5 (content timing).** Given someone else is already building something
similar, there's real pressure to not wait too long — but the bigger risk isn't
"someone beats me to posting," it's **posting a demo where the connection flow
breaks on camera or for a viewer trying it themselves**, which burns the one shot
you get with any given viewer. My concrete suggestion: don't wait for a full
"stable v1.0" — that's too high a bar and too slow. Wait specifically until the
**connection-flow issue above is done** (scan → in, no terminal-reading required).
That's the actual demo-ability bar. Once that's true, start — even a rough-but-honest
"I built this" post beats a polished one that's late.

---

### Issue: Open brainstorm — what else should this have?
**Labels:** `feature`, `backlog`, `P3`
**Your item 7.** Parking lot of ideas not yet scoped, pull individual ones into their
own issues when you're ready to build them:
- Wake-on-LAN (turn the PC on remotely, not just sleep/lock it).
- Multi-monitor picker for the screen-mirror tab and for absolute-tap clicking.
- File transfer / drag-and-drop from phone to PC.
- "Party mode" — a second phone can join as a read-only viewer or co-controller
  (interesting for the presenter/joystick use case specifically).
- Per-app keyboard/hotkey profiles (different quick-phrase sets for e.g. coding vs.
  presenting).
- Notification mirroring (PC notifications shown on phone) — bigger scope, likely
  its own epic if pursued.

---

### Issue: Package as a real installable application
**Labels:** `packaging`, `infra`, `P2` *(bump to P1 once connection-flow + security items land)*
**Your item 8 (packaging half).** Turning `start_windows.bat` / `start_linux.sh` into
something a non-technical user double-clicks once, ever:
- **Windows**: package with PyInstaller into a single `.exe`, or go further with an
  Inno Setup installer that also handles the firewall-rule step from the P1 issue
  above, creates a Start Menu entry, and optionally sets up autostart.
- **Linux**: an AppImage or a `.deb` with a proper systemd user service (you already
  have `dex-controller.service` as a starting point).
- Either way: no visible terminal window for a "normal" run — pipe output to a log
  file instead, with a small tray icon (see below) for status/PIN display instead of
  a terminal banner.
- **Tray icon** showing connection status (idle/connected), current PIN, and a
  right-click "Quit" — replaces "leave the terminal window open."

**Acceptance criteria**
- A user can install and run this without opening a terminal at all.
- The PIN and connect URL are visible somewhere (tray icon tooltip/menu) without
  reading terminal scrollback.
