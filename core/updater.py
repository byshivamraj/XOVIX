import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from core.paths import get_app_dir, get_bundle_dir

DEFAULT_REPO = "byshivamraj/xovix"
DEFAULT_VERSION = "1.0.0"
_ALLOWED_HOSTS = {
    "github.com",
    "raw.githubusercontent.com",
    "api.github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "codeload.github.com",
}
_PROTECTED_PREFIXES = (
    ".env",
    "user_config.json",
    "memory/data/",
    "venv/",
    "env/",
    ".venv/",
    "tools/",
    ".git/",
    "build/",
    "dist/",
    "logs/",
)
_PROTECTED_EXTS = (".exe", ".spec", ".bak", ".tmp", ".log")


def _is_allowed_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse((url or "").strip())
        return parsed.scheme.lower() == "https" and (parsed.hostname or "").lower() in _ALLOWED_HOSTS
    except Exception:
        return False


def get_local_version_info() -> dict:
    """Reads version.json from the EXE bundle dir (frozen) or app root dir (source)."""
    for base in (get_app_dir(), get_bundle_dir()):
        p = os.path.join(base, "version.json")
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict) and data.get("version"):
                    return {
                        "version": str(data.get("version", DEFAULT_VERSION)).strip().lstrip("vV"),
                        "channel": str(data.get("channel", "stable")).strip(),
                        "repo": str(data.get("repo", DEFAULT_REPO)).strip(),
                        "notes": str(data.get("notes", "")).strip(),
                    }
            except Exception:
                pass
    return {"version": DEFAULT_VERSION, "channel": "stable", "repo": DEFAULT_REPO, "notes": ""}


def parse_semver(version_str: str) -> tuple[int, int, int]:
    """Parses 'v1.2.3' / '1.2' into a comparable (major, minor, patch) tuple."""
    nums = [int(n) for n in re.findall(r"\d+", str(version_str or ""))[:3]]
    while len(nums) < 3:
        nums.append(0)
    return (nums[0], nums[1], nums[2])


def is_newer_version(remote_v: str, local_v: str) -> bool:
    return parse_semver(remote_v) > parse_semver(local_v)


def detect_install_mode() -> str:
    if getattr(sys, "frozen", False):
        return "exe"
    app_dir = get_app_dir()
    if os.path.isdir(os.path.join(app_dir, ".git")) and shutil.which("git"):
        return "git"
    return "zip"


def _http_get_json(url: str, timeout: float = 6.0) -> dict | None:
    if not _is_allowed_url(url):
        return None
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Xovix-Updater/1.0",
            "Accept": "application/vnd.github+json, application/json",
            "Cache-Control": "no-cache",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="ignore")
    obj = json.loads(raw)
    return obj if isinstance(obj, dict) else None


def _extract_sha256(asset: dict, body: str) -> str:
    digest = str(asset.get("digest") or "").strip().lower()
    if digest.startswith("sha256:") and len(digest) == 71:
        return digest.split(":", 1)[1]
    m = re.search(r"sha256\s*[:=]\s*([0-9a-f]{64})", (body or "").lower())
    return m.group(1) if m else ""


def check_for_updates(timeout: float = 6.5) -> dict:
    """Checks GitHub raw version.json + latest GitHub Release without any extra server or rate-limit issues."""
    local = get_local_version_info()
    cur_v = local["version"]
    repo = local["repo"] or DEFAULT_REPO
    mode = detect_install_mode()
    result = {
        "ok": False,
        "current_version": cur_v,
        "latest_version": cur_v,
        "update_available": False,
        "mode": mode,
        "notes": "",
        "release_url": f"https://github.com/{repo}/releases",
        "exe_download_url": "",
        "exe_size": 0,
        "exe_sha256": "",
        "repo": repo,
        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "error": "",
    }

    # 1) Fast rate-limit-free check against raw version.json on main
    raw_url = f"https://raw.githubusercontent.com/{repo}/main/version.json?t={int(time.time())}"
    try:
        rj = _http_get_json(raw_url, timeout=timeout)
        if rj and rj.get("version"):
            result["ok"] = True
            result["latest_version"] = str(rj["version"]).strip().lstrip("vV")
            result["notes"] = str(rj.get("notes") or "")[:400]
    except urllib.error.HTTPError as he:
        if he.code == 404:
            result["error"] = "No version.json published on GitHub yet (push this update first)."
        else:
            result["error"] = f"GitHub HTTP {he.code}"
    except Exception as e:
        result["error"] = str(e)[:120]

    # 2) Also check GitHub Releases for a downloadable standalone Xovix.exe asset
    rel_url = f"https://api.github.com/repos/{repo}/releases/latest"
    try:
        rel = _http_get_json(rel_url, timeout=timeout)
        if rel:
            tag = str(rel.get("tag_name") or "").strip().lstrip("vV")
            if tag and (not result["ok"] or parse_semver(tag) >= parse_semver(result["latest_version"])):
                result["ok"] = True
                result["latest_version"] = tag
                if rel.get("body"):
                    result["notes"] = str(rel.get("body") or "")[:400]
                result["error"] = ""
            if rel.get("html_url") and _is_allowed_url(str(rel["html_url"])):
                result["release_url"] = str(rel["html_url"])
            body_txt = str(rel.get("body") or "")
            for asset in rel.get("assets") or []:
                aname = str(asset.get("name") or "").lower()
                dl = str(asset.get("browser_download_url") or "")
                if aname == "xovix.exe" and _is_allowed_url(dl):
                    result["exe_download_url"] = dl
                    result["exe_size"] = int(asset.get("size") or 0)
                    result["exe_sha256"] = _extract_sha256(asset, body_txt)
                    break
    except Exception:
        # Release endpoint is optional (404 simply means no Release published yet)
        pass

    result["update_available"] = bool(result["ok"] and is_newer_version(result["latest_version"], cur_v))
    return result


def _is_safe_zip_member(member_name: str) -> tuple[bool, str]:
    """Strips repo top folder (e.g. 'xovix-main/') and strictly blocks path traversal or private user data!"""
    norm = member_name.replace("\\", "/").lstrip("/")
    if not norm or norm.endswith("/"):
        return False, ""
    parts = norm.split("/")
    if len(parts) < 2 or ".." in parts:
        return False, ""
    rel = "/".join(parts[1:])
    rel_low = rel.lower()
    if any(rel_low == p.rstrip("/") or rel_low.startswith(p) for p in _PROTECTED_PREFIXES):
        return False, ""
    if rel_low.endswith(_PROTECTED_EXTS):
        return False, ""
    return True, rel


def _apply_git_update(app_dir: str, latest_v: str) -> dict:
    no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    st = subprocess.run(
        ["git", "-C", app_dir, "status", "--porcelain"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, creationflags=no_win,
    )
    if st.returncode == 0 and st.stdout.strip():
        return {
            "ok": False,
            "mode": "git",
            "error": "Local code edits detected — commit or stash them first so the update doesn't overwrite your changes.",
        }
    old_head = subprocess.run(
        ["git", "-C", app_dir, "rev-parse", "HEAD"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=8, creationflags=no_win,
    ).stdout.strip()
    fetch = subprocess.run(
        ["git", "-C", app_dir, "fetch", "origin", "main"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=35, creationflags=no_win,
    )
    if fetch.returncode != 0:
        return {"ok": False, "mode": "git", "error": f"git fetch failed: {(fetch.stderr or fetch.stdout)[:160]}"}
    pull = subprocess.run(
        ["git", "-C", app_dir, "pull", "--ff-only", "origin", "main"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=35, creationflags=no_win,
    )
    if pull.returncode != 0:
        return {"ok": False, "mode": "git", "error": f"git pull failed: {(pull.stderr or pull.stdout)[:160]}"}

    new_head = subprocess.run(
        ["git", "-C", app_dir, "rev-parse", "HEAD"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=8, creationflags=no_win,
    ).stdout.strip()
    deps_updated = False
    if old_head and new_head and old_head != new_head:
        diff_res = subprocess.run(
            ["git", "-C", app_dir, "diff", "--name-only", old_head, new_head],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, creationflags=no_win,
        )
        if "requirements.txt" in (diff_res.stdout or "").lower():
            pip_res = subprocess.run(
                [sys.executable, "-m", "pip", "install", "-r", os.path.join(app_dir, "requirements.txt")],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180, creationflags=no_win,
            )
            deps_updated = pip_res.returncode == 0

    return {
        "ok": True,
        "mode": "git",
        "updated_to": latest_v,
        "deps_updated": deps_updated,
        "restart_required": True,
        "message": f"Updated to XOVIX v{latest_v}! Restarting to apply new features...",
    }


def _apply_zip_update(app_dir: str, repo: str, latest_v: str) -> dict:
    zip_url = f"https://github.com/{repo}/archive/refs/heads/main.zip"
    if not _is_allowed_url(zip_url):
        return {"ok": False, "mode": "zip", "error": "Blocked non-GitHub update URL."}
    tmp_zip = os.path.join(tempfile.gettempdir(), f"xovix_upd_{int(time.time())}.zip")
    try:
        req = urllib.request.Request(zip_url, headers={"User-Agent": "Xovix-Updater/1.0"})
        with urllib.request.urlopen(req, timeout=45) as resp, open(tmp_zip, "wb") as out:
            shutil.copyfileobj(resp, out)
        updated_files = 0
        with zipfile.ZipFile(tmp_zip, "r") as zf:
            for member in zf.namelist():
                safe, rel = _is_safe_zip_member(member)
                if not safe:
                    continue
                dest = os.path.abspath(os.path.join(app_dir, rel))
                if not dest.startswith(os.path.abspath(app_dir) + os.sep):
                    continue
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with zf.open(member) as src, open(dest, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                updated_files += 1
        return {
            "ok": True,
            "mode": "zip",
            "updated_to": latest_v,
            "files_updated": updated_files,
            "restart_required": True,
            "message": f"Updated {updated_files} files to XOVIX v{latest_v}! Restarting...",
        }
    except Exception as e:
        return {"ok": False, "mode": "zip", "error": f"ZIP update failed: {str(e)[:140]}"}
    finally:
        if os.path.exists(tmp_zip):
            try:
                os.remove(tmp_zip)
            except Exception:
                pass


def _apply_exe_update(info: dict) -> dict:
    dl_url = str(info.get("exe_download_url") or "").strip()
    latest_v = str(info.get("latest_version") or "").strip()
    expected_sha = str(info.get("exe_sha256") or "").strip().lower()
    if not dl_url or not _is_allowed_url(dl_url):
        return {
            "ok": False,
            "mode": "exe",
            "needs_release": True,
            "release_url": info.get("release_url") or f"https://github.com/{DEFAULT_REPO}/releases",
            "error": f"XOVIX v{latest_v} is available on GitHub, but no Xovix.exe Release asset is uploaded yet.",
        }

    exe_path = os.path.abspath(sys.executable)
    new_path = exe_path + ".new"
    bak_path = exe_path + ".bak"
    h = hashlib.sha256()
    try:
        req = urllib.request.Request(dl_url, headers={"User-Agent": "Xovix-Updater/1.0"})
        with urllib.request.urlopen(req, timeout=180) as resp, open(new_path, "wb") as out:
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                h.update(chunk)
        sz = os.path.getsize(new_path)
        if sz < 5 * 1024 * 1024:
            os.remove(new_path)
            return {"ok": False, "mode": "exe", "error": "Downloaded file was unexpectedly small — aborted safely."}
        if expected_sha and h.hexdigest().lower() != expected_sha:
            os.remove(new_path)
            return {"ok": False, "mode": "exe", "error": "SHA-256 checksum mismatch — aborted safely!"}
    except Exception as e:
        if os.path.exists(new_path):
            try:
                os.remove(new_path)
            except Exception:
                pass
        return {"ok": False, "mode": "exe", "error": f"Download failed: {str(e)[:140]}"}

    pid = os.getpid()
    bat_path = os.path.join(tempfile.gettempdir(), f"xovix_apply_update_{pid}.bat")
    bat_code = (
        "@echo off\r\n"
        f":wait\r\n"
        f'tasklist /FI "PID eq {pid}" 2>NUL | find "{pid}" >NUL\r\n'
        "if not errorlevel 1 (\r\n"
        "  timeout /t 1 /nobreak >NUL\r\n"
        "  goto wait\r\n"
        ")\r\n"
        f'if exist "{bak_path}" del /f /q "{bak_path}"\r\n'
        f'if exist "{exe_path}" move /y "{exe_path}" "{bak_path}" >NUL\r\n'
        f'move /y "{new_path}" "{exe_path}" >NUL\r\n'
        f'start "" "{exe_path}"\r\n'
        'del /f /q "%~f0"\r\n'
    )
    with open(bat_path, "w", encoding="utf-8") as bf:
        bf.write(bat_code)
    subprocess.Popen(
        ["cmd.exe", "/c", bat_path],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0),
        close_fds=True,
    )
    return {
        "ok": True,
        "mode": "exe",
        "updated_to": latest_v,
        "restart_required": True,
        "self_relaunch_started": True,
        "message": f"XOVIX v{latest_v} downloaded & verified! Restarting to finish installation...",
    }


def apply_update(info: dict | None = None) -> dict:
    chk = info if isinstance(info, dict) else check_for_updates()
    if not chk.get("ok"):
        return {"ok": False, "error": chk.get("error") or "Could not reach GitHub update server."}
    if not chk.get("update_available"):
        return {"ok": True, "already_latest": True, "message": f"Already on the latest version (v{chk.get('current_version')})."}
    mode = chk.get("mode") or detect_install_mode()
    if mode == "exe":
        return _apply_exe_update(chk)
    app_dir = get_app_dir()
    if mode == "git":
        return _apply_git_update(app_dir, chk["latest_version"])
    return _apply_zip_update(app_dir, chk.get("repo") or DEFAULT_REPO, chk["latest_version"])


def schedule_source_relaunch(delay_sec: float = 0.8):
    """Relaunches XOVIX cleanly when updated in git/zip mode."""
    def _go():
        time.sleep(max(0.2, delay_sec))
        app_dir = get_app_dir()
        exe = sys.executable
        if exe.lower().endswith("python.exe"):
            pw = os.path.join(os.path.dirname(exe), "pythonw.exe")
            if os.path.exists(pw):
                exe = pw
        subprocess.Popen(
            [exe, os.path.join(app_dir, "main.py")],
            cwd=app_dir,
            creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
            close_fds=True,
        )
    threading.Thread(target=_go, daemon=True).start()
