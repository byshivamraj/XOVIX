import ctypes
import json
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pyautogui
import webview

# Configure Windows Per-Monitor DPI Awareness so screen vision coordinates match physical pixels 1:1
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

from control.autostart import enable_autostart, disable_autostart, is_autostart_enabled
from control.finger_cursor import FingerCursorController
from control.os_actions import execute_action
from core.agent_loop import DiabloAgent
from core.paths import get_env_path, get_config_path, get_ui_path, get_app_dir, get_bundle_dir
from voice.listener import DiabloListener
from voice.speaker import DiabloSpeaker

REMOTE_PORT = 8765
MAIN_WINDOW = None
CURSOR_CTRL = FingerCursorController()
AGENT = DiabloAgent(max_steps=10)


def get_local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


CURRENT_SUBTITLE = "Awaiting command..."
IS_SPEAKING = False


def _eval_js_async(code: str):
    if not MAIN_WINDOW:
        return
    def _run():
        try:
            MAIN_WINDOW.evaluate_js(code)
        except Exception:
            pass
    threading.Thread(target=_run, daemon=True).start()


def _ui_set_speaking(active: bool):
    global IS_SPEAKING
    IS_SPEAKING = active
    lvl = 0.65 if active else 0.0
    _eval_js_async(f"if(window.diabloUI && window.diabloUI.setSpeaking) window.diabloUI.setSpeaking({'true' if active else 'false'}, {lvl});")


def _ui_set_subtitle(msg: str):
    global CURRENT_SUBTITLE
    CURRENT_SUBTITLE = str(msg)
    _eval_js_async(f"if(window.diabloUI && window.diabloUI.setSubtitle) window.diabloUI.setSubtitle({json.dumps(str(msg))});")


SPEAKER = DiabloSpeaker(on_speaking_change=_ui_set_speaking)


def _run_agent_task(text: str):
    clean_text = (text or "").strip()
    if not clean_text:
        return ""
    _ui_set_subtitle(f"YOU: {clean_text}")
    try:
        reply = AGENT.run(clean_text, status_callback=_ui_set_subtitle)
        _ui_set_subtitle(f"DIABLO: {reply}")

        # Mute speech for simple mechanical commands (scroll, page down/up, silent clicks)
        silent_triggers = (
            "scroll", "page down", "page up", "niche", "upar", "niche karo", "upar karo",
            "move cursor", "wait", "hold", "click", "dabao"
        )
        low_cmd = clean_text.lower().strip()
        low_rep = reply.lower().strip()
        is_silent = any(t in low_cmd for t in silent_triggers) or (
            low_rep in {"scrolled.", "scrolled", "done.", "ho gaya.", "clicked.", "waited."}
        )
        if not is_silent:
            SPEAKER.speak(reply)
        return reply
    except Exception as e:
        err = f"AI Error: {e}"
        print(f"[AGENT ERROR] {e}")
        _ui_set_subtitle(err)
        SPEAKER.speak("I encountered an issue processing that command.")
        return err


LISTENER = DiabloListener(
    on_heard=lambda txt: threading.Thread(target=_run_agent_task, args=(txt,), daemon=True).start(),
    is_speaking_fn=lambda: SPEAKER.is_speaking,
)


def verify_api_key(provider: str, api_key: str) -> tuple[bool, str]:
    key = api_key.strip()
    if len(key) < 15:
        return False, "API key is too short."
    try:
        if provider == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models?key={key}"
            req = urllib.request.Request(url, method="GET")
        elif provider == "groq":
            url = "https://api.groq.com/openai/v1/models"
            req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"}, method="GET")
        else:
            url = "https://api.deepseek.com/models"
            req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"}, method="GET")

        with urllib.request.urlopen(req, timeout=8) as resp:
            if resp.status == 200:
                return True, "Verified"
        return False, "API key rejected by server."
    except urllib.error.HTTPError as e:
        if provider == "deepseek" and e.code == 402:
            return True, "Verified (Account active, recharge balance for completions)"
        if e.code in (400, 401, 403):
            return False, f"Invalid {provider.upper()} API key (HTTP {e.code})."
        return False, f"API check failed (HTTP {e.code})."
    except Exception:
        return False, "No internet connection to verify API key."


class DiabloAPI:
    def get_user_config(self) -> dict:
        username = ""
        cfg_path = get_config_path()
        if os.path.exists(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    username = data.get("username", "").strip()
            except Exception:
                pass

        has_gemini = False
        has_deepseek = False
        has_groq = False
        env_file = get_env_path()
        if os.path.exists(env_file):
            try:
                with open(env_file, "r", encoding="utf-8") as f:
                    for line in f:
                        if "=" in line:
                            k, v = line.strip().split("=", 1)
                            val = v.strip()
                            if k == "GEMINI_API_KEY" and len(val) >= 15:
                                has_gemini = True
                            elif k == "DEEPSEEK_API_KEY" and len(val) >= 15:
                                has_deepseek = True
                            elif k == "GROQ_API_KEY" and len(val) >= 15:
                                has_groq = True
            except Exception:
                pass

        return {
            "username": username,
            "has_gemini": has_gemini,
            "has_deepseek": has_deepseek,
            "has_groq": has_groq,
            "has_keys": (has_gemini and has_deepseek) or (has_gemini and has_groq) or (has_groq and has_deepseek),
            "autostart": is_autostart_enabled(),
        }

    def save_user_config(self, username: str, gemini_key: str, deepseek_key: str, groq_key: str = "") -> dict:
        username = username.strip()
        gemini_key = gemini_key.strip()
        deepseek_key = deepseek_key.strip()
        groq_key = (groq_key or "").strip()

        if not username:
            return {"ok": False, "error": "Operator name is required."}

        # Resolve existing keys if user left an input blank
        env_file = get_env_path()
        if os.path.exists(env_file):
            try:
                with open(env_file, "r", encoding="utf-8") as f:
                    for line in f:
                        if "=" in line:
                            k, v = line.strip().split("=", 1)
                            val = v.strip()
                            if not gemini_key and k == "GEMINI_API_KEY":
                                gemini_key = val
                            if not deepseek_key and k == "DEEPSEEK_API_KEY":
                                deepseek_key = val
                            if not groq_key and k == "GROQ_API_KEY":
                                groq_key = val
            except Exception:
                pass

        if not gemini_key or len(gemini_key) < 15:
            return {"ok": False, "error": "Google Gemini API key is required."}
        if not deepseek_key or len(deepseek_key) < 15:
            return {"ok": False, "error": "DeepSeek API key is required."}

        # Verify Google Gemini
        valid_g, msg_g = verify_api_key("gemini", gemini_key)
        if not valid_g:
            return {"ok": False, "error": f"Gemini Error: {msg_g}"}

        # Verify DeepSeek
        valid_d, msg_d = verify_api_key("deepseek", deepseek_key)
        if not valid_d:
            return {"ok": False, "error": f"DeepSeek Error: {msg_d}"}

        # Verify Groq if provided
        if groq_key and len(groq_key) >= 15:
            valid_gr, msg_gr = verify_api_key("groq", groq_key)
            if not valid_gr:
                print(f"[GROQ WARN] Verification note: {msg_gr}")

        cfg_path = get_config_path()
        os.makedirs(os.path.dirname(cfg_path), exist_ok=True)
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump({"username": username, "provider": "gemini"}, f, indent=2)

        env_lines = [
            "AI_PROVIDER=gemini\n",
            f"GEMINI_API_KEY={gemini_key}\n",
            f"DEEPSEEK_API_KEY={deepseek_key}\n",
        ]
        if groq_key:
            env_lines.append(f"GROQ_API_KEY={groq_key}\n")
        env_lines.append("DIABLO_VOICE=en-US-ChristopherNeural\n")
        env_lines.append("DIABLO_HINDI_VOICE=hi-IN-MadhurNeural\n")
        env_lines.append(f"AUTOSTART={'true' if is_autostart_enabled() else 'false'}\n")

        with open(env_file, "w", encoding="utf-8") as f:
            f.writelines(env_lines)

        app_env = os.path.join(get_app_dir(), ".env")
        if app_env != env_file:
            try:
                with open(app_env, "w", encoding="utf-8") as f:
                    f.writelines(env_lines)
            except Exception:
                pass

        AGENT.memory.set_user_name(username)
        return {"ok": True, "message": "All engines verified and unlocked."}

    def toggle_autostart(self, enable: bool) -> dict:
        if enable:
            enable_autostart()
        else:
            disable_autostart()
        return {"active": is_autostart_enabled()}

    def greet_user(self, username: str):
        name = (username or "Boss").strip()
        AGENT.memory.set_user_name(name)
        msg = f"Welcome back, {name}. Diablo is online and ready."
        _ui_set_subtitle(msg)
        SPEAKER.speak(msg)

    def toggle_mic_voice(self, enable: bool) -> dict:
        if enable:
            LISTENER.start()
            return {"active": True}
        else:
            LISTENER.stop()
            return {"active": False}

    def toggle_cursor(self, enable: bool) -> dict:
        if enable:
            CURSOR_CTRL.start(enable_cursor=True)
            return {"active": True}
        else:
            CURSOR_CTRL.stop()
            return {"active": False}

    def toggle_camera(self, enable: bool) -> dict:
        if enable:
            CURSOR_CTRL.start(enable_cursor=True)
            return {"active": True}
        else:
            CURSOR_CTRL.stop()
            return {"active": False}

    def get_remote_info(self) -> dict:
        ip = get_local_ip()
        return {"ip": ip, "port": REMOTE_PORT, "url": f"http://{ip}:{REMOTE_PORT}/remote"}

    def handle_command(self, text: str) -> str:
        print(f"[COMMAND] {text}")
        threading.Thread(target=_run_agent_task, args=(text,), daemon=True).start()
        return "Thinking..."

    def terminate_app(self):
        print("[SYSTEM] Terminating Diablo AI...")
        LISTENER.stop()
        CURSOR_CTRL.stop()
        os._exit(0)


api_instance = DiabloAPI()


class RemoteHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        if self.path in ("/", "/remote"):
            # Check bundle dir first, then app dir
            remote_path = os.path.join(get_app_dir(), "ui", "remote.html")
            if not os.path.exists(remote_path):
                remote_path = os.path.join(get_bundle_dir(), "ui", "remote.html")

            if os.path.exists(remote_path):
                with open(remote_path, "rb") as f:
                    body = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()
        elif self.path == "/api/state":
            state = {
                "subtitle": CURRENT_SUBTITLE,
                "is_speaking": IS_SPEAKING,
                "cam_running": CURSOR_CTRL.running,
                "cursor_enabled": CURSOR_CTRL.cursor_enabled,
                "mic_running": LISTENER.running,
            }
            body = json.dumps(state).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/remote_info":
            info = api_instance.get_remote_info()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(json.dumps(info).encode("utf-8"))
        elif self.path.startswith("/cursor_feed"):
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.send_header("Expires", "0")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            try:
                # 1. Immediate initial frame so HTTP client never triggers timeout or onerror
                init_jpg = CURSOR_CTRL.latest_jpeg or CURSOR_CTRL._make_standby_frame()
                if init_jpg:
                    chunk = (
                        b"--frame\r\n"
                        b"Content-Type: image/jpeg\r\n"
                        b"Content-Length: " + str(len(init_jpg)).encode("ascii") + b"\r\n\r\n"
                        + init_jpg + b"\r\n"
                    )
                    self.wfile.write(chunk)
                    self.wfile.flush()

                while CURSOR_CTRL.running:
                    jpg = CURSOR_CTRL.latest_jpeg
                    if jpg:
                        chunk = (
                            b"--frame\r\n"
                            b"Content-Type: image/jpeg\r\n"
                            b"Content-Length: " + str(len(jpg)).encode("ascii") + b"\r\n\r\n"
                            + jpg + b"\r\n"
                        )
                        self.wfile.write(chunk)
                        self.wfile.flush()
                    time.sleep(0.033)
            except Exception:
                pass
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        try:
            data = json.loads(raw)
        except Exception:
            data = {}

        if self.path in ("/api/command", "/api/chat"):
            cmd = data.get("command") or data.get("text") or ""
            threading.Thread(target=_run_agent_task, args=(cmd,), daemon=True).start()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(json.dumps({"ok": True}).encode("utf-8"))
        elif self.path == "/api/toggle_mic":
            enable = bool(data.get("enable", not LISTENER.running))
            api_instance.toggle_mic_voice(enable)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(json.dumps({"active": LISTENER.running}).encode("utf-8"))
        elif self.path == "/api/toggle_camera":
            enable = bool(data.get("enable", not CURSOR_CTRL.running))
            api_instance.toggle_camera(enable)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(json.dumps({"active": CURSOR_CTRL.running}).encode("utf-8"))
        elif self.path == "/api/action":
            sw, sh = pyautogui.size()
            result = execute_action(data, sw, sh)
            _ui_set_subtitle(f"REMOTE ACTION: {result}")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"result": result}).encode("utf-8"))
        elif self.path == "/api/mouse_move":
            dx = int(data.get("dx", 0))
            dy = int(data.get("dy", 0))
            try:
                ctypes.windll.user32.mouse_event(0x0001, dx, dy, 0, 0)
            except Exception:
                pass
            self.send_response(200)
            self.end_headers()
        elif self.path == "/api/terminate":
            self.send_response(200)
            self.end_headers()
            threading.Timer(0.2, api_instance.terminate_app).start()
        else:
            self.send_response(404)
            self.end_headers()


def start_remote_server():
    try:
        server = ThreadingHTTPServer(("0.0.0.0", REMOTE_PORT), RemoteHandler)
        print(f"[REMOTE] Phone Remote Server listening at http://0.0.0.0:{REMOTE_PORT}/remote")
        server.serve_forever()
    except Exception as e:
        print(f"[REMOTE SERVER WARN] {e}")


def main():
    global MAIN_WINDOW
    threading.Thread(target=start_remote_server, daemon=True).start()

    ui_path = get_ui_path()
    MAIN_WINDOW = webview.create_window(
        title="DIABLO AI",
        url=ui_path,
        js_api=api_instance,
        width=1280,
        height=760,
        background_color="#000000",
        resizable=True,
    )
    webview.start(http_server=True)


if __name__ == "__main__":
    main()
