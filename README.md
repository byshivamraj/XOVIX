# XOVIX — Autonomous Open-Source Windows AI Assistant

> A blazing-fast, local-first, voice-controlled **Windows AI companion** powered by **3-API Genius Mode (`Gemini` + `Groq` + `DeepSeek`)**, **deterministic Hub Automations** (WhatsApp/Telegram/Discord messaging, **real XOVIX voice notes**, calls, and **instant YouTube autoplay**), **millisecond Windows UI Automation screen reading**, **Ask-Once / Remember-Forever memory**, a **sleek 3D XOVIX Neural Core & floating XOVIX Logo Mini-Avatar**, **12+ webcam hand gestures & Air Cursor**, **free Gemini 3.8 Studio + unlimited Edge-TTS Hindi/English voice**, and a **PIN-protected Worldwide Phone Remote with WebRTC H.264 + 30+ FPS DXCam WebSocket HD fallback**.

Works with **1, 2, or all 3 API keys** — zero credit card required to get started.

---

## Table of Contents

- [Why XOVIX?](#why-xovix)
- [Quick Install (Terminal)](#quick-install-terminal)
- [Install Using Claude Code (One-Paste Prompt)](#install-using-claude-code-one-paste-prompt)
- [API Keys & 3-API Genius Mode](#api-keys--3-api-genius-mode)
- [Complete Feature Guide](#complete-feature-guide)
- [Architecture](#architecture)
- [Building Standalone `Xovix.exe`](#building-standalone-xovixexe)
- [Security & Privacy](#security--privacy)
- [Troubleshooting](#troubleshooting)
- [Contributing & License](#contributing--license)

---

## Why XOVIX?

| Capability | XOVIX |
|---|---|
| **Reasoning** | **3-API Genius Council** runs Gemini + Groq (`openai/gpt-oss-120b` first, `qwen`/`20b` fallback) + DeepSeek with **`analysis` → `plan` → `verify`** planning and a fast **Critic Gate** |
| **AI Automate Engine** | **`control/automations.py`** executes verified 1-step `send_chat_message`, `send_voice_message`, `place_call`, `speak_on_call`, and **`play_youtube`** (fuzzy `Bhaijan` ↔ `Bhaijaan` matching + header checks + Hub ON/OFF enforcement) |
| **Talking Styles** | Distinct `Natural`, `Casual`, and `Short` modes with tailored prompt rules and temperatures |
| **Screen Control** | **Windows UI Automation (`control/ui_reader.py`)** reads real buttons/tabs/inputs, detects active app section (`Archived` / `Settings` / `#channel` / `Watch Page`), blocks junk clicks (`Subtitles`/`Mute`), + Gemini live-screenshot fallback |
| **Action Honesty** | Every `click` / `click_element` verifies real frame changes (`before_hash` vs `after_hash`); Critic Gate stops fake `"done"` replies; Hub tracks real `PENDING` / `RUNNING` / `RETRYING` / `COMPLETED` / `FAILED` statuses |
| **Self-Learning Memory** | **Ask-Once / Remember-Forever workflows**, mistake-avoidance rules, working-recipe reuse, and O(1) JSONL command archive |
| **Voice** | **Free Gemini 3.8 Studio TTS** (`Charon`, `Fenrir`, `Algenib`, `Aoede`) + **unlimited Free Edge-TTS** (`Brian`, `Prabhat`, `Neerja`, `Madhur`, `Swara`) with **Voice Lock** + direct `.mp3` voice-note synthesis |
| **Listening** | **Native `44100 Hz` mic capture + NumPy FFT speech-band filter** (cuts `<120–185 Hz` music bass & `>4200 Hz` hiss), **Groq Whisper Large v3**, `"Xovix"` wake word (EN/HI/Hinglish/Devanagari), **music auto-pause/duck**, and noise-safe **barge-in** |
| **Visual Identity & Mini-Avatar** | **Animated 3D metallic XOVIX Neural Core** (cyan→violet obsidian UI, 60 FPS GPU-instanced shards) + **floating XOVIX Logo Mini-Avatar** pinned via Win32 `HWND_TOPMOST` (auto-shows on minimize OR fullscreen apps!) |
| **Hand Gestures & Webcam** | Live webcam auto-detection + **`TEST` preview button** in Settings, **Air Cursor**, and **12+ 3D hand gestures** (Holo Hand, Galaxy, DNA Helix, Crown, Prism, Matrix Wave, Shield, Energy Flow, Holo Cube + Face Mesh, Plasma Sphere, Vortex, Supernova) |
| **Browser Smartness** | **Tab-reuse navigation (`Ctrl+L`)** across Brave/Chrome/Edge/Firefox/Opera instead of spamming new tabs |
| **Phone Remote** | **Matching XOVIX cyan→violet mobile UI**, **WebRTC H.264/VP8** (LAN/Tailscale) + automatic **30+ FPS DXCam WebSocket HD** fallback over 4G Cloudflare Quick Tunnel |
| **App Discovery & Safety** | Dynamic PC scanner (Start Apps + Uninstall Registry + Start Menu + Desktop `.lnk`/`.url`) with per-app **ON/OFF AI permission switches** |

---

## Quick Install (Terminal)

**Requirements:** Windows 10 / 11 (64-bit), Python **3.10–3.12**, optional webcam & microphone.

### Option A — One-Click Setup (Recommended)
```powershell
git clone https://github.com/byshivamraj/XOVIX.git
cd XOVIX
.\setup.bat
.\start_xovix.bat
```

### Option B — Manual Virtual Environment
```powershell
git clone https://github.com/byshivamraj/XOVIX.git
cd XOVIX
python -m venv venv
.\venv\Scripts\python.exe -m pip install --upgrade pip
.\venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\venv\Scripts\python.exe main.py
```

On first launch, **XOVIX Settings** opens automatically: enter your **Username**, an **optional local password**, and **at least 1 AI API key** (add all 3 to unlock **GENIUS 3-API** mode!).

---

## Install Using Claude Code (One-Paste Prompt)

```text
Clone https://github.com/byshivamraj/XOVIX.git into a clean folder on Windows,
verify Python 3.10-3.12 is installed, create a venv, install requirements.txt,
copy .env.example to .env if missing, run py_compile across all Python files
(excluding venv/build/dist), do NOT ask me to paste API keys into chat,
and launch .\start_xovix.bat so I can enter my keys securely in XOVIX Settings.
```

---

## API Keys & 3-API Genius Mode

XOVIX works with **any 1 key** — and unlocks parallel cross-checking with **2 or 3**:

| Provider | Key Prefix | Role | Where to Get |
|---|---|---|---|
| **Google Gemini** *(Recommended)* | `AIza...` | **Live screen vision**, multi-step GUI grounding, **Free Gemini 3.8 Studio Voice (EN + HI)** | https://aistudio.google.com/app/apikey |
| **Groq** *(Recommended)* | `gsk_...` | **Ultra-fast `~0.4s` chat/planning** + **Whisper Large v3** mic recognition (EN/HI/Hinglish) | https://console.groq.com/keys |
| **DeepSeek** *(Optional)* | `sk-...` | **Deep second-opinion reasoning** & edge-case verification inside 3-API Council | https://platform.deepseek.com/api_keys |

A built-in **API Key Guide PDF** (`ui/assets/Xovix_API_Key_Guide.pdf`) is accessible inside **Settings → PDF GUIDE**.

---

## Complete Feature Guide

### 1. AI Automate Engine (`control/automations.py`)
- **Direct YouTube Auto-Play (`play_youtube`)**: Resolves the top real `watch?v=` video in `<0.8s` with zero API key and starts playback in your existing browser tab — never stalls on search results or clicks subtitle buttons.
- **Verified Messaging (`send_chat_message`)**: Opens WhatsApp / Telegram / Discord, leaves wrong panes (`Archived` / `Settings`), fuzzy-matches repeated letters (`Bhaijan` ↔ `Bhaijaan`), blocks Discord `#public-channels`, falls back to WhatsApp `New chat`, **verifies the open chat header**, and sends.
- **Real XOVIX Voice Messages (`send_voice_message`)**: Synthesizes XOVIX's real voice directly to `.mp3` (without playing on your speakers) and attaches it via Windows `CF_HDROP` clipboard paste — **works out-of-the-box with zero extra drivers**!
- **Calls & Optional Live Call Speech (`place_call`, `speak_on_call`)**: Places calls via `Phone Link` (`tel:`) or WhatsApp / Telegram / Discord. To let XOVIX **speak live inside an active call mic**, install the free **VB-Audio Virtual Cable** driver once, reboot, and set `CABLE Output` as your call app's microphone — XOVIX auto-detects `CABLE Input` and displays live status inside **APPS & HUB**.

### 2. Whole-Screen Control (`control/ui_reader.py` + `control/os_actions.py`)
- **Millisecond UI Automation**: Reads real buttons, tabs, menus, links, and inputs (`[BTN] "Archived" @(22,394)`) across Electron, WebView2, Chrome, Brave, Edge, WhatsApp, Discord, Explorer, and Win32/UWP apps — invalidates cache automatically after clicks/typing/navigation.
- **Active-Section Awareness & Junk Guard**: Detects what window/pane is actually open (`WhatsApp Archived`, `YouTube Search Results`, `Discord #channel`, `VS Code`) before acting, blocks unrelated controls (`Subtitles/closed captions`, `Mute`, `Settings`), and checks browser fallback (`chrome` → open Brave/Edge/Firefox).
- **Click Verification & Smart Tab Reuse**: Every click checks `before_hash` vs `after_hash`; `open_url` reuses your active browser tab via `Ctrl+L`.

### 3. Ask-Once Memory & Mistake Avoidance (`memory/memory_manager.py`)
- **Permanent Workflows (`workflows`)**: Confirming a verified UI click (or answering XOVIX's one-time question) saves that workflow forever so XOVIX skips guessing next time.
- **Mistakes & Lessons**: Explicit corrections and failed actions persist locally in `memory/data/facts.json` (git-ignored).
- **Working Recipes & O(1) Command Archive**: Full command history appended to `memory/data/commands_log.jsonl`.

### 4. Dynamic App Detection & Per-App Permissions (`core/app_permissions.py`)
- Scans `Get-StartApps`, Windows Uninstall Registry, Start Menu, and Desktop `.lnk`/`.url` shortcuts with fuzzy matching (`"SK Launcher"` → `SKlauncher`, `"Anti Gravity"` → `Antigravity`).
- Toggle AI access per app inside **APPS & HUB → ALL APPS (ON/OFF)** — enforced across both OS control and Hub automations.

### 5. Music-Aware Listening & Barge-In (`voice/listener.py`)
- **Native Sample-Rate Capture + NumPy FFT Clarity Filter**: Captures at your mic's native rate (e.g. `44100 Hz`), attenuates music bass (`<120–185 Hz`) and hiss (`>4200 Hz`), applies gentle consonant pre-emphasis, resamples cleanly to `16 kHz`, and caps gain at `3.5×`.
- **Groq Whisper Large v3** (with Google `en-IN` fallback) and `6.0s` music-time command window so full sentences aren't chopped.
- **Wake Word (`"Xovix"`)**: Matches English, phonetic variants (`zovix`, `xobix`, `sovix`, `exovix`), and Devanagari (`ज़ोविक्स`, `एक्सोविक्स`, `जोविक्स`) anywhere in a sentence.
- **Auto-Pause or Duck on `"Xovix"`**: Pauses media cleanly (or ducks to `12%` and restores afterward) and opens an `8s` clean command window.
- **Balanced Barge-In**: Stops speech on real voice interruption without cutting replies on short background noise blips.

### 6. Locked Free Hindi & English Voice (`voice/speaker.py`)
- **Auto**, **Gemini 3.8 Studio TTS** (`Charon`, `Fenrir`, `Algenib`, `Aoede`), or **Free Edge-TTS** (`Brian`, `Prabhat`, `Neerja`, `Madhur`, `Swara`) with live English/Hindi test buttons, non-spammy amber fallback notices, and `synthesize_to_file()` for voice messages.

### 7. Floating XOVIX Logo Mini-Avatar (`control/mini_avatar.py`)
- Automatically appears when **minimized** **OR** when another app opens **maximized/fullscreen** over XOVIX (0.45s debounce), and hides again when you return to XOVIX.
- Features your glowing **XOVIX logo medallion**, rotating cyan/violet HUD arcs, reactive equalizer bars, status bubble, right-click menu, and **MIC / CMD / OPEN** dock, pinned with Win32 `WS_EX_TOPMOST | WS_EX_TOOLWINDOW`.

### 8. 3D XOVIX Neural Core, 5 Layouts & 12+ Hand Gestures (`ui/`, `control/finger_cursor.py`)
- **5 Complete UI Layouts**: `XOVIX`, `ASTRA`, `NEXUS`, `EMERALD`, `PLASMA`.
- **10 Interactive 3D Modes**: `CORE`, `XOVIX`, `GALAXY`, `PRISM`, `WINGS`, `HELIX`, `CROWN`, `MATRIX`, `SHIELD`, `NOVA`.
- **12+ Webcam Hand Gestures** (auto-CORS enabled for any PyWebView loopback port!):
  - **1 Hand:** Open = Holo Hand • ☝ = Galaxy • ✌ = DNA Helix • 👍 = Crown • 👌 = Prism Core • 🤘 = Matrix Wave • 3 Fingers = Aegis Shield • ✊ = Core
  - **2 Hands:** Open = Energy Flow • ☝☝ = Holo Cube + Face Mesh • ✌✌ = Vortex • 👌👌 = Plasma Sphere • ✊✊ = Supernova
- Live webcam auto-detection + **`TEST`** preview right inside **Settings → Webcam**.

### 9. Scheduled Hub Automations (`core/personal_hub.py`)
- Natural scheduling (*"at 3:10 send hi and a voice message to Bhaijaan on WhatsApp"*, *"tomorrow 6pm remind me..."*, *"in 15 min..."*, *"parso 7 baje..."*) with hallucination-proof `create_reminder` enforcement, automatic `6s` retry on failure, real status badges (`PENDING` / `RUNNING` / `RETRYING` / `COMPLETED` / `FAILED`), and live **Voice/Call Mic** status.

### 10. Auto-Update System (`core/updater.py` + `version.json`)
- Checks `https://raw.githubusercontent.com/byshivamraj/xovix/main/version.json` and **GitHub Releases** automatically on startup (disable check via `AUTO_CHECK_UPDATES=false`) or manually inside **Settings → Voice & Style → CHECK**.
- **Source / Git users**: safely runs `git pull --ff-only` (and `pip install -r requirements.txt` if changed) — refuses to overwrite uncommitted local edits.
- **ZIP download users**: updates safe code/UI files from GitHub while strictly preserving `.env`, `user_config.json`, `memory/data/`, and `venv/`.
- **Standalone `Xovix.exe` users**: downloads the matching `Xovix.exe` asset from GitHub Releases (HTTPS GitHub allowlist + optional SHA-256 verification), keeps `Xovix.exe.bak`, swaps safely after exit, and relaunches.

### 11. Worldwide XOVIX Phone Remote (`control/webrtc_remote.py`, `ui/remote.html`)
- Rotatable 6-digit PIN (`X-Xovix-Token` / `xovix_token`), QR pairing, one-click Cloudflare Quick Tunnel (`Enable Worldwide`), WebRTC H.264/VP8 + 30+ FPS DXCam WebSocket HD fallback, silky `3.0×` cursor pad, fullscreen mode, keypad, monitor switcher, and keep-awake.

---

## Architecture

```mermaid
flowchart TD
    UI["Desktop HUD (PyWebView + Three.js XOVIX Core)"] --> MAIN["main.py (API + HTTP/WS/WebRTC Server)"]
    AVATAR["control/mini_avatar.py (Win32 Topmost XOVIX Logo)"] --> MAIN
    PHONE["ui/remote.html (XOVIX Mobile WebRTC/WS Client)"] --> MAIN
    MIC["voice/listener.py (Whisper v3 + Xovix Wake + Barge-In)"] --> MAIN
    MAIN --> SPK["voice/speaker.py (Gemini 3.8 TTS + Locked Edge-TTS)"]
    MAIN --> AGENT["core/agent_loop.py (Verify + Reminder Guard + Ask-Once)"]
    AGENT --> BRAIN["core/brain.py (3-API Genius Council + Tone Styles)"]
    AGENT --> MEM["memory/memory_manager.py (facts.json + JSONL)"]
    AGENT --> UIA["control/ui_reader.py (Windows UI Automation)"]
    AGENT --> OS["control/os_actions.py (Fuzzy Apps + Tab Reuse + YT AutoPlay)"]
    AGENT --> AUTO["control/automations.py (Chat / Voice Note / Calls / VB-Cable)"]
    AGENT --> VIS["control/screen_vision.py (DXCam/mss Capture)"]
    MAIN --> CAM["control/finger_cursor.py (MediaPipe Hand/Cursor + Test)"]
    MAIN --> HUB["core/personal_hub.py (Scheduled Hub + Status Tracking)"]
    MAIN --> RTC["control/webrtc_remote.py (aiortc H.264/VP8)"]
```

---

## Building Standalone `Xovix.exe`

```powershell
.\venv\Scripts\python.exe -m pip install pyinstaller
.\venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed `
  --name Xovix --icon "ui/assets/xovix.ico" `
  --add-data "ui;ui" --add-data "version.json;." --add-data "memory/data/.gitkeep;memory/data" `
  --collect-all mediapipe --collect-all edge_tts --collect-all comtypes `
  --distpath "." main.py
```

This embeds `ui/assets/xovix.ico`, `ui/`, and `memory/data/.gitkeep` — it **never** bundles your private `.env` or `memory/data/*.json` files. (`*.spec` and `*.exe` are git-ignored so the repository stays lightweight.)

---

## Security & Privacy

- API keys stay inside local `.env`; memory/history/permissions stay in `memory/data/*.json` / `*.jsonl` (git-ignored and excluded from EXE builds).
- Phone Remote requires a 6-digit pairing PIN with strict loopback/same-host CORS (no wildcard `*`).
- Destructive PowerShell commands and writes into Windows `Startup` / system directories or `.exe`/`.dll` binaries are blocked.
- See [SECURITY.md](SECURITY.md) for full details.

---

## Troubleshooting

- **Voice hits rate limit (`429`)**: Gemini free TTS pauses for `60s` and speaks via your locked Edge-TTS voice with a subtle amber notice. Switch **Voice Engine → Free Edge-TTS** for unlimited instant replies.
- **Phone Remote over 4G**: WebRTC H.264 works on LAN/Tailscale; over Cloudflare Quick Tunnel it stays smoothly on DXCam WebSocket HD.
- **Webcam / Hand Tracking**: Open **Settings → Webcam → TEST** to verify your camera index and preview live.
- **Mini-Avatar over games**: Stays pinned above normal, maximized, and borderless apps. Exclusive-fullscreen DirectX games require Borderless Windowed mode.

---

## Contributing & License

Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).
Licensed under the **MIT License** — see [LICENSE](LICENSE).
