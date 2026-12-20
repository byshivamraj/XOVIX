import os
from core.env_store import get_env_val
from core.paths import get_config_path, get_data_dir, get_env_path

ENV_PATH = get_env_path()
CONFIG_PATH = get_config_path()
DATA_DIR = get_data_dir()
HISTORY_PATH = os.path.join(DATA_DIR, "history.json")
FACTS_PATH = os.path.join(DATA_DIR, "facts.json")

AI_PROVIDER = get_env_val("AI_PROVIDER", "auto").lower()
GEMINI_API_KEY = get_env_val("GEMINI_API_KEY", "")
DEEPSEEK_API_KEY = get_env_val("DEEPSEEK_API_KEY", "")
GROQ_API_KEY = get_env_val("GROQ_API_KEY", "")
GEMINI_TTS_MODEL = get_env_val("GEMINI_TTS_MODEL", "gemini-3.8-flash-lite-tts")
GEMINI_TTS_VOICE = get_env_val("GEMINI_TTS_VOICE", "Charon")
DEFAULT_VOICE = get_env_val("DIABLO_VOICE", "en-US-BrianMultilingualNeural")
DEFAULT_HINDI_VOICE = get_env_val("DIABLO_HINDI_VOICE", "hi-IN-MadhurNeural")
REMOTE_PORT = int(get_env_val("REMOTE_PORT", "8765") or "8765")
