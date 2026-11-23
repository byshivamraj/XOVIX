import os
import sys


def get_app_dir() -> str:
    """Returns the base application directory.
    When running as a PyInstaller executable, returns the folder containing the .exe.
    When running from source, returns the root project directory.
    """
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    
    # In source mode, locate the root DIABLO_AI folder
    cur = os.path.dirname(os.path.abspath(__file__))
    base = os.path.basename(cur)
    if base in ("core", "control", "voice", "memory", "ui"):
        return os.path.dirname(cur)
    return cur


def get_bundle_dir() -> str:
    """Returns the PyInstaller temporary extraction folder (_MEIPASS) or the app dir."""
    return getattr(sys, "_MEIPASS", get_app_dir())


def get_env_path() -> str:
    """Finds .env in the application folder, or parent folder if running inside dist."""
    app_dir = get_app_dir()
    p1 = os.path.join(app_dir, ".env")
    if os.path.exists(p1):
        return p1
    p2 = os.path.join(os.path.dirname(app_dir), ".env")
    if os.path.exists(p2):
        return p2
    p3 = os.path.join(get_bundle_dir(), ".env")
    if os.path.exists(p3):
        return p3
    return p1


def get_config_path() -> str:
    """Returns path to user_config.json."""
    return os.path.join(get_data_dir(), "user_config.json")


def get_data_dir() -> str:
    """Returns the persistent memory/data folder."""
    app_dir = get_app_dir()
    d1 = os.path.join(app_dir, "memory", "data")
    if os.path.exists(d1):
        return d1
    d2 = os.path.join(os.path.dirname(app_dir), "memory", "data")
    if os.path.exists(d2):
        return d2
    os.makedirs(d1, exist_ok=True)
    return d1


def get_ui_path() -> str:
    """Returns path to index.html."""
    app_dir = get_app_dir()
    p1 = os.path.join(app_dir, "ui", "index.html")
    if os.path.exists(p1):
        return p1
    p2 = os.path.join(get_bundle_dir(), "ui", "index.html")
    if os.path.exists(p2):
        return p2
    return p1
