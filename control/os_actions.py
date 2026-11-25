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

try:
    from ctypes import POINTER, cast
    import comtypes
    from comtypes import CLSCTX_ALL, COMMETHOD, GUID, IUnknown
except Exception:
    comtypes = None

pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0.02

VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_STOP = 0xB2
VK_MEDIA_PLAY_PAUSE = 0xB3


def _tap_vk(vk_code: int, times: int = 1):
    for _ in range(max(1, int(times))):
        ctypes.windll.user32.keybd_event(vk_code, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk_code, 0, 2, 0)
        time.sleep(0.02)


def _get_endpoint_volume():
    """Returns Windows Core Audio IAudioEndpointVolume pointer cleanly without extra deps."""
    if comtypes is None:
        return None
    try:
        comtypes.CoInitialize()
    except Exception:
        pass

    clsid_enum = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
    iid_enum = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    iid_dev = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    iid_vol = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")

    class IAudioEndpointVolume(IUnknown):
        _iid_ = iid_vol
        _methods_ = [
            COMMETHOD([], ctypes.HRESULT, "RegisterControlChangeNotify", (["in"], ctypes.c_void_p, "pNotify")),
            COMMETHOD([], ctypes.HRESULT, "UnregisterControlChangeNotify", (["in"], ctypes.c_void_p, "pNotify")),
            COMMETHOD([], ctypes.HRESULT, "GetChannelCount", (["out"], POINTER(ctypes.c_uint), "pnChannelCount")),
            COMMETHOD([], ctypes.HRESULT, "SetMasterVolumeLevel", (["in"], ctypes.c_float, "fLevelDB"), (["in"], POINTER(GUID), "pguidEventContext")),
            COMMETHOD([], ctypes.HRESULT, "SetMasterVolumeLevelScalar", (["in"], ctypes.c_float, "fLevel"), (["in"], POINTER(GUID), "pguidEventContext")),
            COMMETHOD([], ctypes.HRESULT, "GetMasterVolumeLevel", (["out"], POINTER(ctypes.c_float), "pfLevelDB")),
            COMMETHOD([], ctypes.HRESULT, "GetMasterVolumeLevelScalar", (["out"], POINTER(ctypes.c_float), "pfLevel")),
            COMMETHOD([], ctypes.HRESULT, "SetChannelVolumeLevel", (["in"], ctypes.c_uint, "nChannel"), (["in"], ctypes.c_float, "fLevelDB"), (["in"], POINTER(GUID), "pguidEventContext")),
            COMMETHOD([], ctypes.HRESULT, "SetChannelVolumeLevelScalar", (["in"], ctypes.c_uint, "nChannel"), (["in"], ctypes.c_float, "fLevel"), (["in"], POINTER(GUID), "pguidEventContext")),
            COMMETHOD([], ctypes.HRESULT, "GetChannelVolumeLevel", (["in"], ctypes.c_uint, "nChannel"), (["out"], POINTER(ctypes.c_float), "pfLevelDB")),
            COMMETHOD([], ctypes.HRESULT, "GetChannelVolumeLevelScalar", (["in"], ctypes.c_uint, "nChannel"), (["out"], POINTER(ctypes.c_float), "pfLevel")),
            COMMETHOD([], ctypes.HRESULT, "SetMute", (["in"], ctypes.c_int, "bMute"), (["in"], POINTER(GUID), "pguidEventContext")),
            COMMETHOD([], ctypes.HRESULT, "GetMute", (["out"], POINTER(ctypes.c_int), "pbMute")),
        ]

    class IMMDevice(IUnknown):
        _iid_ = iid_dev
        _methods_ = [
            COMMETHOD([], ctypes.HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], ctypes.c_uint32, "dwClsCtx"), (["in"], ctypes.c_void_p, "pActivationParams"), (["out"], POINTER(ctypes.c_void_p), "ppInterface")),
        ]

    class IMMDeviceEnumerator(IUnknown):
        _iid_ = iid_enum
        _methods_ = [
            COMMETHOD([], ctypes.HRESULT, "EnumAudioEndpoints", (["in"], ctypes.c_int, "dataFlow"), (["in"], ctypes.c_uint32, "dwStateMask"), (["out"], POINTER(ctypes.c_void_p), "ppDevices")),
            COMMETHOD([], ctypes.HRESULT, "GetDefaultAudioEndpoint", (["in"], ctypes.c_int, "dataFlow"), (["in"], ctypes.c_int, "role"), (["out"], POINTER(POINTER(IMMDevice)), "ppEndpoint")),
        ]

    try:
        enum = comtypes.CoCreateInstance(clsid_enum, IMMDeviceEnumerator, comtypes.CLSCTX_INPROC_SERVER)
        dev = enum.GetDefaultAudioEndpoint(0, 1)  # eRender=0, eMultimedia=1
        ptr = dev.Activate(ctypes.byref(iid_vol), CLSCTX_ALL, None)
        return cast(ptr, POINTER(IAudioEndpointVolume))
    except Exception:
        return None


def get_audio_status() -> dict:
    vol = _get_endpoint_volume()
    if vol is not None:
        try:
            lvl = int(round(vol.GetMasterVolumeLevelScalar() * 100))
            muted = bool(vol.GetMute())
            return {"ok": True, "volume": max(0, min(100, lvl)), "muted": muted}
        except Exception:
            pass
    return {"ok": False, "volume": None, "muted": None}


def get_system_audio_peak() -> float:
    """Returns real-time Windows default output speaker peak (0.0..1.0) via IAudioMeterInformation."""
    if comtypes is None:
        return 0.0
    try:
        comtypes.CoInitialize()
    except Exception:
        pass

    clsid_enum = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
    iid_enum = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    iid_dev = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    iid_meter = GUID("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")

    class IAudioMeterInformation(IUnknown):
        _iid_ = iid_meter
        _methods_ = [
            COMMETHOD([], ctypes.HRESULT, "GetPeakValue", (["out"], POINTER(ctypes.c_float), "pfPeak")),
        ]

    class IMMDevice(IUnknown):
        _iid_ = iid_dev
        _methods_ = [
            COMMETHOD([], ctypes.HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], ctypes.c_uint32, "dwClsCtx"), (["in"], ctypes.c_void_p, "pActivationParams"), (["out"], POINTER(ctypes.c_void_p), "ppInterface")),
        ]

    class IMMDeviceEnumerator(IUnknown):
        _iid_ = iid_enum
        _methods_ = [
            COMMETHOD([], ctypes.HRESULT, "EnumAudioEndpoints", (["in"], ctypes.c_int, "dataFlow"), (["in"], ctypes.c_uint32, "dwStateMask"), (["out"], POINTER(ctypes.c_void_p), "ppDevices")),
            COMMETHOD([], ctypes.HRESULT, "GetDefaultAudioEndpoint", (["in"], ctypes.c_int, "dataFlow"), (["in"], ctypes.c_int, "role"), (["out"], POINTER(POINTER(IMMDevice)), "ppEndpoint")),
        ]

    try:
        enum = comtypes.CoCreateInstance(clsid_enum, IMMDeviceEnumerator, comtypes.CLSCTX_INPROC_SERVER)
        dev = enum.GetDefaultAudioEndpoint(0, 1)
        ptr = dev.Activate(ctypes.byref(iid_meter), CLSCTX_ALL, None)
        meter = cast(ptr, POINTER(IAudioMeterInformation))
        return max(0.0, min(1.0, float(meter.GetPeakValue())))
    except Exception:
        return 0.0


def set_system_volume(level: int) -> str:
    target = max(0, min(100, int(round(float(level)))))
    vol = _get_endpoint_volume()
    if vol is not None:
        try:
            if target > 0 and vol.GetMute():
                vol.SetMute(0, None)
            vol.SetMasterVolumeLevelScalar(target / 100.0, None)
            actual = int(round(vol.GetMasterVolumeLevelScalar() * 100))
            muted = bool(vol.GetMute())
            return f"System volume set to {actual}% (muted={muted})."
        except Exception as e:
            print(f"[AUDIO WARN] Set volume error: {e}")

    # Fallback via hardware step keys (approximate from 0)
    _tap_vk(VK_VOLUME_DOWN, times=50)
    if target > 0:
        _tap_vk(VK_VOLUME_UP, times=max(1, target // 2))
    return f"Adjusted system volume toward {target}% via audio keys."


def change_system_volume(delta: int) -> str:
    vol = _get_endpoint_volume()
    if vol is not None:
        try:
            cur = int(round(vol.GetMasterVolumeLevelScalar() * 100))
            new_lvl = max(0, min(100, cur + int(delta)))
            if new_lvl > 0 and vol.GetMute():
                vol.SetMute(0, None)
            vol.SetMasterVolumeLevelScalar(new_lvl / 100.0, None)
            actual = int(round(vol.GetMasterVolumeLevelScalar() * 100))
            return f"System volume changed from {cur}% to {actual}%."
        except Exception:
            pass
    steps = max(1, abs(int(delta)) // 2)
    _tap_vk(VK_VOLUME_UP if delta >= 0 else VK_VOLUME_DOWN, times=steps)
    return f"Adjusted system volume by {delta:+d}% via audio keys."


def set_system_mute(mute_state: bool | None) -> str:
    """mute_state=True (mute), False (unmute), None (toggle)."""
    vol = _get_endpoint_volume()
    if vol is not None:
        try:
            cur_mute = bool(vol.GetMute())
            target = (not cur_mute) if mute_state is None else bool(mute_state)
            vol.SetMute(1 if target else 0, None)
            actual_mute = bool(vol.GetMute())
            lvl = int(round(vol.GetMasterVolumeLevelScalar() * 100))
            return f"System audio {'muted' if actual_mute else 'unmuted'} (volume={lvl}%)."
        except Exception:
            pass
    _tap_vk(VK_VOLUME_MUTE, times=1)
    return "Toggled system audio mute via media key."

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
    """Finds best installed Start App (preferring exact/word-boundary desktop app over random partial matches)."""
    terms = APP_ALIASES.get(target_low, [target_low])
    apps = _get_start_apps()
    exact_desktop = []
    word_desktop = []
    web_wrappers = []

    banned = ("uninstall", "setup", "installer", "updater", "readme", "manual", "documentation")

    for app in apps:
        name_low = app["name"].lower()
        appid_low = app["appid"].lower()
        if any(b in name_low for b in banned):
            continue
        is_web = ("web" in name_low or "_crx_" in appid_low)

        if any(t == name_low or f"{t} desktop" == name_low or f"{t} app" == name_low for t in terms):
            (web_wrappers if is_web else exact_desktop).append(app)
        elif any(re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", name_low) for t in terms):
            (web_wrappers if is_web else word_desktop).append(app)

    if exact_desktop:
        return exact_desktop[0]
    if word_desktop:
        word_desktop.sort(key=lambda a: len(a["name"]))
        return word_desktop[0]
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
    """Builds compact live PC telemetry (foreground window, open apps, audio status, missing/installed app checks)."""
    fg = get_foreground_window_title() or "Desktop"
    open_wins = [title[:48] for _, title in list_open_windows()[:12]]
    apps = _get_start_apps()
    audio = get_audio_status()

    # Check common chat & media apps concisely
    key_apps = []
    for name in ("whatsapp", "telegram", "discord", "spotify", "instagram", "chrome", "brave", "notepad"):
        info = inspect_app_status(name)
        key_apps.append(f"{name.title()}={'YES' if info['installed'] else 'NO'}")

    req_low = (user_request or "").lower()
    mentioned = []
    for cand in ("whatsapp", "telegram", "discord", "spotify", "instagram", "netflix", "zoom", "slack", "youtube", "chatgpt", "vlc", "steam", "teams", "chrome", "brave", "edge", "notepad", "calculator", "vscode"):
        if cand in req_low:
            st = inspect_app_status(cand)
            if not st["installed"]:
                mentioned.append(f"{cand}=MISSING(web={st['web_url'] or 'search'},dl={st['download_url'] or 'Store'})")
            else:
                mentioned.append(f"{cand}=INSTALLED(open={st['is_open']})")

    audio_str = f"{audio['volume']}% (muted={audio['muted']})" if audio.get("ok") else "Unknown"
    lines = [
        f"FG_WIN: {fg}",
        f"OPEN_WINS: {' | '.join(open_wins) if open_wins else 'None'}",
        f"AUDIO: {audio_str}",
        f"INSTALLED({len(apps)}): {', '.join(key_apps)}",
    ]
    if mentioned:
        lines.append("TARGET_CHECK: " + " | ".join(mentioned))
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

    # 4. Launch Start App via explorer shell:AppsFolder (verify window actually opens & didn't crash!)
    if status["start_app"]:
        appid = status["start_app"]["appid"]
        try:
            subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{appid}"])
            if wait_for_window(low, timeout=5.0) or focus_window(low):
                return f"Launched {status['start_app']['name']} desktop app."
            return f"FAILED: '{t}' launched but its window crashed or did not open."
        except Exception as e:
            return f"FAILED: Could not start '{t}' ({e})."

    # 5. Direct Windows PATH executable (verify process stays alive & window appears!)
    if status["exe"]:
        try:
            proc = subprocess.Popen([status["exe"]])
            win_ok = wait_for_window(low, timeout=4.5) or focus_window(low)
            rc = proc.poll()
            if rc is not None and rc != 0:
                return f"FAILED: '{t}' crashed immediately on launch (exit code {rc})."
            if win_ok:
                return f"Opened {t} executable on PC."
            return f"FAILED: '{t}' did not open a visible window or crashed."
        except Exception as e:
            return f"FAILED: Could not run '{t}' ({e})."

    # 6. Start Menu shortcut (.lnk)
    if status["shortcut"]:
        try:
            os.startfile(status["shortcut"])
            if wait_for_window(low, timeout=4.5) or focus_window(low):
                return f"Opened {t} shortcut on PC."
            return f"FAILED: '{t}' shortcut launched but window crashed or did not open."
        except Exception as e:
            return f"FAILED: Could not open '{t}' shortcut ({e})."

    # 7. Registry-verified URI scheme
    if status["uri"]:
        try:
            subprocess.Popen(["cmd", "/c", "start", "", status["uri"]], shell=True)
            if wait_for_window(low, timeout=4.5) or focus_window(low):
                return f"Launched {t} via URI."
            return f"FAILED: '{t}' URI launched but window crashed or did not appear."
        except Exception as e:
            return f"FAILED: Could not open '{t}' URI ({e})."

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
            time.sleep(1.5)
            return f"Opened web URL: {url}."

    if act in ("volume_set", "set_volume", "volume"):
        raw_val = action.get("level", action.get("value", action.get("amount", 50)))
        return set_system_volume(int(float(raw_val)))

    if act in ("volume_up", "increase_volume"):
        step_val = abs(int(float(action.get("step", action.get("amount", 10)))))
        return change_system_volume(step_val)

    if act in ("volume_down", "decrease_volume"):
        step_val = abs(int(float(action.get("step", action.get("amount", 10)))))
        return change_system_volume(-step_val)

    if act in ("volume_get", "sound_status", "get_volume"):
        st = get_audio_status()
        if st.get("ok"):
            return f"Current system volume is {st['volume']}% (muted={st['muted']})."
        return "Unable to query audio status."

    if act == "mute":
        return set_system_mute(True)

    if act == "unmute":
        return set_system_mute(False)

    if act in ("toggle_mute", "mute_toggle"):
        return set_system_mute(None)

    if act in ("media_control", "media"):
        cmd = str(action.get("command") or action.get("target") or "play_pause").lower().strip()
        vk_map = {
            "play": VK_MEDIA_PLAY_PAUSE,
            "pause": VK_MEDIA_PLAY_PAUSE,
            "play_pause": VK_MEDIA_PLAY_PAUSE,
            "toggle": VK_MEDIA_PLAY_PAUSE,
            "next": VK_MEDIA_NEXT_TRACK,
            "skip": VK_MEDIA_NEXT_TRACK,
            "previous": VK_MEDIA_PREV_TRACK,
            "prev": VK_MEDIA_PREV_TRACK,
            "back": VK_MEDIA_PREV_TRACK,
            "stop": VK_MEDIA_STOP,
        }
        vk = vk_map.get(cmd, VK_MEDIA_PLAY_PAUSE)
        _tap_vk(vk, times=1)
        return f"Executed media control: {cmd}."

    if act in ("sound_settings", "audio_settings", "sound_mixer"):
        tgt = str(action.get("target", "")).lower().strip()
        if "mixer" in tgt or act == "sound_mixer":
            subprocess.Popen(["sndvol.exe"])
            return "Opened Windows Volume Mixer."
        if "panel" in tgt or "device" in tgt or "control" in tgt:
            subprocess.Popen(["control.exe", "mmsys.cpl"])
            return "Opened Windows Sound Control Panel."
        subprocess.Popen(["cmd", "/c", "start", "", "ms-settings:sound"], shell=True)
        return "Opened Windows Sound Settings."

    if act in ("brightness_set", "set_brightness"):
        lvl = max(0, min(100, int(float(action.get("level", action.get("value", 70))))))
        ps = f"(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods).WmiSetBrightness(1, {lvl})"
        return run_powershell(ps)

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
