import ctypes
import difflib
import os
import re
import struct
import tempfile
import threading
import time
import uuid
import wave

import pyautogui
import pyperclip

from control.os_actions import (
    _safe_open_uri,
    focus_window,
    get_foreground_window_title,
    smart_open,
)
from control.ui_reader import (
    detect_active_section,
    invalidate_ui_cache,
    read_window_elements,
)
from core.app_permissions import APP_PERMS

_VIRTUAL_MIC_KEYWORDS = (
    "cable input",
    "vb-audio",
    "virtual cable",
    "voicemeeter input",
    "virtual audio cable",
)
_IGNORE_CONTACT_LABELS = {
    "chats", "chat", "channels", "meta ai", "new chat", "invite a friend",
    "archived", "settings", "status", "calls", "communities", "updates",
    "search", "search or start a new chat", "filter", "unread", "favorites",
    "groups", "back", "menu", "more options", "profile", "resize the chat list panel",
    "video call", "voice call", "call", "close", "minimize", "maximize",
}
_LAST_VOICE_TMP_FILES: list[str] = []


def _norm_contact(s: str) -> str:
    """Alphanumeric lowercase + collapses repeated letters so 'Bhaijan' == 'Bhaijaan' and 'Amaan' == 'Aman'."""
    low = re.sub(r"[^a-z0-9]+", "", (s or "").lower())
    return re.sub(r"(.)\1+", r"\1", low)


def _contact_score(query: str, label: str) -> float:
    q_raw = re.sub(r"[^a-z0-9]+", "", (query or "").lower())
    l_raw = (label or "").strip().lower()
    if not q_raw or not l_raw:
        return 0.0
    if l_raw in _IGNORE_CONTACT_LABELS:
        return 0.0
    # Never match Discord public server channels (#vip-chat) when looking for a DM person
    if l_raw.startswith("#"):
        return 0.0
    q_c = _norm_contact(query)
    first_chunk = re.split(r"\s{2,}|\n|[|•·]", l_raw)[0].strip()
    first_word = (first_chunk.split() or [""])[0]
    l_c = _norm_contact(first_chunk)
    fw_c = _norm_contact(first_word)
    if not q_c:
        return 0.0
    if q_c == l_c or (len(q_c) >= 3 and q_c == fw_c):
        return 1.0
    if l_c.startswith(q_c) and len(q_c) >= 3:
        return 0.94
    if q_c in l_c and len(q_c) >= 4:
        return 0.89
    return max(
        difflib.SequenceMatcher(None, q_c, fw_c).ratio() if fw_c else 0.0,
        difflib.SequenceMatcher(None, q_c, l_c).ratio() if len(l_c) <= 24 else 0.0,
    )


def detect_virtual_mic() -> dict:
    """Checks if a Windows virtual microphone cable (e.g. VB-Audio Virtual Cable) is installed."""
    try:
        import pyaudio
        pa = pyaudio.PyAudio()
        try:
            for i in range(pa.get_device_count()):
                d = pa.get_device_info_by_index(i)
                name = str(d.get("name") or "")
                low = name.lower()
                if int(d.get("maxOutputChannels") or 0) > 0 and any(k in low for k in _VIRTUAL_MIC_KEYWORDS):
                    return {
                        "has_virtual_mic": True,
                        "output_index": i,
                        "device_name": name,
                        "note": f"Live call/voice-note mic ready via '{name}'.",
                    }
        finally:
            pa.terminate()
    except Exception:
        pass
    return {
        "has_virtual_mic": False,
        "output_index": None,
        "device_name": "",
        "note": "No virtual mic cable installed (VB-Audio Virtual Cable). Chat voice notes still work by attaching XOVIX audio clips directly; install VB-Cable for live call speech.",
    }


def _build_dropfiles_bytes(paths: list[str]) -> bytes:
    """Builds a Windows Unicode CF_HDROP payload (20-byte DROPFILES header + UTF-16LE paths + double NUL)."""
    valid = [os.path.abspath(p) for p in paths if p and os.path.exists(p)]
    if not valid:
        return b""
    header = struct.pack("<IIIII", 20, 0, 0, 0, 1)  # pFiles=20, pt=(0,0), fNC=0, fWide=1
    body = ("\x00".join(valid) + "\x00\x00").encode("utf-16-le")
    return header + body


def set_clipboard_files(paths: list[str]) -> bool:
    """Copies one or more local files onto the Windows clipboard as CF_HDROP so Ctrl+V attaches them in WhatsApp/Discord/Telegram."""
    payload = _build_dropfiles_bytes(paths)
    if not payload:
        return False
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    CF_HDROP = 15
    GMEM_MOVEABLE = 0x0002
    GMEM_ZEROINIT = 0x0040

    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = ctypes.c_int
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_int
    user32.EmptyClipboard.restype = ctypes.c_int
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.CloseClipboard.restype = ctypes.c_int

    hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, len(payload))
    if not hmem:
        return False
    ptr = kernel32.GlobalLock(hmem)
    if not ptr:
        kernel32.GlobalFree(hmem)
        return False
    ctypes.memmove(ptr, payload, len(payload))
    kernel32.GlobalUnlock(hmem)

    opened = False
    for _ in range(5):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.05)
    if not opened:
        kernel32.GlobalFree(hmem)
        return False
    try:
        user32.EmptyClipboard()
        res = user32.SetClipboardData(CF_HDROP, hmem)
        if not res:
            kernel32.GlobalFree(hmem)
            return False
        # Clipboard now owns hmem
        return True
    finally:
        user32.CloseClipboard()


def _play_audio_to_device(audio_path: str, output_index: int) -> bool:
    """Streams WAV/MP3 audio directly into a virtual microphone output device (e.g. VB-Cable)."""
    if not audio_path or not os.path.exists(audio_path):
        return False
    try:
        import pyaudio
        pcm_bytes = b""
        rate = 24000
        channels = 1
        sampwidth = 2
        if audio_path.lower().endswith(".wav"):
            with wave.open(audio_path, "rb") as wf:
                rate = wf.getframerate()
                channels = wf.getnchannels()
                sampwidth = wf.getsampwidth()
                pcm_bytes = wf.readframes(wf.getnframes())
        else:
            # Decode MP3/audio via PyAV (already bundled with Xovix.exe!)
            import av
            import numpy as np
            container = av.open(audio_path)
            stream = next((s for s in container.streams if s.type == "audio"), None)
            if stream is None:
                return False
            resampler = av.AudioResampler(format="s16", layout="mono", rate=44100)
            chunks = []
            for frame in container.decode(stream):
                for rf in resampler.resample(frame):
                    chunks.append(rf.to_ndarray().tobytes())
            container.close()
            pcm_bytes = b"".join(chunks)
            rate, channels, sampwidth = 44100, 1, 2
        if not pcm_bytes:
            return False
        pa = pyaudio.PyAudio()
        try:
            out = pa.open(
                format=pa.get_format_from_width(sampwidth),
                channels=channels,
                rate=rate,
                output=True,
                output_device_index=int(output_index),
            )
            step = max(2048, int(rate * channels * sampwidth * 0.1))
            for i in range(0, len(pcm_bytes), step):
                out.write(pcm_bytes[i : i + step])
            out.stop_stream()
            out.close()
            return True
        finally:
            pa.terminate()
    except Exception as e:
        print(f"[VIRTUAL MIC WARN] {e}")
        return False


def _header_matches_contact(ui_info: dict, contact: str, fg_title: str = "") -> bool:
    """Strictly verifies the currently open chat header matches the intended contact (zero wrong-chat sends!)."""
    sec = detect_active_section(ui_info, fg_title)
    m = re.search(r"Open Chat='([^']+)'", sec)
    if m and _contact_score(contact, m.group(1)) >= 0.72:
        return True
    if _contact_score(contact, fg_title) >= 0.78:
        return True
    for el in (ui_info.get("elements") or [])[:80]:
        ex, ey = int(el.get("x", 0)), int(el.get("y", 999))
        if ex >= 250 and ey <= 165:
            if _contact_score(contact, str(el.get("name") or "")) >= 0.78:
                return True
    return False


def _paste_text(text: str, enter: bool = False):
    prev_clip = None
    try:
        prev_clip = pyperclip.paste()
    except Exception:
        pass
    try:
        pyperclip.copy(text)
        time.sleep(0.05)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.09)
    except Exception:
        pyautogui.write(text, interval=0.01)
    finally:
        if prev_clip is not None:
            def _restore():
                time.sleep(0.30)
                try:
                    pyperclip.copy(prev_clip)
                except Exception:
                    pass
            threading.Thread(target=_restore, daemon=True).start()
    if enter:
        time.sleep(0.08)
        pyautogui.press("enter")
    invalidate_ui_cache()


def open_and_find_chat(app: str, contact: str) -> tuple[bool, str]:
    """Deterministic ~2s opener + fuzzy contact finder ('Bhaijan' == 'Bhaijaan') + strict header verifier."""
    app_norm = (app or "whatsapp").strip().lower()
    if app_norm in ("wa", "whats app"):
        app_norm = "whatsapp"
    elif app_norm in ("tg",):
        app_norm = "telegram"
    elif app_norm in ("dc",):
        app_norm = "discord"
    person = (contact or "").strip()
    if not person:
        return False, "FAILED: No contact name provided."
    if not APP_PERMS.is_allowed(app_norm):
        return False, f"BLOCKED: AI access to '{app_norm}' is turned OFF in Hub Apps."

    open_res = smart_open(app_norm)
    if "missing_app:" in open_res.lower() or "failed:" in open_res.lower() or "blocked:" in open_res.lower():
        return False, open_res
    time.sleep(0.45)
    invalidate_ui_cache()

    fg = get_foreground_window_title()
    ui_info = read_window_elements(query=person, max_items=120, force_refresh=True)

    # Fast-path: already inside this exact person's chat!
    if _header_matches_contact(ui_info, person, fg):
        return True, f"Already open on '{person}' in {app_norm.title()}."

    # If WhatsApp is stuck on Archived / Settings / Status, return to Chats list first!
    if app_norm == "whatsapp":
        sec = detect_active_section(ui_info, fg)
        if any(k in sec for k in ("Archived Pane Open", "Settings/Profile View")):
            for el in (ui_info.get("elements") or []):
                nm = str(el.get("name") or "").strip().lower()
                if nm in ("back", "chats") and int(el.get("x", 999)) <= 300:
                    pyautogui.click(int(el["abs_x"]), int(el["abs_y"]))
                    time.sleep(0.28)
                    invalidate_ui_cache()
                    break

    def _pick_best_row(elements: list[dict], max_x: int = 600, min_y: int = 110) -> dict | None:
        best_el, best_sc = None, 0.0
        for el in elements:
            tag = str(el.get("tag") or "")
            if tag not in ("BTN", "LINK", "TAB", "MENU"):
                continue
            ex, ey = int(el.get("x", 999)), int(el.get("y", 0))
            if app_norm != "discord" and (ex > max_x or ey < min_y):
                continue
            sc = _contact_score(person, str(el.get("name") or ""))
            if sc > best_sc:
                best_sc, best_el = sc, el
        return best_el if best_sc >= 0.72 else None

    # Step A: standard keyboard search (WhatsApp/Telegram: Ctrl+F, Discord: Ctrl+K)
    hk = ("ctrl", "k") if app_norm == "discord" else ("ctrl", "f")
    pyautogui.hotkey(*hk)
    time.sleep(0.32)
    pyautogui.hotkey("ctrl", "a")
    time.sleep(0.05)
    _paste_text(person, enter=False)
    time.sleep(0.55)
    ui_search = read_window_elements(query=person, max_items=120, force_refresh=True)
    hit = _pick_best_row(ui_search.get("elements") or [])

    # Step B: WhatsApp fallback -> click 'New chat' button & search there (solves #283 instantly!)
    if hit is None and app_norm == "whatsapp":
        new_btn = next(
            (e for e in (ui_search.get("elements") or []) if str(e.get("name") or "").strip().lower() == "new chat"),
            None,
        )
        if new_btn is not None:
            pyautogui.click(int(new_btn["abs_x"]), int(new_btn["abs_y"]))
            time.sleep(0.38)
            _paste_text(person, enter=False)
            time.sleep(0.55)
            ui_search = read_window_elements(query=person, max_items=120, force_refresh=True)
            hit = _pick_best_row(ui_search.get("elements") or [])

    if hit is None:
        return False, f"FAILED: Contact '{person}' not found in {app_norm.title()} search."

    pyautogui.click(int(hit["abs_x"]), int(hit["abs_y"]))
    time.sleep(0.42)
    invalidate_ui_cache()

    fg_after = get_foreground_window_title()
    ui_after = read_window_elements(query=person, max_items=100, force_refresh=True)
    if not _header_matches_contact(ui_after, person, fg_after):
        sec_after = detect_active_section(ui_after, fg_after)
        return False, f"FAILED: Opened chat '{sec_after}' did not match '{person}' — aborted safely."
    return True, f"Opened & verified '{hit['name'][:40]}' in {app_norm.title()}."


def _focus_chat_input_box(ui_info: dict, app: str):
    """Clicks the message input box cleanly if needed so typing/pasting lands inside the chat."""
    cues = ("type a message", "message ", "write a message", "message @")
    for el in (ui_info.get("elements") or []):
        if str(el.get("tag") or "") in ("EDIT", "DOCUMENT") or any(c in str(el.get("name") or "").lower() for c in cues):
            if int(el.get("y", 0)) >= 760 and int(el.get("x", 0)) >= 240:
                pyautogui.click(int(el["abs_x"]), int(el["abs_y"]))
                time.sleep(0.14)
                return True
    return False


def send_chat_message(app: str, contact: str, message: str) -> str:
    """Fast, verified end-to-end text sender for WhatsApp, Telegram, and Discord."""
    msg = (message or "").strip()
    if not msg:
        return "FAILED: Message text is empty."
    ok, info = open_and_find_chat(app, contact)
    if not ok:
        return info
    ui_now = read_window_elements(query="type a message", max_items=80, force_refresh=False)
    _focus_chat_input_box(ui_now, (app or "whatsapp").lower())
    _paste_text(msg, enter=True)
    time.sleep(0.20)
    return f"Sent message '{msg[:80]}' to {contact} on {(app or 'whatsapp').title()} ({info})."


def _click_overlay_send_if_present(timeout: float = 1.6) -> bool:
    """After pasting an audio file (Ctrl+V), WhatsApp/Telegram shows a preview with a Send button."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        ui = read_window_elements(query="send", max_items=80, force_refresh=True)
        send_btns = [
            e for e in (ui.get("elements") or [])
            if str(e.get("tag") or "") == "BTN"
            and str(e.get("name") or "").strip().lower() in ("send", "send media", "send message")
            and int(e.get("x", 0)) >= 700 and int(e.get("y", 0)) >= 680
        ]
        if send_btns:
            b = send_btns[-1]
            pyautogui.click(int(b["abs_x"]), int(b["abs_y"]))
            time.sleep(0.25)
            invalidate_ui_cache()
            return True
        time.sleep(0.22)
    return False


def send_voice_message(app: str, contact: str, text: str, speaker, also_text: str = "", prefer_mic: bool = False) -> str:
    """Synthesizes XOVIX's real voice and sends it to WhatsApp/Telegram/Discord (plus optional text first!)."""
    spoken = (text or "").strip()
    if not spoken:
        return "FAILED: Voice message text is empty."
    if speaker is None:
        return "FAILED: XOVIX speaker engine unavailable."

    app_norm = (app or "whatsapp").strip().lower()
    if not APP_PERMS.is_allowed(app_norm):
        return f"BLOCKED: AI access to '{app_norm}' is turned OFF in Hub Apps."

    # Generate real XOVIX voice file first (never touches speakers or blocks live playback!)
    uid = uuid.uuid4().hex[:8]
    out_mp3 = os.path.join(tempfile.gettempdir(), f"xovix_note_{uid}.mp3")
    ok_tts, audio_path, prov_used = speaker.synthesize_to_file(spoken, out_mp3)
    if not ok_tts or not audio_path or not os.path.exists(audio_path):
        return f"FAILED: Could not synthesize XOVIX voice ({prov_used})."
    _LAST_VOICE_TMP_FILES.append(audio_path)

    # Open and strictly verify target chat
    ok_chat, chat_info = open_and_find_chat(app_norm, contact)
    if not ok_chat:
        return chat_info

    # Optional text message right before the voice clip (e.g. "hi" + voice note in one instant automation!)
    if (also_text or "").strip():
        ui_txt = read_window_elements(query="type a message", max_items=80, force_refresh=False)
        _focus_chat_input_box(ui_txt, app_norm)
        _paste_text(also_text.strip(), enter=True)
        time.sleep(0.30)

    # Mode A: Virtual Mic (VB-Cable) live recording when installed & requested
    vmic = detect_virtual_mic()
    if prefer_mic and vmic["has_virtual_mic"]:
        ui_mic = read_window_elements(query="voice message", max_items=80, force_refresh=True)
        mic_btn = next(
            (e for e in (ui_mic.get("elements") or []) if "voice message" in str(e.get("name") or "").lower() or "record" in str(e.get("name") or "").lower()),
            None,
        )
        if mic_btn is not None:
            pyautogui.moveTo(int(mic_btn["abs_x"]), int(mic_btn["abs_y"]))
            pyautogui.mouseDown()
            time.sleep(0.28)
            played = _play_audio_to_device(audio_path, vmic["output_index"])
            time.sleep(0.20)
            pyautogui.mouseUp()
            invalidate_ui_cache()
            if played:
                extra_txt = f"Sent text '{also_text.strip()}' and " if also_text.strip() else "Sent "
                return f"{extra_txt}live XOVIX voice message ({prov_used} via {vmic['device_name']}) to {contact} on {app_norm.title()}."

    # Mode B: Universal studio-quality voice clip attachment via CF_HDROP Ctrl+V (WORKS TODAY with ZERO extra drivers!)
    if not set_clipboard_files([audio_path]):
        return "FAILED: Could not place XOVIX voice clip on clipboard for attachment."

    ui_box = read_window_elements(query="type a message", max_items=80, force_refresh=True)
    _focus_chat_input_box(ui_box, app_norm)
    time.sleep(0.10)
    pyautogui.hotkey("ctrl", "v")
    time.sleep(0.85)
    clicked_send = _click_overlay_send_if_present(timeout=1.8)
    if not clicked_send:
        pyautogui.press("enter")
        time.sleep(0.35)
    invalidate_ui_cache()

    # Clean up temp audio file in background after app reads it
    def _cleanup(p=audio_path):
        time.sleep(8.0)
        try:
            if os.path.exists(p):
                os.remove(p)
        except Exception:
            pass
    threading.Thread(target=_cleanup, daemon=True).start()

    note_mode = "audio clip attachment (install free VB-Audio Virtual Cable for live mic/call speech)" if not vmic["has_virtual_mic"] else "audio clip attachment"
    extra_txt = f"Sent text '{also_text.strip()}' + " if also_text.strip() else "Sent "
    return f"{extra_txt}XOVIX voice message '{spoken[:70]}' ({prov_used}) to {contact} on {app_norm.title()} via {note_mode}."


def place_call_action(app: str, contact: str, call_type: str = "voice") -> str:
    """Places a voice/video call via Phone Link (tel:), WhatsApp, Telegram, or Discord."""
    app_norm = (app or "phone_link").strip().lower()
    if app_norm in ("phone", "dialer", "sim"):
        app_norm = "phone_link"
    target = (contact or "").strip()
    if not target:
        return "FAILED: place_call requires a contact name or phone number."
    if not APP_PERMS.is_allowed(app_norm):
        return f"BLOCKED: AI access to '{app_norm}' is turned OFF in Hub Apps."

    digits = re.sub(r"[^0-9+]", "", target)
    if app_norm == "phone_link" or (len(digits) >= 7 and digits.lstrip("+").isdigit()):
        if len(digits) >= 7:
            if _safe_open_uri(f"tel:{digits}"):
                return f"Opened Phone Link dialer for {digits}."
        return smart_open("phone link")

    ok, info = open_and_find_chat(app_norm, target)
    if not ok:
        return info
    ui = read_window_elements(query="call", max_items=100, force_refresh=True)
    want_video = "video" in (call_type or "").lower()
    call_btn = None
    for el in (ui.get("elements") or []):
        nm = str(el.get("name") or "").strip().lower()
        if int(el.get("y", 999)) > 180 or int(el.get("x", 0)) < 250:
            continue
        if want_video and "video call" in nm:
            call_btn = el
            break
        if (not want_video) and any(k in nm for k in ("voice call", "audio call", "start voice call", "call")):
            if "video" not in nm:
                call_btn = el
                break
    if call_btn is None:
        return f"FAILED: Could not find '{call_type} call' button in {app_norm.title()} chat ({info})."
    pyautogui.click(int(call_btn["abs_x"]), int(call_btn["abs_y"]))
    invalidate_ui_cache()
    vmic = detect_virtual_mic()
    tip = "" if vmic["has_virtual_mic"] else " (Note: install free VB-Audio Virtual Cable if you want XOVIX to speak live into the call mic.)"
    return f"Started {call_type} call to {target} on {app_norm.title()}.{tip}"


def speak_on_call(text: str, speaker) -> str:
    """Routes XOVIX's live voice into VB-Cable virtual microphone so callers hear XOVIX directly."""
    spoken = (text or "").strip()
    if not spoken:
        return "FAILED: speak_on_call requires text to say."
    vmic = detect_virtual_mic()
    if not vmic["has_virtual_mic"]:
        return f"NO_VIRTUAL_MIC: {vmic['note']}"
    if speaker is None:
        return "FAILED: Speaker engine unavailable."
    out_wav = os.path.join(tempfile.gettempdir(), f"xovix_call_{uuid.uuid4().hex[:8]}.wav")
    ok_tts, audio_path, prov = speaker.synthesize_to_file(spoken, out_wav)
    if not ok_tts:
        return f"FAILED: Could not synthesize call speech ({prov})."
    played = _play_audio_to_device(audio_path, vmic["output_index"])
    try:
        os.remove(audio_path)
    except Exception:
        pass
    if played:
        return f"Spoke '{spoken[:70]}' live into virtual mic ({vmic['device_name']}) via {prov}."
    return f"FAILED: Could not stream audio to virtual mic '{vmic['device_name']}'."
