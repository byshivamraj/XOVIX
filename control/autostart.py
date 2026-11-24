import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_startup_vbs_path() -> str:
    appdata = os.environ.get("APPDATA", "")
    if not appdata:
        appdata = os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
    startup_dir = os.path.join(appdata, r"Microsoft\Windows\Start Menu\Programs\Startup")
    os.makedirs(startup_dir, exist_ok=True)
    return os.path.join(startup_dir, "DiabloAI.vbs")


def is_autostart_enabled() -> bool:
    vbs_path = get_startup_vbs_path()
    return os.path.exists(vbs_path)


def enable_autostart() -> bool:
    vbs_path = get_startup_vbs_path()
    root_exe = os.path.join(BASE_DIR, "DiabloAI.exe")
    dist_exe = os.path.join(BASE_DIR, "dist", "DiabloAI", "DiabloAI.exe")
    exe_path = root_exe if os.path.exists(root_exe) else dist_exe

    if os.path.exists(exe_path):
        exe_dir = os.path.dirname(exe_path)
        vbs_content = (
            'Set WshShell = CreateObject("WScript.Shell")\n'
            f'WshShell.CurrentDirectory = "{exe_dir}"\n'
            f'WshShell.Run """{exe_path}""", 0, False\n'
        )
    else:
        pythonw_path = os.path.join(BASE_DIR, "venv", "Scripts", "pythonw.exe")
        if not os.path.exists(pythonw_path):
            pythonw_path = sys.executable
        main_py_path = os.path.join(BASE_DIR, "main.py")
        vbs_content = (
            'Set WshShell = CreateObject("WScript.Shell")\n'
            f'WshShell.CurrentDirectory = "{BASE_DIR}"\n'
            f'WshShell.Run """{pythonw_path}"" ""{main_py_path}""", 0, False\n'
        )

    try:
        with open(vbs_path, "w", encoding="utf-8") as f:
            f.write(vbs_content)
        print(f"[AUTOSTART] Enabled: Created {vbs_path}")
        return True
    except Exception as e:
        print(f"[AUTOSTART ERROR] Failed to enable autostart: {e}")
        return False


def disable_autostart() -> bool:
    vbs_path = get_startup_vbs_path()
    if os.path.exists(vbs_path):
        try:
            os.remove(vbs_path)
            print(f"[AUTOSTART] Disabled: Removed {vbs_path}")
            return True
        except Exception as e:
            print(f"[AUTOSTART ERROR] Failed to disable autostart: {e}")
            return False
    return True
