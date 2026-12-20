import base64
import ctypes
import hashlib
import hmac
import io
import json
import os
import queue
import secrets
import shutil
import socket
import struct
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import webview

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

user32 = ctypes.windll.user32

from control.autostart import disable_autostart, enable_autostart, get_autostart_status, is_autostart_enabled
from control.mini_avatar import NativeMiniAvatar
from control.os_actions import (
    execute_action,
    open_official_app,
    pause_media_or_duck,
    restore_ducked_audio,
    smart_open_url,
    warm_app_cache,
)
from control.screen_vision import (
    acquire_fast_capture,
    capture_screen_hd_with_sig,
    capture_screen_region,
    list_monitors,
    release_fast_capture,
)
from core.app_permissions import APP_PERMS
from core.env_store import get_env_val, load_env_dict, update_env_values
from core.paths import get_app_dir, get_bundle_dir, get_config_path, get_ui_file, get_ui_path
from core.personal_hub import PersonalHub
from core.remote_tunnel import RemoteAccessManager
from core.windows_stats import get_system_stats

REMOTE_PORT = int(get_env_val("REMOTE_PORT", "8765") or "8765")
MAIN_WINDOW = None
MINI_AVATAR = None
CURSOR_CTRL = None
AGENT = None
SPEAKER = None
LISTENER = None
HUB = None
REMOTE_MGR = RemoteAccessManager(port=REMOTE_PORT)
WEBRTC_MGR = None
_WEBRTC_LOCK = threading.Lock()


def get_webrtc():
    global WEBRTC_MGR
    if WEBRTC_MGR is None:
        with _WEBRTC_LOCK:
            if WEBRTC_MGR is None:
                from control.webrtc_remote import WebRTCScreenManager
                WEBRTC_MGR = WebRTCScreenManager()
    return WEBRTC_MGR

LAST_HUD_STATUS = "XOVIX is ready."
LAST_AVATAR_STATE = "idle"
CURRENT_THEME = "xovix"
_AVATAR_SHOWN = False
PENDING_CONFIRM: dict | None = None
_CONFIRM_LOCK = threading.Lock()
_CONFIG_LOCK = threading.RLock()
_CURSOR_LOCK = threading.RLock()
_AGENT_LOCK = threading.RLock()
_SPEAKER_LOCK = threading.RLock()
_LISTENER_LOCK = threading.RLock()
_HUB_LOCK = threading.RLock()
_CAM_STREAM_GEN = 0
_SCREEN_STREAM_GEN = 0
_STREAM_LOCK = threading.Lock()
_STOP_WATCHERS = False

_JS_QUEUE: queue.Queue = queue.Queue(maxsize=200)


def _js_dispatch_worker():
    while True:
        target_kind, code = _JS_QUEUE.get()
        try:
            if target_kind == "main" and MAIN_WINDOW is not None:
                MAIN_WINDOW.evaluate_js(code)
        except Exception:
            pass
        finally:
            _JS_QUEUE.task_done()


threading.Thread(target=_js_dispatch_worker, daemon=True).start()


def _eval_js(target: str, code: str):
    if target == "main":
        try:
            _JS_QUEUE.put_nowait(("main", code))
        except queue.Full:
            pass


def _find_hwnd_by_title(title: str) -> int:
    try:
        return int(user32.FindWindowW(None, title) or 0)
    except Exception:
        return 0


def _show_avatar_native(reset_corner: bool = False):
    global _AVATAR_SHOWN
    if MINI_AVATAR is not None:
        MINI_AVATAR.set_theme(CURRENT_THEME)
        MINI_AVATAR.set_state(LAST_AVATAR_STATE, LAST_HUD_STATUS)
        MINI_AVATAR.show(reset_corner=reset_corner)
        _AVATAR_SHOWN = True


def _hide_avatar_native():
    global _AVATAR_SHOWN
    if MINI_AVATAR is not None:
        MINI_AVATAR.hide()
    _AVATAR_SHOWN = False


_SHELL_WINDOW_CLASSES = {
    "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW",
    "Windows.UI.Core.CoreWindow", "TaskListThumbnailWnd",
    "XamlExplorerHostIslandWindow", "MultitaskingViewFrame",
    "NotifyIconOverflowWindow", "#32768", "ForegroundStaging",
}


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def _window_covers_target(fg_hwnd: int, main_hwnd: int) -> bool:
    """Returns True when another app's window is maximized or covers >= 65% of XOVIX's window."""
    if not fg_hwnd or fg_hwnd == main_hwnd:
        return False
    # Ignore XOVIX's own windows (Mini-Avatar, dialogs)
    fg_pid = ctypes.c_ulong(0)
    user32.GetWindowThreadProcessId(fg_hwnd, ctypes.byref(fg_pid))
    if int(fg_pid.value) == os.getpid():
        return False
    if not user32.IsWindowVisible(fg_hwnd):
        return False
    cls_buf = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(fg_hwnd, cls_buf, 128)
    if cls_buf.value in _SHELL_WINDOW_CLASSES:
        return False
    if user32.IsZoomed(fg_hwnd):
        return True
    mr, fr = _RECT(), _RECT()
    if not user32.GetWindowRect(main_hwnd, ctypes.byref(mr)) or not user32.GetWindowRect(fg_hwnd, ctypes.byref(fr)):
        return False
    mw = max(1, mr.right - mr.left)
    mh = max(1, mr.bottom - mr.top)
    ix = max(0, min(mr.right, fr.right) - max(mr.left, fr.left))
    iy = max(0, min(mr.bottom, fr.bottom) - max(mr.top, fr.top))
    if (ix * iy) / float(mw * mh) >= 0.65:
        return True
    # Also detect borderless fullscreen games/videos covering >= 85% of the primary screen
    sw = max(1, user32.GetSystemMetrics(0))
    sh = max(1, user32.GetSystemMetrics(1))
    fw = max(0, fr.right - fr.left)
    fh = max(0, fr.bottom - fr.top)
    return (fw * fh) / float(sw * sh) >= 0.85


def _minimize_watcher_loop():
    """Shows draggable always-on-top Mini-Avatar when minimized OR covered by another maximized/fullscreen app!"""
    global _AVATAR_SHOWN
    prev_shown_reason = ""
    cover_since = 0.0
    while not _STOP_WATCHERS:
        try:
            main_hwnd = _find_hwnd_by_title("XOVIX")
            if main_hwnd:
                is_min = bool(user32.IsIconic(main_hwnd))
                fg = int(user32.GetForegroundWindow() or 0)
                now = time.monotonic()

                if is_min:
                    cover_since = 0.0
                    if not _AVATAR_SHOWN:
                        prev_shown_reason = "min"
                        _show_avatar_native(reset_corner=False)
                elif fg == main_hwnd:
                    cover_since = 0.0
                    if _AVATAR_SHOWN:
                        prev_shown_reason = ""
                        _hide_avatar_native()
                elif _window_covers_target(fg, main_hwnd):
                    if cover_since == 0.0:
                        cover_since = now
                    elif (now - cover_since) >= 0.45 and not _AVATAR_SHOWN:
                        prev_shown_reason = "cover"
                        _show_avatar_native(reset_corner=False)
                else:
                    cover_since = 0.0
                    # If another small non-covering app was closed/moved away while we auto-showed for cover, keep avatar until XOVIX is focused
                    if prev_shown_reason == "cover" and not _AVATAR_SHOWN:
                        prev_shown_reason = ""
        except Exception:
            pass
        time.sleep(0.22)


def _ui_set_speaking(active: bool):
    lvl = 0.65 if active else 0.0
    _eval_js("main", f"window.xovixUI && window.xovixUI.setSpeaking && window.xovixUI.setSpeaking({'true' if active else 'false'}, {lvl});")
    state = "speaking" if active else ("listening" if (LISTENER and LISTENER.running) else "idle")
    _set_avatar_state(state)


def _set_avatar_state(state: str, bubble: str | None = None):
    global LAST_AVATAR_STATE
    LAST_AVATAR_STATE = state
    if MINI_AVATAR is not None:
        MINI_AVATAR.set_state(state, bubble)


def _ui_set_subtitle(msg: str, state: str | None = None):
    global LAST_HUD_STATUS
    LAST_HUD_STATUS = str(msg)
    safe_msg = json.dumps(LAST_HUD_STATUS)
    _eval_js("main", f"window.xovixUI && window.xovixUI.setSubtitle && window.xovixUI.setSubtitle({safe_msg});")
    if MINI_AVATAR is not None:
        if state:
            MINI_AVATAR.set_state(state, LAST_HUD_STATUS)
        else:
            MINI_AVATAR.set_text(LAST_HUD_STATUS)


def _ui_push_toast(title: str, message: str, kind: str = "info"):
    payload = json.dumps({"title": title, "message": message, "kind": kind})
    _eval_js("main", f"window.xovixUI && window.xovixUI.showToast && window.xovixUI.showToast({payload});")
    _set_avatar_state("alert", f"{title}: {message}")


def _load_user_config_json() -> dict:
    with _CONFIG_LOCK:
        cfg_path = get_config_path()
        if os.path.exists(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        return data
            except Exception:
                pass
        return {}


def _save_user_config_json(updates: dict):
    with _CONFIG_LOCK:
        cfg_path = get_config_path()
        data = _load_user_config_json()
        data.update(updates)
        os.makedirs(os.path.dirname(cfg_path), exist_ok=True)
        tmp = cfg_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, cfg_path)


def _hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    s = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), s.encode("utf-8"), 100_000).hex()
    return h, s


def _verify_password(password: str, stored_hash: str, salt: str) -> bool:
    if not stored_hash or not salt:
        return True
    calc, _ = _hash_password(password or "", salt)
    return hmac.compare_digest(calc, stored_hash)


def _request_confirmation(prompt: str, act: dict) -> bool:
    global PENDING_CONFIRM
    cid = uuid.uuid4().hex[:8]
    ev = threading.Event()
    holder = {"approved": False}
    with _CONFIRM_LOCK:
        PENDING_CONFIRM = {"id": cid, "prompt": prompt, "action": str(act.get("action", "")), "event": ev, "holder": holder}
    payload = json.dumps({"id": cid, "prompt": prompt, "action": str(act.get("action", ""))})
    _eval_js("main", f"window.xovixUI && window.xovixUI.showConfirm && window.xovixUI.showConfirm({payload});")
    _set_avatar_state("alert", f"Confirm: {prompt}")
    ev.wait(timeout=45.0)
    with _CONFIRM_LOCK:
        if PENDING_CONFIRM and PENDING_CONFIRM["id"] == cid:
            PENDING_CONFIRM = None
    _eval_js("main", "window.xovixUI && window.xovixUI.hideConfirm && window.xovixUI.hideConfirm();")
    return bool(holder["approved"])


def _resolve_confirmation(cid: str, approved: bool) -> dict:
    with _CONFIRM_LOCK:
        if not PENDING_CONFIRM or (cid and PENDING_CONFIRM["id"] != cid):
            return {"ok": False, "error": "No matching confirmation pending."}
        PENDING_CONFIRM["holder"]["approved"] = bool(approved)
        PENDING_CONFIRM["event"].set()
        return {"ok": True, "approved": bool(approved)}


def _handle_custom_action(act: dict) -> str:
    global CURRENT_THEME
    t = str(act.get("action", "")).lower().strip()
    if t in ("create_reminder", "update_reminder", "list_reminders", "delete_reminder"):
        return get_hub().handle_action(act)
    if t == "set_theme":
        theme = str(act.get("target") or "xovix").lower().strip()
        if theme not in ("xovix", "astra", "nexus", "emerald", "plasma"):
            theme = "xovix"
        CURRENT_THEME = theme
        _save_user_config_json({"theme": theme})
        _eval_js("main", f"window.xovixUI && window.xovixUI.setTheme && window.xovixUI.setTheme({json.dumps(theme)});")
        if MINI_AVATAR is not None:
            MINI_AVATAR.set_theme(theme)
        return f"Switched style to {theme.upper()}."
    if t == "set_shape":
        shape = str(act.get("target") or "CORE").upper().strip()
        _eval_js("main", f"window.XovixGraphics && window.XovixGraphics.setShape && window.XovixGraphics.setShape({json.dumps(shape)});")
        return f"Switched 3D mode to {shape}."
    if t == "toggle_mini_avatar":
        api_instance.set_mini_avatar(bool(act.get("enable", True)))
        return "Mini-avatar updated."
    if t == "open_hub":
        tab = str(act.get("tab") or act.get("target") or "apps").lower().strip()
        _eval_js("main", f"window.xovixUI && window.xovixUI.openHub && window.xovixUI.openHub({json.dumps(tab)});")
        return f"Opened {tab}."
    if t == "open_remote":
        _eval_js("main", "window.xovixUI && window.xovixUI.openRemote && window.xovixUI.openRemote();")
        return "Opened phone remote."
    if t == "toggle_cam":
        res = api_instance.toggle_hand_cam(bool(act.get("enable", True)))
        return "Hand Cam ON." if res.get("active") else f"Hand Cam OFF ({res.get('error', '')})."
    if t == "toggle_cursor":
        res = api_instance.toggle_cursor(bool(act.get("enable", True)))
        return "Air Cursor ON." if res.get("active") else f"Air Cursor OFF ({res.get('error', '')})."
    if t == "toggle_mic":
        res = api_instance.toggle_mic_voice(bool(act.get("enable", True)))
        return "Mic ON." if res.get("active") else "Mic OFF."
    return "Custom action ignored."


def get_cursor():
    global CURSOR_CTRL
    if CURSOR_CTRL is None:
        with _CURSOR_LOCK:
            if CURSOR_CTRL is None:
                from control.finger_cursor import FingerCursorController
                CURSOR_CTRL = FingerCursorController()
    return CURSOR_CTRL


def get_hub():
    global HUB
    if HUB is None:
        with _HUB_LOCK:
            if HUB is None:
                def _on_alert(item):
                    _ui_push_toast(item["title"], item["message"], kind="reminder")
                    get_speaker().speak(f"{item['title']}. {item.get('message', '')}")
                HUB = PersonalHub(
                    on_alert=_on_alert,
                    on_run_command=lambda cmd: _dispatch_command(cmd),
                    memory=get_agent().memory if AGENT is not None else None,
                )
    return HUB


def get_agent():
    global AGENT
    if AGENT is None:
        with _AGENT_LOCK:
            if AGENT is None:
                from core.agent_loop import XovixAgent
                AGENT = XovixAgent(
                    max_steps=10,
                    custom_action_handler=_handle_custom_action,
                    confirm_handler=_request_confirmation,
                    on_notice=lambda title, msg: _ui_push_toast(title, msg, kind="warn"),
                    speaker_getter=get_speaker,
                )
                if HUB is not None and HUB.memory is None:
                    HUB.memory = AGENT.memory
    return AGENT


def get_speaker():
    global SPEAKER
    if SPEAKER is None:
        with _SPEAKER_LOCK:
            if SPEAKER is None:
                from voice.speaker import XovixSpeaker
                SPEAKER = XovixSpeaker(
                    on_speaking_change=_ui_set_speaking,
                    on_notice=lambda title, msg: _ui_push_toast(title, msg, kind="warn"),
                )
    return SPEAKER


def _on_wake_word(cmd_after_wake: str = ""):
    """Pauses/ducks active songs immediately on 'Xovix' wake word (skips pre-toggle for media/volume commands)."""
    tail_low = (cmd_after_wake or "").lower().strip()
    media_or_vol_words = (
        "pause", "stop", "play", "resume", "next", "previous", "prev", "skip",
        "mute", "unmute", "volume", "awaz", "aawaz", "band", "ruko", "roko", "rok", "chup", "quiet", "louder",
    )
    has_media_cmd = bool(tail_low) and any(w in tail_low for w in media_or_vol_words)
    if not has_media_cmd:
        try:
            res = pause_media_or_duck()
            if res.get("paused"):
                print("[WAKE] Paused playing media cleanly.")
            elif res.get("ducked"):
                print("[WAKE] Ducked active audio temporarily so XOVIX hears command.")
        except Exception:
            pass
    if not tail_low:
        interrupt_current_work("Listening...")


def get_listener():
    global LISTENER
    if LISTENER is None:
        with _LISTENER_LOCK:
            if LISTENER is None:
                from control.os_actions import get_system_audio_peak
                from voice.listener import XovixListener
                sp = get_speaker()
                ag = get_agent()
                LISTENER = XovixListener(
                    on_heard=_dispatch_command,
                    is_speaking_fn=lambda: sp.is_speaking,
                    on_barge_in=lambda: interrupt_current_work("Listening..."),
                    is_busy_fn=lambda: ag.is_running,
                    get_spoken_text_fn=lambda: sp.get_recent_spoken_text(),
                    get_media_peak_fn=get_system_audio_peak,
                    on_wake_fn=_on_wake_word,
                    on_wake_end_fn=restore_ducked_audio,
                    on_error=lambda msg: _ui_push_toast("Microphone", msg, "error"),
                )
                LISTENER.set_wake_only(get_env_val("WAKE_ONLY", "false").lower() == "true")
    return LISTENER


def _background_update_check():
    """Silently checks GitHub for a newer XOVIX version 6s after startup (zero slowdown!)."""
    time.sleep(6.0)
    if _STOP_WATCHERS:
        return
    if get_env_val("AUTO_CHECK_UPDATES", "true").strip().lower() in ("false", "0", "no"):
        return
    try:
        from core.updater import check_for_updates
        res = check_for_updates(timeout=6.0)
        if res.get("update_available") and not _STOP_WATCHERS:
            ver = res.get("latest_version", "")
            _ui_push_toast(
                f"Update Available (v{ver})",
                "Open Settings → Voice & Style → UPDATE NOW to get the latest XOVIX features!",
                kind="info",
            )
            _eval_js("main", f"window.xovixUI && window.xovixUI.setUpdateInfo && window.xovixUI.setUpdateInfo({json.dumps(res)});")
    except Exception:
        pass


def _warm_subsystems():
    """Fast non-blocking warmup: skips heavy mediapipe/opencv/pygame until actually used!"""
    threading.Thread(target=warm_app_cache, daemon=True).start()
    threading.Thread(target=get_agent, daemon=True).start()
    threading.Thread(target=get_hub, daemon=True).start()
    threading.Thread(target=_minimize_watcher_loop, daemon=True).start()
    threading.Thread(target=_background_update_check, daemon=True).start()


def get_local_ip() -> str:
    candidates = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith(("127.", "169.254.", "192.168.56.")):
            return ip
        candidates.append(ip)
    except Exception:
        pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if ip.startswith(("127.", "169.254.", "192.168.56.")):
                continue
            if ip.startswith(("192.168.", "10.", "172.")):
                return ip
            candidates.append(ip)
    except Exception:
        pass
    return candidates[0] if candidates else "127.0.0.1"


def generate_qr_data_url(text: str) -> str:
    try:
        import qrcode
        qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=8, border=2)
        qr.add_data(text)
        qr.make(fit=True)
        img = qr.make_image(fill_color="#111111", back_color="#ffffff").convert("RGB").resize((220, 220))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return ""


TASK_LOCK = threading.Lock()
TASK_SEQ = 0
CURRENT_CANCEL_EVENT = threading.Event()
STOP_ONLY_WORDS = {"stop", "wait", "cancel", "ruko", "band karo", "bas", "chup", "stop it", "stop working", "chup raho", "ruk jao", "abort"}


def interrupt_current_work(reason: str = ""):
    global TASK_SEQ
    with TASK_LOCK:
        TASK_SEQ += 1
        CURRENT_CANCEL_EVENT.set()
    if AGENT is not None:
        AGENT.cancel_current()
    if SPEAKER is not None:
        SPEAKER.stop_now()
    if reason:
        _ui_set_subtitle(reason, state="listening")


def _dispatch_command(text: str):
    clean = (text or "").strip()
    if not clean:
        return
    with TASK_LOCK:
        global TASK_SEQ, CURRENT_CANCEL_EVENT
        TASK_SEQ += 1
        CURRENT_CANCEL_EVENT.set()
        ev = threading.Event()
        CURRENT_CANCEL_EVENT = ev
        my_seq = TASK_SEQ
    if AGENT is not None:
        AGENT.cancel_current()
    if SPEAKER is not None:
        SPEAKER.stop_now()
    threading.Thread(target=_run_agent_task, args=(clean, my_seq, ev), daemon=True).start()


def _clean_for_speech(text: str) -> str:
    """Converts replies into short, clear natural spoken lines (never reads raw FAILED/markdown walls!)."""
    import re as _re
    s = (text or "").strip()
    if not s:
        return ""
    low = s.lower()
    if low.startswith(("that step failed:", "failed:", "error:")):
        if "loop" in low:
            return "Couldn't complete that step right now, tell me the app name again."
        if "not found" in low:
            return "I couldn't find that window open."
        return "That step hit an error — check the screen message."
    # Strip markdown, URLs, and extra lines for crisp speech
    s = _re.sub(r"https?://\S+", "", s)
    s = _re.sub(r"[`*_#]+", "", s)
    s = _re.sub(r"\s+", " ", s).strip()
    # Keep up to 2 short crisp sentences (max 220 chars) so voice replies don't chop off the second half!
    parts = _re.split(r"(?<=[.!?।])\s+", s)
    if len(parts) >= 2 and len(" ".join(parts[:2])) <= 220:
        spoken = " ".join(parts[:2]).strip()
    else:
        spoken = parts[0].strip()
    if len(spoken) > 220:
        cut = spoken[:220].rsplit(" ", 1)[0].rstrip(",;:-")
        spoken = cut + "."
    return spoken


def _run_agent_task(text: str, seq: int | None = None, cancel_event: threading.Event | None = None):
    clean_text = (text or "").strip()
    if not clean_text:
        return ""

    ag = get_agent()
    sp = get_speaker()

    if seq is None or cancel_event is None:
        with TASK_LOCK:
            global TASK_SEQ, CURRENT_CANCEL_EVENT
            TASK_SEQ += 1
            CURRENT_CANCEL_EVENT.set()
            cancel_event = threading.Event()
            CURRENT_CANCEL_EVENT = cancel_event
            seq = TASK_SEQ
        ag.cancel_current()
        sp.stop_now()

    norm = clean_text.lower().strip(" .!?")
    if PENDING_CONFIRM is not None:
        if norm in ("yes", "yeah", "yep", "confirm", "approve", "ok", "haan", "ha", "kar do"):
            _resolve_confirmation(PENDING_CONFIRM["id"], True)
            _ui_set_subtitle("Confirmed.", state="success")
            return "Confirmed."
        if norm in ("no", "nope", "cancel", "nahi", "mat karo"):
            _resolve_confirmation(PENDING_CONFIRM["id"], False)
            _ui_set_subtitle("Cancelled.", state="idle")
            return "Cancelled."

    if norm in STOP_ONLY_WORDS:
        hin = any(w in norm for w in ("ruko", "band", "bas", "chup", "ruk"))
        ack = "Ruk gaya." if hin else "Stopped."
        _ui_set_subtitle(ack, state="idle")
        sp.speak(ack)
        return ack

    _ui_set_subtitle(f"YOU: {clean_text}  •  Thinking...", state="thinking")
    try:
        def _step_cb(msg: str):
            if not cancel_event.is_set() and seq == TASK_SEQ:
                _ui_set_subtitle(msg, state="thinking")

        reply = ag.run(clean_text, status_callback=_step_cb, cancel_event=cancel_event)
        if cancel_event.is_set() or seq != TASK_SEQ or reply == "Interrupted.":
            return "Interrupted."

        is_err = reply.lower().startswith(("that step failed", "yeh step complete nahi", "i couldn't reach"))
        _ui_set_subtitle(reply, state="error" if is_err else "success")
        if is_err:
            _ui_push_toast("Action Failed", reply[:160], kind="error")

        silent_triggers = ("scroll", "page down", "page up", "niche", "upar", "move cursor", "wait", "click", "dabao", "close tab", "mute", "unmute", "volume up", "volume down")
        low_cmd = clean_text.lower().strip()
        is_silent = any(t in low_cmd for t in silent_triggers) or reply.lower().strip() in {"scrolled.", "done.", "ho gaya.", "clicked.", "waited.", "muted."}
        if not is_silent:
            sp.speak(_clean_for_speech(reply))
        restore_ducked_audio()
        return reply
    except Exception as e:
        restore_ducked_audio()
        if cancel_event.is_set() or seq != TASK_SEQ:
            return "Interrupted."
        err = f"Error: {e}"
        _ui_set_subtitle(err, state="error")
        sp.speak("Something went wrong with that command.")
        return err


def _parse_http_error(body: bytes, default_msg: str) -> str:
    txt = (body or b"").decode("utf-8", errors="replace").strip()
    if not txt:
        return default_msg
    try:
        j = json.loads(txt)
        if isinstance(j, dict):
            err = j.get("error") or j.get("detail")
            if isinstance(err, dict):
                return str(err.get("message") or err.get("status") or default_msg)[:140]
            if err:
                return str(err)[:140]
            if j.get("message"):
                return str(j["message"])[:140]
    except Exception:
        pass
    return (txt.replace("\n", " ")[:120]) or default_msg


def verify_api_key(provider: str, api_key: str) -> tuple[bool, str]:
    key = (api_key or "").strip()
    if len(key) < 12:
        return False, "API key is too short."
    base_hdrs = {
        "User-Agent": "Xovix/1.0 (Windows NT 10.0; Win64; x64)",
        "Accept": "application/json",
    }
    try:
        if provider == "gemini":
            req = urllib.request.Request(
                f"https://generativelanguage.googleapis.com/v1beta/models?key={urllib.parse.quote(key)}",
                headers=base_hdrs,
                method="GET",
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                return (True, "Verified") if resp.status == 200 else (False, f"HTTP {resp.status}")
        elif provider == "groq":
            hdrs = {**base_hdrs, "Authorization": f"Bearer {key}"}
            req = urllib.request.Request("https://api.groq.com/openai/v1/models", headers=hdrs, method="GET")
            with urllib.request.urlopen(req, timeout=10) as resp:
                return (True, "Verified") if resp.status == 200 else (False, f"HTTP {resp.status}")
        elif provider == "deepseek":
            hdrs = {**base_hdrs, "Authorization": f"Bearer {key}"}
            req = urllib.request.Request("https://api.deepseek.com/models", headers=hdrs, method="GET")
            with urllib.request.urlopen(req, timeout=10) as resp:
                return (True, "Verified") if resp.status == 200 else (False, f"HTTP {resp.status}")
        return False, "Unknown provider."
    except urllib.error.HTTPError as e:
        detail = _parse_http_error(e.read(), f"HTTP {e.code}")
        if provider == "deepseek" and e.code == 402:
            return True, "Verified (add balance for completions)"
        if e.code == 403 and "1010" in detail:
            return False, f"Network/Cloudflare blocked check ({detail}). Retry or tick offline save."
        if e.code in (400, 401, 403):
            return False, f"Invalid {provider.upper()} key: {detail}"
        return False, f"{provider.upper()} HTTP {e.code}: {detail}"
    except Exception:
        return False, "OFFLINE"


def _get_guide_pdf_path() -> str:
    for root in (get_app_dir(), get_bundle_dir()):
        cand = os.path.join(root, "ui", "assets", "Xovix_API_Key_Guide.pdf")
        if os.path.exists(cand):
            return cand
    return ""


class XovixAPI:
    def get_user_config(self) -> dict:
        global CURRENT_THEME
        cfg = _load_user_config_json()
        env = load_env_dict()
        username = str(cfg.get("username", "")).strip()
        raw_theme = str(cfg.get("theme", "xovix")).lower().strip() or "xovix"
        CURRENT_THEME = raw_theme if raw_theme in ("xovix", "astra", "nexus", "emerald", "plasma") else "xovix"

        has_gemini = len(env.get("GEMINI_API_KEY", "")) >= 12
        has_deepseek = len(env.get("DEEPSEEK_API_KEY", "")) >= 12
        has_groq = len(env.get("GROQ_API_KEY", "")) >= 12
        has_password = bool(cfg.get("password_hash") and cfg.get("password_salt"))
        raw_vp = env.get("VOICE_PROVIDER", "auto").lower().strip()
        vp = "auto" if raw_vp in ("", "elevenlabs") else raw_vp

        return {
            "username": username,
            "has_password": has_password,
            "theme": CURRENT_THEME,
            "ai_provider": env.get("AI_PROVIDER", "auto"),
            "voice_provider": vp if vp in ("auto", "gemini", "edge") else "auto",
            "gemini_tts_voice": env.get("GEMINI_TTS_VOICE", "Charon") or "Charon",
            "gemini_tts_model": env.get("GEMINI_TTS_MODEL", "gemini-3.8-flash-lite-tts") or "gemini-3.8-flash-lite-tts",
            "edge_voice_en": env.get("XOVIX_VOICE", "en-US-BrianMultilingualNeural") or "en-US-BrianMultilingualNeural",
            "edge_voice_hi": env.get("XOVIX_HINDI_VOICE", "hi-IN-MadhurNeural") or "hi-IN-MadhurNeural",
            "tone": env.get("XOVIX_TONE", "natural"),
            "camera_index": env.get("CAMERA_INDEX", "0"),
            "wake_only": env.get("WAKE_ONLY", "false").lower() == "true",
            "has_gemini": has_gemini,
            "has_deepseek": has_deepseek,
            "has_groq": has_groq,
            "has_keys": has_gemini or has_groq or has_deepseek,
            "autostart": is_autostart_enabled(),
        }

    def unlock_local(self, username: str, password: str) -> dict:
        cfg = _load_user_config_json()
        stored_user = str(cfg.get("username", "")).strip()
        if stored_user and username.strip().lower() != stored_user.lower():
            return {"ok": False, "error": "Username does not match."}
        if not _verify_password(password, cfg.get("password_hash", ""), cfg.get("password_salt", "")):
            return {"ok": False, "error": "Wrong password."}
        return {"ok": True, "username": stored_user or username.strip()}

    def save_user_config(self, payload_or_user, gemini_key: str = "", deepseek_key: str = "", groq_key: str = "") -> dict:
        p = payload_or_user if isinstance(payload_or_user, dict) else {
            "username": payload_or_user, "gemini_key": gemini_key, "deepseek_key": deepseek_key, "groq_key": groq_key,
        }
        env = load_env_dict()
        username = str(p.get("username", "")).strip()
        if not username:
            return {"ok": False, "error": "Username is required."}

        gk = str(p.get("gemini_key", "")).strip() or env.get("GEMINI_API_KEY", "")
        dk = str(p.get("deepseek_key", "")).strip() or env.get("DEEPSEEK_API_KEY", "")
        grk = str(p.get("groq_key", "")).strip() or env.get("GROQ_API_KEY", "")

        if not (len(gk) >= 12 or len(dk) >= 12 or len(grk) >= 12):
            return {"ok": False, "error": "Enter at least ONE AI API key (Gemini, Groq, or DeepSeek)."}

        warnings = []
        if not bool(p.get("skip_verify", False)):
            for prov, key in (("gemini", gk), ("groq", grk), ("deepseek", dk)):
                if key and bool(str(p.get(f"{prov}_key", "")).strip()):
                    ok, msg = verify_api_key(prov, key)
                    if not ok:
                        if msg == "OFFLINE":
                            warnings.append(f"{prov.upper()} saved offline.")
                        else:
                            return {"ok": False, "error": f"{prov.upper()}: {msg}"}

        vp = str(p.get("voice_provider") or env.get("VOICE_PROVIDER") or "auto").lower().strip()
        if vp not in ("auto", "gemini", "edge"):
            vp = "auto"

        prev_prov = str(env.get("AI_PROVIDER", "auto")).lower()
        new_prov = str(p.get("ai_provider") or prev_prov or "auto").lower()
        prev_cam = str(env.get("CAMERA_INDEX", "0"))
        new_cam = str(p.get("camera_index") if p.get("camera_index") not in (None, "") else prev_cam)
        updates: dict[str, str | None] = {
            "AI_PROVIDER": new_prov,
            "VOICE_PROVIDER": vp,
            "XOVIX_TONE": str(p.get("tone") or env.get("XOVIX_TONE") or "natural").lower(),
            "CAMERA_INDEX": new_cam,
            "WAKE_ONLY": "true" if p.get("wake_only") else "false",
            # Cleanly drop legacy ElevenLabs env entries when saving
            "ELEVENLABS_API_KEY": None,
            "ELEVENLABS_VOICE_EN": None,
            "ELEVENLABS_VOICE_HI": None,
            "ELEVENLABS_MODEL": None,
        }
        if gk:
            updates["GEMINI_API_KEY"] = gk
        if dk:
            updates["DEEPSEEK_API_KEY"] = dk
        if grk:
            updates["GROQ_API_KEY"] = grk
        if p.get("gemini_tts_voice"):
            updates["GEMINI_TTS_VOICE"] = str(p.get("gemini_tts_voice")).strip()
        if p.get("gemini_tts_model"):
            updates["GEMINI_TTS_MODEL"] = str(p.get("gemini_tts_model")).strip()
        if p.get("edge_voice_en"):
            updates["XOVIX_VOICE"] = str(p.get("edge_voice_en")).strip()
        if p.get("edge_voice_hi"):
            updates["XOVIX_HINDI_VOICE"] = str(p.get("edge_voice_hi")).strip()
        update_env_values(updates)

        if LISTENER is not None:
            LISTENER.set_wake_only(bool(p.get("wake_only")))

        cfg_updates: dict = {"username": username}
        if p.get("theme"):
            cfg_updates["theme"] = str(p["theme"]).lower().strip()
        # Optional local password (leave blank to keep, check clear_password to remove!)
        if p.get("clear_password"):
            cfg_updates["password_hash"] = ""
            cfg_updates["password_salt"] = ""
        elif str(p.get("local_password") or "").strip():
            pw_hash, pw_salt = _hash_password(str(p["local_password"]).strip())
            cfg_updates["password_hash"] = pw_hash
            cfg_updates["password_salt"] = pw_salt

        _save_user_config_json(cfg_updates)
        ag = get_agent()
        ag.memory.set_user_name(username)
        if new_prov != prev_prov:
            ag.brain.last_engine_used = f"{new_prov.upper()} (PRIMARY)" if new_prov != "auto" else ag.brain.get_thinking_tier()
        cam_restarted = False
        if new_cam != prev_cam and CURSOR_CTRL is not None and CURSOR_CTRL.running:
            cam_restarted = CURSOR_CTRL.restart_if_running()
        return {
            "ok": True,
            "message": "Saved." + (" " + " ".join(warnings) if warnings else ""),
            "cam_restarted": cam_restarted,
            "config": self.get_user_config(),
        }

    def list_cameras(self) -> dict:
        try:
            return {"ok": True, "cameras": get_cursor().list_cameras()}
        except Exception as e:
            return {"ok": False, "cameras": [{"index": 0, "label": "Camera 0 (Default)", "ok": False}], "error": str(e)}

    def test_camera(self, index: int = 0) -> dict:
        try:
            return get_cursor().test_camera(int(index))
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def test_voice(self, lang: str = "en", overrides=None) -> dict:
        sp = get_speaker()
        txt = (
            "Namaste! Xovix bol raha hoon, meri awaaz bilkul clear aa rahi hai na?"
            if lang == "hi"
            else "Hey! This is Xovix. My voice is working properly now."
        )
        ok, prov, err = sp.speak_and_report(txt, timeout=18.0, overrides=overrides if isinstance(overrides, dict) else None)
        return {"ok": ok, "text": txt, "provider": prov, "error": err}

    def toggle_wake_only(self, enable: bool) -> dict:
        update_env_values({"WAKE_ONLY": "true" if enable else "false"})
        if LISTENER is not None:
            LISTENER.set_wake_only(bool(enable))
        return {"wake_only": bool(enable)}

    def set_theme(self, theme: str) -> dict:
        global CURRENT_THEME
        t = (theme or "xovix").lower().strip()
        if t not in ("xovix", "astra", "nexus", "emerald", "plasma"):
            t = "xovix"
        CURRENT_THEME = t
        _save_user_config_json({"theme": t})
        if MINI_AVATAR is not None:
            MINI_AVATAR.set_theme(t)
        return {"ok": True, "theme": t}

    def get_system_stats(self) -> dict:
        ag = get_agent() if AGENT else None
        eng = ag.brain.last_engine_used if ag else "READY"
        tier = ag.brain.get_thinking_tier() if ag else "READY"
        return {
            "engine": eng if eng and eng != "READY" else tier,
            "tier": tier,
            "voice": SPEAKER.last_provider_used if SPEAKER else "READY",
            "due_reminders": sum(1 for r in get_hub().list_reminders() if not r.get("done")) if HUB else 0,
            "disabled_apps": len(APP_PERMS.get_disabled()),
        }

    def toggle_autostart(self, enable: bool) -> dict:
        enable_autostart() if enable else disable_autostart()
        return {"active": is_autostart_enabled(), "detail": get_autostart_status()}

    def greet_user(self, username: str):
        name = (username or "friend").strip()
        get_agent().memory.set_user_name(name)
        msg = f"Hey {name}, I'm online and ready."
        _ui_set_subtitle(msg, state="idle")
        # Gentle non-blocking voice greeting after UI settles
        threading.Timer(0.6, lambda: get_speaker().speak(msg)).start()

    def toggle_mic_voice(self, enable: bool) -> dict:
        try:
            lst = get_listener()
            if enable:
                lst.start()
                if MINI_AVATAR is not None:
                    MINI_AVATAR.set_mic(True)
                _set_avatar_state("listening", "Listening...")
                _eval_js("main", "window.xovixUI && window.xovixUI.syncMicState && window.xovixUI.syncMicState(true);")
                return {"active": True, "error": ""}
            lst.stop()
            restore_ducked_audio()
            if MINI_AVATAR is not None:
                MINI_AVATAR.set_mic(False)
            _set_avatar_state("idle")
            _eval_js("main", "window.xovixUI && window.xovixUI.syncMicState && window.xovixUI.syncMicState(false);")
            return {"active": False, "error": ""}
        except Exception as e:
            return {"active": False, "error": str(e)}

    def toggle_cursor(self, enable: bool) -> dict:
        try:
            cur = get_cursor()
            if enable:
                ok, err = cur.start(mode="cursor")
                return {"active": ok, "error": err}
            cur.stop_mode("cursor")
            return {"active": False, "error": ""}
        except Exception as e:
            return {"active": False, "error": str(e)}

    def toggle_hand_cam(self, enable: bool) -> dict:
        try:
            cur = get_cursor()
            if enable:
                ok, err = cur.start(mode="sword")
                return {"active": ok, "error": err}
            cur.stop_mode("sword")
            return {"active": False, "error": ""}
        except Exception as e:
            return {"active": False, "error": str(e)}

    # ---------- MINI-AVATAR ----------
    def set_mini_avatar(self, show: bool) -> dict:
        try:
            main_hwnd = _find_hwnd_by_title("XOVIX")
            if show:
                if main_hwnd:
                    user32.ShowWindow(main_hwnd, 6)  # SW_MINIMIZE
                elif MAIN_WINDOW is not None:
                    MAIN_WINDOW.minimize()
                _show_avatar_native(reset_corner=True)
                return {"ok": True, "visible": True}
            else:
                _hide_avatar_native()
                if main_hwnd:
                    user32.ShowWindow(main_hwnd, 9)  # SW_RESTORE
                    user32.SetForegroundWindow(main_hwnd)
                elif MAIN_WINDOW is not None:
                    MAIN_WINDOW.restore()
                return {"ok": True, "visible": False}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def restore_main_window(self) -> dict:
        return self.set_mini_avatar(False)

    def respond_confirm(self, cid: str, approved: bool) -> dict:
        return _resolve_confirmation(cid, approved)

    # ---------- HUB: SCHEDULED MEMORY + ALL APPS PERMISSIONS ----------
    def get_hub_state(self) -> dict:
        return get_hub().get_hub_state()

    def hub_create_reminder(self, title: str, when: str, repeat: str = "none", command: str = "") -> dict:
        return get_hub().create_reminder(title, when, repeat, command)

    def hub_delete_reminder(self, rem_id: str) -> dict:
        return get_hub().delete_reminder(rem_id)

    def hub_set_app_permission(self, app_name: str, allowed: bool) -> dict:
        return get_hub().set_app_permission(app_name, allowed)

    def hub_set_bulk_permissions(self, allowed: bool) -> dict:
        return get_hub().set_bulk_permissions(allowed)

    def get_voice_automation_status(self) -> dict:
        from control.automations import detect_virtual_mic
        return detect_virtual_mic()

    def get_app_version(self) -> dict:
        from core.updater import get_local_version_info, detect_install_mode
        info = get_local_version_info()
        info["mode"] = detect_install_mode()
        return info

    def check_for_updates(self) -> dict:
        from core.updater import check_for_updates as _chk
        return _chk()

    def install_update(self) -> dict:
        from core.updater import apply_update, schedule_source_relaunch
        res = apply_update()
        if res.get("ok") and res.get("restart_required"):
            if not res.get("self_relaunch_started"):
                schedule_source_relaunch(0.9)
            def _exit_soon():
                time.sleep(0.75)
                self.terminate_app()
            threading.Thread(target=_exit_soon, daemon=True).start()
        elif res.get("needs_release") and res.get("release_url"):
            try:
                webbrowser.open(res["release_url"])
            except Exception:
                pass
        return res

    def hub_open_app(self, target: str) -> dict:
        if not APP_PERMS.is_allowed(target):
            return {"ok": False, "message": f"{target} is turned OFF. Turn it ON first to let XOVIX open it."}
        return {"ok": True, "message": open_official_app(target)}

    # ---------- MEMORY INSPECTOR ----------
    def get_memory_snapshot(self) -> dict:
        return get_agent().memory.get_snapshot()

    def delete_memory_mistake(self, mistake_id: int) -> dict:
        return {"ok": get_agent().memory.delete_mistake(int(mistake_id))}

    def delete_memory_lesson(self, text: str) -> dict:
        return {"ok": get_agent().memory.delete_lesson(text)}

    def clear_chat_history(self) -> dict:
        get_agent().memory.clear_history()
        return {"ok": True}

    # ---------- REMOTE ACCESS + WORLDWIDE TUNNEL ----------
    def get_remote_info(self) -> dict:
        ip = get_local_ip()
        tinfo = REMOTE_MGR.get_status()
        lan_url = f"http://{ip}:{REMOTE_PORT}/remote?token={tinfo['token']}"
        primary_url = tinfo["tunnel_remote_url"] or tinfo["tailscale_url"] or lan_url
        return {
            "ip": ip, "port": REMOTE_PORT, "url": primary_url, "lan_url": lan_url,
            "qr_data_url": generate_qr_data_url(primary_url), "monitors": list_monitors(), **tinfo,
        }

    def start_worldwide_tunnel(self) -> dict:
        res = REMOTE_MGR.start_worldwide_tunnel(auto_download=True)
        info = self.get_remote_info()
        info["ok"] = bool(res.get("ok", False))
        if res.get("error"):
            info["error"] = res["error"]
        return info

    def stop_worldwide_tunnel(self) -> dict:
        REMOTE_MGR.stop_worldwide_tunnel()
        return self.get_remote_info()

    def rotate_remote_pin(self) -> dict:
        REMOTE_MGR.rotate_token()
        return self.get_remote_info()

    def handle_command(self, text: str) -> str:
        _dispatch_command(text)
        return "Thinking..."

    def open_external_url(self, url: str) -> dict:
        clean = (url or "").strip()
        if not clean.startswith(("http://", "https://")):
            return {"ok": False, "error": "Invalid URL."}
        try:
            smart_open_url(clean)
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def open_api_guide(self, external: bool = False) -> dict:
        pdf_path = _get_guide_pdf_path()
        if not pdf_path:
            return {"ok": False, "error": "Guide PDF not found."}
        if external:
            try:
                tmp_dst = os.path.join(tempfile.gettempdir(), "Xovix_API_Key_Guide.pdf")
                shutil.copyfile(pdf_path, tmp_dst)
                os.startfile(tmp_dst)
            except Exception as e:
                return {"ok": False, "error": str(e)}
        return {"ok": True, "url": f"http://127.0.0.1:{REMOTE_PORT}/api/guide.pdf"}

    def download_api_guide(self) -> dict:
        pdf_path = _get_guide_pdf_path()
        if not pdf_path:
            return {"ok": False, "error": "Guide PDF not found."}
        dl_dir = os.path.join(os.path.expanduser("~"), "Downloads")
        if not os.path.exists(dl_dir):
            dl_dir = os.path.join(os.path.expanduser("~"), "Desktop")
        os.makedirs(dl_dir, exist_ok=True)
        dst = os.path.join(dl_dir, "Xovix_API_Key_Guide.pdf")
        try:
            shutil.copyfile(pdf_path, dst)
            return {"ok": True, "path": dst}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def terminate_app(self):
        global _STOP_WATCHERS
        _STOP_WATCHERS = True
        interrupt_current_work()
        REMOTE_MGR.stop_worldwide_tunnel()
        if HUB is not None:
            HUB.stop()
        if LISTENER is not None:
            LISTENER.stop()
        restore_ducked_audio()
        if CURSOR_CTRL is not None:
            CURSOR_CTRL.stop()
        if MINI_AVATAR is not None:
            MINI_AVATAR.stop()
        if WEBRTC_MGR is not None:
            WEBRTC_MGR.close_all()
        os._exit(0)


api_instance = XovixAPI()


_AUDIO_CACHE = {"ts": 0.0, "val": {"ok": False, "volume": None, "muted": None}}
_MON_CACHE = {"ts": 0.0, "val": []}


def _smooth_mouse_move(dx: int, dy: int):
    """Zero-sleep instant cursor movement (Windows time.sleep(0.002) actually blocks ~15.6ms!)."""
    if dx or dy:
        user32.mouse_event(0x0001, int(dx), int(dy), 0, 0)


_WS_MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def _ws_recv_exact(sock: socket.socket, n: int) -> bytes | None:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def _ws_read_frame(sock: socket.socket) -> tuple[int, bytes] | None:
    hdr = _ws_recv_exact(sock, 2)
    if not hdr:
        return None
    opcode = hdr[0] & 0x0F
    masked = (hdr[1] & 0x80) != 0
    length = hdr[1] & 0x7F
    if length == 126:
        ext = _ws_recv_exact(sock, 2)
        if not ext:
            return None
        length = struct.unpack("!H", ext)[0]
    elif length == 127:
        ext = _ws_recv_exact(sock, 8)
        if not ext:
            return None
        length = struct.unpack("!Q", ext)[0]
    if length > 2_000_000:
        return None
    mask_key = _ws_recv_exact(sock, 4) if masked else None
    if masked and not mask_key:
        return None
    data = _ws_recv_exact(sock, length) if length else b""
    if data is None:
        return None
    if masked and data:
        data = bytes(b ^ mask_key[i & 3] for i, b in enumerate(data))
    return opcode, data


def _ws_send_frame(sock: socket.socket, lock: threading.Lock, opcode: int, payload: bytes):
    n = len(payload)
    if n < 126:
        hdr = bytes([0x80 | opcode, n])
    elif n < 65536:
        hdr = struct.pack("!BBH", 0x80 | opcode, 126, n)
    else:
        hdr = struct.pack("!BBQ", 0x80 | opcode, 127, n)
    with lock:
        sock.sendall(hdr + payload)


def _exec_remote_ws_command(msg: str, state: dict, frame_ev: threading.Event):
    """Ultra-low-latency handler for phone WebSocket control packets (zero JSON/HTTP overhead!)."""
    if not msg:
        return
    kind = msg[0]
    if kind == "m":
        # m:dx,dy -> INSTANT relative cursor move (<0.05ms!)
        try:
            dx_s, dy_s = msg[2:].split(",", 1)
            dx, dy = int(dx_s), int(dy_s)
            if dx or dy:
                user32.mouse_event(0x0001, dx, dy, 0, 0)
                state["force_frame"] = True
                frame_ev.set()
        except Exception:
            pass
    elif kind == "x":
        # x:1 -> pause stream, x:0 -> resume continuous 30 FPS HD push
        state["paused"] = (msg[2:3] == "1")
        if not state["paused"]:
            state["force_frame"] = True
            frame_ev.set()
    elif kind == "f":
        # f:mon[:1] -> switch monitor / force immediate refresh
        parts = msg[2:].split(":")
        try:
            if parts[0]:
                state["mon"] = max(1, int(parts[0]))
        except Exception:
            pass
        if len(parts) > 1 and parts[1] == "1":
            state["force_frame"] = True
        state["paused"] = False
        frame_ev.set()
    elif kind == "p":
        # p:nx,ny,btn,mon -> direct touch-to-position / click on HD live screen
        try:
            nx_s, ny_s, btn, mon_s = msg[2:].split(",", 3)
            mon = int(mon_s or 1)
            now_m = time.monotonic()
            if not _MON_CACHE["val"] or (now_m - _MON_CACHE["ts"] > 5.0):
                _MON_CACHE["val"] = list_monitors()
                _MON_CACHE["ts"] = now_m
            mons = _MON_CACHE["val"]
            m = next((x for x in mons if x["index"] == mon), mons[0])
            nx = max(0.0, min(1.0, float(nx_s)))
            ny = max(0.0, min(1.0, float(ny_s)))
            user32.SetCursorPos(m["left"] + int(nx * (m["width"] - 1)), m["top"] + int(ny * (m["height"] - 1)))
            if btn == "right":
                user32.mouse_event(0x0008, 0, 0, 0, 0); user32.mouse_event(0x0010, 0, 0, 0, 0)
            elif btn == "double":
                user32.mouse_event(0x0002, 0, 0, 0, 0); user32.mouse_event(0x0004, 0, 0, 0, 0)
                user32.mouse_event(0x0002, 0, 0, 0, 0); user32.mouse_event(0x0004, 0, 0, 0, 0)
            elif btn == "left":
                user32.mouse_event(0x0002, 0, 0, 0, 0); user32.mouse_event(0x0004, 0, 0, 0, 0)
            state["force_frame"] = True
            frame_ev.set()
        except Exception:
            pass
    elif kind == "c":
        cmd = msg[2:]
        if cmd == "click":
            user32.mouse_event(0x0002, 0, 0, 0, 0); user32.mouse_event(0x0004, 0, 0, 0, 0)
        elif cmd == "dbl":
            user32.mouse_event(0x0002, 0, 0, 0, 0); user32.mouse_event(0x0004, 0, 0, 0, 0)
            user32.mouse_event(0x0002, 0, 0, 0, 0); user32.mouse_event(0x0004, 0, 0, 0, 0)
        elif cmd == "rclk":
            user32.mouse_event(0x0008, 0, 0, 0, 0); user32.mouse_event(0x0010, 0, 0, 0, 0)
        state["force_frame"] = True
        frame_ev.set()
    elif kind == "s":
        try:
            user32.mouse_event(0x0800, 0, 0, int(msg[2:]), 0)
            state["force_frame"] = True
            frame_ev.set()
        except Exception:
            pass
    elif kind == "k":
        threading.Thread(target=execute_action, args=({"action": "press", "key": msg[2:]}, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)), daemon=True).start()
    elif kind == "h":
        keys = [x for x in msg[2:].split("+") if x]
        threading.Thread(target=execute_action, args=({"action": "hotkey", "keys": keys}, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)), daemon=True).start()
    elif kind == "t":
        ent = msg[2:3] == "1"
        txt = msg[4:]
        threading.Thread(target=execute_action, args=({"action": "type", "text": txt, "enter": ent}, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)), daemon=True).start()
    elif kind == "z":
        # z:action (lock_pc, toggle_mute, volume_up, volume_down)
        a = msg[2:]
        if a == "lock_pc":
            user32.LockWorkStation()
        else:
            threading.Thread(target=execute_action, args=({"action": a, "step": 10}, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)), daemon=True).start()


class RemoteHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        try:
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass

    def log_message(self, format, *args):
        pass

    def _parsed(self):
        p = urllib.parse.urlparse(self.path)
        return p.path, urllib.parse.parse_qs(p.query)

    def _is_local(self) -> bool:
        ip = (self.client_address[0] or "").strip()
        if self.headers.get("CF-Connecting-IP") or self.headers.get("X-Forwarded-For"):
            return False
        return ip in ("127.0.0.1", "::1", "localhost")

    def _extract_token(self, qs: dict) -> str:
        if qs.get("token"):
            return str(qs["token"][0])
        hdr = self.headers.get("X-Xovix-Token", "") or self.headers.get("X-Diablo-Token", "")
        if hdr:
            return hdr.strip()
        raw_cookie = self.headers.get("Cookie", "")
        if raw_cookie:
            try:
                c = SimpleCookie()
                c.load(raw_cookie)
                if "xovix_token" in c:
                    return c["xovix_token"].value
            except Exception:
                pass
        return ""

    def _authorized(self, qs: dict) -> bool:
        return self._is_local() or REMOTE_MGR.verify_token(self._extract_token(qs))

    def _send_cors(self):
        origin = (self.headers.get("Origin") or "").strip()
        host = (self.headers.get("Host") or "").strip().lower()
        allowed = ""
        # Allow ANY loopback port so PyWebView's random http_server port can fetch /api/hands & /cursor_feed cleanly!
        if origin in ("null", "http://127.0.0.1", "http://localhost", "http://[::1]"):
            allowed = origin
        elif origin.startswith(("http://127.0.0.1:", "http://localhost:", "http://[::1]:")):
            allowed = origin
        elif origin and host and origin.lower().endswith(f"://{host}"):
            allowed = origin
        if allowed:
            self.send_header("Access-Control-Allow-Origin", allowed)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Xovix-Token")

    def _send_json(self, payload: dict, status: int = 200):
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self._send_cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_no_content(self):
        self.send_response(204)
        self._send_cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_OPTIONS(self):
        self.send_response(204)
        self._send_cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        try:
            self._handle_get()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as e:
            try:
                self._send_json({"error": str(e)}, status=500)
            except Exception:
                pass

    def _handle_get(self):
        global _CAM_STREAM_GEN, _SCREEN_STREAM_GEN
        path, qs = self._parsed()
        if path == "/assets/xovix_logo.png":
            lp = get_ui_file(os.path.join("assets", "xovix_logo.png"))
            if os.path.exists(lp):
                with open(lp, "rb") as f:
                    body = f.read()
                self.send_response(200)
                self._send_cors()
                self.send_header("Content-Type", "image/png")
                self.send_header("Cache-Control", "public, max-age=3600")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()
            return
        if path in ("/", "/remote"):
            remote_path = get_ui_file("remote.html")
            if os.path.exists(remote_path):
                with open(remote_path, "rb") as f:
                    body = f.read()
                self.send_response(200)
                self._send_cors()
                tok = qs.get("token", [""])[0]
                if tok and REMOTE_MGR.verify_token(tok):
                    self.send_header("Set-Cookie", f"xovix_token={tok}; Path=/; SameSite=Lax; HttpOnly")
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store, must-revalidate")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
            return

        if not self._authorized(qs):
            self._send_json({"error": "Unauthorized — PIN required."}, status=401)
            return

        if path == "/ws":
            self._handle_ws()
            return
        elif path == "/api/remote_info":
            self._send_json(api_instance.get_remote_info())
        elif path == "/api/hands":
            self._send_json(get_cursor().latest_hands_state)
        elif path == "/api/status":
            pending = {"id": PENDING_CONFIRM["id"], "prompt": PENDING_CONFIRM["prompt"]} if PENDING_CONFIRM else None
            now_m = time.monotonic()
            if now_m - _AUDIO_CACHE["ts"] > 1.5:
                from control.os_actions import get_audio_status
                _AUDIO_CACHE["val"] = get_audio_status()
                _AUDIO_CACHE["ts"] = now_m
            aud = _AUDIO_CACHE["val"]
            self._send_json({
                "status": LAST_HUD_STATUS,
                "avatar_state": LAST_AVATAR_STATE,
                "mic_on": bool(LISTENER and LISTENER.running),
                "cam_on": bool(CURSOR_CTRL and CURSOR_CTRL.running and CURSOR_CTRL.mode == "sword"),
                "cursor_on": bool(CURSOR_CTRL and CURSOR_CTRL.running and CURSOR_CTRL.mode == "cursor"),
                "volume": aud.get("volume"),
                "muted": aud.get("muted"),
                "pending_confirm": pending,
                "stats": get_system_stats(),
            })
        elif path == "/api/monitors":
            self._send_json({"monitors": list_monitors()})
        elif path == "/api/guide.pdf":
            pdf_path = _get_guide_pdf_path()
            if pdf_path and os.path.exists(pdf_path):
                with open(pdf_path, "rb") as f:
                    body = f.read()
                self.send_response(200)
                self._send_cors()
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()
        elif path == "/api/screen_snapshot":
            mon = int(qs.get("mon", ["1"])[0] or 1)
            # Locked sharp HD preset (1280px q=64) — zero quality dropdown clutter!
            jpeg, _, _, _, _ = capture_screen_region(max_width=1280, quality=64, monitor_index=mon, draw_cursor=True)
            self.send_response(200)
            self._send_cors()
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(jpeg)))
            self.end_headers()
            self.wfile.write(jpeg)
        elif path == "/screen_feed":
            self.close_connection = True
            mon = int(qs.get("mon", ["1"])[0] or 1)
            q_mode = qs.get("q", ["med"])[0]
            fps = max(2, min(15, int(qs.get("fps", ["8"])[0] or 8)))
            mw = 560 if q_mode == "low" else (1152 if q_mode == "high" else 800)
            jq = 38 if q_mode == "low" else (62 if q_mode == "high" else 48)
            interval = 1.0 / fps
            with _STREAM_LOCK:
                _SCREEN_STREAM_GEN += 1
                my_gen = _SCREEN_STREAM_GEN
            self.send_response(200)
            self._send_cors()
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.end_headers()
            while my_gen == _SCREEN_STREAM_GEN:
                t0 = time.time()
                jpeg, _, _, _, _ = capture_screen_region(max_width=mw, quality=jq, monitor_index=mon, draw_cursor=True)
                self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpeg)).encode("ascii") + b"\r\n\r\n" + jpeg + b"\r\n")
                self.wfile.flush()
                dt = time.time() - t0
                if dt < interval:
                    time.sleep(interval - dt)
        elif path == "/cursor_feed":
            self.close_connection = True
            cur = get_cursor()
            with _STREAM_LOCK:
                _CAM_STREAM_GEN += 1
                my_gen = _CAM_STREAM_GEN
            self.send_response(200)
            self._send_cors()
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.end_headers()
            wait_start = time.time()
            while my_gen == _CAM_STREAM_GEN and (cur.running or (time.time() - wait_start < 1.5 and cur.latest_jpeg is None)):
                jpeg = cur.latest_jpeg
                if jpeg:
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpeg)).encode("ascii") + b"\r\n\r\n" + jpeg + b"\r\n")
                    self.wfile.flush()
                time.sleep(0.022)
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def _handle_ws(self):
        """Full-duplex binary WebSocket: zero-lag fire-and-forget cursor + locked HD dirty-checked screen!"""
        self.close_connection = True
        key = self.headers.get("Sec-WebSocket-Key", "").strip()
        if not key:
            self.send_response(400)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        accept = base64.b64encode(hashlib.sha1((key + _WS_MAGIC).encode("ascii")).digest()).decode("ascii")
        resp = (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
        ).encode("ascii")
        sock = self.connection
        sock.sendall(resp)
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass

        send_lock = threading.Lock()
        frame_ev = threading.Event()
        stop_ev = threading.Event()
        state = {"mon": 1, "paused": False, "force_frame": True}

        # Keep PC awake + 1ms Windows timer precision while phone WS is active (so 30 FPS never oversleeps!)
        acquire_fast_capture()
        try:
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000003)
            ctypes.windll.winmm.timeBeginPeriod(1)
        except Exception:
            pass

        def _sender_loop():
            last_sig = -1
            last_sent = 0.0
            target_interval = 1.0 / 32.0
            while not stop_ev.is_set():
                t0 = time.monotonic()
                if state["paused"]:
                    frame_ev.wait(timeout=0.15)
                    frame_ev.clear()
                    continue
                force = state["force_frame"]
                mon = state["mon"]
                try:
                    jpg, sig = capture_screen_hd_with_sig(
                        monitor_index=mon,
                        max_width=1280,
                        quality=58,
                        prev_sig=-1 if force else last_sig,
                    )
                    now_t = time.monotonic()
                    if jpg is not None:
                        state["force_frame"] = False
                        last_sig = sig
                        last_sent = now_t
                        _ws_send_frame(sock, send_lock, 0x2, jpg)
                    elif now_t - last_sent >= 0.55:
                        jpg, sig = capture_screen_hd_with_sig(monitor_index=mon, max_width=1280, quality=58, prev_sig=-1)
                        if jpg is not None:
                            last_sig = sig
                            last_sent = now_t
                            _ws_send_frame(sock, send_lock, 0x2, jpg)
                except Exception:
                    stop_ev.set()
                    break
                elapsed = time.monotonic() - t0
                rem = target_interval - elapsed
                if rem > 0.002:
                    frame_ev.wait(timeout=rem)
                frame_ev.clear()

        sender = threading.Thread(target=_sender_loop, daemon=True)
        sender.start()
        frame_ev.set()
        try:
            while not stop_ev.is_set():
                pkt = _ws_read_frame(sock)
                if pkt is None:
                    break
                op, data = pkt
                if op == 0x8:
                    break
                elif op == 0x9:
                    _ws_send_frame(sock, send_lock, 0xA, data)
                elif op == 0x1:
                    _exec_remote_ws_command(data.decode("utf-8", errors="ignore"), state, frame_ev)
        except Exception:
            pass
        finally:
            stop_ev.set()
            frame_ev.set()
            release_fast_capture()
            try:
                ctypes.windll.winmm.timeEndPeriod(1)
                ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
            except Exception:
                pass

    def do_POST(self):
        try:
            self._handle_post()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as e:
            try:
                self._send_json({"error": str(e)}, status=500)
            except Exception:
                pass

    def _handle_post(self):
        path, qs = self._parsed()
        length = int(self.headers.get("Content-Length", 0))
        raw_bytes = self.rfile.read(length) if length else b""

        if path == "/api/auth":
            try:
                data = json.loads(raw_bytes.decode("utf-8"))
            except Exception:
                data = {}
            pin = str(data.get("token", "")).strip()
            if REMOTE_MGR.verify_token(pin):
                body = json.dumps({"ok": True}).encode("utf-8")
                self.send_response(200)
                self._send_cors()
                self.send_header("Set-Cookie", f"xovix_token={pin}; Path=/; SameSite=Lax; HttpOnly")
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self._send_json({"ok": False, "error": "Invalid PIN."}, status=401)
            return

        if not self._authorized(qs):
            self._send_json({"error": "Unauthorized — PIN required."}, status=401)
            return

        if path == "/api/voice_upload":
            ext = qs.get("ext", ["webm"])[0] or "webm"
            transcript = get_listener().transcribe_bytes(raw_bytes, filename=f"phone.{ext}")
            if not transcript:
                self._send_json({"ok": False, "error": "Could not hear clearly."})
                return
            reply = _run_agent_task(transcript)
            self._send_json({"ok": True, "transcript": transcript, "reply": reply})
            return

        try:
            data = json.loads(raw_bytes.decode("utf-8")) if raw_bytes else {}
        except Exception:
            data = {}

        if path == "/api/command":
            self._send_json({"reply": _run_agent_task(data.get("command", ""))})
        elif path == "/api/command_async":
            api_instance.handle_command(data.get("command", ""))
            self._send_json({"queued": True})
        elif path == "/api/confirm_response":
            self._send_json(_resolve_confirmation(str(data.get("id", "")), bool(data.get("approved", False))))
        elif path == "/api/webrtc_offer":
            res = get_webrtc().handle_offer(
                str(data.get("sdp", "")),
                str(data.get("type", "offer")),
                int(data.get("mon", 1) or 1),
                int(data.get("fps", 30) or 30),
            )
            self._send_json(res, status=200 if res.get("ok") else 500)
        elif path == "/api/toggle_hand_cam":
            self._send_json(api_instance.toggle_hand_cam(bool(data.get("enable", False))))
        elif path == "/api/toggle_cursor":
            self._send_json(api_instance.toggle_cursor(bool(data.get("enable", False))))
        elif path == "/api/toggle_mic":
            self._send_json(api_instance.toggle_mic_voice(bool(data.get("enable", False))))
        elif path == "/api/screen_click":
            mon = int(data.get("mon", 1) or 1)
            now_m = time.monotonic()
            if not _MON_CACHE["val"] or (now_m - _MON_CACHE["ts"] > 5.0):
                _MON_CACHE["val"] = list_monitors()
                _MON_CACHE["ts"] = now_m
            mons = _MON_CACHE["val"]
            m = next((x for x in mons if x["index"] == mon), mons[0])
            nx = max(0.0, min(1.0, float(data.get("nx", 0.5))))
            ny = max(0.0, min(1.0, float(data.get("ny", 0.5))))
            tx = m["left"] + int(nx * (m["width"] - 1))
            ty = m["top"] + int(ny * (m["height"] - 1))
            btn = str(data.get("button", "left")).lower()
            user32.SetCursorPos(tx, ty)
            if btn == "move":
                self._send_no_content()
                return
            elif btn == "right":
                user32.mouse_event(0x0008, 0, 0, 0, 0)
                user32.mouse_event(0x0010, 0, 0, 0, 0)
            elif btn == "double":
                user32.mouse_event(0x0002, 0, 0, 0, 0)
                user32.mouse_event(0x0004, 0, 0, 0, 0)
                time.sleep(0.05)
                user32.mouse_event(0x0002, 0, 0, 0, 0)
                user32.mouse_event(0x0004, 0, 0, 0, 0)
            else:
                user32.mouse_event(0x0002, 0, 0, 0, 0)
                user32.mouse_event(0x0004, 0, 0, 0, 0)
            self._send_json({"ok": True, "x": tx, "y": ty})
        elif path == "/api/action":
            act = str(data.get("action", "")).lower().strip()
            if act == "click":
                user32.mouse_event(0x0002, 0, 0, 0, 0)
                user32.mouse_event(0x0004, 0, 0, 0, 0)
                result = "Left click."
            elif act == "double_click":
                user32.mouse_event(0x0002, 0, 0, 0, 0)
                user32.mouse_event(0x0004, 0, 0, 0, 0)
                time.sleep(0.05)
                user32.mouse_event(0x0002, 0, 0, 0, 0)
                user32.mouse_event(0x0004, 0, 0, 0, 0)
                result = "Double click."
            elif act == "right_click":
                user32.mouse_event(0x0008, 0, 0, 0, 0)
                user32.mouse_event(0x0010, 0, 0, 0, 0)
                result = "Right click."
            elif act == "scroll":
                user32.mouse_event(0x0800, 0, 0, int(data.get("amount", -450)), 0)
                result = "Scrolled."
            elif act == "lock_pc":
                user32.LockWorkStation()
                result = "Locked PC."
            elif act == "type_text":
                result = execute_action({"action": "type", "text": str(data.get("text", "")), "enter": bool(data.get("enter", False))}, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
            else:
                result = execute_action(data, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
            _ui_set_subtitle(f"REMOTE: {result}")
            self._send_json({"result": result})
        elif path == "/api/mouse_move":
            dx, dy = int(data.get("dx", 0)), int(data.get("dy", 0))
            if dx or dy:
                _smooth_mouse_move(dx, dy)
            self._send_no_content()
        elif path == "/api/terminate":
            self._send_json({"terminating": True})
            threading.Timer(0.2, api_instance.terminate_app).start()
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()


def start_remote_server():
    try:
        ThreadingHTTPServer.allow_reuse_address = True
        ThreadingHTTPServer.daemon_threads = True
        server = ThreadingHTTPServer(("0.0.0.0", REMOTE_PORT), RemoteHandler)
        print(f"[REMOTE] Server active on 0.0.0.0:{REMOTE_PORT} (HTTP/1.1 Keep-Alive + TCP_NODELAY)")
        server.serve_forever()
    except Exception as e:
        print(f"[REMOTE SERVER WARN] {e}")


def main():
    global MAIN_WINDOW, MINI_AVATAR, CURRENT_THEME
    # Pre-load saved style BEFORE creating window so user's layout appears immediately on reopen!
    saved_cfg = _load_user_config_json()
    saved_theme = str(saved_cfg.get("theme", "xovix")).lower().strip()
    CURRENT_THEME = saved_theme if saved_theme in ("xovix", "astra", "nexus", "emerald", "plasma") else "xovix"
    _THEME_BG = {
        "xovix": "#060b14", "astra": "#030a14", "nexus": "#090a0f",
        "emerald": "#020e0b", "plasma": "#070414",
    }

    threading.Thread(target=start_remote_server, daemon=True).start()

    # Launch standalone native Win32/Tkinter floating Mini-Avatar (zero WebView2 hidden bugs!)
    try:
        MINI_AVATAR = NativeMiniAvatar(
            on_restore=lambda: api_instance.restore_main_window(),
            on_toggle_mic=lambda en: api_instance.toggle_mic_voice(en),
            on_command=lambda cmd: _dispatch_command(cmd),
        )
        MINI_AVATAR.set_theme(CURRENT_THEME)
    except Exception as e:
        print(f"[MINI AVATAR WARN] {e}")
        MINI_AVATAR = None

    ui_path = get_ui_path()
    MAIN_WINDOW = webview.create_window(
        title="XOVIX",
        url=ui_path,
        js_api=api_instance,
        width=1280,
        height=760,
        min_size=(900, 600),
        background_color=_THEME_BG.get(CURRENT_THEME, "#060b14"),
        resizable=True,
    )

    def _on_closing():
        global _STOP_WATCHERS
        _STOP_WATCHERS = True
        REMOTE_MGR.stop_worldwide_tunnel()
        if MINI_AVATAR is not None:
            MINI_AVATAR.stop()
        if HUB is not None:
            HUB.stop()
        if LISTENER is not None:
            LISTENER.stop()
        restore_ducked_audio()
        if CURSOR_CTRL is not None:
            CURSOR_CTRL.stop()
        if WEBRTC_MGR is not None:
            WEBRTC_MGR.close_all()

    def _guard_external_navigation():
        try:
            cur_url = str(MAIN_WINDOW.get_current_url() or "")
        except Exception:
            return
        if cur_url.startswith(("http://", "https://")) and not cur_url.startswith(("http://127.0.0.1", "http://localhost")):
            try:
                smart_open_url(cur_url)
            except Exception:
                pass
            try:
                MAIN_WINDOW.load_url(ui_path)
            except Exception:
                pass
            return
        # Immediately enforce saved style on every main window load (no default reset!)
        _eval_js("main", f"window.xovixUI && window.xovixUI.setTheme && window.xovixUI.setTheme({json.dumps(CURRENT_THEME)});")

    try:
        MAIN_WINDOW.events.loaded += _guard_external_navigation
        MAIN_WINDOW.events.closing += _on_closing
    except Exception:
        pass

    webview.start(func=_warm_subsystems, http_server=True)


if __name__ == "__main__":
    main()
