import os
import sys


def get_app_dir() -> str:
    """Returns the base application directory.
    When running as a PyInstaller executable, returns the folder containing the .exe.
    When running from source, returns the root project directory.
    """
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))

    cur = os.path.dirname(os.path.abspath(__file__))
    base = os.path.basename(cur)
    if base in ("core", "control", "voice", "memory", "ui"):
        return os.path.dirname(cur)
    return cur


def get_bundle_dir() -> str:
    """Returns the PyInstaller temporary extraction folder (_MEIPASS) or the app dir."""
    return getattr(sys, "_MEIPASS", get_app_dir())


def get_env_path() -> str:
    """Returns the persistent writable .env path in the application folder."""
    app_dir = get_app_dir()
    p1 = os.path.join(app_dir, ".env")
    if os.path.exists(p1):
        return p1
    p2 = os.path.join(os.path.dirname(app_dir), ".env")
    if os.path.exists(p2) and os.path.basename(app_dir).lower() == "dist":
        return p2
    return p1


def get_data_dir() -> str:
    """Returns the persistent writable memory/data folder."""
    app_dir = get_app_dir()
    d1 = os.path.join(app_dir, "memory", "data")
    if os.path.exists(d1):
        return d1
    d2 = os.path.join(os.path.dirname(app_dir), "memory", "data")
    if os.path.exists(d2) and os.path.basename(app_dir).lower() == "dist":
        return d2
    os.makedirs(d1, exist_ok=True)
    return d1


def get_config_path() -> str:
    """Returns path to user_config.json."""
    return os.path.join(get_data_dir(), "user_config.json")


def get_tools_dir() -> str:
    """Returns writable tools directory (e.g. for optional cloudflared binary)."""
    d = os.path.join(get_app_dir(), "tools")
    os.makedirs(d, exist_ok=True)
    return d


def get_ui_file(filename: str) -> str:
    """Finds a UI asset file. Frozen EXE uses its bundled UI first to avoid UI/backend version mismatch."""
    app_dir = get_app_dir()
    p_app = os.path.join(app_dir, "ui", filename)
    p_bundle = os.path.join(get_bundle_dir(), "ui", filename)
    order = (p_bundle, p_app) if getattr(sys, "frozen", False) else (p_app, p_bundle)
    for cand in order:
        if os.path.exists(cand):
            return cand
    return p_app


def get_ui_path() -> str:
    """Returns path to index.html."""
    return get_ui_file("index.html")
