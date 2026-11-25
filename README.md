# DIABLO AI — Autonomous PC Agent

An elite, fully autonomous Windows AI assistant powered by **Google Gemini + Groq LPU + DeepSeek** with live screen vision, native MediaPipe 3D sword gestures, desktop Air Cursor, mobile QR remote control, English/Hindi natural voice, and self-improving command memory.

---

## Key Capabilities

- **Zero Prefix Commands & Full Autonomy**: Speak or type naturally in English or Hindi/Hinglish with crisp Groq `whisper-large-v3-turbo` voice transcription (plus Google Web Speech fallback), anti-phantom ambient calibration, and speaker/music-bleed filtering (`Diablo ...` wake protection when music plays).
- **Real-Time Voice Barge-In & Instant Interruption**: Speaking at any time immediately stops active speech and cancels ongoing multi-step tasks so Diablo listens cleanly to your newest command.
- **Triple AI Engine with Smart Failover**:
  - **Google Gemini (`gemini-3.5-flash-lite`, `gemini-2.5-flash`, `gemini-3.5-flash`)**: Live screen vision, coordinate clicking & verified multi-step OS automation with crash/failure verification.
  - **Groq LPU (`qwen/qwen3.8-27b`, `gpt-oss-120b`, `gpt-oss-20b`)**: Sub-second chat, utility control, uncensored/18+ support, and fast failover.
  - **DeepSeek**: Reasoning fallback.
- **Built-In Login API Setup Guide & PDF**: Click **PDF GUIDE** right on the Login/Settings modal to view step-by-step instructions for Gemini, DeepSeek & Groq with safe external browser portal links (never traps the app window), security warnings, external PDF viewer launch, and download to `Downloads`.
- **Native Windows System Sound & Media Controls**: Set exact master volume (`0–100%`), adjust volume up/down, mute/unmute, open Sound Settings/Volume Mixer, adjust brightness, and trigger hardware media playback controls via Windows Core Audio APIs.
- **PC App Inspection & Missing-App Logic**: Inspects installed Windows Store/UWP, Start Menu, and registry apps before launching—verifying actual window spawn and never reporting `"Done"` on crashed/failed launches.
- **Native 3D Sword Hand Controls (`CAM: ON`)**:
  - **1 Hand Open**: 3D swords copy your exact hand & finger skeleton (`HAND MIMIC`).
  - **2 Hands Open**: Real fluid liquid waves, currents, and dual-hand splash wakes (`WATER FLOW`).
  - **2 Hands Pointing (Index Up)**: Interactive 3D Square/Cube frame sensing your live **3D Face Mesh inside the square** (`TWO HAND SQUARE`).
  - **2 Hands Peace Sign (V + V)**: Spinning 3D Vortex (`TWO HAND VORTEX`).
  - **2 Hands Pinch (Thumb + Index)**: Dynamic 3D Energy Sphere (`TWO HAND SPHERE`).
  - **Closed Fist**: Summons Diablo's 3D Devil Face (`DEVIL FACE`).
- **Desktop Air Cursor (`CURSOR: ON`)**: Whole-screen low-latency One-Euro filtered hand cursor with pinch click freeze, Left Click/Drag, Right Click, Scroll, and Fist Lock.
- **Abyssal Telemetry HUD**: Local zero-lag Three.js engine (`ui/js/three.min.js`), rotating occult sigil ring, live neural ECG/spectral graph, and subtle CRT scanlines.
- **Offline QR Phone Remote (`PHONE`)**: Locally generated QR code (`http://<PC-IP>:8765/remote`) with coalesced trackpad mouse, keyboard dictation / PC mic toggle, quick volume keys, chat commands, and live HUD sync.
- **Self-Improving Memory**: Permanently archives every executed command and learns contacts, app availability, workflow lessons, and user corrections automatically.

---

## Running `DiabloAI.exe` (PC Standalone App)

Simply double-click `DiabloAI.exe` in `DIABLO_AI` (no `.bat` files required). On first launch, enter your operator name and API keys to unlock.

---

## Running from Source & Building `DiabloAI.exe`

```powershell
cd DIABLO_AI
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python main.py
```

To compile the single standalone executable with bundled UI/PDF guide, MediaPipe models, CA certs, Core Audio COM, and QR assets:

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --onefile --windowed --add-data "ui;ui" --add-data "memory/data;memory/data" --collect-all mediapipe --collect-data certifi --hidden-import qrcode --hidden-import qrcode.image.pil --hidden-import comtypes --hidden-import win32gui --hidden-import win32con --hidden-import win32api --hidden-import win32com --hidden-import pyttsx3.drivers --hidden-import pyttsx3.drivers.sapi5 --exclude-module jax --exclude-module jaxlib --exclude-module scipy --exclude-module torch --exclude-module tkinter --exclude-module pocketsphinx --name "DiabloAI" --distpath "." main.py
```

---

## Git Upload Ready

`.gitignore` excludes all large binaries (`*.exe`, `build/`, `dist/`, `*.spec`), virtual environments (`venv/`), secrets (`.env`), caches (`__pycache__/`), and personal memory logs (`memory/data/*.json`) so only the clean application source code and `README.md` are committed to Git:

```powershell
git add .
git commit -m "Diablo AI standalone release"
git branch -M main
git remote add origin https://github.com/<YOUR_USERNAME>/<YOUR_REPO_NAME>.git
git push -u origin main
```
