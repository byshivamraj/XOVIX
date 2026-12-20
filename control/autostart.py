import os
import subprocess
import sys
import winreg
from core.env_store import update_env_values
from core.paths import get_app_dir

BASE_DIR = get_app_dir()
RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAMES = ("DiabloAI", "DIABLO AI", "Diablo AI", "DiabloAI.exe")
STARTUP_FILENAMES = ("DiabloAI.vbs", "DiabloAI.lnk", "Diablo AI.vbs", "Diablo AI.lnk")


def get_startup_dir() -> str:
    appdata = os.environ.get("APPDATA", "") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
    startup_dir = os.path.join(appdata, r"Microsoft\Windows\Start Menu\Programs\Startup")
    os.makedirs(startup_dir, exist_ok=True)
    return startup_dir


def get_startup_vbs_path() -> str:
    return os.path.join(get_startup_dir(), "DiabloAI.vbs")


def _get_registry_autostart_entries() -> list[str]:
    found = []
    for hive in (winreg.HKEY_CURRENT_USER,):
        try:
            with winreg.OpenKey(hive, RUN_REG_PATH, 0, winreg.KEY_READ) as key:
                i = 0
                while True:
                    try:
                        name, val, _ = winreg.EnumValue(key, i)
                        i += 1
                        name_low = str(name).lower()
                        val_low = str(val).lower()
                        if "diablo" in name_low or "diabloai" in val_low or "diablo_ai" in val_low:
                            found.append(str(name))
                    except OSError:
                        break
        except OSError:
            pass
    return found


def _get_startup_files() -> list[str]:
    found = []
    try:
        sdir = get_startup_dir()
        for fname in os.listdir(sdir):
            if "diablo" in fname.lower():
                found.append(os.path.join(sdir, fname))
    except OSError:
        pass
    return found


def get_autostart_status() -> dict:
    reg_entries = _get_registry_autostart_entries()
    startup_files = _get_startup_files()
    return {
        "enabled": bool(reg_entries or startup_files),
        "registry_entries": reg_entries,
        "startup_files": startup_files,
    }


def is_autostart_enabled() -> bool:
    return get_autostart_status()["enabled"]


def _resolve_launch_target() -> tuple[str, str, str]:
    """Returns (command, args, workdir) for current Diablo installation."""
    if getattr(sys, "frozen", False):
        exe_path = os.path.abspath(sys.executable)
        return exe_path, "", os.path.dirname(exe_path)

    root_exe = os.path.join(BASE_DIR, "DiabloAI.exe")
    dist_exe = os.path.join(BASE_DIR, "dist", "DiabloAI.exe")
    dist_sub_exe = os.path.join(BASE_DIR, "dist", "DiabloAI", "DiabloAI.exe")
    for cand in (root_exe, dist_exe, dist_sub_exe):
        if os.path.exists(cand):
            return cand, "", os.path.dirname(cand)

    pythonw_path = os.path.join(BASE_DIR, "venv", "Scripts", "pythonw.exe")
    if not os.path.exists(pythonw_path):
        pythonw_path = sys.executable
    main_py_path = os.path.join(BASE_DIR, "main.py")
    return pythonw_path, f'"{main_py_path}"', BASE_DIR


def enable_autostart() -> bool:
    # Clean legacy duplicates first so only ONE canonical autostart entry exists
    disable_autostart(sync_env=False)

    cmd, args, workdir = _resolve_launch_target()
    reg_value = f'"{cmd}" {args}'.strip() if args else f'"{cmd}"'
    vbs_path = get_startup_vbs_path()

    ok = False
    # Use HKCU Run key (standard Windows mechanism visible in Task Manager -> Startup apps!)
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "DiabloAI", 0, winreg.REG_SZ, reg_value)
        ok = True
        print(f"[AUTOSTART] Enabled HKCU Run entry: {reg_value}")
    except Exception as e:
        print(f"[AUTOSTART WARN] Registry write failed, falling back to Startup folder: {e}")
        try:
            run_expr = f'"""{cmd}""" & " " & "{args.replace(chr(34), chr(34)*2)}"' if args else f'"""{cmd}"""'
            vbs_content = (
                'Set WshShell = CreateObject("WScript.Shell")\n'
                f'WshShell.CurrentDirectory = "{workdir}"\n'
                f'WshShell.Run {run_expr}, 0, False\n'
            )
            with open(vbs_path, "w", encoding="utf-8") as f:
                f.write(vbs_content)
            ok = True
            print(f"[AUTOSTART] Enabled Startup VBS: {vbs_path}")
        except Exception as e2:
            print(f"[AUTOSTART ERROR] Failed to enable autostart: {e2}")

    try:
        update_env_values({"AUTOSTART": "true" if ok else "false"})
    except Exception:
        pass
    return ok


def disable_autostart(sync_env: bool = True) -> bool:
    """Removes ALL Diablo autostart entries: Registry Run keys, Startup folder files, and Task Scheduler."""
    ok = True

    # 1. Remove every Diablo-related value from HKCU Run
    entries = set(_get_registry_autostart_entries()) | set(RUN_VALUE_NAMES)
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            for name in entries:
                try:
                    winreg.DeleteValue(key, name)
                    print(f"[AUTOSTART] Removed HKCU Run entry: {name}")
                except FileNotFoundError:
                    pass
                except OSError as e:
                    print(f"[AUTOSTART WARN] Could not remove Run\\{name}: {e}")
                    ok = False
    except OSError:
        pass

    # 2. Remove every Diablo-related file from Startup folder (.vbs, .lnk, etc.)
    files = set(_get_startup_files()) | {os.path.join(get_startup_dir(), f) for f in STARTUP_FILENAMES}
    for fpath in files:
        if os.path.exists(fpath):
            try:
                os.remove(fpath)
                print(f"[AUTOSTART] Removed Startup file: {fpath}")
            except Exception as e:
                print(f"[AUTOSTART WARN] Could not remove {fpath}: {e}")
                ok = False

    # 3. Also remove any legacy Scheduled Task named DiabloAI (ignore if missing)
    try:
        subprocess.run(
            ["schtasks", "/Delete", "/TN", "DiabloAI", "/F"],
            capture_output=True,
            timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        pass

    if sync_env:
        try:
            update_env_values({"AUTOSTART": "false"})
        except Exception:
            pass

    return ok and not is_autostart_enabled()
