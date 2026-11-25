import json
import os
import re
from datetime import datetime

from core.paths import get_data_dir

DATA_DIR = get_data_dir()
HISTORY_FILE = os.path.join(DATA_DIR, "history.json")
FACTS_FILE = os.path.join(DATA_DIR, "facts.json")
COMMANDS_LOG_FILE = os.path.join(DATA_DIR, "commands_log.json")
USER_CONFIG_FILE = os.path.join(DATA_DIR, "user_config.json")

_BLOCKED_FACT_FRAGMENTS = (
    "user_mood", "last_command", "prefers hindi", "prefers hinglish",
    "hindi communication", "language preference", "speaking hindi"
)


class MemoryManager:
    def __init__(self, max_history: int = 200):
        self.max_history = max_history
        os.makedirs(DATA_DIR, exist_ok=True)
        self.history = self._load_json(HISTORY_FILE, default=[])
        self.commands_log = self._load_json(COMMANDS_LOG_FILE, default=[])
        self.facts = self._load_json(FACTS_FILE, default={
            "user_name": "Operator",
            "contacts": {},
            "preferences": {},
            "lessons": [],
            "facts": []
        })
        if "lessons" not in self.facts:
            self.facts["lessons"] = []
        self._sanitize_legacy_facts()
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

    def _sanitize_legacy_facts(self):
        changed = False
        cleaned = []
        for item in self.facts.get("facts", []):
            low = str(item).lower()
            if any(b in low for b in _BLOCKED_FACT_FRAGMENTS):
                changed = True
                continue
            cleaned.append(item)
        if changed:
            self.facts["facts"] = cleaned
            self._save_json(FACTS_FILE, self.facts)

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

    def record_command_execution(self, command: str, language: str, step_log: list, reply: str, success: bool):
        """Stores EVERY command permanently (never truncated) and extracts reusable lessons."""
        cmd = str(command or "").strip()
        if not cmd:
            return

        entry = {
            "id": len(self.commands_log) + 1,
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "command": cmd,
            "language": language,
            "steps": list(step_log or []),
            "reply": str(reply or "").strip(),
            "success": bool(success),
        }
        self.commands_log.append(entry)
        self._save_json(COMMANDS_LOG_FILE, self.commands_log)

        # Self-learning extraction from execution steps
        joined = " | ".join(step_log or []).lower()
        if "missing_app:" in joined:
            m = re.search(r"missing_app:\s*'([^']+)'", joined)
            if m:
                app_name = m.group(1)
                self.set_fact(f"app_status_{app_name}", "Not installed locally; offer Web URL or Store/Download.")
        if not success and step_log:
            lesson = f"When '{cmd[:60]}' ran ({'; '.join(step_log[-2:])[:120]}), it needed verification before finishing."
            self.add_lesson(lesson)

    def add_lesson(self, lesson: str):
        clean = str(lesson or "").strip()
        if not clean:
            return
        lessons = self.facts.setdefault("lessons", [])
        if clean not in lessons:
            lessons.append(clean)
            if len(lessons) > 40:
                self.facts["lessons"] = lessons[-40:]
            self._save_json(FACTS_FILE, self.facts)

    def set_user_name(self, name: str):
        if name and name.strip():
            self.facts["user_name"] = name.strip()
            self._save_json(FACTS_FILE, self.facts)

    def set_fact(self, key: str, value: str):
        """Stores durable learned facts, contacts, and preferences without language contamination."""
        k = str(key).strip().lower()
        val = str(value).strip()
        if not k or not val:
            return

        combined_low = f"{k}: {val}".lower()
        if any(b in combined_low for b in _BLOCKED_FACT_FRAGMENTS):
            return

        if k.startswith("contact_") or "contact" in k:
            contact_name = k.replace("contact_", "").replace("contact", "").strip("_ ")
            if not contact_name:
                contact_name = val.split()[0].lower()
            self.facts.setdefault("contacts", {})[contact_name] = val
        elif k in ("preference", "pref") or k.startswith("pref_"):
            sub = k.replace("pref_", "").replace("preference_", "").strip("_ ")
            self.facts.setdefault("preferences", {})[sub or "general"] = val
        elif k.startswith("lesson"):
            self.add_lesson(val)
            return
        else:
            facts_list = self.facts.setdefault("facts", [])
            # Update existing key prefix if present instead of duplicating stale versions
            prefix = f"{k}:"
            facts_list = [f for f in facts_list if not f.lower().startswith(prefix)]
            facts_list.append(f"{k}: {val}")
            if len(facts_list) > 50:
                facts_list = facts_list[-50:]
            self.facts["facts"] = facts_list

        self._save_json(FACTS_FILE, self.facts)

    def search_relevant_commands(self, query: str, limit: int = 5) -> list[dict]:
        """Searches ALL past permanently stored commands to recall relevant context & workflows."""
        if not self.commands_log or not query:
            return []
        stop = {"open", "the", "and", "karo", "khol", "kholo", "please", "can", "you", "for", "with", "that", "this", "what", "how"}
        tokens = [w for w in re.findall(r"\b[a-zA-Z0-9]{3,}\b", query.lower()) if w not in stop]
        if not tokens:
            return self.commands_log[-limit:]

        scored = []
        q_norm = query.strip().lower()
        for item in self.commands_log:
            if item.get("command", "").strip().lower() == q_norm and item.get("id") == len(self.commands_log):
                continue
            hay = f"{item.get('command', '')} {item.get('reply', '')} {' '.join(item.get('steps', []))}".lower()
            hits = sum(1 for tok in tokens if tok in hay)
            if hits > 0:
                scored.append((hits, item.get("id", 0), item))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [x[2] for x in scored[:limit]]

    def get_recent_context(self, limit: int = 6) -> str:
        recent = self.history[-limit:]
        if not recent:
            return "No previous commands yet."
        return "\n".join(f"[{m['time']}] {m['role'].upper()}: {m['text']}" for m in recent)

    def get_full_memory_context(self, query: str = "", limit: int = 4) -> str:
        sections = [
            f"OPERATOR: {self.facts.get('user_name', 'Operator')} (Cmds logged: {len(self.commands_log)})"
        ]

        contacts = self.facts.get("contacts", {})
        if contacts:
            sections.append("CONTACTS: " + ", ".join(f"{c.capitalize()}={d}" for c, d in contacts.items()))

        prefs = self.facts.get("preferences", {})
        if prefs:
            sections.append("PREFS: " + ", ".join(f"{k}={v}" for k, v in prefs.items()))

        facts = self.facts.get("facts", [])
        if facts:
            sections.append("FACTS: " + "; ".join(facts[-5:]))

        lessons = self.facts.get("lessons", [])
        if lessons:
            sections.append("LESSONS: " + " | ".join(lessons[-3:]))

        if query:
            matches = self.search_relevant_commands(query, limit=2)
            if matches:
                rel = [f"'{m.get('command')}'->'{m.get('reply')}'" for m in matches]
                sections.append("RECALLED: " + " ; ".join(rel))

        recent = self.history[-limit:]
        if recent:
            conv = "\n".join(f"{m['role'].upper()}: {m['text']}" for m in recent)
            sections.append(f"RECENT:\n{conv}")

        return "\n".join(sections)
