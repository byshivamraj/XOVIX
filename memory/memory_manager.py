import json
import os
from datetime import datetime

from core.paths import get_data_dir

DATA_DIR = get_data_dir()
HISTORY_FILE = os.path.join(DATA_DIR, "history.json")
FACTS_FILE = os.path.join(DATA_DIR, "facts.json")
USER_CONFIG_FILE = os.path.join(DATA_DIR, "user_config.json")


class MemoryManager:
    def __init__(self, max_history: int = 50):
        self.max_history = max_history
        os.makedirs(DATA_DIR, exist_ok=True)
        self.history = self._load_json(HISTORY_FILE, default=[])
        self.facts = self._load_json(FACTS_FILE, default={
            "user_name": "Operator",
            "contacts": {},
            "preferences": {},
            "facts": []
        })
        self._sync_username_from_config()

    def _load_json(self, path: str, default):
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                return default
        return default

    def _save_json(self, path: str, data):
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"[MEMORY ERROR] Failed to save {path}: {e}")

    def _sync_username_from_config(self):
        if os.path.exists(USER_CONFIG_FILE):
            try:
                with open(USER_CONFIG_FILE, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                    uname = cfg.get("username", "").strip()
                    if uname:
                        self.facts["user_name"] = uname
            except Exception:
                pass

    def add(self, role: str, text: str):
        clean_text = str(text or "").strip()
        if not clean_text:
            return
        self.history.append({
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "role": role,
            "text": clean_text,
        })
        if len(self.history) > self.max_history:
            self.history = self.history[-self.max_history:]
        self._save_json(HISTORY_FILE, self.history)

    def set_user_name(self, name: str):
        if name and name.strip():
            self.facts["user_name"] = name.strip()
            self._save_json(FACTS_FILE, self.facts)

    def set_fact(self, key: str, value: str):
        """Stores or updates a learned fact into long-term memory."""
        k = str(key).strip().lower()
        val = str(value).strip()
        if not k or not val:
            return

        # Check if it's a contact
        if k.startswith("contact_") or "contact" in k:
            contact_name = k.replace("contact_", "").replace("contact", "").strip("_ ")
            if not contact_name:
                contact_name = val.split()[0].lower()
            if "contacts" not in self.facts:
                self.facts["contacts"] = {}
            self.facts["contacts"][contact_name] = val
        elif k in ("preference", "pref") or k.startswith("pref_"):
            sub = k.replace("pref_", "").replace("preference_", "")
            if "preferences" not in self.facts:
                self.facts["preferences"] = {}
            self.facts["preferences"][sub or "general"] = val
        else:
            if "facts" not in self.facts:
                self.facts["facts"] = []
            entry = f"{k}: {val}"
            if entry not in self.facts["facts"]:
                self.facts["facts"].append(entry)

        self._save_json(FACTS_FILE, self.facts)

    def get_recent_context(self, limit: int = 8) -> str:
        recent = self.history[-limit:]
        if not recent:
            return "No previous commands yet."
        return "\n".join(f"[{m['time']}] {m['role'].upper()}: {m['text']}" for m in recent)

    def get_full_memory_context(self, limit: int = 10) -> str:
        sections = []
        user = self.facts.get("user_name", "Operator")
        sections.append(f"OPERATOR NAME: {user}")

        contacts = self.facts.get("contacts", {})
        if contacts:
            contacts_list = ", ".join(f"{c.capitalize()} ({desc})" for c, desc in contacts.items())
            sections.append(f"KNOWN CONTACTS: {contacts_list}")

        prefs = self.facts.get("preferences", {})
        if prefs:
            prefs_list = ", ".join(f"{k}: {v}" for k, v in prefs.items())
            sections.append(f"USER PREFERENCES: {prefs_list}")

        facts = self.facts.get("facts", [])
        if facts:
            sections.append(f"LEARNED FACTS: {'; '.join(facts[-5:])}")

        recent = self.history[-limit:]
        if recent:
            conv = "\n".join(f"[{m['time']}] {m['role'].upper()}: {m['text']}" for m in recent)
            sections.append(f"RECENT CONVERSATION:\n{conv}")
        else:
            sections.append("RECENT CONVERSATION: (Session starting now)")

        return "\n\n".join(sections)
