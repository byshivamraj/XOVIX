# Security Policy

## Privacy & Local-First Design

- **API keys stay local**: Keys entered in Settings are saved exclusively in your local `.env` file (excluded from Git via `.gitignore` and never bundled into PyInstaller builds).
- **Private memory stays local**: Chat history, command archives, learned workflows, mistakes, and app permissions live inside `memory/data/*.json` / `*.jsonl` (excluded from Git and EXE builds).
- **No external telemetry**: XOVIX only sends requests to the AI/voice providers you configure (Gemini, Groq, DeepSeek, Microsoft Edge-TTS) and optionally Cloudflare Quick Tunnel when you click **Enable Worldwide**.

## Built-In Safeguards

- **PIN-Protected Phone Remote**: All non-local HTTP, WebSocket (`/ws`), and WebRTC (`/api/webrtc_offer`) endpoints require a valid rotatable 6-digit pairing PIN (`X-Xovix-Token` header or `HttpOnly; SameSite=Lax` cookie).
- **Restricted CORS**: Wildcard `*` CORS is disabled; only matching remote host and loopback (`127.0.0.1` / `localhost` / `[::1]`) origins are allowed.
- **Confirmation Gates**: High-impact actions (such as sending emails or placing calls) prompt for explicit user confirmation.
- **Safe OS Execution**:
  - No `shell=True` subprocess calls.
  - Destructive shell commands (`Format-Volume`, `diskpart`, `bcdedit`, recursive `C:\` deletes, `reg delete HKLM`, etc.) are blocked.
  - Writing directly into Windows `Startup` folders, `C:\Windows`, `Program Files`, or creating `.exe`/`.dll`/`.sys`/`.scr` files via `create_file` is blocked.
  - XOVIX protects its own window from accidental `Alt+F4` (`close_window`).
- **Per-App ON/OFF Permissions**: Disable AI control over any installed PC application inside **APPS & HUB**.

## Reporting a Vulnerability

Please report security issues privately by opening a GitHub Security Advisory (avoid posting live API keys, logs, or `.env` files in public issues).
