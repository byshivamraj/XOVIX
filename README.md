# DIABLO AI — Autonomous Open-Source Windows Desktop Agent

> A blazing-fast, local-first, voice-controlled **Windows AI companion** powered by **3-API Genius Mode (`Gemini` + `Groq` + `DeepSeek`)**, **millisecond Windows UI Automation screen reading**, **Ask-Once / Remember-Forever memory**, **realistic 3D always-on-top Mini-Avatar**, **10+ webcam hand gestures & Air Cursor**, **free Gemini 3.8 Studio + unlimited Edge-TTS Hindi/English voice**, and a **PIN-protected Worldwide Phone Remote with WebRTC H.264 + 30+ FPS DXCam WebSocket HD fallback**.

Works with **1, 2, or all 3 API keys** — zero credit card required to get started.

---

## Table of Contents

- [Why Diablo AI?](#why-diablo-ai)
- [Quick Install (Terminal)](#quick-install-terminal)
- [Install Using Claude Code (One-Paste Prompt)](#install-using-claude-code-one-paste-prompt)
- [API Keys & 3-API Genius Mode](#api-keys--3-api-genius-mode)
- [Complete Feature Guide](#complete-feature-guide)
- [Architecture](#architecture)
- [Building Standalone `DiabloAI.exe`](#building-standalone-diabloaiexe)
- [Security & Privacy](#security--privacy)
- [Troubleshooting](#troubleshooting)
- [Contributing & License](#contributing--license)

---

## Why Diablo AI?

| Capability | Diablo AI |
|---|---|
| **Reasoning** | **3-API Genius Council** runs Gemini + Groq + DeepSeek in parallel on hard/GUI/multi-step tasks; single-engine fast path (`~0.5–0.8s`) for routine commands |
| **Screen Control** | **Windows UI Automation (`control/ui_reader.py`)** reads real buttons/tabs/inputs with normalized `(0..1000)` coords + `click_element` + Gemini live-screenshot vision fallback |
| **Action Honesty** | Every `click` / `click_element` verifies real frame changes (`before_hash` vs `after_hash`) — never fakes `"Opening..."` when a click did nothing |
| **Self-Learning Memory** | **Ask-Once / Remember-Forever workflows**, mistake-avoidance rules, working-recipe reuse, and O(1) JSONL command archive |
| **Voice** | **Free Gemini 3.8 Studio TTS** (`Charon`, `Fenrir`, `Algenib`, `Aoede`) + **unlimited Free Edge-TTS** (`Brian`, `Prabhat`, `Neerja`, `Madhur`, `Swara`) with **Voice Lock** |
| **Listening** | **Groq Whisper Large v3**, PCM gain normalization, English/Hindi/Hinglish/Devanagari wake word, **music auto-pause/duck**, and **instant barge-in while speaking** |
| **Floating Companion** | **3D heightmap-shaded realistic skull Mini-Avatar** pinned above apps via Win32 `HWND_TOPMOST` + `WS_EX_TOOLWINDOW` |
| **Browser Smartness** | **Tab-reuse navigation (`Ctrl+L`)** across Brave/Chrome/Edge/Firefox/Opera instead of spamming new tabs |
| **Phone Remote** | **WebRTC H.264/VP8** (LAN/Tailscale) + automatic **30+ FPS DXCam WebSocket HD** fallback over 4G Cloudflare Quick Tunnel |
| **App Discovery & Safety** | Dynamic PC scanner (Start Apps + Uninstall Registry + Start Menu + Desktop `.lnk`/`.url`) with per-app **ON/OFF AI permission switches** |

---

## Quick Install (Terminal)

**Requirements:** Windows 10 / 11 (64-bit), Python **3.10–3.12**, optional webcam & microphone.

### Option A — One-Click Setup (Recommended)
```powershell
git clone https://github.com/byshivamraj/DIABLO_AI.git
cd DIABLO_AI
.\setup.bat
.\start_diablo.bat
```

### Option B — Manual Virtual Environment
```powershell
git clone https://github.com/byshivamraj/DIABLO_AI.git
cd DIABLO_AI
python -m venv venv
.\venv\Scripts\python.exe -m pip install --upgrade pip
.\venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\venv\Scripts\python.exe main.py
```

On first launch, **Settings** opens automatically: enter your **Username**, an **optional local password**, and **at least 1 AI API key** (add all 3 to unlock **GENIUS 3-API** mode!).

---

## Install Using Claude Code (One-Paste Prompt)

Paste this directly into **Claude Code** (or any coding agent with shell access):

```text
Clone https://github.com/byshivamraj/DIABLO_AI.git into a clean folder on Windows,
verify Python 3.10-3.12 is installed, create a venv, install requirements.txt,
copy .env.example to .env if missing, run py_compile across all Python files
(excluding venv/build/dist), do NOT ask me to paste API keys into chat,
and launch .\start_diablo.bat so I can enter my keys securely in the app Settings UI.
```

---

## API Keys & 3-API Genius Mode

Diablo AI works with **any 1 key** — and gets dramatically smarter when you add **2 or 3**:

| Provider | Key Prefix | Role | Where to Get |
|---|---|---|---|
| **Google Gemini** *(Recommended)* | `AIza...` | **Live screen vision**, multi-step GUI grounding, **Free Gemini 3.8 Studio Voice (EN + HI)** | https://aistudio.google.com/app/apikey |
| **Groq** *(Recommended)* | `gsk_...` | **Ultra-fast `~0.5s` chat/planning** + **Whisper Large v3** mic recognition (EN/HI/Hinglish) | https://console.groq.com/keys |
| **DeepSeek** *(Optional)* | `sk-...` | **Deep second-opinion reasoning** & edge-case verification inside 3-API Council | https://platform.deepseek.com/api_keys |

### How Thinking Tiers Work Automatically
- **1 key (`SINGLE`)**: Runs fast on your configured provider.
- **2 keys (`DUAL 2-API`)**: Fast single engine for simple actions (`volume`, `open_app`); parallel cross-check on complex/multi-step/GUI tasks.
- **3 keys (`GENIUS 3-API`)**:
  - **Routine commands** stay instant (`~0.5–0.8s`) via Groq.
  - **Complex, multi-step, screen-GUI, error-solving & retry tasks** run **Gemini + Groq + DeepSeek in parallel** (bounded `6.0s` budget), cross-checking `LIVE UI ELEMENTS`, live screenshots, `MATCHED_INSTALLED_APPS`, `LEARNED WORKFLOWS`, and `PAST MISTAKES` to pick the highest-accuracy, fewest-step plan!

A built-in **API Key Guide PDF** (`ui/assets/Diablo_AI_API_Key_Guide.pdf`) is accessible right inside **Settings → PDF GUIDE**.

---

## Complete Feature Guide

### 1. Whole-Screen Control (`control/ui_reader.py` + `control/os_actions.py`)
- **Millisecond UI Automation**: Reads real buttons, tabs, menus, links, and input boxes (`[BTN] "Archived" @(22,394)`) across Electron, WebView2, Chrome, Brave, Edge, WhatsApp, Discord, Explorer, and Win32/UWP apps — cached per window (`<1ms` warm hits!) and pre-warmed automatically whenever you switch apps.
- **`click_element` Action**: Clicks buttons by exact/fuzzy label instead of guessing pixels.
- **Visual Fallback**: Gemini live-screenshot analysis (`960px`) handles canvas/game/custom UIs that don't expose accessibility labels.
- **Click Verification**: Every click compares `before_hash` vs `after_hash`; unchanged screens trigger retries or honest failure messages — never fake success.
- **Smart Tab Reuse**: `open_url` detects your most recently used open browser by executable name (`brave.exe`, `chrome.exe`, `msedge.exe`, `firefox.exe`, `opera.exe`, `vivaldi.exe`, `arc.exe`) and navigates inside the **same tab** via `Ctrl+L` (preserving clipboard). Only opens a new tab if no browser is running or you explicitly ask for one.
- **Strict Chat/DM Guard**: For Discord/WhatsApp/Telegram messages or calls, Diablo searches first without pressing `Enter` blindly, verifies the exact DM/header on the live screenshot, and only then sends.

### 2. Ask-Once Memory & Mistake Avoidance (`memory/memory_manager.py`)
- **Permanent Workflows (`workflows`)**: When Diablo isn't sure how to perform a task in an app (or fails twice), it asks **one short question**. Your reply is saved forever for that `(app, goal)` pair and executed directly next time without asking again.
- **Mistakes & Lessons**: Explicit corrections (`"I said..."`, `"from next time..."`, `"remember this..."`, `"yaad rakh..."`) and failed actions persist in `memory/data/facts.json` (never committed to Git).
- **Working Recipes**: Proven successful action sequences are stored and recalled automatically (poisoned/correction turns are excluded).
- **O(1) Command Archive**: Full execution log appended to `memory/data/commands_log.jsonl`.
- Inspect or delete any mistake, lesson, or recipe anytime in **APPS & HUB → LEARNED BRAIN**.

### 3. Dynamic App Detection & Per-App ON/OFF Permissions (`core/app_permissions.py`)
- **Zero hardcoded app lists**: Scans `Get-StartApps`, Windows Uninstall Registry (`DisplayIcon` executables), Start Menu, and Desktop `.lnk` / `.url` (Steam/Epic game) shortcuts.
- **Normalized + Fuzzy Matching**: Handles spaces, punctuation, and minor speech typos (`"SK Launcher"` / `"Ski Launcher"` → `SKlauncher`, `"Anti Gravity"` → `Antigravity`, `"dev c++"` → `Dev-C++`).
- **App-First Rule**: Checks `MATCHED_INSTALLED_APPS` before ever touching a web browser.
- **Per-App Access Control**: Open **APPS & HUB → ALL APPS (ON/OFF)** to toggle which installed apps Diablo is allowed to touch (or use `ALL ON` / `ALL OFF`).

### 4. Music-Aware Listening & Instant Barge-In (`voice/listener.py`)
- **Groq Whisper Large v3** (`whisper-large-v3`) with automatic **PCM peak gain normalization** (up to `6×`) for clear English, Hindi, and Hinglish accuracy, plus Google `en-IN` fallback.
- **Wake Word Anywhere (EN + Hinglish + Devanagari)**: Matches `Diablo`, phonetic typos (`dyablo`, `dablo`, etc.), and Devanagari (`डायब्लो`, `दियाब्लो`, `डियाब्लो`) **even mid-sentence**, stripping song lyrics before the wake word.
- **Auto-Pause or Duck on `"Diablo"`**: Taps Windows Play/Pause (`VK_MEDIA_PLAY_PAUSE`) when audio is playing; if a player ignores media keys, temporarily ducks volume to `12%` and restores it cleanly afterward (skips pre-toggle when your command already controls media/volume so it never double-toggles!).
- **Clean `8s` Command Window**: Saying `"Diablo"` alone pauses/ducks the song and listens cleanly without needing `"Diablo"` again.
- **Instant Barge-In**: Lowered speech trigger + `0.18s` post-speech guard + `72%` semantic self-echo filter with command-word overrides (`open`, `close`, `stop`, `wait`, `no`, `nahi`, etc.) so speaking stops Diablo immediately and captures your new command.
- **Wake-Word Mode**: Toggle **`WAKE: ON/OFF`** in the left dock (or Settings) to ignore background chatter.

### 5. Locked Free Hindi & English Voice (`voice/speaker.py`)
- **Zero paid voice API required!**
- **Voice Engines** (`Settings → Voice & Style`):
  - **Auto**: Uses Gemini 3.8 Studio TTS when available, falls back to your selected Edge-TTS voice with a `60s` cooldown + clear toast notification if Google's free `429` limit triggers.
  - **Gemini 3.8 Studio TTS**: Uses your existing Gemini key (`gemini-3.8-flash-lite-tts` fast / `gemini-3.8-flash-tts` ultra quality) with 4 distinct curated voices (`Charon`, `Fenrir`, `Algenib`, `Aoede`).
  - **Free Edge-TTS (Unlimited & Fastest)**: English (`Brian`, `Prabhat`, `Neerja`) and Hindi (`Madhur`, `Swara`) — retries your exact chosen voice before ever falling back, and uses strict Hindi-ratio detection so casual words (`"Done bhai"`) never swap voices unexpectedly.
- Live **TEST ENGLISH** / **TEST HINDI** preview buttons directly test unsaved settings.

### 6. Realistic 3D Mini-Avatar (`control/mini_avatar.py`)
- Minimize Diablo (or click **`MINI AVATAR`**) to spawn a sleek, draggable, always-on-top obsidian medallion featuring a **NumPy heightmap + Blinn-Phong normal-shaded 3D skull** with keratin-ribbed curved horns, deep recessed glowing eyes, blinking, dynamic equalizer bars below the jaw, live speech bubble, right-click menu, and vector **Mic / Keyboard / Restore** pill dock.
- Enforces native Win32 **`WS_EX_TOPMOST | WS_EX_TOOLWINDOW`** + periodic **`SetWindowPos(HWND_TOPMOST, ..., SWP_NOACTIVATE)`** + `SW_SHOWNOACTIVATE` recovery so it stays visible above normal, maximized, and borderless apps and recovers from `Win+D`.
- *(Note: Exclusive-fullscreen DirectX games still draw above `HWND_TOPMOST` per Windows design.)*

### 7. 3D Core, 5 Full Layouts & 10+ Hand Gestures (`ui/`, `control/finger_cursor.py`)
- **5 Complete UI Layouts**: `ABYSS`, `CYBER`, `OBSIDIAN`, `EMERALD`, `INFERNO` (persisted automatically across restarts).
- **9 Interactive 3D Structures**: `SKULL`, `TEXT`, `VORTEX`, `ORB`, `WINGS`, `DNA`, `CROWN`, `SIGIL`, `SHIELD`.
- **Dedicated Air Cursor** (`320×240`, single-hand tracker) & **Hand Gesture Cam** (`448×336`, 2-hand + lazy FaceMesh):
  - **1 Hand:** Open = Swords mimic hand • ✌ = DNA • 👍 = Crown • 🤘 = Sigil • 3 Fingers = Shield
  - **2 Hands:** Open = Water • ☝☝ = Cube + Face • ✌✌ = Vortex • 👌👌 = Orb • ✊ = Skull

### 8. Scheduled Memory (`core/personal_hub.py`)
- Just tell Diablo naturally (e.g., *"at 6pm open Gmail and mail Rahul hi"* or *"tomorrow 9am remind me to call mom"*).
- Tasks appear in **APPS & HUB → SCHEDULED MEMORY** and trigger automatically on time (with optional auto-run commands).

### 9. Worldwide Phone Remote + Live Screen Share (`control/webrtc_remote.py`, `control/screen_vision.py`, `ui/remote.html`)
- **Protected by a rotatable 6-digit Pairing PIN** (`REMOTE` button shows QR code + LAN/Tailscale/Tunnel URLs).
- **WebRTC H.264/VP8** (`aiortc` + `av`) over LAN Wi-Fi / Tailscale / direct IP.
- **Automatic Fallback to 30+ FPS DXCam WebSocket HD** (`1280px` JPEG via DXGI GPU capture, auto-released on disconnect for `0%` idle GPU) over strict 4G/Cloudflare NAT.
- **Worldwide Access (km away)**: One-click **Enable Worldwide** launches an encrypted Cloudflare Quick Tunnel (`cloudflared.exe` auto-downloaded into git-ignored `tools/`).
- Clean low-lag phone UI with smooth `3.0×` cursor pad (`1.4×–5.0×` sensitivity), touch-to-click, double-tap, hold right-click, fullscreen mode, keypad, monitor switcher, and keep-awake during active sessions.

### 10. Reliable Auto-Boot Control (`control/autostart.py`)
- **`BOOT: ON/OFF`** manages Windows `HKCU\...\Run` Registry entries, Startup folder shortcuts, and legacy scheduled tasks together so turning it OFF truly disables auto-start.

---

## Architecture

```mermaid
flowchart TD
    UI["Desktop HUD (PyWebView + Three.js)"] --> MAIN["main.py (API + HTTP/WS/WebRTC Server)"]
    AVATAR["control/mini_avatar.py (Win32 Topmost Tk Skull)"] --> MAIN
    PHONE["ui/remote.html (Mobile WebRTC/WS Client)"] --> MAIN
    MIC["voice/listener.py (Whisper v3 + Music Wake + Barge-In)"] --> MAIN
    MAIN --> SPK["voice/speaker.py (Gemini 3.8 TTS + Locked Edge-TTS)"]
    MAIN --> AGENT["core/agent_loop.py (Verify + Ask-Once + Recipes)"]
    AGENT --> BRAIN["core/brain.py (3-API Genius Council: Gemini/Groq/DeepSeek)"]
    AGENT --> MEM["memory/memory_manager.py (facts.json + JSONL)"]
    AGENT --> UIA["control/ui_reader.py (Windows UI Automation)"]
    AGENT --> OS["control/os_actions.py (Fuzzy Apps + Tab Reuse + Media Duck)"]
    AGENT --> VIS["control/screen_vision.py (DXCam/mss Capture)"]
    MAIN --> CAM["control/finger_cursor.py (MediaPipe Hand/Cursor)"]
    MAIN --> HUB["core/personal_hub.py (Scheduled Memory)"]
    MAIN --> RTC["control/webrtc_remote.py (aiortc H.264/VP8)"]
```

---

## Building Standalone `DiabloAI.exe`

```powershell
.\venv\Scripts\python.exe -m pip install pyinstaller
.\venv\Scripts\python.exe -m PyInstaller --noconfirm DiabloAI.spec --distpath "."
```

`DiabloAI.spec` packs only the app code, `ui/`, and `memory/data/.gitkeep` — it **never** bundles your private `.env` or `memory/data/*.json` files. Frozen builds always load their own bundled `ui/` first to prevent UI/backend version mismatches.

---

## Security & Privacy

- API keys stay inside your local `.env`; personal history, mistakes, workflows, and permissions stay in `memory/data/*.json` / `*.jsonl` (all excluded by `.gitignore`).
- Remote endpoints enforce **6-digit PIN authentication** and **restricted CORS** (no wildcard `*`).
- Destructive PowerShell commands and writes into Windows `Startup` / system directories or `.exe`/`.dll` binaries are blocked.
- High-impact actions (emails/calls) require confirmation; per-app **ON/OFF** switches block AI interaction with disabled apps.
- See [SECURITY.md](SECURITY.md) for full details.

---

## Troubleshooting

- **Voice hits rate limit (`429`)**: Gemini's free TTS allows ~3 calls/min; Diablo pauses Gemini TTS for `60s` and uses your selected Edge-TTS voice with a notice. Switch **Voice Engine → Free Edge-TTS** for unlimited consistent fast replies.
- **Phone Remote over 4G**: WebRTC H.264 engages directly on LAN/Tailscale; over strict cellular NAT / Cloudflare Quick Tunnel (UDP blocked), `remote.html` automatically stays on the DXCam WebSocket HD stream.
- **Windows Lock Screen (`Win+L`)**: Regular Windows apps cannot bypass or type passwords into Windows' isolated Secure Desktop (`LogonUI.exe`). Diablo uses `SetThreadExecutionState` keep-awake during active Remote sessions so your PC doesn't auto-sleep.
- **Mini-Avatar over games**: Stays pinned above normal, maximized, and borderless apps. Exclusive-fullscreen DirectX games require switching the game to Borderless Windowed for overlays to draw on top.
- **Mic deaf during music**: Turn **`MIC: ON`**, say **`"Diablo"`** — Diablo automatically pauses (or ducks to `12%`) active media and opens an `8s` clean command window.

---

## Contributing & License

Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).
Licensed under the **MIT License** — see [LICENSE](LICENSE).
