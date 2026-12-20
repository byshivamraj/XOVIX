import ctypes
import difflib
import glob
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
import winreg
import pyautogui
import pyperclip

from control.screen_vision import save_screenshot
from control.ui_reader import (
    find_and_click_element,
    format_ui_map,
    invalidate_ui_cache,
    read_window_elements,
    warm_window_ui_cache,
)
from core.app_permissions import APP_PERMS
from core.windows_stats import get_system_stats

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


def _co_init():
    if comtypes is not None:
        try:
            comtypes.CoInitialize()
        except Exception:
            pass


def _get_endpoint_volume():
    if comtypes is None:
        return None
    _co_init()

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
        dev = enum.GetDefaultAudioEndpoint(0, 1)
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
    if comtypes is None:
        return 0.0
    _co_init()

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


_DUCK_LOCK = threading.Lock()
_DUCK_PREV_VOL: float | None = None
_BROWSER_EXES = {
    "chrome.exe", "brave.exe", "msedge.exe", "firefox.exe",
    "opera.exe", "opera_gx.exe", "vivaldi.exe", "arc.exe",
}
_SITE_TITLE_HINTS = {
    "youtube.com": "youtube",
    "mail.google.com": "gmail",
    "web.whatsapp.com": "whatsapp",
    "web.telegram.org": "telegram",
    "open.spotify.com": "spotify",
    "github.com": "github",
    "chatgpt.com": "chatgpt",
    "discord.com": "discord",
    "x.com": "x",
    "instagram.com": "instagram",
    "reddit.com": "reddit",
    "netflix.com": "netflix",
    "tradingview.com": "tradingview",
    "kite.zerodha.com": "kite",
    "groww.in": "groww",
    "notion.so": "notion",
    "app.slack.com": "slack",
    "outlook.live.com": "outlook",
    "calendar.google.com": "calendar",
}


def _get_hwnd_exe_name(hwnd: int) -> str:
    if not hwnd:
        return ""
    try:
        pid = ctypes.c_ulong(0)
        ctypes.windll.user32.GetWindowThreadProcessId(int(hwnd), ctypes.byref(pid))
        if not pid.value:
            return ""
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(512)
            size = ctypes.c_ulong(512)
            if ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value).lower()
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    except Exception:
        return ""
    return ""


def _find_open_browser_window() -> tuple[int | None, str]:
    """Returns (hwnd, title) of the most recently used open desktop browser window (never XOVIX!)."""
    for hwnd, title in list_open_windows():
        tl = title.lower()
        if "xovix" in tl or "diablo ai" in tl or "diablo mini" in tl:
            continue
        exe = _get_hwnd_exe_name(hwnd)
        if exe in _BROWSER_EXES:
            return hwnd, title
    return None, ""


def _focus_hwnd(hwnd: int) -> bool:
    if not hwnd or win32gui is None:
        return False
    try:
        if win32con and win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        ctypes.windll.user32.keybd_event(0x12, 0, 0, 0)
        ctypes.windll.user32.keybd_event(0x12, 0, 2, 0)
        win32gui.SetForegroundWindow(hwnd)
        time.sleep(0.14)
        return True
    except Exception:
        try:
            win32gui.ShowWindow(hwnd, 5)
            win32gui.SetForegroundWindow(hwnd)
            time.sleep(0.14)
            return True
        except Exception:
            return False


def smart_open_url(url: str, new_tab: bool = False) -> str:
    """Reuses the active browser tab by default via Ctrl+L instead of spamming new tabs!"""
    clean_url = (url or "").strip()
    if not clean_url:
        return "FAILED: Empty URL."
    if not clean_url.lower().startswith(("http://", "https://")):
        clean_url = f"https://{clean_url}"

    if not new_tab and win32gui is not None:
        hwnd, title = _find_open_browser_window()
        if hwnd:
            try:
                parsed = urllib.parse.urlparse(clean_url)
                host = parsed.netloc.lower().removeprefix("www.")
                is_bare_home = parsed.path in ("", "/") and not parsed.query
                hint = _SITE_TITLE_HINTS.get(host, "")
                # If already sitting on that exact bare homepage, just focus it without killing playback!
                if is_bare_home and hint and hint in title.lower():
                    _focus_hwnd(hwnd)
                    return f"Focused existing {hint.title()} tab ({clean_url})."

                if _focus_hwnd(hwnd):
                    fg_hwnd = win32gui.GetForegroundWindow()
                    fg_exe = _get_hwnd_exe_name(fg_hwnd)
                    if fg_exe in _BROWSER_EXES:
                        prev_clip = None
                        try:
                            prev_clip = pyperclip.paste()
                        except Exception:
                            pass
                        try:
                            pyperclip.copy(clean_url)
                            pyautogui.hotkey("ctrl", "l")
                            time.sleep(0.08)
                            pyautogui.hotkey("ctrl", "v")
                            time.sleep(0.06)
                            pyautogui.press("enter")
                            time.sleep(0.18)
                        finally:
                            if prev_clip is not None:
                                def _restore_clip():
                                    time.sleep(0.35)
                                    try:
                                        pyperclip.copy(prev_clip)
                                    except Exception:
                                        pass
                                threading.Thread(target=_restore_clip, daemon=True).start()
                        invalidate_ui_cache()
                        return f"Navigated current browser tab to {clean_url}."
            except Exception as e:
                print(f"[BROWSER REUSE NOTE] {e}")

    invalidate_ui_cache()
    webbrowser.open(clean_url)
    time.sleep(0.9)
    return f"Opened web URL: {clean_url}."


def resolve_youtube_first_video(query: str) -> tuple[str, str]:
    """Resolves the top real YouTube watch?v= video URL + title in <0.5s with zero API key."""
    q = re.sub(r"\s+", " ", (query or "")).strip()
    if not q:
        return "", ""
    # Strip trailing filler like "in low volume" or "on youtube"
    q_clean = re.sub(r"\b(?:on|in|at)\s+(?:youtube|low|high|medium|full)\s*(?:volume|voice|sound)?\b", "", q, flags=re.IGNORECASE).strip(" ,.?!")
    q_use = q_clean or q
    search_url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(q_use)
    try:
        req = urllib.request.Request(
            search_url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
                "Accept-Language": "en-IN,en;q=0.9,hi;q=0.8",
            },
        )
        with urllib.request.urlopen(req, timeout=5.5) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        # Prefer standard videoRenderer entries (skip Shorts/ads/channels!)
        m = re.search(
            r'"videoRenderer":\{"videoId":"([a-zA-Z0-9_-]{11})".*?"title":\{"runs":\[\{"text":"([^"]{1,120})"',
            html,
        )
        if m:
            vid_id = m.group(1)
            raw_title = m.group(2)
            try:
                title = json.loads(f'"{raw_title}"')
            except Exception:
                title = raw_title
            return f"https://www.youtube.com/watch?v={vid_id}", title[:90]
        vids = re.findall(r'"videoRenderer":\{"videoId":"([a-zA-Z0-9_-]{11})"', html)
        if vids:
            return f"https://www.youtube.com/watch?v={vids[0]}", q_use
    except Exception as e:
        print(f"[YT RESOLVE NOTE] {e}")
    return "", ""


def play_youtube_query(query: str, new_tab: bool = False) -> str:
    """Directly opens and auto-plays the top matching YouTube video inside the active browser tab."""
    q = (query or "").strip()
    if not q:
        return "FAILED: play_youtube requires a song/video query."
    vid_url, vid_title = resolve_youtube_first_video(q)
    if vid_url:
        nav_res = smart_open_url(vid_url, new_tab=new_tab)
        invalidate_ui_cache()
        if "failed:" in nav_res.lower():
            return nav_res
        return f"Playing YouTube video '{vid_title}' ({vid_url}). {nav_res}"
    # Graceful fallback: search page (caller knows watch?v= wasn't reached yet)
    fallback_url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(q)
    nav_res = smart_open_url(fallback_url, new_tab=new_tab)
    invalidate_ui_cache()
    return f"Opened YouTube search page (could not auto-resolve top video): {nav_res}"


def pause_media_or_duck(duck_level: float = 0.12) -> dict:
    """Pauses active song/media on wake word; if player ignores media key, temporarily ducks volume."""
    global _DUCK_PREV_VOL
    try:
        peak = float(get_system_audio_peak())
    except Exception:
        peak = 0.0
    if peak <= 0.015:
        return {"active": False, "paused": False, "ducked": False}

    # Try standard Windows play/pause key first (works on Spotify, YouTube in Brave/Chrome/Edge, VLC, etc.)
    _tap_vk(VK_MEDIA_PLAY_PAUSE, times=1)
    time.sleep(0.22)
    try:
        peak_after = float(get_system_audio_peak())
    except Exception:
        peak_after = 0.0

    if peak_after <= 0.025:
        return {"active": True, "paused": True, "ducked": False}

    # Player ignored media key (or ad/stream still loud) -> temporarily duck volume so XOVIX hears user cleanly!
    with _DUCK_LOCK:
        vol = _get_endpoint_volume()
        if vol is not None:
            try:
                cur = float(vol.GetMasterVolumeLevelScalar())
                if _DUCK_PREV_VOL is None and cur > duck_level + 0.04:
                    _DUCK_PREV_VOL = cur
                    vol.SetMasterVolumeLevelScalar(max(0.0, min(1.0, duck_level)), None)
                    return {"active": True, "paused": False, "ducked": True}
            except Exception:
                pass
    return {"active": True, "paused": False, "ducked": False}


def restore_ducked_audio() -> bool:
    """Restores master volume if XOVIX temporarily ducked it during a wake command."""
    global _DUCK_PREV_VOL
    with _DUCK_LOCK:
        prev = _DUCK_PREV_VOL
        _DUCK_PREV_VOL = None
    if prev is None:
        return False
    vol = _get_endpoint_volume()
    if vol is not None:
        try:
            vol.SetMasterVolumeLevelScalar(max(0.0, min(1.0, prev)), None)
            return True
        except Exception:
            pass
    return False


def set_system_volume(level: int) -> str:
    global _DUCK_PREV_VOL
    with _DUCK_LOCK:
        _DUCK_PREV_VOL = None  # Explicit user volume change supersedes prior duck!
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

    _tap_vk(VK_VOLUME_DOWN, times=50)
    if target > 0:
        _tap_vk(VK_VOLUME_UP, times=max(1, target // 2))
    return f"Adjusted system volume toward {target}% via audio keys."


def change_system_volume(delta: int) -> str:
    global _DUCK_PREV_VOL
    with _DUCK_LOCK:
        _DUCK_PREV_VOL = None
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
    global _DUCK_PREV_VOL
    with _DUCK_LOCK:
        _DUCK_PREV_VOL = None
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
    "phone_link": "ms-phone:",
    "phone link": "ms-phone:",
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
    "outlook": "https://outlook.live.com",
    "calendar": "https://calendar.google.com",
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
    "tradingview": "https://www.tradingview.com/chart/",
    "kite": "https://kite.zerodha.com",
    "zerodha": "https://kite.zerodha.com",
    "groww": "https://groww.in/stocks",
    "binance": "https://www.binance.com/en/trade/BTC_USDT",
    "slack": "https://app.slack.com",
    "teams": "https://teams.microsoft.com",
    "zoom": "https://app.zoom.us/wc",
    "notion": "https://www.notion.so",
    "phone_link": "https://www.microsoft.com/en-us/windows/sync-across-your-devices",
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
    "tradingview": "https://www.tradingview.com/desktop/",
    "notion": "https://www.notion.so/desktop",
    "slack": "https://slack.com/downloads/windows",
    "phone_link": "https://apps.microsoft.com/detail/9nmpj99vjbwv",
}

OFFICIAL_APPS = [
    {"id": "gmail", "name": "Gmail", "category": "Mail", "icon": "✉", "target": "gmail", "url": "https://mail.google.com"},
    {"id": "outlook", "name": "Outlook", "category": "Mail", "icon": "📧", "target": "outlook", "url": "https://outlook.live.com"},
    {"id": "whatsapp", "name": "WhatsApp", "category": "Calls/Chat", "icon": "💬", "target": "whatsapp", "url": "https://web.whatsapp.com"},
    {"id": "telegram", "name": "Telegram", "category": "Calls/Chat", "icon": "✈", "target": "telegram", "url": "https://web.telegram.org"},
    {"id": "phone_link", "name": "Phone Link", "category": "Calls/Chat", "icon": "📞", "target": "phone link", "url": "ms-phone:"},
    {"id": "discord", "name": "Discord", "category": "Calls/Chat", "icon": "🎧", "target": "discord", "url": "https://discord.com/app"},
    {"id": "zoom", "name": "Zoom", "category": "Calls/Chat", "icon": "📹", "target": "zoom", "url": "https://app.zoom.us/wc"},
    {"id": "teams", "name": "Teams", "category": "Calls/Chat", "icon": "👥", "target": "teams", "url": "https://teams.microsoft.com"},
    {"id": "calendar", "name": "Calendar", "category": "Schedule", "icon": "📅", "target": "calendar", "url": "https://calendar.google.com"},
    {"id": "tradingview", "name": "TradingView", "category": "Trades", "icon": "📈", "target": "tradingview", "url": "https://www.tradingview.com/chart/"},
    {"id": "kite", "name": "Zerodha Kite", "category": "Trades", "icon": "💹", "target": "kite", "url": "https://kite.zerodha.com"},
    {"id": "groww", "name": "Groww", "category": "Trades", "icon": "📊", "target": "groww", "url": "https://groww.in/stocks"},
    {"id": "binance", "name": "Binance", "category": "Trades", "icon": "₿", "target": "binance", "url": "https://www.binance.com/en/trade/BTC_USDT"},
    {"id": "slack", "name": "Slack", "category": "Work", "icon": "#", "target": "slack", "url": "https://app.slack.com"},
    {"id": "notion", "name": "Notion", "category": "Work", "icon": "📝", "target": "notion", "url": "https://www.notion.so"},
    {"id": "vscode", "name": "VS Code", "category": "Work", "icon": "💻", "target": "vscode", "url": "https://code.visualstudio.com"},
    {"id": "spotify", "name": "Spotify", "category": "Media", "icon": "🎵", "target": "spotify", "url": "https://open.spotify.com"},
    {"id": "chrome", "name": "Chrome", "category": "Browser", "icon": "🌐", "target": "chrome", "url": "https://www.google.com"},
]

APP_ALIASES = {
    "vscode": ["visual studio code", "code"],
    "vs code": ["visual studio code", "code"],
    "visual code": ["visual studio code", "code"],
    "dev c++": ["dev-c++", "devcpp"],
    "devc++": ["dev-c++", "devcpp"],
    "chrome": ["google chrome", "chrome"],
    "edge": ["microsoft edge", "msedge"],
    "telegram": ["telegram desktop", "telegram"],
    "whatsapp": ["whatsapp", "whatsapp desktop"],
    "phone_link": ["phone link", "your phone"],
    "phone link": ["phone link", "your phone"],
    "calc": ["calculator", "calc"],
    "file explorer": ["file explorer", "explorer"],
    "explorer": ["file explorer", "explorer"],
    "teams": ["microsoft teams", "teams"],
    "outlook": ["outlook", "microsoft outlook"],
}

_CACHE_LOCK = threading.RLock()
_START_APPS_CACHE: list[dict] = []
_START_APPS_CACHE_TIME = 0.0
_SHORTCUT_CACHE: list[tuple[str, str]] = []
_SHORTCUT_CACHE_TIME = 0.0
_REG_EXE_MAP: dict[str, str] = {}
_APP_STATUS_CACHE: dict[str, tuple[float, dict]] = {}
_REFRESHING_APPS = False


def _refresh_start_apps_sync():
    global _START_APPS_CACHE, _START_APPS_CACHE_TIME, _SHORTCUT_CACHE, _SHORTCUT_CACHE_TIME, _REFRESHING_APPS
    try:
        res = subprocess.run(
            [
                "powershell", "-NoProfile", "-Command",
                "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress",
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode == 0 and res.stdout.strip():
            data = json.loads(res.stdout.strip())
            if isinstance(data, dict):
                data = [data]
            if isinstance(data, list):
                parsed = [
                    {"name": str(item.get("Name", "")).strip(), "appid": str(item.get("AppID", "")).strip()}
                    for item in data if item.get("Name") and item.get("AppID")
                ]
                with _CACHE_LOCK:
                    _START_APPS_CACHE = parsed
                    _START_APPS_CACHE_TIME = time.time()
    except Exception:
        pass

    # Cache Start Menu + Desktop shortcuts (.lnk AND Steam/Epic .url game shortcuts!) + Registry exe paths!
    shortcuts: list[tuple[str, str]] = []
    search_dirs = [
        os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), r"Microsoft\Windows\Start Menu\Programs"),
        os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
        os.path.join(os.path.expanduser("~"), "Desktop"),
        os.path.join(os.environ.get("PUBLIC", r"C:\Users\Public"), "Desktop"),
    ]
    for base in search_dirs:
        if os.path.exists(base):
            is_desktop = base.lower().endswith("desktop")
            for pat in ("*.lnk", "*.url"):
                if is_desktop:
                    for sc in glob.glob(os.path.join(base, pat)):
                        shortcuts.append((os.path.basename(sc).lower(), sc))
                else:
                    for sc in glob.glob(os.path.join(base, "**", pat), recursive=True):
                        shortcuts.append((os.path.basename(sc).lower(), sc))
    try:
        _get_registry_installed_apps()
    except Exception:
        pass
    with _CACHE_LOCK:
        _SHORTCUT_CACHE = shortcuts
        _SHORTCUT_CACHE_TIME = time.time()
        _APP_STATUS_CACHE.clear()
        _REFRESHING_APPS = False


def warm_app_cache():
    """Call in a background thread on startup so OS telemetry stays instant (<20ms)."""
    global _REFRESHING_APPS
    with _CACHE_LOCK:
        if _REFRESHING_APPS:
            return
        _REFRESHING_APPS = True
    threading.Thread(target=_refresh_start_apps_sync, daemon=True).start()


def _get_start_apps(force_refresh: bool = False) -> list[dict]:
    with _CACHE_LOCK:
        fresh = bool(_START_APPS_CACHE) and (time.time() - _START_APPS_CACHE_TIME < 300)
        cached = list(_START_APPS_CACHE)
    if force_refresh:
        _refresh_start_apps_sync()
        with _CACHE_LOCK:
            return list(_START_APPS_CACHE)
    if not fresh:
        warm_app_cache()
    return cached


def _uri_scheme_exists(scheme_colon: str) -> bool:
    scheme = scheme_colon.rstrip(":").strip()
    if not scheme or scheme in ("calc", "notepad", "mspaint", "wt", "cmd"):
        return shutil.which(scheme) is not None or shutil.which(f"{scheme}.exe") is not None
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, scheme) as key:
            winreg.OpenKey(key, r"shell\open\command").Close()
            return True
    except OSError:
        return False


def _norm_app(text: str) -> str:
    """Alphanumeric-only normalized name so 'SK Launcher' == 'SKlauncher' and 'Anti Gravity' == 'Antigravity'."""
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def _match_score(query: str, candidate: str) -> float:
    qn = _norm_app(query)
    cn = _norm_app(candidate)
    if not qn or not cn:
        return 0.0
    if qn == cn:
        return 1.0
    if len(qn) >= 3 and re.search(rf"(?<![a-z0-9]){re.escape(query.lower().strip())}(?![a-z0-9])", candidate.lower()):
        return 0.94
    if len(qn) >= 4 and (qn in cn or (len(cn) >= 5 and cn in qn)):
        return 0.89
    if len(qn) >= 4 and len(cn) >= 4:
        return difflib.SequenceMatcher(None, qn, cn).ratio()
    return 0.0


def _find_start_menu_shortcut(app_name: str):
    name = app_name.lower().strip()
    with _CACHE_LOCK:
        fresh = bool(_SHORTCUT_CACHE) and (time.time() - _SHORTCUT_CACHE_TIME < 300)
        shortcuts = list(_SHORTCUT_CACHE)
    if not fresh:
        warm_app_cache()
    terms = APP_ALIASES.get(name, [name])
    banned = ("uninstall", "setup", "installer", "updater", "readme", "manual", "faq")
    best_sc, best_score = None, 0.0
    for fname, lnk in shortcuts:
        if any(b in fname for b in banned):
            continue
        stem = os.path.splitext(fname)[0]
        for t in terms:
            sc = _match_score(t, stem)
            if sc > best_score:
                best_score, best_sc = sc, lnk
    return best_sc if best_score >= 0.80 else None


def _match_start_app(target_low: str):
    terms = APP_ALIASES.get(target_low, [target_low])
    apps = _get_start_apps()
    banned = ("uninstall", "setup", "installer", "updater", "readme", "manual", "documentation", "faq")
    scored = []
    for app in apps:
        name_low = app["name"].lower()
        appid_low = app["appid"].lower()
        if any(b in name_low for b in banned):
            continue
        is_web = ("web" in name_low or "_crx_" in appid_low)
        top = max((_match_score(t, name_low) for t in terms), default=0.0)
        if top >= 0.80:
            scored.append((top, 0 if is_web else 1, -len(app["name"]), app))
    if not scored:
        return None
    scored.sort(key=lambda x: (round(x[0], 2), x[1], x[2]), reverse=True)
    return scored[0][3]


def get_foreground_window_title() -> str:
    if win32gui is None:
        return ""
    try:
        hwnd = win32gui.GetForegroundWindow()
        return win32gui.GetWindowText(hwnd).strip() if hwnd else ""
    except Exception:
        return ""


def _find_window_hwnd(query: str):
    if win32gui is None:
        return None
    q = (query or "").lower().strip()
    if not q:
        return None
    terms = APP_ALIASES.get(q, [q])
    wins = list_open_windows()
    for hwnd, title in wins:
        t_low = title.lower()
        if any(term in t_low or (_norm_app(term) and len(_norm_app(term)) >= 4 and _norm_app(term) in _norm_app(t_low)) for term in terms):
            return hwnd
    best_hwnd, best_sc = None, 0.0
    for hwnd, title in wins:
        sc = max((_match_score(term, title) for term in terms), default=0.0)
        if sc > best_sc:
            best_sc, best_hwnd = sc, hwnd
    return best_hwnd if best_sc >= 0.80 else None


def list_open_windows() -> list[tuple[int, str]]:
    if win32gui is None:
        return []
    wins = []

    def _cb(hwnd, _):
        try:
            if win32gui.IsWindowVisible(hwnd):
                title = win32gui.GetWindowText(hwnd).strip()
                if title and title not in ("Program Manager", "Windows Input Experience"):
                    wins.append((hwnd, title))
        except Exception:
            pass

    try:
        win32gui.EnumWindows(_cb, None)
    except Exception:
        pass
    return wins


def focus_window(query: str) -> bool:
    q = (query or "").lower().strip()
    hwnd = _find_window_hwnd(query)
    # Smart browser fallback: if LLM guesses 'chrome' when user runs Brave/Edge/Firefox, focus the actual open browser!
    if not hwnd and q in ("chrome", "google chrome", "brave", "edge", "microsoft edge", "firefox", "opera", "browser", "web browser"):
        b_hwnd, _ = _find_open_browser_window()
        if b_hwnd:
            hwnd = b_hwnd
    if not hwnd or win32gui is None:
        return False
    try:
        if win32con and win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        ctypes.windll.user32.keybd_event(0x12, 0, 0, 0)
        ctypes.windll.user32.keybd_event(0x12, 0, 2, 0)
        win32gui.SetForegroundWindow(hwnd)
        time.sleep(0.12)
        warm_window_ui_cache(hwnd)
        return True
    except Exception:
        try:
            win32gui.ShowWindow(hwnd, 5)
            win32gui.SetForegroundWindow(hwnd)
            time.sleep(0.12)
            return True
        except Exception:
            return False


def wait_for_window(target: str, timeout: float = 5.0) -> bool:
    q = (target or "").lower().strip()
    terms = APP_ALIASES.get(q, [q])
    deadline = time.time() + timeout
    while time.time() < deadline:
        fg = get_foreground_window_title().lower()
        if any(t in fg for t in terms):
            time.sleep(0.30)
            return True
        if focus_window(q):
            time.sleep(0.30)
            return True
        time.sleep(0.22)
    return False


def inspect_app_status(target: str, force: bool = False) -> dict:
    t = (target or "").strip()
    low = t.lower()
    open_titles = [title for _, title in list_open_windows()]
    terms = APP_ALIASES.get(low, [low])
    is_open = any(any(term in title.lower() for term in terms) for title in open_titles)

    now = time.time()
    cached = None
    if not force:
        with _CACHE_LOCK:
            entry = _APP_STATUS_CACHE.get(low)
            if entry and (now - entry[0] < 90):
                cached = dict(entry[1])
    if cached is not None:
        cached["is_open"] = is_open
        return cached

    start_app = _match_start_app(low)
    shortcut = _find_start_menu_shortcut(low)
    with _CACHE_LOCK:
        reg_exe = _REG_EXE_MAP.get(low)
        if not reg_exe:
            best_exe, best_sc = None, 0.0
            for rk, rv in _REG_EXE_MAP.items():
                sc = _match_score(low, rk)
                if sc > best_sc:
                    best_sc, best_exe = sc, rv
            if best_sc >= 0.80:
                reg_exe = best_exe
    exe = shutil.which(low) or shutil.which(f"{low}.exe") or (reg_exe if (reg_exe and os.path.exists(reg_exe)) else None)
    uri = URI_SCHEMES.get(low)
    uri_ok = bool(uri and _uri_scheme_exists(uri))

    info = {
        "target": t,
        "installed": bool(start_app or shortcut or exe or uri_ok),
        "is_open": is_open,
        "start_app": start_app,
        "shortcut": shortcut,
        "exe": exe,
        "uri": uri if uri_ok else None,
        "web_url": WEB_URLS.get(low),
        "download_url": DOWNLOAD_PAGES.get(low),
    }
    with _CACHE_LOCK:
        _APP_STATUS_CACHE[low] = (now, dict(info))
    return info


def get_official_apps_status() -> list[dict]:
    out = []
    for app in OFFICIAL_APPS:
        st = inspect_app_status(app["target"])
        out.append({
            **app,
            "installed": st["installed"],
            "is_open": st["is_open"],
            "allowed": APP_PERMS.is_allowed(app["name"]) and APP_PERMS.is_allowed(app["target"]),
        })
    return out


def _clean_registry_exe(raw_icon: str) -> str:
    s = str(raw_icon or "").strip()
    if not s:
        return ""
    if "," in s:
        s = s.rsplit(",", 1)[0].strip()
    s = s.strip('"').strip("'")
    low = s.lower()
    if not low.endswith(".exe") or not os.path.exists(s):
        return ""
    base = os.path.basename(low)
    if any(bad in base for bad in ("unins", "setup", "install", "update", "helper", "crash", "mainten", "clicktorun", "onedrive.app")):
        return ""
    return s


def _get_registry_installed_apps() -> list[str]:
    """Reads real desktop programs installed on this PC from Windows Uninstall Registry keys."""
    found = []
    exe_map: dict[str, str] = {}
    banned = (
        "redistributable", "visual c++", "runtime", "sdk", "update for", "hotfix",
        "driver", "webview2", "launcher prerequisites", "windows desktop runtime",
        ".net ", "setup", "uninstall", "installer", "helper", "component", "service",
    )
    roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, sub in roots:
        try:
            with winreg.OpenKey(hive, sub) as key:
                n = winreg.QueryInfoKey(key)[0]
                for i in range(n):
                    try:
                        sk_name = winreg.EnumKey(key, i)
                        with winreg.OpenKey(key, sk_name) as sk:
                            dn, _ = winreg.QueryValueEx(sk, "DisplayName")
                            name = str(dn or "").strip()
                            low = name.lower()
                            if not name or len(name) < 2 or any(b in low for b in banned):
                                continue
                            # Skip system/Windows internal entries
                            try:
                                sys_comp, _ = winreg.QueryValueEx(sk, "SystemComponent")
                                if int(sys_comp or 0) == 1:
                                    continue
                            except OSError:
                                pass
                            try:
                                raw_icon, _ = winreg.QueryValueEx(sk, "DisplayIcon")
                                exe_p = _clean_registry_exe(raw_icon)
                                if exe_p and low not in exe_map:
                                    exe_map[low] = exe_p
                            except OSError:
                                pass
                            found.append(name)
                    except OSError:
                        continue
        except OSError:
            continue
    with _CACHE_LOCK:
        _REG_EXE_MAP.update(exe_map)
    return found


def get_all_software_apps() -> list[dict]:
    """Dynamically detects ONLY real software actually installed on this user's PC (zero prebuilt lists!)."""
    if not _START_APPS_CACHE:
        _refresh_start_apps_sync()
    open_titles = [title.lower() for _, title in list_open_windows()]
    seen = set()
    items = []
    banned = (
        "uninstall", "readme", "release notes", "license", "documentation", "manual",
        "reference", "website", "help", "changelog", "redistributable", "visual c++",
    )

    def _add(raw_name: str, source_tag: str):
        name = raw_name.strip()
        low = name.lower()
        if not name or low in seen or any(b in low for b in banned):
            return
        seen.add(low)
        is_open = any(len(low) >= 3 and low in title for title in open_titles)
        items.append({
            "id": low,
            "name": name,
            "target": name,
            "category": source_tag,
            "installed": True,
            "is_open": is_open,
            "allowed": APP_PERMS.is_allowed(name),
        })

    for app in _START_APPS_CACHE:
        _add(app["name"], "Start Menu / Store")

    for reg_name in _get_registry_installed_apps():
        _add(reg_name, "Installed Program")

    items.sort(key=lambda a: (0 if a["is_open"] else 1, a["name"].lower()))
    return items


def _find_matching_installed_apps(user_request: str, limit: int = 8) -> list[str]:
    """Dynamically matches ANY installed PC app/game mentioned in the user's request (normalized + fuzzy!)."""
    if not _START_APPS_CACHE:
        _refresh_start_apps_sync()
    words = [w for w in re.findall(r"[a-zA-Z0-9]+", (user_request or "").lower()) if len(w) >= 2]
    stop = {"open", "launch", "start", "close", "check", "find", "play", "app", "the", "my", "on", "in", "pc", "for", "and", "to", "me", "it", "is", "not", "kholo", "khol", "karo", "kar", "band", "please", "bhai", "yaar", "said", "want", "show", "there", "that", "this", "why", "website", "installed", "with"}
    queries = []
    for i, w in enumerate(words):
        if w not in stop and len(w) >= 3:
            queries.append(w)
        if i + 1 < len(words) and not (words[i] in stop and words[i + 1] in stop):
            queries.append(f"{words[i]} {words[i + 1]}")
    if not queries:
        return []

    seen = set()
    candidates = []
    with _CACHE_LOCK:
        for a in _START_APPS_CACHE:
            nm = a["name"].strip()
            if nm and nm.lower() not in seen:
                seen.add(nm.lower())
                candidates.append(nm)
        for rk in _REG_EXE_MAP:
            if rk not in seen:
                seen.add(rk)
                candidates.append(rk)
        for fname, _ in _SHORTCUT_CACHE:
            stem = os.path.splitext(fname)[0].strip()
            if stem and stem.lower() not in seen and "uninstall" not in stem.lower():
                seen.add(stem.lower())
                candidates.append(stem)

    open_titles = [t.lower() for _, t in list_open_windows()]
    scored = []
    for cand in candidates:
        cn = _norm_app(cand)
        if len(cn) < 3:
            continue
        best = 0.0
        for q in queries:
            qn = _norm_app(q)
            if len(qn) < 3:
                continue
            sc = _match_score(q, cand)
            if sc > best:
                best = sc
        if best >= 0.80:
            is_open = any(cn in _norm_app(t) for t in open_titles)
            scored.append((best, 1 if is_open else 0, cand + (" [OPEN]" if is_open else "")))
    scored.sort(key=lambda x: (round(x[0], 2), x[1]), reverse=True)
    return [x[2] for x in scored[:limit]]


def get_system_snapshot(user_request: str = "") -> str:
    fg = get_foreground_window_title() or "Desktop"
    fg_hwnd = win32gui.GetForegroundWindow() if win32gui is not None else 0
    fg_exe = _get_hwnd_exe_name(fg_hwnd) if fg_hwnd else ""
    open_wins = [title[:48] for _, title in list_open_windows()[:12]]
    _, br_title = _find_open_browser_window()
    audio = get_audio_status()
    stats = get_system_stats()

    matched_apps = _find_matching_installed_apps(user_request)
    audio_str = f"{audio['volume']}% (muted={audio['muted']})" if audio.get("ok") else "Unknown"
    bat_str = f"{stats['battery']}% ({'charging' if stats['charging'] else 'battery'})" if stats.get("battery") is not None else "AC/Desktop"
    lines = [
        f"FG_WIN: {fg}" + (f" [{fg_exe}]" if fg_exe else ""),
        f"OPEN_BROWSER: {br_title[:52] if br_title else 'None open'}",
        f"OPEN_WINS: {' | '.join(open_wins) if open_wins else 'None'}",
        f"HW: CPU={stats['cpu']}% RAM={stats['ram']}% ({stats['ram_used_gb']}/{stats['ram_total_gb']}GB) BAT={bat_str} NET={'ONLINE' if stats['online'] else 'OFFLINE'}",
        f"AUDIO: {audio_str}",
    ]
    if matched_apps:
        lines.append(f"MATCHED_INSTALLED_APPS({len(_START_APPS_CACHE)} total on PC): {', '.join(matched_apps)}")
    else:
        lines.append(f"INSTALLED_APPS_COUNT: {len(_START_APPS_CACHE)} (use open_app first for any app name!)")
    return "\n".join(lines)


def _looks_like_domain_url(text: str) -> bool:
    low = text.lower().strip()
    if low.startswith(("http://", "https://")):
        return True
    if " " in low or os.path.exists(text):
        return False
    # Exclude local source/code filenames so "main.py" is never opened as https://main.py!
    non_web_exts = (
        ".py", ".js", ".ts", ".jsx", ".tsx", ".css", ".html", ".json", ".jsonl",
        ".txt", ".md", ".cpp", ".c", ".h", ".java", ".cs", ".exe", ".bat", ".ps1",
        ".vbs", ".lnk", ".pdf", ".docx", ".xlsx", ".csv", ".zip", ".mp3", ".mp4", ".png", ".jpg",
    )
    if any(low.endswith(ext) for ext in non_web_exts):
        return False
    return bool(re.match(r"^[a-z0-9-]+(\.[a-z0-9-]+)+(:\d+)?(/.*)?$", low))


def _safe_open_uri(uri: str) -> bool:
    """Opens URI protocols cleanly without shell=True command injection risk."""
    if not uri or any(c in uri for c in ("&", "|", ";", "`", "\n", "\r")):
        return False
    try:
        os.startfile(uri)
        return True
    except Exception:
        return False


def smart_open(target: str) -> str:
    t = (target or "").strip()
    low = t.lower()
    if not t:
        return "FAILED: No target provided."

    # 0. Respect per-app ON/OFF permission switch
    if not APP_PERMS.is_allowed(t):
        return f"BLOCKED: AI access to '{t}' is turned OFF in Official Apps."

    # 1. Direct Web URL (excluding local filenames!)
    if _looks_like_domain_url(t):
        url = t if low.startswith(("http://", "https://")) else f"https://{t}"
        return smart_open_url(url)

    # 2. If already open, bring cleanly to foreground!
    if focus_window(low):
        return f"Focused open {t} window."

    # 3. Inspect real installation status (refresh cache if empty)
    if not _START_APPS_CACHE:
        _refresh_start_apps_sync()
    status = inspect_app_status(t)

    # 4. Launch Start App via explorer shell:AppsFolder
    if status["start_app"]:
        appid = status["start_app"]["appid"]
        try:
            subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{appid}"])
            if wait_for_window(low, timeout=5.5) or focus_window(low):
                return f"Launched {status['start_app']['name']} desktop app."
            return f"FAILED: '{t}' launched but its window crashed or did not open."
        except Exception as e:
            return f"FAILED: Could not start '{t}' ({e})."

    # 5. Direct PATH or Registry-detected desktop executable (works for ANY newly installed app/game!)
    if status["exe"]:
        try:
            proc = subprocess.Popen([status["exe"]])
            win_ok = wait_for_window(low, timeout=6.5) or focus_window(low)
            rc = proc.poll()
            if rc is not None and rc != 0:
                return f"FAILED: '{t}' crashed immediately on launch (exit code {rc})."
            if win_ok:
                return f"Opened {t} executable on PC."
            if rc is None:
                return f"Launched {t} — window is still loading."
            return f"FAILED: '{t}' did not open a visible window or crashed."
        except Exception as e:
            return f"FAILED: Could not run '{t}' ({e})."

    # 6. Start Menu or Desktop shortcut (.lnk / Steam & Epic .url games!)
    if status["shortcut"]:
        try:
            os.startfile(status["shortcut"])
            if wait_for_window(low, timeout=7.5) or focus_window(low):
                return f"Opened {t} shortcut on PC."
            return f"Launched {t} shortcut — waiting for window/game launcher to finish loading."
        except Exception as e:
            return f"FAILED: Could not open '{t}' shortcut ({e})."

    # 7. Registry-verified URI scheme (safe os.startfile, zero shell=True!)
    if status["uri"]:
        if _safe_open_uri(status["uri"]):
            if wait_for_window(low, timeout=4.5) or focus_window(low):
                return f"Launched {t} via URI."
            return f"FAILED: '{t}' URI launched but window crashed or did not appear."
        return f"FAILED: Could not open '{t}' URI."

    # 8. Web-first official apps fallback
    if low in ("youtube", "google", "gmail", "outlook", "calendar", "github", "chatgpt", "netflix", "x", "twitter", "facebook", "reddit", "whatsapp web", "tradingview", "kite", "zerodha", "groww", "binance", "slack", "notion"):
        key = "kite" if low == "zerodha" else low
        url = WEB_URLS[key]
        return smart_open_url(url)

    web_opt = status.get("web_url")
    dl_opt = status.get("download_url")
    return (
        f"MISSING_APP: '{t}' desktop app is not installed on this PC. "
        f"Options: web_url={web_opt or 'none'}, download_url={dl_opt or 'Microsoft Store / winget'}."
    )


def open_official_app(target: str) -> str:
    low = (target or "").strip().lower().replace(" ", "_")
    alt = low.replace("_", " ")
    # Try desktop app first if natively installed
    if inspect_app_status(alt)["installed"]:
        return smart_open(alt)
    if low in WEB_URLS:
        return smart_open_url(WEB_URLS[low])
    if alt in WEB_URLS:
        return smart_open_url(WEB_URLS[alt])
    return smart_open(target)


def install_or_download_app(target: str) -> str:
    t = (target or "").strip()
    low = t.lower()
    if not t:
        return "No target specified to install."
    dl = DOWNLOAD_PAGES.get(low)
    if dl:
        return smart_open_url(dl, new_tab=True)
    q = urllib.parse.quote(t)
    if _safe_open_uri(f"ms-windows-store://search/?query={q}"):
        return f"Opened Microsoft Store search for '{t}'."
    return smart_open_url(f"https://www.google.com/search?q=download+{q}+windows")


def run_powershell(cmd: str) -> str:
    # Block slow accidental recursive home-drive scans that always time out
    low = (cmd or "").lower()
    if "-recurse" in low and any(p in low for p in ("userprofile", "c:\\\"", "c:\\ ", "c:\\'", "env:homedrive")):
        return (
            "FAILED: Refused slow recursive scan of entire home/C: drive (causes timeout). "
            "Check the visible screen, clipboard, or specify the exact project folder instead."
        )
    # Block catastrophic destructive shell commands (security safeguard)
    blocked_ps = (
        "format-volume", "diskpart", "bcdedit", "cipher /w",
        "remove-item -recurse c:\\", "remove-item c:\\ -recurse",
        "del /s /q c:\\", "rd /s /q c:\\", "rm -rf /", "reg delete hklm",
        "stop-computer", "restart-computer", "clear-disk",
    )
    if any(b in re.sub(r"\s+", " ", low) for b in blocked_ps):
        return "BLOCKED: Refused potentially destructive system command."
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", f"[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; {cmd}"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=12,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (res.stdout or res.stderr or "").strip()
        if res.returncode != 0 and not out:
            return f"FAILED: PowerShell exited with code {res.returncode}."
        if res.returncode != 0:
            return f"FAILED: {out[:800]}"
        return out[:900] if out else "PowerShell completed."
    except subprocess.TimeoutExpired:
        return "FAILED: PowerShell command timed out after 12s — use a narrower path or direct shortcut."
    except Exception as e:
        return f"FAILED: PowerShell error: {e}"


def _extract_target(action: dict) -> str:
    """Resiliently extracts target app/window/URL even if an LLM sends an alternate key name."""
    for k in ("target", "app", "name", "window", "application", "program", "query", "value"):
        val = action.get(k)
        if val is not None and str(val).strip():
            return str(val).strip()
    return ""


def execute_action(
    action: dict,
    screen_w: int,
    screen_h: int,
    origin_x: int = 0,
    origin_y: int = 0,
) -> str:
    act = str(action.get("action", "")).lower().strip()

    if act in ("click_element", "double_click_element", "click_ui"):
        tgt = str(action.get("target") or action.get("name") or action.get("label") or _extract_target(action) or "").strip()
        res_el = find_and_click_element(tgt, double_click=(act == "double_click_element"))
        invalidate_ui_cache()
        return res_el

    if act in ("play_youtube", "youtube_play"):
        q = str(action.get("query") or action.get("target") or action.get("text") or "").strip()
        return play_youtube_query(q, new_tab=bool(action.get("new_tab", False)))

    if act in ("read_screen_ui", "inspect_ui"):
        tgt = str(action.get("target") or action.get("query") or "").strip()
        info = read_window_elements(query=tgt, max_items=40, force_refresh=True)
        return format_ui_map(info) or "No readable UI elements found on active window."

    if act in ("click", "double_click", "right_click"):
        raw_x = float(action.get("x", 500))
        raw_y = float(action.get("y", 500))
        x = origin_x + int((raw_x / 1000.0) * screen_w)
        y = origin_y + int((raw_y / 1000.0) * screen_h)
        x = max(origin_x, min(origin_x + screen_w - 1, x))
        y = max(origin_y, min(origin_y + screen_h - 1, y))
        button = "right" if act == "right_click" else str(action.get("button", "left")).lower()
        clicks = 2 if act == "double_click" else int(action.get("clicks", 1))
        pyautogui.click(x=x, y=y, clicks=clicks, button=button)
        return f"Clicked {button} at ({x}, {y})."

    if act == "move_to":
        x = origin_x + int((float(action.get("x", 500)) / 1000.0) * screen_w)
        y = origin_y + int((float(action.get("y", 500)) / 1000.0) * screen_h)
        pyautogui.moveTo(x=x, y=y, duration=0.14)
        return f"Moved cursor to ({x}, {y})."

    if act == "drag":
        x1 = origin_x + int((float(action.get("x", 400)) / 1000.0) * screen_w)
        y1 = origin_y + int((float(action.get("y", 400)) / 1000.0) * screen_h)
        x2 = origin_x + int((float(action.get("x2", 600)) / 1000.0) * screen_w)
        y2 = origin_y + int((float(action.get("y2", 600)) / 1000.0) * screen_h)
        pyautogui.moveTo(x=x1, y=y1, duration=0.08)
        pyautogui.dragTo(x=x2, y=y2, duration=0.35, button="left")
        return f"Dragged from ({x1}, {y1}) to ({x2}, {y2})."

    if act == "type":
        text = str(action.get("text", ""))
        if text:
            prev_clip = None
            try:
                prev_clip = pyperclip.paste()
            except Exception:
                pass
            try:
                pyperclip.copy(text)
                time.sleep(0.05)
                pyautogui.hotkey("ctrl", "v")
                time.sleep(0.08)
            except Exception:
                pyautogui.write(text, interval=0.012)
            finally:
                if prev_clip is not None:
                    def _restore():
                        time.sleep(0.25)
                        try:
                            pyperclip.copy(prev_clip)
                        except Exception:
                            pass
                    threading.Thread(target=_restore, daemon=True).start()

        if action.get("enter", False):
            time.sleep(0.10)
            pyautogui.press("enter")
            invalidate_ui_cache()
            return f"Typed '{text}' and pressed enter."
        invalidate_ui_cache()
        return f"Typed '{text}'."

    if act == "read_clipboard":
        try:
            content = str(pyperclip.paste() or "")
            return f"CLIPBOARD: {content[:900]}" if content else "Clipboard is empty."
        except Exception as e:
            return f"FAILED: Could not read clipboard: {e}"

    if act == "hotkey":
        keys = action.get("keys", [])
        if isinstance(keys, list) and keys:
            clean_keys = [str(k).lower().strip() for k in keys]
            pyautogui.hotkey(*clean_keys)
            invalidate_ui_cache()
            return f"Pressed {'+'.join(clean_keys)}."

    if act == "press":
        key = str(action.get("key", "enter")).lower().strip()
        pyautogui.press(key)
        invalidate_ui_cache()
        return f"Pressed {key}."

    if act == "scroll":
        amount = int(action.get("amount", -450))
        if action.get("x") is not None and action.get("y") is not None:
            sx = origin_x + int((float(action["x"]) / 1000.0) * screen_w)
            sy = origin_y + int((float(action["y"]) / 1000.0) * screen_h)
            pyautogui.moveTo(x=sx, y=sy, duration=0.05)
        pyautogui.scroll(amount)
        return f"Scrolled {amount}."

    if act in ("create_file", "write_code_file", "save_file"):
        file_path = str(action.get("path") or action.get("filename") or "generated_code.py").strip()
        content = str(action.get("content") or action.get("code") or action.get("text") or "")
        if not os.path.isabs(file_path):
            desktop = os.path.join(os.path.expanduser("~"), "Desktop")
            base = desktop if os.path.exists(desktop) else os.getcwd()
            file_path = os.path.join(base, file_path)
        try:
            abs_fp = os.path.abspath(file_path)
            low_fp = abs_fp.lower()
            # Security safeguard: never write executables/scripts into Windows Startup or system dirs
            if "\\start menu\\programs\\startup" in low_fp or low_fp.startswith(("c:\\windows\\", "c:\\program files")):
                return "BLOCKED: Refused writing directly into system or Windows Startup directory."
            if os.path.splitext(low_fp)[1] in (".exe", ".dll", ".sys", ".scr"):
                return "BLOCKED: Refused creating executable/system binary file directly."
            os.makedirs(os.path.dirname(abs_fp), exist_ok=True)
            with open(abs_fp, "w", encoding="utf-8") as f:
                f.write(content)
            return f"Saved file to {abs_fp}."
        except Exception as e:
            return f"FAILED: Could not save file: {e}"

    if act == "save_screenshot":
        p = str(action.get("path") or "").strip()
        if not p:
            pics = os.path.join(os.path.expanduser("~"), "Pictures")
            if not os.path.exists(pics):
                pics = os.path.join(os.path.expanduser("~"), "Desktop")
            os.makedirs(pics, exist_ok=True)
            p = os.path.join(pics, f"xovix_shot_{time.strftime('%Y%m%d_%H%M%S')}.jpg")
        return save_screenshot(p)

    if act == "system_info":
        st = get_system_stats()
        au = get_audio_status()
        bat = f"{st['battery']}% ({'charging' if st['charging'] else 'on battery'})" if st["battery"] is not None else "Desktop/AC"
        return f"CPU: {st['cpu']}% | RAM: {st['ram']}% ({st['ram_used_gb']}/{st['ram_total_gb']} GB) | Battery: {bat} | Audio: {au.get('volume')}% (muted={au.get('muted')}) | Net: {'Online' if st['online'] else 'Offline'}"

    if act == "close_tab":
        pyautogui.hotkey("ctrl", "w")
        return "Closed active tab."

    if act == "close_window":
        fg_now = get_foreground_window_title().lower()
        if "xovix" in fg_now or "diablo ai" in fg_now or "diablo mini" in fg_now:
            return "SKIPPED: Protected XOVIX window from accidental close_window (Alt+F4)."
        pyautogui.hotkey("alt", "f4")
        return f"Closed active window ({fg_now or 'window'})."

    if act == "maximize_window":
        tgt = _extract_target(action)
        if tgt and not APP_PERMS.is_allowed(tgt):
            return f"BLOCKED: AI access to '{tgt}' is turned OFF in Official Apps."
        if tgt:
            hwnd = _find_window_hwnd(tgt)
            if hwnd and win32gui and win32con:
                win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
                return f"Maximized '{tgt}'."
        pyautogui.hotkey("win", "up")
        return "Maximized active window."

    if act == "minimize_window":
        tgt = _extract_target(action)
        if tgt and not APP_PERMS.is_allowed(tgt):
            return f"BLOCKED: AI access to '{tgt}' is turned OFF in Official Apps."
        if tgt:
            hwnd = _find_window_hwnd(tgt)
            if hwnd and win32gui and win32con:
                win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
                return f"Minimized '{tgt}'."
        pyautogui.hotkey("win", "down")
        return "Minimized active window."

    if act == "restore_window":
        tgt = _extract_target(action)
        if tgt and not APP_PERMS.is_allowed(tgt):
            return f"BLOCKED: AI access to '{tgt}' is turned OFF in Official Apps."
        if tgt and focus_window(tgt):
            return f"Restored '{tgt}'."
        return f"FAILED: Window '{tgt}' not found."

    if act == "snap_window":
        direction = str(action.get("direction") or _extract_target(action) or "left").lower().strip()
        pyautogui.hotkey("win", "right" if "right" in direction else "left")
        return f"Snapped active window {direction}."

    if act == "minimize_all":
        pyautogui.hotkey("win", "d")
        return "Toggled desktop (minimize all)."

    if act == "focus_window":
        target = _extract_target(action)
        if not target:
            return "FAILED: focus_window requires 'target' window name (e.g. 'chrome', 'whatsapp')."
        if not APP_PERMS.is_allowed(target):
            return f"BLOCKED: AI access to '{target}' is turned OFF in Official Apps."
        if focus_window(target):
            return f"Focused window matching '{target}'."
        return f"FAILED: Window matching '{target}' not found."

    if act == "open_app":
        target = _extract_target(action)
        if not target:
            return "FAILED: open_app requires 'target' app name (e.g. 'discord', 'whatsapp', 'chrome')."
        if not APP_PERMS.is_allowed(target):
            return f"BLOCKED: AI access to '{target}' is turned OFF in Official Apps."
        return smart_open(target)

    if act == "open_official_app":
        target = _extract_target(action)
        if not target:
            return "FAILED: open_official_app requires 'target' app name."
        if not APP_PERMS.is_allowed(target):
            return f"BLOCKED: AI access to '{target}' is turned OFF in Official Apps."
        return open_official_app(target)

    if act in ("open_url", "open_web"):
        url = str(action.get("url") or _extract_target(action) or "").strip()
        low = url.lower()
        if low in WEB_URLS:
            url = WEB_URLS[low]
        elif url and not low.startswith(("http://", "https://")):
            url = f"https://www.google.com/search?q={urllib.parse.quote(url)}" if " " in url else f"https://{url}"
        if url:
            return smart_open_url(url, new_tab=bool(action.get("new_tab", False)))
        return "FAILED: open_url requires 'url'."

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
            "play": VK_MEDIA_PLAY_PAUSE, "pause": VK_MEDIA_PLAY_PAUSE,
            "play_pause": VK_MEDIA_PLAY_PAUSE, "toggle": VK_MEDIA_PLAY_PAUSE,
            "next": VK_MEDIA_NEXT_TRACK, "skip": VK_MEDIA_NEXT_TRACK,
            "previous": VK_MEDIA_PREV_TRACK, "prev": VK_MEDIA_PREV_TRACK,
            "back": VK_MEDIA_PREV_TRACK, "stop": VK_MEDIA_STOP,
        }
        _tap_vk(vk_map.get(cmd, VK_MEDIA_PLAY_PAUSE), times=1)
        return f"Executed media control: {cmd}."

    if act in ("sound_settings", "audio_settings", "sound_mixer"):
        tgt = str(action.get("target", "")).lower().strip()
        if "mixer" in tgt or act == "sound_mixer":
            subprocess.Popen(["sndvol.exe"])
            return "Opened Windows Volume Mixer."
        if "panel" in tgt or "device" in tgt or "control" in tgt:
            subprocess.Popen(["control.exe", "mmsys.cpl"])
            return "Opened Windows Sound Control Panel."
        _safe_open_uri("ms-settings:sound")
        return "Opened Windows Sound Settings."

    if act in ("brightness_set", "set_brightness"):
        lvl = max(0, min(100, int(float(action.get("level", action.get("value", 70))))))
        ps = f"(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods).WmiSetBrightness(1, {lvl})"
        return run_powershell(ps)

    if act in ("install_app", "download_app"):
        return install_or_download_app(str(action.get("target", "")).strip())

    if act == "inspect_apps":
        target = str(action.get("target", "")).strip()
        return json.dumps(inspect_app_status(target), default=str) if target else get_system_snapshot("")

    if act == "run_powershell":
        cmd = str(action.get("cmd") or action.get("command") or action.get("text") or "").strip()
        if cmd:
            return run_powershell(cmd)

    if act == "wait":
        sec = min(5.0, max(0.15, float(action.get("seconds", 1.0))))
        time.sleep(sec)
        return f"Waited {sec:.1f}s."

    return "No OS action executed."
