import ctypes
import glob
import os
import shutil
import subprocess
import time
import webbrowser
import pyautogui
import pyperclip

user32 = ctypes.windll.user32

pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0.02

URI_SCHEMES = {
    "whatsapp": "whatsapp:",
    "spotify": "spotify:",
    "discord": "discord:",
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

WEB_FALLBACKS = {
    "youtube": "https://www.youtube.com",
    "whatsapp": "https://web.whatsapp.com",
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
}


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


def smart_open(target: str) -> str:
    t = target.strip()
    low = t.lower()

    # 1. Direct Web URL
    if low.startswith("http://") or low.startswith("https://") or ('.' in low and ' ' not in low and not low.endswith('.exe')):
        url = t if low.startswith("http") else f"https://{t}"
        webbrowser.open(url)
        time.sleep(1.5)
        return f"Opened {url} in browser."

    # 2. Windows Protocol / URI schemes
    if low in URI_SCHEMES:
        cmd_target = URI_SCHEMES[low]
        try:
            subprocess.Popen(["cmd", "/c", "start", "", cmd_target], shell=True)
            time.sleep(2.0)
            return f"Launched {t} application."
        except Exception:
            pass

    # 3. Check Windows PATH executables
    exe = shutil.which(low) or shutil.which(f"{low}.exe")
    if exe:
        try:
            subprocess.Popen([exe])
            time.sleep(1.8)
            return f"Opened {t} on PC."
        except Exception:
            pass

    # 4. Check Start Menu shortcuts
    shortcut = _find_start_menu_shortcut(low)
    if shortcut:
        try:
            os.startfile(shortcut)
            time.sleep(2.0)
            return f"Opened {t} app on PC."
        except Exception:
            pass

    # 5. Try Windows shell start command
    try:
        res = subprocess.run(["cmd", "/c", "start", "", low], shell=True, capture_output=True, timeout=2)
        if res.returncode == 0:
            time.sleep(1.8)
            return f"Launched {t} on PC."
    except Exception:
        pass

    # 6. Web fallback if known site
    if low in WEB_FALLBACKS:
        webbrowser.open(WEB_FALLBACKS[low])
        time.sleep(1.8)
        return f"{t} opened in browser."

    # 7. Last resort: Google search
    webbrowser.open(f"https://www.google.com/search?q={t}")
    time.sleep(1.5)
    return f"Opened search for {t} in browser."


def execute_action(action: dict, screen_w: int, screen_h: int) -> str:
    act = str(action.get("action", "")).lower().strip()

    # 1. CLICK ACTIONS (Supports in-place clicks when x/y omitted, e.g. from Phone Remote)
    if act in ("click", "double_click", "right_click"):
        clicks = 2 if act == "double_click" else int(action.get("clicks", 1))
        button = action.get("button", "left").lower()
        if act == "right_click":
            button = "right"

        # Coordinates
        if "x" in action and "y" in action and action.get("x") is not None:
            raw_x = action.get("x")
            raw_y = action.get("y")
            x = int((float(raw_x) / 1000.0) * screen_w)
            y = int((float(raw_y) / 1000.0) * screen_h)
            x = max(0, min(screen_w - 1, x))
            y = max(0, min(screen_h - 1, y))
            user32.SetCursorPos(x, y)
            target_str = f"at ({x}, {y})"
        else:
            target_str = "in-place"

        if button == "right":
            user32.mouse_event(0x0008, 0, 0, 0, 0)
            user32.mouse_event(0x0010, 0, 0, 0, 0)
        elif clicks == 2:
            user32.mouse_event(0x0002, 0, 0, 0, 0)
            user32.mouse_event(0x0004, 0, 0, 0, 0)
            time.sleep(0.04)
            user32.mouse_event(0x0002, 0, 0, 0, 0)
            user32.mouse_event(0x0004, 0, 0, 0, 0)
        else:
            user32.mouse_event(0x0002, 0, 0, 0, 0)
            user32.mouse_event(0x0004, 0, 0, 0, 0)

        return f"Clicked {button} {target_str}."

    # 2. SYSTEM VOLUME CONTROLS (Direct hardware keys, never opens Settings app)
    if act in ("volume_up", "sound_up"):
        steps = int(action.get("steps", 6))
        for _ in range(steps):
            pyautogui.press("volumeup")
            time.sleep(0.02)
        return f"Increased system volume (+{steps})."

    if act in ("volume_down", "sound_down"):
        steps = int(action.get("steps", 6))
        for _ in range(steps):
            pyautogui.press("volumedown")
            time.sleep(0.02)
        return f"Decreased system volume (-{steps})."

    if act in ("mute", "unmute", "volume_mute"):
        pyautogui.press("volumemute")
        return "Toggled volume mute."

    # 3. ATOMIC APP SEARCH (Focuses search, types query, and selects result)
    if act in ("search_app", "search"):
        query = str(action.get("query") or action.get("text") or action.get("target") or "").strip()
        if query:
            # Focus search bar
            pyautogui.hotkey("ctrl", "f")
            time.sleep(0.25)
            # Paste query reliably
            pyperclip.copy(query)
            time.sleep(0.05)
            pyautogui.hotkey("ctrl", "v")
            time.sleep(0.2)
            pyautogui.press("enter")
            time.sleep(0.6)
            return f"Searched and opened '{query}'."

    # 4. CURSOR MOVEMENT
    if act == "move_to":
        raw_x = action.get("x", 500)
        raw_y = action.get("y", 500)
        x = int((float(raw_x) / 1000.0) * screen_w)
        y = int((float(raw_y) / 1000.0) * screen_h)
        pyautogui.moveTo(x=x, y=y, duration=0.15)
        return f"Moved cursor to ({x}, {y})."

    # 5. TYPING & KEY PRESSES
    if act == "type":
        text = str(action.get("text", ""))
        if text:
            try:
                pyperclip.copy(text)
                time.sleep(0.05)
                pyautogui.hotkey("ctrl", "v")
            except Exception:
                pyautogui.write(text, interval=0.02)

        if action.get("enter", False):
            time.sleep(0.12)
            pyautogui.press("enter")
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

    # 6. SCROLLING
    if act == "scroll":
        amount = int(action.get("amount", -450))
        pyautogui.scroll(amount)
        return f"Scrolled {amount}."

    # 7. CODE & FILE CREATION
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

    # 8. WINDOW & TAB MANAGEMENT
    if act == "close_tab":
        pyautogui.hotkey("ctrl", "w")
        return "Closed active tab."

    if act == "close_window":
        pyautogui.hotkey("alt", "f4")
        return "Closed active window."

    if act == "minimize_all":
        pyautogui.hotkey("win", "d")
        return "Minimized all windows (Desktop)."

    if act == "open_app":
        target = str(action.get("target", "")).strip()
        if target:
            return smart_open(target)

    if act == "wait":
        sec = min(5.0, max(0.2, float(action.get("seconds", 1.0))))
        time.sleep(sec)
        return f"Waited {sec:.1f}s."

    return "No OS action executed."
