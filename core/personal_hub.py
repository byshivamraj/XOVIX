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


def _parse_when_timestamp(when_str: str) -> float:
    raw = (when_str or "").strip().lower()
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

    tomorrow = "tomorrow" in raw or "kal" in raw
    tm = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", raw)
    if tm:
        hh = int(tm.group(1))
        mm = int(tm.group(2) or 0)
        ampm = tm.group(3)
        if ampm == "pm" and hh < 12:
            hh += 12
        elif ampm == "am" and hh == 12:
            hh = 0
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if tomorrow or target <= now:
                target += timedelta(days=1)
            return target.timestamp()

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
    - Scheduled Memory Tasks & Reminders (say it once; Diablo remembers & does it on time!)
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
                        else:
                            rem["done"] = True
                        changed = True
                if changed:
                    self._save()

            for rem in due_items:
                title = rem.get("title", "Scheduled Task")
                cmd = (rem.get("command") or "").strip()
                self._push_alert(title, f"Running now: {cmd}" if cmd else f"Time for: {title}")
                if cmd and self.on_run_command:
                    threading.Thread(target=self.on_run_command, args=(cmd,), daemon=True).start()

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
        }
        with self._lock:
            self.data.setdefault("reminders", []).append(rem)
            self._save()
        return {"ok": True, "reminder": rem}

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
        with self._lock:
            alerts = list(reversed(self.data.get("alerts_log", [])[-15:]))
        return {
            "reminders": reminders,
            "alerts": alerts,
            "apps": apps,
            "disabled_count": len(APP_PERMS.get_disabled()),
            "due_count": sum(1 for r in reminders if not r.get("done")),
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
        if t == "delete_reminder":
            res = self.delete_reminder(str(act.get("id") or ""))
            return "Task deleted." if res["ok"] else "FAILED: ID not found."
        if t == "open_official_app":
            return open_official_app(str(act.get("target") or ""))
        return "Hub action skipped."
