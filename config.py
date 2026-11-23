import os
from dotenv import load_dotenv
from core.paths import get_env_path, get_config_path, get_data_dir

ENV_PATH = get_env_path()
CONFIG_PATH = get_config_path()
DATA_DIR = get_data_dir()
HISTORY_PATH = os.path.join(DATA_DIR, "history.json")
FACTS_PATH = os.path.join(DATA_DIR, "facts.json")

if os.path.exists(ENV_PATH):
    load_dotenv(ENV_PATH, override=True)

AI_PROVIDER = os.getenv("AI_PROVIDER", "gemini").strip().lower()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
DEFAULT_VOICE = os.getenv("DIABLO_VOICE", "en-US-ChristopherNeural").strip()
DEFAULT_HINDI_VOICE = os.getenv("DIABLO_HINDI_VOICE", "hi-IN-MadhurNeural").strip()
