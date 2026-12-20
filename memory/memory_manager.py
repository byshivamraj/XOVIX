import json
import os
import re
import threading
from datetime import datetime

from core.paths import get_data_dir

DATA_DIR = get_data_dir()
HISTORY_FILE = os.path.join(DATA_DIR, "history.json")
FACTS_FILE = os.path.join(DATA_DIR, "facts.json")
COMMANDS_LOG_JSON_FILE = os.path.join(DATA_DIR, "commands_log.json")
COMMANDS_LOG_JSONL_FILE = os.path.join(DATA_DIR, "commands_log.jsonl")
USER_CONFIG_FILE = os.path.join(DATA_DIR, "user_config.json")

_BLOCKED_FACT_FRAGMENTS = (
    "user_mood", "last_command", "prefers hindi", "prefers hinglish",
    "hindi communication", "language preference", "speaking hindi",
)

_STOP_WORDS = {
    "open", "the", "and", "karo", "khol", "kholo", "please", "can", "you", "for",
    "with", "that", "this", "what", "how", "from", "into", "mera", "meri", "mere",
    "just", "now", "are", "was", "have", "your", "diablo", "hey", "ok", "okay",
}


def _extract_keywords(text: str) -> list[str]:
    tokens = re.findall(r"\b[a-zA-Z0-9\u0900-\u097F_]{3,}\b", (text or "").lower())
    seen = set()
    out = []
    for tok in tokens:
        if tok not in _STOP_WORDS and tok not in seen:
            seen.add(tok)
            out.append(tok)
    return out[:18]


class MemoryManager:
    def __init__(self, max_history: int = 250):
        self.max_history = max_history
        self._lock = threading.RLock()
        os.makedirs(DATA_DIR, exist_ok=True)
        self.history = self._load_json(HISTORY_FILE, default=[])
        self.commands_log = self._load_commands_log()
        self.facts = self._load_json(FACTS_FILE, default={
            "user_name": "Operator",
            "contacts": {},
            "preferences": {},
            "lessons": [],
            "mistakes": [],
            "facts": [],
        })
        self.facts.setdefault("contacts", {})
        self.facts.setdefault("preferences", {})
        self.facts.setdefault("lessons", [])
        self.facts.setdefault("mistakes", [])
        self.facts.setdefault("recipes", [])
        self.facts.setdefault("workflows", [])
        self.facts.setdefault("facts", [])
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
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            os.replace(tmp, path)
        except Exception as e:
            print(f"[MEMORY ERROR] Failed to save {path}: {e}")

    def _load_commands_log(self) -> list[dict]:
        """Reads O(1) JSONL archive if present, seamlessly migrating legacy commands_log.json."""
        entries: list[dict] = []
        if os.path.exists(COMMANDS_LOG_JSONL_FILE):
            try:
                with open(COMMANDS_LOG_JSONL_FILE, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line:
                            try:
                                entries.append(json.loads(line))
                            except Exception:
                                pass
                return entries[-1500:]
            except Exception:
                pass

        # One-time migration from legacy array JSON (keeps original file untouched as backup)
        legacy = self._load_json(COMMANDS_LOG_JSON_FILE, default=[])
        if isinstance(legacy, list) and legacy:
            entries = legacy[-1500:]
            try:
                with open(COMMANDS_LOG_JSONL_FILE, "w", encoding="utf-8") as f:
                    for item in entries:
                        f.write(json.dumps(item, ensure_ascii=False) + "\n")
            except Exception:
                pass
        return entries

    def _append_command_jsonl(self, entry: dict):
        try:
            with open(COMMANDS_LOG_JSONL_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception as e:
            print(f"[MEMORY ERROR] JSONL append failed: {e}")

    def _sanitize_legacy_facts(self):
        changed = False
        cleaned = []
        for item in self.facts.get("facts", []):
            low = str(item).lower()
            if any(b in low for b in _BLOCKED_FACT_FRAGMENTS):
                changed = True
                continue
            cleaned.append(item)

        # Strip low-value or demonstrably false legacy auto-lessons so mistake memory stays sharp
        stale_lesson_fragments = (
            "system volume cannot be set via current actions",
            "needed verification before finishing.",
        )
        clean_lessons = []
        for les in self.facts.get("lessons", []):
            ls = str(les).strip()
            if any(frag in ls.lower() for frag in stale_lesson_fragments):
                changed = True
                continue
            if ls and ls not in clean_lessons:
                clean_lessons.append(ls)
        if len(clean_lessons) != len(self.facts.get("lessons", [])):
            self.facts["lessons"] = clean_lessons
            changed = True

        # Strip contradictory LLM-saved mistake rules that instruct blind retry loops
        bad_mistake_ids = {"avoid_discord_loop_blind_retry"}
        raw_mistakes = self.facts.get("mistakes", [])
        clean_mistakes = [
            m for m in raw_mistakes
            if str(m.get("failed_action", "")).lower() not in bad_mistake_ids
        ]
        if len(clean_mistakes) != len(raw_mistakes):
            self.facts["mistakes"] = clean_mistakes
            changed = True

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
        with self._lock:
            self.history.append({
                "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "role": role,
                "text": clean_text,
            })
            if len(self.history) > self.max_history:
                self.history = self.history[-self.max_history:]
            self._save_json(HISTORY_FILE, self.history)

    def record_mistake(
        self,
        command: str,
        failed_action: str,
        error: str,
        avoid_rule: str,
        fix_worked: str = "",
        root_cause: str = "",
    ) -> dict:
        """Records a concrete, deduplicated mistake pattern so Diablo never repeats it."""
        cmd = str(command or "").strip()[:180]
        err = str(error or "").strip()[:220]
        rule = str(avoid_rule or "").strip()[:240]
        act = str(failed_action or "").strip()[:80]
        if not rule and not err:
            return {}

        kws = _extract_keywords(f"{cmd} {act} {err} {rule}")
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        sig = f"{act.lower()}::{rule.lower()[:80]}"

        with self._lock:
            mistakes = self.facts.setdefault("mistakes", [])
            for m in mistakes:
                existing_sig = f"{str(m.get('failed_action', '')).lower()}::{str(m.get('avoid_rule', '')).lower()[:80]}"
                if existing_sig == sig or (
                    rule and rule.lower() == str(m.get("avoid_rule", "")).lower()
                ):
                    m["hits"] = int(m.get("hits", 1)) + 1
                    m["last_seen"] = now_str
                    m["error"] = err or m.get("error", "")
                    if fix_worked:
                        m["fix_worked"] = str(fix_worked)[:220]
                    if root_cause:
                        m["root_cause"] = str(root_cause)[:220]
                    merged_kws = list(dict.fromkeys(list(m.get("keywords", [])) + kws))[:20]
                    m["keywords"] = merged_kws
                    self._save_json(FACTS_FILE, self.facts)
                    return m

            entry = {
                "id": int(datetime.now().timestamp() * 1000) % 10000000,
                "command": cmd,
                "failed_action": act,
                "error": err,
                "root_cause": str(root_cause or "")[:220],
                "avoid_rule": rule or f"Avoid repeating '{act}' blindly after error: {err[:120]}",
                "fix_worked": str(fix_worked or "")[:220],
                "keywords": kws,
                "hits": 1,
                "last_seen": now_str,
            }
            mistakes.append(entry)
            if len(mistakes) > 80:
                # Keep highest-hit and most-recent mistakes
                mistakes.sort(key=lambda x: (int(x.get("hits", 1)), x.get("last_seen", "")), reverse=True)
                self.facts["mistakes"] = mistakes[:80]
            self._save_json(FACTS_FILE, self.facts)
            return entry

    def mark_mistake_fixed(self, command: str, fix_summary: str):
        """Attaches the strategy that actually worked ONLY when strongly matching the failed command."""
        if not fix_summary:
            return
        cmd_kws = set(_extract_keywords(command))
        if len(cmd_kws) < 2:
            return
        with self._lock:
            changed = False
            for m in reversed(self.facts.get("mistakes", [])[-15:]):
                m_kws = set(m.get("keywords", []))
                overlap = cmd_kws & m_kws
                if not m.get("fix_worked") and len(overlap) >= 2:
                    m["fix_worked"] = str(fix_summary)[:220]
                    changed = True
                    break
            if changed:
                self._save_json(FACTS_FILE, self.facts)

    def record_recipe(self, command: str, actions_trace: list[dict]):
        """Stores a verified working multi-step/app action sequence so Diablo can reuse proven processes."""
        cmd = str(command or "").strip()[:180]
        if not cmd or not actions_trace:
            return
        # Summarize each action cleanly without storing secrets/long text blobs
        compact_steps = []
        for a in actions_trace[:8]:
            t = str(a.get("action", "")).lower().strip()
            if not t or t in ("none", "request_vision"):
                continue
            if t == "hotkey":
                compact_steps.append(f"hotkey({'+'.join(str(k) for k in (a.get('keys') or []))})")
            elif t == "press":
                compact_steps.append(f"press({a.get('key', '')})")
            elif t == "type":
                compact_steps.append(f"type(<text>,enter={bool(a.get('enter', False))})")
            elif t in ("click", "double_click", "right_click"):
                compact_steps.append(f"{t}(live_screen)")
            elif t == "open_url":
                u = str(a.get("url", ""))
                base = u.split("?")[0][:48]
                compact_steps.append(f"open_url({base}{'...' if '?' in u else ''})")
            elif t == "wait":
                continue
            elif a.get("target"):
                compact_steps.append(f"{t}({str(a['target'])[:32]})")
            else:
                compact_steps.append(t)
        if not compact_steps:
            return
        sig = " -> ".join(compact_steps)
        kws = _extract_keywords(cmd + " " + " ".join(compact_steps))
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._lock:
            recipes = self.facts.setdefault("recipes", [])
            for r in recipes:
                if r.get("sig") == sig:
                    r["hits"] = int(r.get("hits", 1)) + 1
                    r["last_used"] = now_str
                    r["command"] = cmd
                    r["keywords"] = list(dict.fromkeys(list(r.get("keywords", [])) + kws))[:20]
                    self._save_json(FACTS_FILE, self.facts)
                    return
            recipes.append({
                "id": int(datetime.now().timestamp() * 1000) % 10000000,
                "command": cmd,
                "sig": sig,
                "keywords": kws,
                "hits": 1,
                "last_used": now_str,
            })
            if len(recipes) > 45:
                recipes.sort(key=lambda x: (int(x.get("hits", 1)), x.get("last_used", "")), reverse=True)
                self.facts["recipes"] = recipes[:45]
            self._save_json(FACTS_FILE, self.facts)

    def get_relevant_recipes(self, query: str, limit: int = 3) -> list[dict]:
        """Finds previously verified action sequences matching the current command."""
        with self._lock:
            recipes = list(self.facts.get("recipes", []))
        if not recipes or not query:
            return []
        q_kws = set(_extract_keywords(query))
        if not q_kws:
            return []
        scored = []
        for r in recipes:
            r_kws = set(r.get("keywords", []))
            ov = len(q_kws & r_kws)
            if ov > 0:
                score = ov * 3 + min(3, int(r.get("hits", 1)) - 1)
                scored.append((score, r.get("last_used", ""), r))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [x[2] for x in scored[:limit]]

    def get_relevant_mistakes(self, query: str, limit: int = 4) -> list[dict]:
        """Ranks past mistakes relevant to the current command so Diablo proactively avoids them."""
        with self._lock:
            mistakes = list(self.facts.get("mistakes", []))
        if not mistakes:
            return []
        q_kws = set(_extract_keywords(query))
        if not q_kws:
            return mistakes[-limit:]

        scored = []
        for m in mistakes:
            m_kws = set(m.get("keywords", []))
            overlap = len(q_kws & m_kws)
            # Also lightly boost frequently hit general mistakes
            score = overlap * 3 + min(3, int(m.get("hits", 1)) - 1)
            if overlap > 0:
                scored.append((score, m.get("last_seen", ""), m))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        if scored:
            return [x[2] for x in scored[:limit]]
        # Always remind Diablo of its 2 most frequent recent mistakes if none match specifically
        by_hits = sorted(mistakes, key=lambda x: (int(x.get("hits", 1)), x.get("last_seen", "")), reverse=True)
        return by_hits[:min(2, limit)]

    def record_command_execution(
        self,
        command: str,
        language: str,
        step_log: list,
        reply: str,
        success: bool,
        failure_meta: dict | None = None,
    ):
        """Appends EVERY command to JSONL (O(1)) and updates structured lessons cleanly."""
        cmd = str(command or "").strip()
        if not cmd:
            return

        with self._lock:
            next_id = (self.commands_log[-1].get("id", 0) + 1) if self.commands_log else 1
            entry = {
                "id": next_id,
                "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "command": cmd,
                "language": language,
                "steps": list(step_log or []),
                "reply": str(reply or "").strip(),
                "success": bool(success),
            }
            self.commands_log.append(entry)
            if len(self.commands_log) > 1500:
                self.commands_log = self.commands_log[-1500:]
            self._append_command_jsonl(entry)

            joined = " | ".join(step_log or []).lower()
            if "missing_app:" in joined:
                m = re.search(r"missing_app:\s*'([^']+)'", joined)
                if m:
                    app_name = m.group(1)
                    self.set_fact(
                        f"app_status_{app_name}",
                        "Not installed locally; offer Web URL or Store/Download directly next time.",
                    )

            if not success and failure_meta:
                self.record_mistake(
                    command=cmd,
                    failed_action=failure_meta.get("action", ""),
                    error=failure_meta.get("error", ""),
                    avoid_rule=failure_meta.get("avoid_rule", ""),
                    root_cause=failure_meta.get("root_cause", ""),
                )
            elif success and step_log:
                self.mark_mistake_fixed(cmd, f"Worked via: {' -> '.join(step_log[-2:])[:180]}")

    def add_lesson(self, lesson: str):
        clean = str(lesson or "").strip()
        if not clean or clean.endswith("needed verification before finishing."):
            return
        with self._lock:
            lessons = self.facts.setdefault("lessons", [])
            if clean not in lessons:
                lessons.append(clean)
                if len(lessons) > 50:
                    self.facts["lessons"] = lessons[-50:]
                self._save_json(FACTS_FILE, self.facts)

    def set_user_name(self, name: str):
        if name and name.strip():
            with self._lock:
                self.facts["user_name"] = name.strip()
                self._save_json(FACTS_FILE, self.facts)

    def set_fact(self, key: str, value: str):
        k = str(key).strip().lower()
        val = str(value).strip()
        if not k or not val:
            return
        combined_low = f"{k}: {val}".lower()
        if any(b in combined_low for b in _BLOCKED_FACT_FRAGMENTS):
            return

        with self._lock:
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
            elif k.startswith("mistake") or k.startswith("avoid_"):
                self.record_mistake(command=k, failed_action=k, error=val, avoid_rule=val)
                return
            else:
                facts_list = self.facts.setdefault("facts", [])
                prefix = f"{k}:"
                facts_list = [f for f in facts_list if not f.lower().startswith(prefix)]
                facts_list.append(f"{k}: {val}")
                if len(facts_list) > 60:
                    facts_list = facts_list[-60:]
                self.facts["facts"] = facts_list
            self._save_json(FACTS_FILE, self.facts)

    def get_contact(self, name: str) -> str:
        low = (name or "").strip().lower()
        with self._lock:
            contacts = self.facts.get("contacts", {})
            if low in contacts:
                return contacts[low]
            for k, v in contacts.items():
                if low in k or k in low:
                    return v
        return ""

    def search_relevant_commands(self, query: str, limit: int = 4) -> list[dict]:
        with self._lock:
            log_copy = list(self.commands_log)
        if not log_copy or not query:
            return []
        tokens = _extract_keywords(query)
        if not tokens:
            return log_copy[-limit:]
        scored = []
        q_norm = query.strip().lower()
        for item in log_copy:
            if item.get("command", "").strip().lower() == q_norm and item.get("id") == log_copy[-1].get("id"):
                continue
            hay = f"{item.get('command', '')} {item.get('reply', '')} {' '.join(item.get('steps', []))}".lower()
            hits = sum(1 for tok in tokens if tok in hay)
            if hits > 0:
                bonus = 1 if item.get("success") else 0
                scored.append((hits, bonus, item.get("id", 0), item))
        scored.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
        return [x[3] for x in scored[:limit]]

    def get_recent_context(self, limit: int = 6) -> str:
        with self._lock:
            recent = list(self.history[-limit:])
        if not recent:
            return "No previous commands yet."
        return "\n".join(f"[{m['time']}] {m['role'].upper()}: {m['text']}" for m in recent)

    def record_workflow(self, app_name: str, goal: str, instruction: str, steps: list[dict] | None = None):
        """Stores a permanent ask-once workflow taught by the user for (app, goal) so Diablo never asks again."""
        clean_app = (app_name or "general").strip()[:60]
        clean_goal = (goal or "").strip()[:160]
        clean_inst = (instruction or "").strip()[:260]
        if not clean_goal or not clean_inst:
            return
        kw = _extract_keywords(f"{clean_app} {clean_goal}")
        with self._lock:
            wfs = self.facts.setdefault("workflows", [])
            for w in wfs:
                if w.get("app", "").lower() == clean_app.lower() and _extract_keywords(w.get("goal", "")) == _extract_keywords(clean_goal):
                    w["instruction"] = clean_inst
                    if steps:
                        w["steps"] = steps[:6]
                    w["hits"] = int(w.get("hits", 1)) + 1
                    w["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    self._save_json(FACTS_FILE, self.facts)
                    return
            wfs.append({
                "id": abs(hash((clean_app.lower(), clean_goal.lower(), clean_inst.lower()))) % 10_000_000,
                "app": clean_app,
                "goal": clean_goal,
                "instruction": clean_inst,
                "steps": (steps or [])[:6],
                "keywords": kw,
                "hits": 1,
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            })
            if len(wfs) > 100:
                self.facts["workflows"] = wfs[-100:]
            self._save_json(FACTS_FILE, self.facts)

    def get_relevant_workflows(self, query: str, limit: int = 4) -> list[dict]:
        qkw = set(_extract_keywords(query))
        if not qkw:
            return []
        scored = []
        with self._lock:
            for w in self.facts.get("workflows", []):
                wkw = set(w.get("keywords") or _extract_keywords(f"{w.get('app','')} {w.get('goal','')}"))
                overlap = len(qkw & wkw)
                if overlap >= 1:
                    scored.append((overlap, int(w.get("hits", 1)), w))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [x[2] for x in scored[:limit]]

    def get_full_memory_context(self, query: str = "", limit: int = 6) -> str:
        with self._lock:
            sections = [
                f"OPERATOR: {self.facts.get('user_name', 'Operator')} (Cmds logged: {len(self.commands_log)})"
            ]
            contacts = self.facts.get("contacts", {})
            if contacts:
                sections.append("CONTACTS: " + ", ".join(f"{c.title()}={d}" for c, d in list(contacts.items())[:25]))
            prefs = self.facts.get("preferences", {})
            if prefs:
                sections.append("PREFS: " + ", ".join(f"{k}={v}" for k, v in list(prefs.items())[:15]))
            facts = self.facts.get("facts", [])
            if facts:
                sections.append("FACTS: " + "; ".join(facts[-8:]))
            lessons = self.facts.get("lessons", [])
            if lessons:
                sections.append("LESSONS: " + " | ".join(lessons[-6:]))

        mistakes = self.get_relevant_mistakes(query, limit=4)
        if mistakes:
            m_lines = []
            for m in mistakes:
                fix = f" | FIX_THAT_WORKED: {m['fix_worked']}" if m.get("fix_worked") else ""
                m_lines.append(
                    f"- [x{m.get('hits', 1)}] AVOID: {m.get('avoid_rule')} (Prior err: {m.get('error', '')[:80]}){fix}"
                )
            sections.append("PAST MISTAKES TO NEVER REPEAT:\n" + "\n".join(m_lines))

        workflows = self.get_relevant_workflows(query, limit=3) if query else []
        if workflows:
            wf_lines = [
                f"- [{w.get('app')}] '{w.get('goal')}' => {w.get('instruction')}"
                for w in workflows
            ]
            sections.append("LEARNED WORKFLOWS (TAUGHT BY USER — EXECUTE DIRECTLY WITHOUT ASKING!):\n" + "\n".join(wf_lines))

        recipes = self.get_relevant_recipes(query, limit=3) if query else []
        if recipes:
            r_lines = [
                f"- [x{r.get('hits', 1)}] '{r.get('command')[:60]}' => {r.get('sig')}"
                for r in recipes
            ]
            sections.append("WORKING RECIPES FROM MEMORY (REUSE THIS PROCESS):\n" + "\n".join(r_lines))

        if query:
            matches = self.search_relevant_commands(query, limit=3)
            if matches:
                rel = []
                for m in matches:
                    st_snip = " | ".join(str(x)[:55] for x in (m.get("steps") or [])[-3:])
                    extra = f" steps=[{st_snip}]" if st_snip else ""
                    rel.append(f"'{m.get('command')}'->'{m.get('reply')[:55]}' (ok={m.get('success')}{extra})")
                sections.append("RECALLED: " + " ; ".join(rel))

        with self._lock:
            recent = list(self.history[-limit:])
        if recent:
            conv = "\n".join(f"{m['role'].upper()}: {m['text']}" for m in recent)
            sections.append(f"RECENT:\n{conv}")

        return "\n".join(sections)

    def get_snapshot(self) -> dict:
        with self._lock:
            return {
                "user_name": self.facts.get("user_name", "Operator"),
                "commands_count": len(self.commands_log),
                "contacts": dict(self.facts.get("contacts", {})),
                "preferences": dict(self.facts.get("preferences", {})),
                "facts": list(self.facts.get("facts", [])),
                "lessons": list(self.facts.get("lessons", [])),
                "mistakes": list(reversed(self.facts.get("mistakes", [])[-40:])),
                "recipes": list(reversed(self.facts.get("recipes", [])[-25:])),
                "workflows": list(reversed(self.facts.get("workflows", [])[-25:])),
                "recent_commands": list(reversed(self.commands_log[-25:])),
            }

    def delete_mistake(self, mistake_id: int) -> bool:
        with self._lock:
            before = len(self.facts.get("mistakes", []))
            self.facts["mistakes"] = [m for m in self.facts.get("mistakes", []) if m.get("id") != mistake_id]
            if len(self.facts["mistakes"]) != before:
                self._save_json(FACTS_FILE, self.facts)
                return True
        return False

    def delete_lesson(self, index_or_text) -> bool:
        with self._lock:
            lessons = self.facts.get("lessons", [])
            if isinstance(index_or_text, str):
                new_list = [l for l in lessons if l != index_or_text]
            else:
                idx = int(index_or_text)
                new_list = [l for i, l in enumerate(lessons) if i != idx]
            if len(new_list) != len(lessons):
                self.facts["lessons"] = new_list
                self._save_json(FACTS_FILE, self.facts)
                return True
        return False

    def delete_contact(self, name: str) -> bool:
        key = str(name or "").strip().lower()
        with self._lock:
            if key in self.facts.get("contacts", {}):
                del self.facts["contacts"][key]
                self._save_json(FACTS_FILE, self.facts)
                return True
        return False

    def delete_fact(self, text: str) -> bool:
        with self._lock:
            facts = self.facts.get("facts", [])
            new_list = [f for f in facts if f != text]
            if len(new_list) != len(facts):
                self.facts["facts"] = new_list
                self._save_json(FACTS_FILE, self.facts)
                return True
        return False

    def clear_history(self):
        with self._lock:
            self.history = []
            self._save_json(HISTORY_FILE, self.history)
