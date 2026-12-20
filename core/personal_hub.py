import json
import os
import re
import threading
import time
import uuid
from datetime import datetime, timedelta

from control.os_actions import get_all_software_apps, open_official_app
from core.app_permissions import APP_PERMS
from core.paths import get_data_dir

HUB_FILE = os.path.join(get_data_dir(), "hub_data.json")


def _normalize_spoken_time(when_str: str) -> str:
    """Fixes common Whisper Indian-accent errors: '8 to 25' -> 'at 2:25', '8.2.25' -> 'at 2:25', '8-11-55' -> 'at 11:55'."""
    s = (when_str or "").strip().lower()
    # Whisper frequently hears "at" as "8" or "8." before a time!
    s = re.sub(r"\b8[\s.\-]+(\d{1,2})[\s.\-]+(\d{2})\b", r"at \1:\2", s)
    s = re.sub(r"\b8\s+to\s+(\d{1,2})\b", r"at 2:\1", s)
    s = re.sub(r"\b(\d{1,2})\s+to\s+(\d{2})\b", r"\1:\2", s)
    return s


def has_explicit_time(when_str: str) -> bool:
    raw = _normalize_spoken_time(when_str)
    if not raw:
        return False
    return bool(
        re.search(r"(\d+\s*(?:s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours|d|day|days)\b|\d{1,2}(?:[:.\-]\d{2})(?:[:.\-]\d{2})?|\d{1,2}\s*(?:am|pm)\b|\d{1,2}\s*baje\b|\btomorrow\b|\bkal\b|\bparso\b|\btonight\b|\baaj raat\b)", raw)
    )


def _parse_when_timestamp(when_str: str) -> float:
    raw = _normalize_spoken_time(when_str)
    now = datetime.now()
    if not raw:
        return (now + timedelta(minutes=10)).timestamp()

    m = re.search(r"(\d+)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours|d|day|days)\b", raw)
    if m and ("in " in raw or re.match(r"^\d+\s*[smhd]", raw)):
        val = int(m.group(1))
        unit = m.group(2)[0]
        delta = (
            timedelta(seconds=val) if unit == "s"
            else timedelta(minutes=val) if unit == "m"
            else timedelta(hours=val) if unit == "h"
            else timedelta(days=val)
        )
        return (now + delta).timestamp()

    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%d-%m-%Y %H:%M", "%d/%m/%Y %H:%M"):
        try:
            return datetime.strptime(raw, fmt).timestamp()
        except ValueError:
            pass

    parso = "day after tomorrow" in raw or "parso" in raw
    tomorrow = (not parso) and ("tomorrow" in raw or "kal" in raw)
    tonight = "tonight" in raw or "aaj raat" in raw

    hh, mm, ss = None, 0, 0
    # 1) Prefer explicit am/pm times FIRST (handles "8-6pm tomorrow" -> 6pm, NOT 8am!)
    ampm_matches = list(re.finditer(r"(\d{1,2})(?:[:.\-](\d{2}))?\s*(am|pm)\b", raw))
    if ampm_matches:
        pick = ampm_matches[-1]
        hh = int(pick.group(1))
        mm = int(pick.group(2) or 0)
        ampm = pick.group(3)
        if ampm == "pm" and hh < 12:
            hh += 12
        elif ampm == "am" and hh == 12:
            hh = 0
    else:
        # 2) Next prefer explicit HH:MM / HH:MM:SS / HH.MM / HH-MM (use LAST valid time pair so "8-11-55" -> 23:55 or 11:55!)
        hms = re.search(r"\b(\d{1,2})[:.\-](\d{2})[:.\-](\d{2})\b", raw)
        if hms:
            a, b, c = int(hms.group(1)), int(hms.group(2)), int(hms.group(3))
            if 0 <= a <= 23 and 0 <= b <= 59 and 0 <= c <= 59:
                hh, mm, ss = a, b, c
            elif 0 <= b <= 23 and 0 <= c <= 59:
                hh, mm, ss = b, c, 0
        if hh is None:
            colon_m = re.search(r"\b(\d{1,2})[:.](\d{2})\b", raw)
            if colon_m:
                hh = int(colon_m.group(1))
                mm = int(colon_m.group(2))
        if hh is None:
            # 3) Next prefer "at HH" / "HH baje"
            cue_m = re.search(r"(?:\bat\s+(\d{1,2})\b|\b(\d{1,2})\s*baje\b)", raw)
            if cue_m:
                hh = int(cue_m.group(1) or cue_m.group(2))
            else:
                # 4) Last resort: standalone hour number
                bare = re.search(r"\b(\d{1,2})\b", raw)
                if bare:
                    hh = int(bare.group(1))
        if hh is not None and tonight and hh < 12:
            hh += 12

    if hh is not None and 0 <= hh <= 23 and 0 <= mm <= 59:
        # Smart PM rollover for bare 12h clock times (e.g. "11:55" at 23:52 -> 23:55, not 11:55 AM tomorrow!)
        target = now.replace(hour=hh, minute=mm, second=ss, microsecond=0)
        if not ampm_matches and hh < 12 and target <= now and now.hour >= 12:
            alt = now.replace(hour=hh + 12, minute=mm, second=ss, microsecond=0)
            if alt > now:
                target = alt
        if parso:
            target += timedelta(days=2)
        elif tomorrow or target <= now:
            target += timedelta(days=1)
        return target.timestamp()

    if parso:
        return (now + timedelta(days=2)).replace(hour=9, minute=0, second=0, microsecond=0).timestamp()
    if tomorrow:
        return (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0).timestamp()

    return (now + timedelta(minutes=15)).timestamp()


def _next_repeat_ts(ts: float, repeat: str) -> float | None:
    rep = (repeat or "none").lower().strip()
    if rep == "none" or not rep:
        return None
    dt = datetime.fromtimestamp(ts)
    now = datetime.now()
    if rep == "daily":
        while dt <= now:
            dt += timedelta(days=1)
        return dt.timestamp()
    if rep == "weekdays":
        dt += timedelta(days=1)
        while dt.weekday() >= 5 or dt <= now:
            dt += timedelta(days=1)
        return dt.timestamp()
    if rep == "weekly":
        while dt <= now:
            dt += timedelta(weeks=1)
        return dt.timestamp()
    return None


class PersonalHub:
    """Clean, zero-form Hub:
    - Scheduled Memory Tasks & Reminders (say it once; XOVIX remembers & does it on time!)
    - ALL installed PC Software & Official Apps with per-app ON/OFF AI access toggles
    - Alerts log
    """

    def __init__(self, on_alert=None, on_run_command=None, memory=None):
        self._lock = threading.RLock()
        self.on_alert = on_alert
        self.on_run_command = on_run_command
        self.memory = memory
        self._running = True
        self.data = self._load()
        self._thread = threading.Thread(target=self._scheduler_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False

    def _load(self) -> dict:
        default = {"reminders": [], "alerts_log": []}
        if os.path.exists(HUB_FILE):
            try:
                with open(HUB_FILE, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    return {
                        "reminders": list(loaded.get("reminders", [])),
                        "alerts_log": list(loaded.get("alerts_log", [])),
                    }
            except Exception:
                pass
        return default

    def _save(self):
        try:
            os.makedirs(os.path.dirname(HUB_FILE), exist_ok=True)
            tmp = HUB_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2, ensure_ascii=False)
            os.replace(tmp, HUB_FILE)
        except Exception as e:
            print(f"[HUB SAVE WARN] {e}")

    def _push_alert(self, title: str, message: str):
        item = {
            "id": uuid.uuid4().hex[:8],
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "kind": "reminder",
            "title": title,
            "message": message,
        }
        with self._lock:
            self.data.setdefault("alerts_log", []).append(item)
            self.data["alerts_log"] = self.data["alerts_log"][-50:]
            self._save()
        if self.on_alert:
            try:
                self.on_alert(item)
            except Exception:
                pass

    def _scheduler_loop(self):
        while self._running:
            now_ts = time.time()
            due_items = []
            with self._lock:
                changed = False
                for rem in self.data.get("reminders", []):
                    if not rem.get("done") and float(rem.get("due_ts", 0)) <= now_ts:
                        due_items.append(dict(rem))
                        nxt = _next_repeat_ts(float(rem["due_ts"]), rem.get("repeat", "none"))
                        if nxt:
                            rem["due_ts"] = nxt
                            rem["due_str"] = datetime.fromtimestamp(nxt).strftime("%Y-%m-%d %H:%M")
                            rem["status"] = "running"
                        else:
                            rem["done"] = True
                            rem["status"] = "running" if (rem.get("command") or "").strip() else "completed"
                        changed = True
                if changed:
                    self._save()

            for rem in due_items:
                rem_id = rem.get("id", "")
                title = rem.get("title", "Scheduled Task")
                cmd = (rem.get("command") or "").strip()
                self._push_alert(title, f"Running now: {cmd}" if cmd else f"Time for: {title}")
                if cmd and self.on_run_command:
                    def _run_with_retry(rid=rem_id, task_title=title, task_cmd=cmd):
                        def _mark(status: str, note: str, attempts: int):
                            with self._lock:
                                for item in self.data.get("reminders", []):
                                    if item.get("id") == rid:
                                        item["status"] = status
                                        item["last_result"] = (note or "")[:160]
                                        item["attempts"] = attempts
                                        break
                                self._save()
                        res = ""
                        try:
                            res = str(self.on_run_command(task_cmd) or "")
                        except Exception as ex:
                            res = f"FAILED: {ex}"
                        low = res.lower()
                        failed = any(k in low for k in ("that step failed", "couldn't", "failed:", "error:", "no_virtual_mic"))
                        if failed:
                            _mark("retrying", res, 1)
                            self._push_alert(f"Retrying: {task_title}", f"First attempt had an issue — retrying in 6s ({res[:80]})")
                            time.sleep(6.0)
                            try:
                                res2 = str(self.on_run_command(task_cmd) or "")
                            except Exception as ex2:
                                res2 = f"FAILED: {ex2}"
                            if any(k in res2.lower() for k in ("that step failed", "couldn't", "failed:", "error:", "no_virtual_mic")):
                                _mark("failed", res2, 2)
                                self._push_alert(f"Task Failed: {task_title}", res2[:150])
                            else:
                                _mark("completed", res2, 2)
                                self._push_alert(f"Task Completed: {task_title}", res2[:150] or "Done on retry.")
                        else:
                            _mark("completed", res, 1)
                    threading.Thread(target=_run_with_retry, daemon=True).start()

            time.sleep(2.0)

    def create_reminder(self, title: str, when: str = "in 10 min", repeat: str = "none", command: str = "") -> dict:
        t = (title or "").strip()
        if not t:
            return {"ok": False, "error": "Task title required."}
        ts = _parse_when_timestamp(when)
        due_str = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
        rem = {
            "id": uuid.uuid4().hex[:8],
            "title": t,
            "due_ts": ts,
            "due_str": due_str,
            "repeat": (repeat or "none").lower().strip(),
            "command": (command or "").strip(),
            "done": False,
            "status": "pending",
            "last_result": "",
            "attempts": 0,
        }
        with self._lock:
            self.data.setdefault("reminders", []).append(rem)
            self._save()
        return {"ok": True, "reminder": rem}

    def update_reminder(self, target_query_or_id: str = "", new_when: str = "", new_title: str = "", new_command: str = "") -> dict:
        """Updates the matching or most recent pending reminder's time/title/command."""
        q = (target_query_or_id or "").strip().lower()
        with self._lock:
            pending = [r for r in self.data.get("reminders", []) if not r.get("done")]
            if not pending:
                return {"ok": False, "error": "No pending scheduled tasks to update."}
            chosen = None
            if q:
                chosen = next((r for r in pending if r.get("id", "").lower() == q or q in r.get("title", "").lower()), None)
            if chosen is None:
                chosen = pending[-1]
            if new_when:
                ts = _parse_when_timestamp(new_when)
                chosen["due_ts"] = ts
                chosen["due_str"] = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
            if new_title:
                chosen["title"] = new_title.strip()
            if new_command:
                chosen["command"] = new_command.strip()
            self._save()
            return {"ok": True, "reminder": dict(chosen)}

    def delete_reminder(self, rem_id: str) -> dict:
        with self._lock:
            before = len(self.data.get("reminders", []))
            self.data["reminders"] = [r for r in self.data.get("reminders", []) if r.get("id") != rem_id]
            self._save()
            return {"ok": len(self.data["reminders"]) != before}

    def list_reminders(self) -> list[dict]:
        with self._lock:
            items = list(self.data.get("reminders", []))
        items.sort(key=lambda r: (bool(r.get("done")), float(r.get("due_ts", 0))))
        return items

    def set_app_permission(self, app_name: str, allowed: bool) -> dict:
        state = APP_PERMS.set_allowed(app_name, bool(allowed))
        return {"ok": True, "name": app_name, "allowed": state}

    def set_bulk_permissions(self, allowed: bool) -> dict:
        apps = get_all_software_apps()
        APP_PERMS.set_many([a["name"] for a in apps] + [a["target"] for a in apps], bool(allowed))
        return {"ok": True, "allowed": bool(allowed)}

    def get_hub_state(self, include_quotes: bool = False) -> dict:
        reminders = self.list_reminders()
        apps = get_all_software_apps()
        from control.automations import detect_virtual_mic
        with self._lock:
            alerts = list(reversed(self.data.get("alerts_log", [])[-15:]))
        return {
            "reminders": reminders,
            "alerts": alerts,
            "apps": apps,
            "disabled_count": len(APP_PERMS.get_disabled()),
            "due_count": sum(1 for r in reminders if not r.get("done")),
            "virtual_mic": detect_virtual_mic(),
        }

    def handle_action(self, act: dict) -> str:
        t = str(act.get("action", "")).lower().strip()
        if t == "create_reminder":
            res = self.create_reminder(
                act.get("title") or act.get("text") or "Task",
                act.get("when") or "in 10 min",
                act.get("repeat") or "none",
                act.get("command") or "",
            )
            return f"Saved for {res['reminder']['due_str']}: {res['reminder']['title']}" if res["ok"] else f"FAILED: {res.get('error')}"
        if t == "list_reminders":
            items = [r for r in self.list_reminders() if not r.get("done")]
            if not items:
                return "No active scheduled tasks."
            return "Scheduled: " + " | ".join(f"[{r['id']}] {r['title']} @ {r['due_str']}" for r in items[:8])
        if t == "update_reminder":
            res = self.update_reminder(
                str(act.get("id") or act.get("target") or ""),
                str(act.get("when") or ""),
                str(act.get("title") or ""),
                str(act.get("command") or ""),
            )
            return f"Updated for {res['reminder']['due_str']}: {res['reminder']['title']}" if res["ok"] else f"FAILED: {res.get('error')}"
        if t == "delete_reminder":
            res = self.delete_reminder(str(act.get("id") or ""))
            return "Task deleted." if res["ok"] else "FAILED: ID not found."
        if t == "open_official_app":
            return open_official_app(str(act.get("target") or ""))
        return "Hub action skipped."
