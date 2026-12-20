import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import requests
from core.paths import get_config_path, get_tools_dir

CLOUDFLARED_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
_URL_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")


class RemoteAccessManager:
    """Manages pairing PIN/token authentication + worldwide HTTPS remote tunnels:
    - Cloudflare Quick Tunnel (free, zero account, HTTPS anywhere on Earth via 4G/5G!)
    - Tailscale auto-detection (mesh VPN IP)
    - ngrok auto-detection
    """

    def __init__(self, port: int = 8765):
        self.port = port
        self._lock = threading.RLock()
        self.token = self._load_or_create_token()
        self._cf_proc = None
        self._cf_url = ""
        self._cf_status = "OFF"
        self._cf_error = ""
        self._downloading = False

    def _load_or_create_token(self) -> str:
        cfg_path = get_config_path()
        data = {}
        if os.path.exists(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                data = {}
        tok = str(data.get("remote_token") or "").strip()
        if len(tok) >= 6:
            return tok
        tok = f"{secrets.randbelow(900000) + 100000}"  # Crisp 6-digit numeric PIN easy to type on phone
        data["remote_token"] = tok
        try:
            os.makedirs(os.path.dirname(cfg_path), exist_ok=True)
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass
        return tok

    def rotate_token(self) -> str:
        with self._lock:
            tok = f"{secrets.randbelow(900000) + 100000}"
            self.token = tok
            cfg_path = get_config_path()
            data = {}
            if os.path.exists(cfg_path):
                try:
                    with open(cfg_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                except Exception:
                    data = {}
            data["remote_token"] = tok
            try:
                os.makedirs(os.path.dirname(cfg_path), exist_ok=True)
                with open(cfg_path, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=2)
            except Exception:
                pass
            return tok

    def verify_token(self, candidate: str) -> bool:
        c = (candidate or "").strip()
        if not c:
            return False
        return hmac.compare_digest(c, self.token)

    @staticmethod
    def find_cloudflared() -> str:
        in_path = shutil.which("cloudflared")
        if in_path:
            return in_path
        local = os.path.join(get_tools_dir(), "cloudflared.exe")
        if os.path.exists(local) and os.path.getsize(local) > 1_000_000:
            return local
        return ""

    @staticmethod
    def get_tailscale_ip() -> str:
        ts = shutil.which("tailscale")
        if not ts:
            return ""
        try:
            res = subprocess.run(
                [ts, "ip", "-4"],
                capture_output=True, text=True, timeout=3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if res.returncode == 0 and res.stdout.strip():
                ip = res.stdout.strip().splitlines()[0].strip()
                if ip.startswith("100."):
                    return ip
        except Exception:
            pass
        return ""

    def download_cloudflared(self) -> tuple[bool, str]:
        with self._lock:
            if self._downloading:
                return False, "Download already in progress..."
            self._downloading = True
            self._cf_status = "DOWNLOADING"
            self._cf_error = ""
        dst = os.path.join(get_tools_dir(), "cloudflared.exe")
        tmp = dst + ".part"
        try:
            with requests.get(CLOUDFLARED_URL, stream=True, timeout=60) as r:
                r.raise_for_status()
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(chunk_size=131072):
                        if chunk:
                            f.write(chunk)
            os.replace(tmp, dst)
            with self._lock:
                self._downloading = False
                self._cf_status = "READY"
            return True, dst
        except Exception as e:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except Exception:
                    pass
            with self._lock:
                self._downloading = False
                self._cf_status = "ERROR"
                self._cf_error = f"Download failed: {e}"
            return False, str(e)

    def start_worldwide_tunnel(self, auto_download: bool = True) -> dict:
        with self._lock:
            if self._cf_proc is not None and self._cf_proc.poll() is None and self._cf_url:
                return self.get_status()

        exe = self.find_cloudflared()
        if not exe and auto_download:
            ok, msg = self.download_cloudflared()
            if not ok:
                return {"ok": False, "error": f"Could not download cloudflared: {msg}", **self.get_status()}
            exe = msg
        elif not exe:
            return {"ok": False, "error": "cloudflared not installed.", **self.get_status()}

        self.stop_worldwide_tunnel()
        with self._lock:
            self._cf_status = "CONNECTING"
            self._cf_url = ""
            self._cf_error = ""
            try:
                self._cf_proc = subprocess.Popen(
                    [exe, "tunnel", "--url", f"http://127.0.0.1:{self.port}", "--no-autoupdate"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except Exception as e:
                self._cf_status = "ERROR"
                self._cf_error = str(e)
                return {"ok": False, "error": str(e), **self.get_status()}

            proc = self._cf_proc

        def _watch():
            try:
                for line in proc.stdout:
                    m = _URL_RE.search(line)
                    if m:
                        with self._lock:
                            self._cf_url = m.group(0)
                            self._cf_status = "ONLINE"
                        print(f"[TUNNEL] Worldwide HTTPS ready: {self._cf_url}")
            except Exception:
                pass
            finally:
                with self._lock:
                    if self._cf_proc is proc:
                        if self._cf_status != "OFF":
                            self._cf_status = "OFF"
                        self._cf_url = ""

        threading.Thread(target=_watch, daemon=True).start()

        deadline = time.time() + 18.0
        while time.time() < deadline:
            with self._lock:
                if self._cf_url:
                    return {"ok": True, **self.get_status()}
                if proc.poll() is not None:
                    self._cf_status = "ERROR"
                    self._cf_error = "Tunnel exited before getting URL."
                    return {"ok": False, "error": self._cf_error, **self.get_status()}
            time.sleep(0.35)
        return {"ok": False, "error": "Tunnel still connecting — check again in a few seconds.", **self.get_status()}

    def stop_worldwide_tunnel(self):
        with self._lock:
            self._cf_status = "OFF"
            self._cf_url = ""
            proc = self._cf_proc
            self._cf_proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def get_status(self) -> dict:
        ts_ip = self.get_tailscale_ip()
        with self._lock:
            alive = self._cf_proc is not None and self._cf_proc.poll() is None
            if not alive and self._cf_status == "ONLINE":
                self._cf_status = "OFF"
                self._cf_url = ""
            cf_url = self._cf_url if alive else ""
            return {
                "token": self.token,
                "tunnel_status": self._cf_status,
                "tunnel_url": cf_url,
                "tunnel_remote_url": f"{cf_url}/remote?token={self.token}" if cf_url else "",
                "tunnel_error": self._cf_error,
                "cloudflared_installed": bool(self.find_cloudflared()),
                "tailscale_ip": ts_ip,
                "tailscale_url": f"http://{ts_ip}:{self.port}/remote?token={self.token}" if ts_ip else "",
            }
