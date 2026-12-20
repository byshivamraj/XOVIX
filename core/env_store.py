import os
import threading
from dotenv import dotenv_values
from core.paths import get_env_path

_LOCK = threading.RLock()
_CACHE_MTIME: float = -1.0
_CACHE_PATH: str = ""
_CACHE_DATA: dict[str, str] = {}


def load_env_dict(force: bool = False) -> dict[str, str]:
    """Reads .env with mtime caching (zero disk/dotenv overhead per AI/voice call)."""
    global _CACHE_MTIME, _CACHE_PATH, _CACHE_DATA
    path = get_env_path()
    with _LOCK:
        try:
            mtime = os.path.getmtime(path) if os.path.exists(path) else -1.0
        except OSError:
            mtime = -1.0
        if not force and path == _CACHE_PATH and mtime == _CACHE_MTIME:
            return dict(_CACHE_DATA)
        raw = dotenv_values(path) if mtime >= 0 else {}
        clean = {str(k).strip(): str(v).strip() for k, v in raw.items() if k and v is not None}
        # Also allow process environment variables to supply defaults if absent in .env
        for k in (
            "AI_PROVIDER", "GEMINI_API_KEY", "DEEPSEEK_API_KEY", "GROQ_API_KEY",
            "GEMINI_MODEL", "GROQ_MODEL", "DEEPSEEK_MODEL",
            "GEMINI_TTS_MODEL", "GEMINI_TTS_VOICE", "DIABLO_VOICE", "DIABLO_HINDI_VOICE",
            "DIABLO_VOICE_RATE", "DIABLO_VOICE_PITCH", "VOICE_PROVIDER",
            "AUTOSTART", "REMOTE_PORT", "CAMERA_INDEX",
            "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASS",
            "IMAP_HOST", "IMAP_PORT", "EMAIL_FROM",
            "NGROK_AUTHTOKEN", "DIABLO_TONE",
        ):
            if k not in clean and os.environ.get(k):
                clean[k] = os.environ[k].strip()
        _CACHE_PATH = path
        _CACHE_MTIME = mtime
        _CACHE_DATA = clean
        return dict(_CACHE_DATA)


def get_env_val(key: str, default: str = "") -> str:
    return load_env_dict().get(key, default).strip()


def update_env_values(updates: dict[str, str | None]) -> str:
    """Safely updates specific keys in .env while preserving all other keys & comments."""
    global _CACHE_MTIME
    path = get_env_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with _LOCK:
        existing_lines: list[str] = []
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    existing_lines = f.readlines()
            except Exception:
                existing_lines = []

        remaining = {str(k).strip(): v for k, v in updates.items() if k}
        out_lines: list[str] = []
        for line in existing_lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in line:
                out_lines.append(line if line.endswith("\n") else line + "\n")
                continue
            key = line.split("=", 1)[0].strip()
            if key in remaining:
                val = remaining.pop(key)
                if val is not None:
                    safe_val = str(val).replace("\r", "").replace("\n", "")
                    out_lines.append(f"{key}={safe_val}\n")
                # If val is None, drop the key cleanly
            else:
                out_lines.append(line if line.endswith("\n") else line + "\n")

        for key, val in remaining.items():
            if val is not None:
                safe_val = str(val).replace("\r", "").replace("\n", "")
                out_lines.append(f"{key}={safe_val}\n")

        tmp_path = path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.writelines(out_lines)
        os.replace(tmp_path, path)
        _CACHE_MTIME = -1.0  # Invalidate cache immediately
        return path
