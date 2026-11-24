import os
import sys
import winreg

REG_RUN_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "DiabloAI"


def get_base_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    cur = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(cur)


def get_target_exe() -> str:
    """Returns the absolute path to the executable to run on Windows boot."""
    if getattr(sys, "frozen", False):
        return os.path.abspath(sys.executable)

    base = get_base_dir()
    root_exe = os.path.join(base, "DiabloAI.exe")
    if os.path.exists(root_exe):
        return os.path.abspath(root_exe)

    # In development mode, use pythonw.exe with main.py
    pythonw = os.path.join(base, "venv", "Scripts", "pythonw.exe")
    if not os.path.exists(pythonw):
        pythonw = sys.executable
    main_py = os.path.join(base, "main.py")
    return f'"{pythonw}" "{main_py}"'


def get_startup_vbs_path() -> str:
    appdata = os.environ.get("APPDATA", "")
    if not appdata:
        appdata = os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
    startup_dir = os.path.join(appdata, r"Microsoft\Windows\Start Menu\Programs\Startup")
    os.makedirs(startup_dir, exist_ok=True)
    return os.path.join(startup_dir, "DiabloAI.vbs")


def is_autostart_enabled() -> bool:
    """Checks if autostart is registered in the Windows Registry."""
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_RUN_PATH, 0, winreg.KEY_READ)
        val, _ = winreg.QueryValueEx(key, APP_NAME)
        winreg.CloseKey(key)
        return bool(val and val.strip())
    except FileNotFoundError:
        return False
    except Exception:
        return False


def enable_autostart() -> bool:
    """Registers Diablo AI in the Windows Registry Run key for clean startup on boot."""
    target = get_target_exe()
    clean_cmd = target if target.startswith('"') else f'"{target}"'

    # 1. Clean up any stale or corrupted VBS scripts from Startup folder
    vbs_path = get_startup_vbs_path()
    if os.path.exists(vbs_path):
        try:
            os.remove(vbs_path)
        except Exception:
            pass

    # 2. Register in Windows HKCU Run key
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_RUN_PATH, 0, winreg.KEY_SET_VALUE)
        winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, clean_cmd)
        winreg.CloseKey(key)
        print(f"[AUTOSTART] Registered in Windows Registry: {clean_cmd}")
        return True
    except Exception as e:
        print(f"[AUTOSTART ERROR] Registry registration failed: {e}")
        return False


def disable_autostart() -> bool:
    """Removes Diablo AI from Windows Registry Run key and Startup folder."""
    # Remove from Registry
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_RUN_PATH, 0, winreg.KEY_SET_VALUE)
        winreg.DeleteValue(key, APP_NAME)
        winreg.CloseKey(key)
        print("[AUTOSTART] Removed from Windows Registry.")
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"[AUTOSTART ERROR] Failed to delete Registry key: {e}")

    # Remove any leftover VBS
    vbs_path = get_startup_vbs_path()
    if os.path.exists(vbs_path):
        try:
            os.remove(vbs_path)
            print(f"[AUTOSTART] Cleaned up legacy VBS: {vbs_path}")
        except Exception:
            pass

    return True
