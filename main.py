import base64
import ctypes
import io
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import webview

# Configure Windows Per-Monitor DPI Awareness so screen vision coordinates match physical pixels 1:1
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

user32 = ctypes.windll.user32

from control.autostart import enable_autostart, disable_autostart, is_autostart_enabled
from core.paths import get_env_path, get_config_path, get_ui_path, get_app_dir, get_bundle_dir

REMOTE_PORT = 8765
MAIN_WINDOW = None
CURSOR_CTRL = None
AGENT = None
SPEAKER = None
LISTENER = None
LAST_HUD_STATUS = "Diablo AI connected and ready."
_CURSOR_LOCK = threading.RLock()
_AGENT_LOCK = threading.RLock()
_SPEAKER_LOCK = threading.RLock()
_LISTENER_LOCK = threading.RLock()


def get_cursor():
    global CURSOR_CTRL
    if CURSOR_CTRL is None:
        with _CURSOR_LOCK:
            if CURSOR_CTRL is None:
                from control.finger_cursor import FingerCursorController
                CURSOR_CTRL = FingerCursorController()
    return CURSOR_CTRL


def get_agent():
    global AGENT
    if AGENT is None:
        with _AGENT_LOCK:
            if AGENT is None:
                from core.agent_loop import DiabloAgent
                AGENT = DiabloAgent(max_steps=8)
    return AGENT


def get_speaker():
    global SPEAKER
    if SPEAKER is None:
        with _SPEAKER_LOCK:
            if SPEAKER is None:
                from voice.speaker import DiabloSpeaker
                SPEAKER = DiabloSpeaker(on_speaking_change=_ui_set_speaking)
    return SPEAKER


def get_listener():
    global LISTENER
    if LISTENER is None:
        with _LISTENER_LOCK:
            if LISTENER is None:
                from control.os_actions import get_system_audio_peak
                from voice.listener import DiabloListener
                sp = get_speaker()
                ag = get_agent()
                LISTENER = DiabloListener(
                    on_heard=_dispatch_command,
                    is_speaking_fn=lambda: sp.is_speaking,
                    on_barge_in=lambda: interrupt_current_work("DIABLO: Listening..."),
                    is_busy_fn=lambda: ag.is_running,
                    get_spoken_text_fn=lambda: sp.get_recent_spoken_text(),
                    get_media_peak_fn=get_system_audio_peak,
                )
    return LISTENER


def _warm_subsystems():
    """Pre-warms heavy modules cleanly AFTER the desktop UI window is already visible."""
    threading.Thread(target=get_speaker, daemon=True).start()
    threading.Thread(target=get_agent, daemon=True).start()
    threading.Thread(target=get_cursor, daemon=True).start()


def get_local_ip() -> str:
    """Finds the true LAN/Wi-Fi IP address, avoiding virtual adapter subnets."""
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
    """Generates a crisp offline PNG QR code data URL with zero external web requests."""
    try:
        import qrcode
        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=8,
            border=2,
        )
        qr.add_data(text)
        qr.make(fit=True)
        img = qr.make_image(fill_color="#111111", back_color="#ffffff").convert("RGB")
        img = img.resize((220, 220))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/png;base64,{b64}"
    except Exception as e:
        print(f"[QR WARN] {e}")
        return ""


def _eval_js_safe(code: str):
    if not MAIN_WINDOW:
        return

    def _worker():
        try:
            MAIN_WINDOW.evaluate_js(code)
        except Exception:
            pass

    threading.Thread(target=_worker, daemon=True).start()


def _ui_set_speaking(active: bool):
    lvl = 0.65 if active else 0.0
    _eval_js_safe(f"if(window.diabloUI && window.diabloUI.setSpeaking) window.diabloUI.setSpeaking({'true' if active else 'false'}, {lvl});")


def _ui_set_subtitle(msg: str):
    global LAST_HUD_STATUS
    LAST_HUD_STATUS = str(msg)
    safe_msg = json.dumps(LAST_HUD_STATUS)
    _eval_js_safe(f"if(window.diabloUI && window.diabloUI.setSubtitle) window.diabloUI.setSubtitle({safe_msg});")


TASK_LOCK = threading.Lock()
TASK_SEQ = 0
CURRENT_CANCEL_EVENT = threading.Event()
STOP_ONLY_WORDS = {
    "stop", "wait", "cancel", "ruko", "band karo", "bas", "chup",
    "stop it", "stop working", "chup raho", "ruk jao", "abort",
}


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
        _ui_set_subtitle(reason)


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
    if norm in STOP_ONLY_WORDS:
        hin = any(w in norm for w in ("ruko", "band", "bas", "chup", "ruk"))
        ack = "Ruk gaya." if hin else "Stopped."
        _ui_set_subtitle(f"DIABLO: {ack}")
        sp.speak(ack)
        return ack

    _ui_set_subtitle(f"YOU: {clean_text}  •  Thinking...")
    try:
        def _step_cb(msg: str):
            if not cancel_event.is_set() and seq == TASK_SEQ:
                _ui_set_subtitle(msg)

        reply = ag.run(clean_text, status_callback=_step_cb, cancel_event=cancel_event)
        if cancel_event.is_set() or seq != TASK_SEQ or reply == "Interrupted.":
            return "Interrupted."

        _ui_set_subtitle(f"DIABLO: {reply}")

        silent_triggers = (
            "scroll", "page down", "page up", "niche", "upar",
            "move cursor", "wait", "hold", "click", "dabao", "close tab",
            "mute", "unmute", "volume up", "volume down"
        )
        low_cmd = clean_text.lower().strip()
        low_rep = reply.lower().strip()
        is_silent = any(t in low_cmd for t in silent_triggers) or (
            low_rep in {"scrolled.", "scrolled", "scrolled down.", "scrolled up.", "done.", "ho gaya.", "clicked.", "waited.", "muted."}
        )
        if not is_silent:
            sp.speak(reply)
        return reply
    except Exception as e:
        if cancel_event.is_set() or seq != TASK_SEQ:
            return "Interrupted."
        err = f"AI Error: {e}"
        print(f"[AGENT ERROR] {e}")
        _ui_set_subtitle(err)
        sp.speak("I encountered an issue processing that command.")
        return err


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
            "has_keys": has_gemini and has_deepseek,
            "autostart": is_autostart_enabled(),
        }

    def save_user_config(self, username: str, gemini_key: str, deepseek_key: str, groq_key: str = "") -> dict:
        username = username.strip()
        gemini_key = gemini_key.strip()
        deepseek_key = deepseek_key.strip()
        groq_key = (groq_key or "").strip()

        if not username:
            return {"ok": False, "error": "Operator name is required."}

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

        valid_g, msg_g = verify_api_key("gemini", gemini_key)
        if not valid_g:
            return {"ok": False, "error": f"Gemini Error: {msg_g}"}

        valid_d, msg_d = verify_api_key("deepseek", deepseek_key)
        if not valid_d:
            return {"ok": False, "error": f"DeepSeek Error: {msg_d}"}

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

        get_agent().memory.set_user_name(username)
        return {"ok": True, "message": "All engines verified and unlocked."}

    def toggle_autostart(self, enable: bool) -> dict:
        if enable:
            enable_autostart()
        else:
            disable_autostart()
        return {"active": is_autostart_enabled()}

    def greet_user(self, username: str):
        name = (username or "Boss").strip()
        get_agent().memory.set_user_name(name)
        msg = f"Welcome back, {name}. Diablo is online and ready."
        _ui_set_subtitle(msg)
        get_speaker().speak(msg)

    def toggle_mic_voice(self, enable: bool) -> dict:
        try:
            lst = get_listener()
            if enable:
                lst.start()
                return {"active": True, "error": ""}
            lst.stop()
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

    def get_remote_info(self) -> dict:
        ip = get_local_ip()
        url = f"http://{ip}:{REMOTE_PORT}/remote"
        return {
            "ip": ip,
            "port": REMOTE_PORT,
            "url": url,
            "qr_data_url": generate_qr_data_url(url),
        }

    def handle_command(self, text: str) -> str:
        print(f"[COMMAND] {text}")
        _dispatch_command(text)
        return "Thinking..."

    def open_external_url(self, url: str) -> dict:
        clean = (url or "").strip()
        if not clean.startswith(("http://", "https://")):
            return {"ok": False, "error": "Invalid URL."}
        try:
            webbrowser.open(clean)
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def open_api_guide(self, external: bool = False) -> dict:
        pdf_path = _get_guide_pdf_path()
        if not pdf_path:
            return {"ok": False, "error": "Guide PDF not found."}
        if external:
            try:
                tmp_dst = os.path.join(tempfile.gettempdir(), "Diablo_AI_API_Key_Guide.pdf")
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
        dst = os.path.join(dl_dir, "Diablo_AI_API_Key_Guide.pdf")
        try:
            shutil.copyfile(pdf_path, dst)
            return {"ok": True, "path": dst}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def terminate_app(self):
        print("[SYSTEM] Terminating Diablo AI...")
        interrupt_current_work()
        if LISTENER is not None:
            LISTENER.stop()
        if CURSOR_CTRL is not None:
            CURSOR_CTRL.stop()
        os._exit(0)


def _get_guide_pdf_path() -> str:
    for root in (get_app_dir(), get_bundle_dir()):
        cand = os.path.join(root, "ui", "assets", "Diablo_AI_API_Key_Guide.pdf")
        if os.path.exists(cand):
            return cand
    return ""


api_instance = DiabloAPI()


class RemoteHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send_cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _send_json(self, payload: dict, status: int = 200):
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self._send_cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self):
        self.send_response(204)
        self._send_cors()
        self.end_headers()

    def do_GET(self):
        try:
            self._handle_get()
        except Exception as e:
            print(f"[REMOTE GET ERR] {e}")
            try:
                self._send_json({"error": str(e)}, status=500)
            except Exception:
                pass

    def _handle_get(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/remote"):
            remote_path = os.path.join(get_app_dir(), "ui", "remote.html")
            if not os.path.exists(remote_path):
                remote_path = os.path.join(get_bundle_dir(), "ui", "remote.html")

            if os.path.exists(remote_path):
                with open(remote_path, "rb") as f:
                    body = f.read()
                self.send_response(200)
                self._send_cors()
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()
        elif path == "/api/remote_info":
            self._send_json(api_instance.get_remote_info())
        elif path == "/api/hands":
            cur = get_cursor()
            self._send_json(cur.latest_hands_state)
        elif path == "/api/status":
            self._send_json({"status": LAST_HUD_STATUS})
        elif path == "/api/guide.pdf":
            pdf_path = _get_guide_pdf_path()
            if pdf_path and os.path.exists(pdf_path):
                with open(pdf_path, "rb") as f:
                    body = f.read()
                self.send_response(200)
                self._send_cors()
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Disposition", 'inline; filename="Diablo_AI_API_Key_Guide.pdf"')
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()
        elif path == "/cursor_feed":
            cur = get_cursor()
            self.send_response(200)
            self._send_cors()
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.send_header("Expires", "0")
            self.end_headers()
            try:
                wait_start = time.time()
                while cur.running or (time.time() - wait_start < 1.5 and cur.latest_jpeg is None):
                    jpeg = cur.latest_jpeg
                    if jpeg:
                        header = (
                            b"--frame\r\n"
                            b"Content-Type: image/jpeg\r\n"
                            b"Content-Length: " + str(len(jpeg)).encode("ascii") + b"\r\n\r\n"
                        )
                        self.wfile.write(header + jpeg + b"\r\n")
                        self.wfile.flush()
                    time.sleep(0.032)
            except Exception:
                pass
            return
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        try:
            self._handle_post()
        except Exception as e:
            print(f"[REMOTE POST ERR] {e}")
            try:
                self._send_json({"error": str(e)}, status=500)
            except Exception:
                pass

    def _handle_post(self):
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        try:
            data = json.loads(raw)
        except Exception:
            data = {}

        if path == "/api/command":
            cmd = data.get("command", "")
            reply = _run_agent_task(cmd)
            self._send_json({"reply": reply})
        elif path == "/api/command_async":
            cmd = data.get("command", "")
            api_instance.handle_command(cmd)
            self._send_json({"queued": True})
        elif path == "/api/toggle_hand_cam":
            res = api_instance.toggle_hand_cam(bool(data.get("enable", False)))
            self._send_json(res)
        elif path == "/api/toggle_cursor":
            res = api_instance.toggle_cursor(bool(data.get("enable", False)))
            self._send_json(res)
        elif path == "/api/toggle_mic":
            res = api_instance.toggle_mic_voice(bool(data.get("enable", False)))
            self._send_json(res)
        elif path == "/api/action":
            act = str(data.get("action", "")).lower().strip()
            if act == "click":
                user32.mouse_event(0x0002, 0, 0, 0, 0)
                user32.mouse_event(0x0004, 0, 0, 0, 0)
                result = "Left click."
            elif act == "right_click":
                user32.mouse_event(0x0008, 0, 0, 0, 0)
                user32.mouse_event(0x0010, 0, 0, 0, 0)
                result = "Right click."
            elif act == "scroll":
                amt = int(data.get("amount", -450))
                user32.mouse_event(0x0800, 0, 0, amt, 0)
                result = f"Scrolled {amt}."
            else:
                from control.os_actions import execute_action
                sw = user32.GetSystemMetrics(0)
                sh = user32.GetSystemMetrics(1)
                result = execute_action(data, sw, sh)
            _ui_set_subtitle(f"REMOTE: {result}")
            self._send_json({"result": result})
        elif path == "/api/mouse_move":
            dx = int(data.get("dx", 0))
            dy = int(data.get("dy", 0))
            if dx != 0 or dy != 0:
                user32.mouse_event(0x0001, dx, dy, 0, 0)
            self._send_json({"ok": True})
        elif path == "/api/terminate":
            self._send_json({"terminating": True})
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

    # Prevent clicking external API/PDF links from ever trapping the main Diablo WebView window
    def _guard_external_navigation():
        try:
            cur_url = str(MAIN_WINDOW.get_current_url() or "")
        except Exception:
            return
        if cur_url.startswith(("http://", "https://")) and not cur_url.startswith(("http://127.0.0.1", "http://localhost")):
            try:
                webbrowser.open(cur_url)
            except Exception:
                pass
            try:
                MAIN_WINDOW.load_url(ui_path)
            except Exception:
                pass

    try:
        MAIN_WINDOW.events.loaded += _guard_external_navigation
    except Exception:
        pass

    webview.start(func=_warm_subsystems, http_server=True)


if __name__ == "__main__":
    main()
