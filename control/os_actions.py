import ctypes
import glob
import json
import os
import re
import shutil
import subprocess
import time
import urllib.parse
import webbrowser
import winreg
import pyautogui
import pyperclip

try:
    import win32con
    import win32gui
except Exception:
    win32gui = None
    win32con = None

pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0.02

URI_SCHEMES = {
    "whatsapp": "whatsapp:",
    "spotify": "spotify:",
    "discord": "discord:",
    "telegram": "tg:",
    "calculator": "calc",
    "calc": "calc",
    "notepad": "notepad",
    "settings": "ms-settings:",
    "camera": "microsoft.windows.camera:",
    "photos": "ms-photos:",
    "mail": "mailto:",
    "calendar": "outlookcal:",
    "edge": "microsoft-edge:",
    "store": "ms-windows-store:",
    "paint": "mspaint",
    "terminal": "wt",
    "cmd": "cmd",
}

WEB_URLS = {
    "youtube": "https://www.youtube.com",
    "whatsapp": "https://web.whatsapp.com",
    "whatsapp web": "https://web.whatsapp.com",
    "telegram": "https://web.telegram.org",
    "instagram": "https://www.instagram.com",
    "spotify": "https://open.spotify.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
    "chatgpt": "https://chatgpt.com",
    "discord": "https://discord.com/app",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "google": "https://www.google.com",
    "facebook": "https://www.facebook.com",
    "reddit": "https://www.reddit.com",
    "netflix": "https://www.netflix.com",
    "linkedin": "https://www.linkedin.com",
}

DOWNLOAD_PAGES = {
    "spotify": "https://www.spotify.com/download/windows/",
    "whatsapp": "https://apps.microsoft.com/detail/9nksqgp7f2nh",
    "telegram": "https://desktop.telegram.org/",
    "discord": "https://discord.com/download",
    "instagram": "https://apps.microsoft.com/detail/9nblggh5l9xt",
    "chrome": "https://www.google.com/chrome/",
    "brave": "https://brave.com/download/",
    "vscode": "https://code.visualstudio.com/download",
    "vs code": "https://code.visualstudio.com/download",
    "vlc": "https://www.videolan.org/vlc/",
    "zoom": "https://zoom.us/download",
}

APP_ALIASES = {
    "vscode": ["visual studio code", "code"],
    "vs code": ["visual studio code", "code"],
    "visual code": ["visual studio code", "code"],
    "chrome": ["google chrome", "chrome"],
    "edge": ["microsoft edge", "msedge"],
    "telegram": ["telegram desktop", "telegram"],
    "whatsapp": ["whatsapp", "whatsapp desktop"],
    "calc": ["calculator", "calc"],
    "file explorer": ["file explorer", "explorer"],
    "explorer": ["file explorer", "explorer"],
}

_START_APPS_CACHE = None
_START_APPS_CACHE_TIME = 0.0


def _get_start_apps(force_refresh: bool = False) -> list[dict]:
    """Lists installed Windows Start Menu / Microsoft Store UWP apps cleanly."""
    global _START_APPS_CACHE, _START_APPS_CACHE_TIME
    if not force_refresh and _START_APPS_CACHE is not None and (time.time() - _START_APPS_CACHE_TIME < 120):
        return _START_APPS_CACHE
    try:
        res = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode == 0 and res.stdout.strip():
            data = json.loads(res.stdout.strip())
            if isinstance(data, dict):
                data = [data]
            if isinstance(data, list):
                _START_APPS_CACHE = [
                    {"name": str(item.get("Name", "")).strip(), "appid": str(item.get("AppID", "")).strip()}
                    for item in data
                    if item.get("Name") and item.get("AppID")
                ]
                _START_APPS_CACHE_TIME = time.time()
                return _START_APPS_CACHE
    except Exception:
        pass
    return _START_APPS_CACHE or []


def _uri_scheme_exists(scheme_colon: str) -> bool:
    """Checks Windows Registry to see if a URI protocol (e.g. whatsapp:, spotify:) is truly installed."""
    scheme = scheme_colon.rstrip(":").strip()
    if not scheme or scheme in ("calc", "notepad", "mspaint", "wt", "cmd"):
        return shutil.which(scheme) is not None or shutil.which(f"{scheme}.exe") is not None
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, scheme) as key:
            winreg.OpenKey(key, r"shell\open\command").Close()
            return True
    except OSError:
        return False


def _find_start_menu_shortcut(app_name: str):
    name = app_name.lower().strip()
    search_dirs = [
        os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), r"Microsoft\Windows\Start Menu\Programs"),
        os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
    ]
    for base in search_dirs:
        if not os.path.exists(base):
            continue
        for lnk in glob.glob(os.path.join(base, "**", "*.lnk"), recursive=True):
            if name in os.path.basename(lnk).lower():
                return lnk
    return None


def _match_start_app(target_low: str):
    """Finds best installed Start App (preferring native desktop app over PWA Web wrappers)."""
    terms = APP_ALIASES.get(target_low, [target_low])
    apps = _get_start_apps()
    exact_desktop = []
    partial_desktop = []
    web_wrappers = []

    for app in apps:
        name_low = app["name"].lower()
        appid_low = app["appid"].lower()
        if any(t == name_low or f"{t} desktop" == name_low for t in terms):
            if "web" in name_low or "_crx_" in appid_low:
                web_wrappers.append(app)
            else:
                exact_desktop.append(app)
        elif any(t in name_low for t in terms):
            if "web" in name_low or "_crx_" in appid_low or "uninstall" in name_low:
                web_wrappers.append(app)
            else:
                partial_desktop.append(app)

    if exact_desktop:
        return exact_desktop[0]
    if partial_desktop:
        return partial_desktop[0]
    if web_wrappers:
        return web_wrappers[0]
    return None


def get_foreground_window_title() -> str:
    if win32gui is None:
        return ""
    try:
        hwnd = win32gui.GetForegroundWindow()
        return win32gui.GetWindowText(hwnd).strip() if hwnd else ""
    except Exception:
        return ""


def list_open_windows() -> list[tuple[int, str]]:
    if win32gui is None:
        return []
    wins = []

    def _cb(hwnd, _):
        try:
            if win32gui.IsWindowVisible(hwnd):
                title = win32gui.GetWindowText(hwnd).strip()
                if title and title not in ("Program Manager", "Windows Input Experience", "Settings"):
                    wins.append((hwnd, title))
        except Exception:
            pass

    try:
        win32gui.EnumWindows(_cb, None)
    except Exception:
        pass
    return wins


def focus_window(query: str) -> bool:
    """Reliably restores and focuses an already open desktop window matching query."""
    if win32gui is None:
        return False
    q = (query or "").lower().strip()
    if not q:
        return False
    terms = APP_ALIASES.get(q, [q])
    for hwnd, title in list_open_windows():
        t_low = title.lower()
        if any(term in t_low for term in terms):
            try:
                if win32con and win32gui.IsIconic(hwnd):
                    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                # Alt-key tap unlocks SetForegroundWindow restriction on Windows cleanly
                ctypes.windll.user32.keybd_event(0x12, 0, 0, 0)
                ctypes.windll.user32.keybd_event(0x12, 0, 2, 0)
                win32gui.SetForegroundWindow(hwnd)
                time.sleep(0.25)
                return True
            except Exception:
                try:
                    win32gui.ShowWindow(hwnd, 5)
                    win32gui.SetForegroundWindow(hwnd)
                    time.sleep(0.25)
                    return True
                except Exception:
                    pass
    return False


def wait_for_window(target: str, timeout: float = 4.5) -> bool:
    """Waits dynamically until target window opens & gains focus, up to timeout seconds."""
    q = (target or "").lower().strip()
    terms = APP_ALIASES.get(q, [q])
    deadline = time.time() + timeout
    while time.time() < deadline:
        fg = get_foreground_window_title().lower()
        if any(t in fg for t in terms):
            time.sleep(0.35)
            return True
        if focus_window(q):
            time.sleep(0.35)
            return True
        time.sleep(0.25)
    return False


def inspect_app_status(target: str) -> dict:
    """Checks accurately whether an app is open, installed natively, only on web, or missing."""
    t = (target or "").strip()
    low = t.lower()
    open_titles = [title for _, title in list_open_windows()]
    terms = APP_ALIASES.get(low, [low])
    is_open = any(any(term in title.lower() for term in terms) for title in open_titles)

    start_app = _match_start_app(low)
    shortcut = _find_start_menu_shortcut(low)
    exe = shutil.which(low) or shutil.which(f"{low}.exe")
    uri = URI_SCHEMES.get(low)
    uri_ok = bool(uri and _uri_scheme_exists(uri))

    installed = bool(start_app or shortcut or exe or uri_ok)
    return {
        "target": t,
        "installed": installed,
        "is_open": is_open,
        "start_app": start_app,
        "shortcut": shortcut,
        "exe": exe,
        "uri": uri if uri_ok else None,
        "web_url": WEB_URLS.get(low),
        "download_url": DOWNLOAD_PAGES.get(low),
    }


def get_system_snapshot(user_request: str = "") -> str:
    """Builds concise live PC state (active window, open apps, installed chat/media apps, missing checks)."""
    fg = get_foreground_window_title() or "Desktop / None"
    open_wins = [title for _, title in list_open_windows()[:12]]
    apps = _get_start_apps()

    # Highlight installed communication, browser, and utility apps automatically
    key_categories = []
    for name in ("whatsapp", "telegram", "discord", "spotify", "instagram", "chrome", "brave", "edge", "visual studio code", "notepad"):
        info = inspect_app_status(name)
        status = "INSTALLED" if info["installed"] else "NOT INSTALLED"
        key_categories.append(f"{name.title()}={status}")

    # Also check any specific app mentioned in user request
    req_low = (user_request or "").lower()
    mentioned_notes = []
    for cand in ("whatsapp", "telegram", "discord", "spotify", "instagram", "netflix", "zoom", "slack", "youtube", "chatgpt", "vlc", "steam", "teams"):
        if cand in req_low:
            st = inspect_app_status(cand)
            if not st["installed"]:
                opts = []
                if st["web_url"]:
                    opts.append(f"Web: {st['web_url']}")
                if st["download_url"]:
                    opts.append(f"Download: {st['download_url']}")
                mentioned_notes.append(f"'{cand}' desktop app is MISSING on this PC ({', '.join(opts) or 'Web/Store search available'}).")
            else:
                mentioned_notes.append(f"'{cand}' IS installed (open={st['is_open']}).")

    lines = [
        f"ACTIVE FOREGROUND WINDOW: {fg}",
        f"OPEN WINDOWS: {', '.join(open_wins) if open_wins else 'None'}",
        f"PC INSTALLED CHECK ({len(apps)} Start apps indexed): {', '.join(key_categories)}",
    ]
    if mentioned_notes:
        lines.append("TARGET APP DIAGNOSTIC: " + " | ".join(mentioned_notes))
    return "\n".join(lines)


def smart_open(target: str) -> str:
    t = target.strip()
    low = t.lower()

    # 1. Direct Web URL
    if low.startswith("http://") or low.startswith("https://") or ('.' in low and ' ' not in low and not low.endswith('.exe')):
        url = t if low.startswith("http") else f"https://{t}"
        webbrowser.open(url)
        time.sleep(1.2)
        return f"Opened URL {url} in browser."

    # 2. If already open, bring cleanly to foreground!
    if focus_window(low):
        return f"Focused open {t} window."

    # 3. Inspect real installation status before attempting launch
    status = inspect_app_status(t)

    # 4. Launch Start App via explorer shell:AppsFolder (handles WhatsApp UWP, Telegram, Brave, Chrome, VS Code reliably!)
    if status["start_app"]:
        appid = status["start_app"]["appid"]
        try:
            subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{appid}"])
            wait_for_window(low, timeout=4.5)
            return f"Launched {status['start_app']['name']} desktop app."
        except Exception:
            pass

    # 5. Direct Windows PATH executable (notepad, calc, cmd, code, etc.)
    if status["exe"]:
        try:
            subprocess.Popen([status["exe"]])
            wait_for_window(low, timeout=3.5)
            return f"Opened {t} executable on PC."
        except Exception:
            pass

    # 6. Start Menu shortcut (.lnk)
    if status["shortcut"]:
        try:
            os.startfile(status["shortcut"])
            wait_for_window(low, timeout=4.0)
            return f"Opened {t} shortcut on PC."
        except Exception:
            pass

    # 7. Registry-verified URI scheme
    if status["uri"]:
        try:
            subprocess.Popen(["cmd", "/c", "start", "", status["uri"]], shell=True)
            wait_for_window(low, timeout=4.0)
            return f"Launched {t} via URI."
        except Exception:
            pass

    # 8. Check explicit web site request vs missing desktop app
    if low in ("youtube", "google", "gmail", "github", "chatgpt", "netflix", "x", "twitter", "facebook", "reddit", "whatsapp web"):
        url = WEB_URLS[low]
        webbrowser.open(url)
        time.sleep(1.2)
        return f"Opened {t} in browser ({url})."

    # App IS genuinely missing from desktop PC — report clearly instead of lying!
    web_opt = status.get("web_url")
    dl_opt = status.get("download_url")
    return (
        f"MISSING_APP: '{t}' desktop app is not installed on this PC. "
        f"Options: web_url={web_opt or 'none'}, download_url={dl_opt or 'Microsoft Store / winget'}."
    )


def install_or_download_app(target: str) -> str:
    """Starts winget install in terminal or opens Microsoft Store / official download page cleanly."""
    t = (target or "").strip()
    low = t.lower()
    if not t:
        return "No target specified to install."

    dl = DOWNLOAD_PAGES.get(low)
    if dl:
        webbrowser.open(dl)
        return f"Opened download/Store page for {t} ({dl})."

    # Try Microsoft Store search URI
    q = urllib.parse.quote(t)
    try:
        subprocess.Popen(["cmd", "/c", "start", "", f"ms-windows-store://search/?query={q}"], shell=True)
        return f"Opened Microsoft Store search for '{t}'."
    except Exception:
        webbrowser.open(f"https://www.google.com/search?q=download+{q}+windows")
        return f"Opened browser download search for '{t}'."


def run_powershell(cmd: str) -> str:
    """Executes safe read/diagnostic or user-requested PowerShell command cleanly."""
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", f"[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; {cmd}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (res.stdout or res.stderr or "").strip()
        return out[:900] if out else f"PowerShell exited ({res.returncode})."
    except Exception as e:
        return f"PowerShell error: {e}"


def execute_action(action: dict, screen_w: int, screen_h: int) -> str:
    act = str(action.get("action", "")).lower().strip()

    if act in ("click", "double_click", "right_click"):
        raw_x = action.get("x", 500)
        raw_y = action.get("y", 500)
        x = int((float(raw_x) / 1000.0) * screen_w)
        y = int((float(raw_y) / 1000.0) * screen_h)
        x = max(0, min(screen_w - 1, x))
        y = max(0, min(screen_h - 1, y))

        button = action.get("button", "left").lower()
        if act == "right_click":
            button = "right"

        clicks = 2 if act == "double_click" else int(action.get("clicks", 1))
        pyautogui.click(x=x, y=y, clicks=clicks, button=button)
        return f"Clicked {button} at ({x}, {y})."

    if act == "move_to":
        raw_x = action.get("x", 500)
        raw_y = action.get("y", 500)
        x = int((float(raw_x) / 1000.0) * screen_w)
        y = int((float(raw_y) / 1000.0) * screen_h)
        pyautogui.moveTo(x=x, y=y, duration=0.18)
        return f"Moved cursor to ({x}, {y})."

    if act == "type":
        text = str(action.get("text", ""))
        if text:
            try:
                pyperclip.copy(text)
                time.sleep(0.06)
                pyautogui.hotkey("ctrl", "v")
                time.sleep(0.08)
            except Exception:
                pyautogui.write(text, interval=0.015)

        if action.get("enter", False):
            time.sleep(0.12)
            pyautogui.press("enter")
            return f"Typed '{text}' and pressed enter."
        return f"Typed '{text}'."

    if act == "hotkey":
        keys = action.get("keys", [])
        if isinstance(keys, list) and keys:
            clean_keys = [str(k).lower().strip() for k in keys]
            pyautogui.hotkey(*clean_keys)
            return f"Pressed {'+'.join(clean_keys)}."

    if act == "press":
        key = str(action.get("key", "enter")).lower().strip()
        pyautogui.press(key)
        return f"Pressed {key}."

    if act == "scroll":
        amount = int(action.get("amount", -450))
        pyautogui.scroll(amount)
        return f"Scrolled {amount}."

    if act in ("create_file", "write_code_file", "save_file"):
        file_path = str(action.get("path") or action.get("filename") or "generated_code.py").strip()
        content = str(action.get("content") or action.get("code") or action.get("text") or "")
        if not os.path.isabs(file_path):
            desktop = os.path.join(os.path.expanduser("~"), "Desktop")
            if os.path.exists(desktop):
                file_path = os.path.join(desktop, file_path)
            else:
                file_path = os.path.join(os.getcwd(), file_path)
        try:
            os.makedirs(os.path.dirname(file_path), exist_ok=True)
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(content)
            return f"Saved file to {file_path}."
        except Exception as e:
            return f"Failed to save file: {e}"

    if act == "close_tab":
        pyautogui.hotkey("ctrl", "w")
        return "Closed active browser/editor tab."

    if act == "close_window":
        pyautogui.hotkey("alt", "f4")
        return "Closed active window."

    if act == "minimize_all":
        pyautogui.hotkey("win", "d")
        return "Toggled desktop (minimize all)."

    if act == "focus_window":
        target = str(action.get("target", "")).strip()
        if target and focus_window(target):
            return f"Focused window matching '{target}'."
        return f"Window matching '{target}' not found."

    if act == "open_app":
        target = str(action.get("target", "")).strip()
        if target:
            return smart_open(target)

    if act in ("open_url", "open_web"):
        url = str(action.get("url") or action.get("target") or "").strip()
        low = url.lower()
        if low in WEB_URLS:
            url = WEB_URLS[low]
        elif url and not low.startswith(("http://", "https://")):
            url = f"https://www.google.com/search?q={urllib.parse.quote(url)}" if " " in url else f"https://{url}"
        if url:
            webbrowser.open(url)
            time.sleep(1.2)
            return f"Opened web URL: {url}."

    if act in ("install_app", "download_app"):
        target = str(action.get("target", "")).strip()
        return install_or_download_app(target)

    if act == "inspect_apps":
        target = str(action.get("target", "")).strip()
        if target:
            return json.dumps(inspect_app_status(target), default=str)
        return get_system_snapshot("")

    if act == "run_powershell":
        cmd = str(action.get("cmd") or action.get("command") or action.get("text") or "").strip()
        if cmd:
            return run_powershell(cmd)

    if act == "wait":
        sec = min(5.0, max(0.2, float(action.get("seconds", 1.0))))
        time.sleep(sec)
        return f"Waited {sec:.1f}s."

    return "No OS action executed."
