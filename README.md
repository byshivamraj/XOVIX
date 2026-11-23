# DIABLO AI — Autonomous PC Agent

An elite, fully autonomous Windows AI assistant with multi-engine intelligence (Google Gemini + DeepSeek + Groq), real-time screen automation, code generation, Hindi & English natural voice accents, phone remote control, and air gesture controls.

---

## ⚡ Core Capabilities

- **Standalone Single PC Executable**: Ready-to-run desktop application directly located at `DiabloAI.exe`. Zero batch files, zero console popup windows. Just double-click to launch.
- **Phone Remote Web Controller**: Control Diablo from your mobile phone over Wi-Fi. Click `PHONE` on the deck, scan the QR code with your phone camera, and access a mobile touch trackpad, voice microphone, scroll buttons, and live AI responses.
- **No Prefix Commands**: Talks and acts naturally. No need for `/open`, `command:`, or preset syntax.
- **Triple AI Engine Setup**:
  - **Google Gemini**: High-speed screen vision, tab closing, and OS automation.
  - **DeepSeek**: Deep reasoning, complex problem solving, and raw intelligence.
  - **Groq LPU**: Sub-200ms ultra-fast inference, handling unrestricted queries and instant failover.
  - Automatic cross-engine failover: if one engine encounters a rate limit or spike, the other takes over instantly with zero downtime.
- **Bilingual Voice with Native Accent Switching**:
  - **English**: Deep, commanding persona voiced via `en-US-ChristopherNeural`.
  - **Hindi & Hinglish**: Speaks authentic Hindi/Hinglish with a native Indian male accent via `hi-IN-MadhurNeural` automatically whenever addressed in Hindi.
  - Strict single-language discipline: Never repeats answers bilingually.
  - Silent utility actions: scrolling and window navigation are performed quickly and silently without repetitive verbal chatter.
- **Autonomous Operating System & Screen Control**:
  - **Live Screen Vision**: Reads, analyzes, and inspects active Windows displays.
  - **Tab & Window Control**: Closes tabs (`Ctrl+W`), closes applications (`Alt+F4`), minimizes windows (`Win+D`).
  - **Multi-Step App Tasks**: Opens native Windows apps (e.g. WhatsApp Desktop, Spotify, Notepad, Chrome), waits for the window to load, searches contacts or terms, types messages, and completes compound workflows autonomously without blind clicking.
  - **Code Generation & File Creation**: Writes complete, production-ready code in Python, JavaScript, HTML, C++, etc., and saves scripts directly to your Desktop or project workspace.
- **Persistent Long-Term Memory**:
  - Remembers your identity, preferences, known contacts, and past commands across sessions in `memory/data/`.
- **Air Cursor & Gesture Control**:
  - MediaPipe-powered real-time finger cursor tracking and 3D devil face visualizer.
- **Silent Windows Boot Autostart**:
  - Click `BOOT: ON` on the control deck to have Diablo launch silently in the background on PC startup.

---

## 🖥️ Running the PC App

Simply double-click:
```
DiabloAI.exe
```
right in the `DIABLO_AI` folder. No `.bat` files or terminal commands needed.

---

## 📱 Phone Remote Setup
1. Launch `DiabloAI.exe`.
2. Click the **PHONE** button on the bottom-left control deck.
3. A QR code and local network URL (`http://<PC-IP>:8765/remote`) will appear.
4. Scan the QR code on your mobile phone (ensure phone and PC are on the same Wi-Fi).
5. You can now use your phone as a voice mic, touchpad, and remote control for Diablo.

---

## 🛠️ Running from Source (Development)

```powershell
cd DIABLO_AI
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

---

## 📁 Git Upload Ready

The repository is pre-configured with `.gitignore` to keep your commits lightweight (<5MB):
- Large build files (`DiabloAI.exe`, `build/`, `dist/`, `*.spec`) are ignored.
- Virtual environments (`venv/`) are ignored.
- Personal secrets (`.env`) and private logs are ignored.

### Push to GitHub:
```powershell
git add .
git commit -m "feat: complete Diablo AI standalone executable with phone remote and multi-engine intelligence"
git branch -M main
git remote add origin https://github.com/<YOUR_USERNAME>/<YOUR_REPO_NAME>.git
git push -u origin main
```
