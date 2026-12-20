# Contributing to Diablo AI

Thanks for helping improve **Diablo AI**!

## Local Setup

```powershell
git clone https://github.com/byshivamraj/DIABLO_AI.git
cd DIABLO_AI
.\setup.bat
.\start_diablo.bat
```

## Before Opening a Pull Request

1. **Never commit secrets or personal memory**: confirm `git status` does **not** include `.env`, `memory/data/*.json`, `memory/data/*.jsonl`, `tools/`, `*.exe`, `build/`, `dist/`, or `*.spec`.
2. **Syntax checks**:
   ```powershell
   Get-ChildItem -Recurse -Filter '*.py' | Where-Object { $_.FullName -notmatch '\\(venv|build|dist|__pycache__)\\' } | ForEach-Object { .\venv\Scripts\python.exe -m py_compile $_.FullName }
   node --check ui/js/bridge.js
   node --check ui/js/graphics.js
   ```
3. **Keep modules focused and lightweight**: prefer stdlib or already-installed dependencies (`requirements.txt`), lazy-import heavy packages (`cv2`, `mediapipe`, `pygame`, `aiortc`, `dxcam`), and keep idle CPU/GPU near 0%.
4. **Describe what you tested**: include screenshots or exact test output for UI, voice, remote, or agent-loop changes.
