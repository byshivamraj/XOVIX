# DIABLO AI — Autonomous PC Agent

An elite, fully autonomous Windows AI assistant with multi-engine intelligence (Google Gemini + DeepSeek + Groq), real-time screen automation, code generation, Hindi & English natural voice accents, and air gesture controls.

---

## ⚡ Core Capabilities

- **Standalone PC Executable**: Ready-to-run desktop application (`dist\DiabloAI\DiabloAI.exe` or double-click `Diablo_AI.bat`). No command prompt needed.
- **No Prefix Commands**: Talks and acts naturally. No need for `/open`, `command:`, or preset syntax.
- **Triple AI Engine Setup**:
  - **Google Gemini**: High-speed screen vision, tab closing, and OS automation.
  - **DeepSeek**: Deep reasoning, complex problem solving, and raw intelligence.
  - **Groq LPU**: Sub-400ms ultra-fast inference, handling unrestricted queries and instant failover.
  - Automatic cross-engine failover: if one engine encounters a rate limit or spike, the other takes over instantly with zero downtime.
- **Bilingual Voice with Native Accent Switching**:
  - **English**: Deep, commanding persona voiced via `en-US-ChristopherNeural`.
  - **Hindi & Hinglish**: Speaks authentic Hindi/Hinglish with a native Indian male accent via `hi-IN-MadhurNeural` automatically whenever addressed in Hindi.
  - Strict single-language discipline: Never repeats answers bilingually.
  - Silent utility actions: scrolling and window navigation are performed quickly and silently without repetitive verbal chatter.
- **Autonomous Operating System & Screen Control**:
  - **Live Screen Vision**: Reads, analyzes, and inspects active Windows displays.
  - **Tab & Window Control**: Closes tabs (`Ctrl+W`), closes applications (`Alt+F4`), minimizes windows (`Win+D`).
  - **Multi-Step App Tasks**: Opens native Windows apps (e.g. WhatsApp Desktop, Spotify, Notepad, Chrome), waits for the window to load, searches contacts or terms, types messages, and completes compound workflows autonomously.
  - **Code Generation & File Creation**: Writes complete, production-ready code in Python, JavaScript, HTML, C++, etc., and saves scripts directly to your Desktop or project workspace.
- **Persistent Long-Term Memory**:
  - Remembers your identity, preferences, known contacts, and past commands across sessions in `memory/data/`.
- **Air Cursor & Gesture Control**:
  - MediaPipe-powered real-time finger cursor tracking and 3D devil face visualizer.
- **Silent Windows Boot Autostart**:
  - Click `BOOT: ON` on the control deck to have Diablo launch silently in the background on PC startup.

---

## 🖥️ Running the PC App

### Which file is the PC App?
The compiled, standalone PC application is located at:
```
dist\DiabloAI\DiabloAI.exe
```
Or simply double-click:
```
Diablo_AI.bat
```
in the project folder to launch the standalone PC app immediately.

---

## 🛠️ Running from Source (Development)

### 1. Requirements
- Windows 10/11
- Python 3.10, 3.11, or 3.12

### 2. Setup
```powershell
# Navigate into the project directory
cd DIABLO_AI

# Create virtual environment
python -m venv venv
.\venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements.txt
```

### 3. Running via Python
```powershell
python main.py
```

### 4. Unlocking the System
On the login screen, enter:
1. **Operator Name**: Your name or callsign (e.g., `Shivam`).
2. **Google Gemini API Key**: Your Gemini key (for vision and PC control).
3. **DeepSeek API Key**: Your DeepSeek key (for deep reasoning and chat).
4. **Groq API Key (Optional)**: For unrestricted 18+ queries and ultra-fast failover.

Keys are verified and securely saved to your local `.env`. Diablo will greet you by name and stand by for voice or text commands.

---

## 📦 Building Standalone .EXE
To recompile the PC standalone app:
```powershell
.\build_pc_app.bat
```
The output executable will be placed in `dist\DiabloAI\DiabloAI.exe`.

---

## 📁 Ready for Git Upload

This repository is pre-configured with a `.gitignore` that excludes large virtual environments, personal API keys, and build artifacts:
- `.env` and personal API keys are protected and ignored.
- `venv/` (large ~2GB library folder) is ignored.
- `build/` and `dist/` are ignored so git commits remain lightweight (<5MB).
- `memory/data/*.json` user chats are ignored while preserving the directory structure.

### How to push to GitHub:
```powershell
git init
git add .
git commit -m "Initial commit of Diablo AI"
git branch -M main
git remote add origin https://github.com/<your-username>/<your-repo-name>.git
git push -u origin main
```
