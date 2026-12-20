import json
import os
import threading
from core.paths import get_data_dir

PERM_FILE = os.path.join(get_data_dir(), "app_permissions.json")
_LOCK = threading.RLock()


class AppPermissions:
    """Stores per-app ON/OFF switches so users decide which apps Diablo may control.
    Default policy: allowed (True) unless explicitly turned OFF by the user.
    """

    def __init__(self):
        self._disabled: set[str] = set()
        self._load()

    def _load(self):
        if os.path.exists(PERM_FILE):
            try:
                with open(PERM_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    self._disabled = {str(k).strip().lower() for k in data.get("disabled", []) if k}
            except Exception:
                self._disabled = set()

    def _save(self):
        try:
            os.makedirs(os.path.dirname(PERM_FILE), exist_ok=True)
            tmp = PERM_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"disabled": sorted(self._disabled)}, f, indent=2)
            os.replace(tmp, PERM_FILE)
        except Exception as e:
            print(f"[PERM SAVE WARN] {e}")

    @staticmethod
    def _norm(name: str) -> str:
        return (name or "").strip().lower()

    def is_allowed(self, app_name: str) -> bool:
        key = self._norm(app_name)
        if not key:
            return True
        with self._LOCK if hasattr(self, "_LOCK") else _LOCK:
            if key in self._disabled:
                return False
            # Also match partial name if user disabled e.g. "whatsapp" and agent says "whatsapp desktop"
            for dis in self._disabled:
                if dis and (dis == key or dis in key or key in dis):
                    return False
            return True

    def set_allowed(self, app_name: str, allowed: bool) -> bool:
        key = self._norm(app_name)
        if not key:
            return False
        with _LOCK:
            if allowed:
                self._disabled.discard(key)
                # Remove matching variants
                self._disabled = {d for d in self._disabled if d != key}
            else:
                self._disabled.add(key)
            self._save()
        return self.is_allowed(key)

    def set_many(self, app_names: list[str], allowed: bool):
        with _LOCK:
            for name in app_names:
                key = self._norm(name)
                if not key:
                    continue
                if allowed:
                    self._disabled.discard(key)
                else:
                    self._disabled.add(key)
            self._save()

    def get_disabled(self) -> list[str]:
        with _LOCK:
            return sorted(self._disabled)


APP_PERMS = AppPermissions()
