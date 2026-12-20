import concurrent.futures
import json
import re
import threading
import time
from core.env_store import load_env_dict
from core.prompts import SYSTEM_PROMPT
from control.ui_reader import is_junk_ui_target

# Verified live blazing-fast models (with automatic discovery fallback if any retires!)
DEFAULT_GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.6-flash",
]

GROQ_MODELS = [
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-20b",
]

DEEPSEEK_MODELS = [
    "deepseek-chat",
]

HINDI_COMMAND_WORDS = {
    "kya", "kaise", "kaisa", "kaisi", "kholo", "khol", "karo", "karna", "band",
    "chalo", "chalao", "bhej", "bhejo", "batao", "bata", "sunao", "likho", "dekho", "dekh",
    "bhai", "yaar", "haan", "nahi", "hoon", "hai", "raha", "rahi", "rahe", "mera", "meri",
    "mere", "tum", "aap", "mujhe", "humne", "maine", "dijiye", "kijiye", "thoda", "mast",
    "badhiya", "abhi", "phir", "fir", "aur", "liye", "toh", "kaun", "kab", "kyun", "kahan",
    "accha", "acha", "suno", "samajh", "aaya", "gaya", "karunga", "karke", "upar", "niche", "dabao",
    "isko", "ise", "yeh", "dikha", "awaz", "aawaz", "bataiye", "rakho", "lagao",
}


def detect_command_language(user_request: str) -> str:
    req = (user_request or "").strip()
    if not req:
        return "ENGLISH"
    for ch in req:
        if "\u0900" <= ch <= "\u097F":
            return "HINDI"
    words = [w.lower() for w in re.findall(r"\b[a-zA-Z]+\b", req)]
    if any(w in HINDI_COMMAND_WORDS for w in words):
        return "HINDI"
    return "ENGLISH"


def needs_screen_image(user_request: str, step_log: str = "", last_visual_age_sec: float = 999.0) -> bool:
    """Only capture/upload a screenshot when the user truly asks about screen contents or Step 2+ GUI clicks."""
    if step_log and step_log.strip():
        low_log = step_log.lower()
        # Skip expensive 2-4s Gemini Vision uploads after non-visual/verified automation actions!
        if any(k in low_log for k in ("playing youtube video", "sent message '", "sent xovix voice", "live xovix voice message", "started voice call", "started video call", "opened phone link dialer", "spoke '")):
            return False
        if any(w in low_log for w in (
            "opened web url", "navigated current browser", "focused existing",
            "system volume", "system audio", "reminder", "blocked:",
            "missing_app:", "inspect_apps", "launched ", "opened ", "focused open ",
        )):
            # Still attach vision if the user explicitly asked to click/message/read inside that app
            req_l = (user_request or "").lower()
            if not any(v in req_l for v in ("click", "message", "msg", "dm", "call", "screen", "read", "error", "play")):
                return False
        return True
    req = (user_request or "").lower().strip()
    # Skip slow Step 1 screenshot upload for deterministic automations (WhatsApp/Telegram/Discord/YouTube/calls)!
    auto_cues = ("send ", "message ", "msg ", "voice message", "voice note", "call ", "play youtube", "hindi songs", "youtube", "remind ", "schedule ")
    if any(c in req for c in auto_cues) and not any(v in req for v in ("look at", "see my", "read this", "screenshot", "error on", "this chat", "this page")):
        return False
    visual_phrases = (
        "screen", "look at", "see my", "able to see", "can you see", "see on", "see this", "see that",
        "read this", "read the", "read it", "what is on", "what's on", "analyze", "pdf", "page",
        "front page", "picture", "photo", "open it", "close this", "this chat", "that chat", "this video",
        "play it", "click", "double click", "right click", "select ", "hover", "button", "icon",
        "left side", "right side", "top bar", "sidebar", "menu", "archived", "archive",
        "channel", "chat", "inbox", "settings", "this one", "that one", "follow this",
        "solve this error", "fix this error", "error on", "bug on", "explain this",
        "what is this", "what's this", "screenshot", "dekho", "dekh ke", "dikha",
        "kya dikh", "kya likha", "there is a", "click on",
    )
    return any(p in req for p in visual_phrases)


def needs_system_telemetry(user_request: str, step_log: str = "") -> bool:
    if step_log and step_log.strip():
        return True
    req = (user_request or "").lower()
    os_words = (
        "screen", "look", "see", "read", "tab", "window", "close", "click", "open",
        "search", "whatsapp", "telegram", "discord", "instagram", "spotify", "youtube",
        "chrome", "brave", "notepad", "vscode", "code", "type", "find", "minimize",
        "maximize", "snap", "scroll", "press", "inspect", "check", "missing", "installed",
        "download", "install", "dekho", "dekh", "band", "chalao", "kholo", "khol", "likho",
        "daba", "dabao", "bhejo", "bhej", "send", "message", "msg", "chat", "play", "sunao",
        "shutdown", "file", "save", "volume", "sound", "audio", "mute", "unmute", "speaker",
        "mic", "brightness", "dim", "awaz", "aawaz", "kam", "zyada", "jyada", "badhao",
        "ghatao", "chup", "pause", "resume", "next", "previous", "song", "gana", "battery",
        "error", "solve", "fix", "remind", "schedule", "app", "theme", "avatar",
    )
    if len(req.split()) <= 3:
        # Still provide MATCHED_INSTALLED_APPS for short app names like "SK Launcher" or "Open Discord"
        return True
    return any(re.search(rf"\b{re.escape(w)}\b", req) for w in os_words)


def sanitize_bilingual_repetition(text: str) -> str:
    if not text:
        return ""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?।])\s+", text.strip()) if s.strip()]
    if len(sentences) <= 1:
        return text.strip()
    s1, s2 = sentences[0].lower(), sentences[1].lower()
    for eng, hin in (("open", "khol"), ("done", "ho gaya"), ("done", "kar diya"), ("closed", "band"), ("sent", "bhej")):
        if (eng in s1 and hin in s2) or (hin in s1 and eng in s2):
            return sentences[0]
    return text.strip()


TONE_PROFILES = {
    "short": (
        "SHORT & DIRECT — ULTRA-CONCISE: reply in 1 tiny sentence (max 6-8 words). "
        "State only the direct fact/action. ZERO greetings, ZERO small talk, ZERO slang, ZERO fluff.",
        0.20,
    ),
    "casual": (
        "CASUAL & FRIENDLY — talk like a chill, warm close friend/buddy. "
        "Use natural contractions (gonna, gotcha, yeah, nah), relaxed everyday energy, light humor when chatting, 1-2 lively sentences. Never formal or robotic.",
        0.65,
    ),
    "natural": (
        "NATURAL & POLITE — calm, clear, composed, respectful everyday assistant. "
        "Balanced neutral tone (no slang, no hype, no bro talk), 1-2 neat sentences.",
        0.35,
    ),
}


def get_tone_profile(tone_pref: str) -> tuple[str, str, float]:
    key = (tone_pref or "natural").strip().lower()
    if key not in TONE_PROFILES:
        key = "natural"
    desc, temp = TONE_PROFILES[key]
    return key, desc, temp


def _apply_short_trim(reply: str, tone_key: str) -> str:
    if tone_key != "short" or not reply:
        return reply
    s = reply.strip()
    if s.lower().startswith(("failed", "error", "that step failed", "scheduled:", "no active")):
        return s
    parts = [p.strip() for p in re.split(r"(?<=[.!?।])\s+", s) if p.strip()]
    if parts:
        first = parts[0]
        words = first.split()
        if len(words) <= 12:
            return first
        return " ".join(words[:10]).rstrip(",;:-") + "."
    return s


class XovixBrain:
    def __init__(self, on_notice=None):
        self._lock = threading.RLock()
        self.on_notice = on_notice
        self._notice_cooldowns: dict[str, float] = {}
        self._gemini_cooldowns: dict[str, float] = {}
        self._groq_cooldowns: dict[str, float] = {}
        self._deepseek_cooldowns: dict[str, float] = {}

        self._gemini_client = None
        self._gemini_key_cached = ""
        self._discovered_gemini_models: list[str] = []

        self._groq_client = None
        self._groq_key_cached = ""
        self._discovered_groq_models: list[str] = []

        self._deepseek_client = None
        self._deepseek_key_cached = ""

        self.last_engine_used = "READY"
        self.last_error = ""

    def _emit_notice(self, key: str, title: str, message: str, cooldown: float = 120.0):
        if not self.on_notice:
            return
        now = time.time()
        if now < self._notice_cooldowns.get(key, 0.0):
            return
        self._notice_cooldowns[key] = now + cooldown
        try:
            self.on_notice(title, message)
        except Exception:
            pass

    def get_thinking_tier(self) -> str:
        env = load_env_dict()
        n = sum(1 for k in ("GEMINI_API_KEY", "GROQ_API_KEY", "DEEPSEEK_API_KEY") if len(env.get(k, "").strip()) >= 12)
        if n >= 3:
            return "GENIUS 3-API"
        if n == 2:
            return "DUAL 2-API"
        return "SINGLE" if n == 1 else "NO KEY"

    @staticmethod
    def _is_complex_task(user_request: str, step_log: str, attach_image: bool) -> bool:
        """Uses full 3-API Genius Council on hard/multi-step/GUI/error/retry tasks; keeps simple commands instant!"""
        if attach_image or (step_log and step_log.strip()):
            return True
        low = (user_request or "").lower()
        words = low.split()
        if len(words) >= 9:
            return True
        hard_words = (
            " and ", " then ", " aur ", " phir ", " fir ", "error", "fix", "solve", "bug",
            "debug", "code", "script", "archived", "message", "dm ", "call ", "email", "mail",
            "schedule", "remind", "analyze", "compare", "explain", "why ", "how ", "plan",
            "workflow", "multi", "wrong", "not working", "instead", "search and play",
        )
        return any(w in low for w in hard_words)

    def _synthesize_council(
        self,
        primary: dict,
        reviewers: list[dict],
        has_img: bool,
        ui_map: str = "",
        user_request: str = "",
        fg_win: str = "",
    ) -> dict:
        """Genius multi-API synthesis: rewards grounded plans, wrong-window switches, and play_youtube; blocks junk clicks!"""
        if not reviewers:
            return primary

        req_l = (user_request or "").lower()
        fg_l = (fg_win or "").lower()
        wants_play = any(re.search(rf"\b{w}\b", req_l) for w in ("play", "chalao", "sunao"))
        wants_msg = any(re.search(rf"\b{w}\b", req_l) for w in ("message", "msg", "dm", "send", "text", "bhej", "bhejo"))
        target_app_hints = [a for a in ("whatsapp", "discord", "telegram", "youtube", "spotify", "gmail", "outlook", "brave", "chrome", "notepad", "vscode") if a in req_l]
        wrong_fg = bool(target_app_hints) and not any(a in fg_l for a in target_app_hints)

        def _act_name(d: dict) -> str:
            return str((d.get("action") or {}).get("action", "none")).lower().strip()

        def _all_acts(d: dict) -> list[dict]:
            acts = []
            if isinstance(d.get("action"), dict) and str(d["action"].get("action", "none")).lower() not in ("", "none"):
                acts.append(d["action"])
            if isinstance(d.get("steps"), list):
                acts.extend([s for s in d["steps"] if isinstance(s, dict)])
            return acts

        def _score_plan(d: dict) -> float:
            score = 0.0
            act = d.get("action") or {}
            an = _act_name(d)
            all_a = _all_acts(d)
            all_names = [str(a.get("action", "")).lower().strip() for a in all_a]

            if d.get("_vision_used"):
                score += 2.2
            if str(d.get("analysis") or "").strip():
                score += 0.9
            if isinstance(d.get("plan"), list) and len(d["plan"]) >= 1:
                score += 0.7
            if str(d.get("verify") or "").strip():
                score += 0.4

            # Strong reward for instant verified Hub automations over slow manual multi-step clicks!
            if any(n in ("send_chat_message", "send_voice_message", "place_call", "speak_on_call") for n in all_names):
                score += 4.5
            # Strong reward for direct YouTube playback vs search-page stall
            if wants_play and "play_youtube" in all_names:
                score += 4.2
            if wants_play and any(a.get("action", "").lower() == "open_url" and "youtube.com/results" in str(a.get("url", "")).lower() for a in all_a):
                score -= 3.2

            # Penalize bogus/unrelated UI clicks like "Subtitles/closed captions unavailable"
            for a in all_a:
                if str(a.get("action", "")).lower() in ("click_element", "double_click_element", "click_ui"):
                    tgt = str(a.get("target", "")).strip()
                    if is_junk_ui_target(tgt, user_request):
                        score -= 6.0
                    elif ui_map and tgt and tgt.lower() in ui_map.lower():
                        score += 3.2
                    else:
                        score += 1.2

            # Reward switching to the requested app when the wrong app/section is foreground!
            if wrong_fg and any(n in ("open_app", "focus_window", "play_youtube") for n in all_names):
                score += 2.5
            elif an == "open_app" and act.get("target"):
                score += 1.6

            # Penalize blind message send with enter=true when wrong app is foreground or no search/verify step
            if wants_msg and wrong_fg and any(str(a.get("action", "")).lower() == "type" and a.get("enter") for a in all_a):
                score -= 3.5

            if an == "open_url" and "google.com/search" in str(act.get("url", "")).lower():
                score -= 1.5
            if isinstance(d.get("remember"), dict) and d["remember"].get("value"):
                score += 0.4
            if isinstance(d.get("steps"), list) and d["steps"]:
                score += 0.3
            if d.get("needs_user_help"):
                score += 0.2
            # Reward consensus across independent engines (skip bogus "none" consensus)
            for other in reviewers + [primary]:
                if other is not d and _act_name(other) == an and an not in ("", "none"):
                    score += 0.8
            return score

        all_cands = [primary] + reviewers
        winner = max(all_cands, key=_score_plan)
        merged = dict(winner)
        # Merge richest analysis/plan/verify/remember from any engine
        for fld in ("analysis", "verify"):
            if not str(merged.get(fld) or "").strip():
                for cand in all_cands:
                    if str(cand.get(fld) or "").strip():
                        merged[fld] = cand[fld]
                        break
        if not (isinstance(merged.get("plan"), list) and merged["plan"]):
            for cand in all_cands:
                if isinstance(cand.get("plan"), list) and cand["plan"]:
                    merged["plan"] = cand["plan"]
                    break
        if not (isinstance(merged.get("remember"), dict) and merged["remember"].get("value")):
            for cand in all_cands:
                rem = cand.get("remember")
                if isinstance(rem, dict) and rem.get("key") and rem.get("value"):
                    merged["remember"] = rem
                    break
        merged["_vision_used"] = any(bool(c.get("_vision_used")) for c in all_cands)
        used_provs = []
        for c in all_cands:
            eng_tag = str(c.get("_engine", "")).split(" ", 1)[0]
            if eng_tag and eng_tag not in used_provs:
                used_provs.append(eng_tag)
        merged["_engine"] = f"GENIUS {len(used_provs)}-API ({'+'.join(used_provs)})"
        self.last_engine_used = merged["_engine"]
        return merged

    def _get_gemini_client(self, key: str):
        with self._lock:
            if self._gemini_client is None or self._gemini_key_cached != key:
                from google import genai
                from google.genai import types
                self._gemini_client = genai.Client(
                    api_key=key,
                    http_options=types.HttpOptions(
                        client_args={"timeout": 10.0},
                        retry_options=types.HttpRetryOptions(attempts=1),
                    ),
                )
                self._gemini_key_cached = key
                self._discovered_gemini_models = []
            return self._gemini_client

    def _get_groq_client(self, key: str):
        with self._lock:
            if self._groq_client is None or self._groq_key_cached != key:
                from openai import OpenAI
                self._groq_client = OpenAI(
                    api_key=key,
                    base_url="https://api.groq.com/openai/v1",
                    timeout=7.5,
                    max_retries=0,
                )
                self._groq_key_cached = key
                self._discovered_groq_models = []
            return self._groq_client

    def _get_deepseek_client(self, key: str):
        with self._lock:
            if self._deepseek_client is None or self._deepseek_key_cached != key:
                from openai import OpenAI
                self._deepseek_client = OpenAI(
                    api_key=key,
                    base_url="https://api.deepseek.com",
                    timeout=8.5,
                    max_retries=0,
                )
                self._deepseek_key_cached = key
            return self._deepseek_client

    def _discover_gemini_models(self, client) -> list[str]:
        with self._lock:
            if self._discovered_gemini_models:
                return list(self._discovered_gemini_models)
        found = []
        try:
            for m in client.models.list():
                name = str(getattr(m, "name", "") or "").replace("models/", "")
                if not name or any(b in name for b in ("embedding", "tts", "imagen", "veo", "audio", "live", "native", "thinking")):
                    continue
                if "gemini" in name and "flash" in name:
                    found.append(name)
        except Exception:
            pass
        found.sort(key=lambda s: (0 if "flash-lite" in s else 1, s), reverse=True)
        with self._lock:
            self._discovered_gemini_models = found[:8]
        return found[:8]

    def _discover_groq_models(self, client) -> list[str]:
        with self._lock:
            if self._discovered_groq_models:
                return list(self._discovered_groq_models)
        found = []
        try:
            for m in getattr(client.models.list(), "data", []) or []:
                mid = str(getattr(m, "id", "") or "")
                if mid and not any(b in mid.lower() for b in ("whisper", "guard", "tts", "embed", "playai", "orpheus")):
                    found.append(mid)
        except Exception:
            pass
        # Sort discovered Groq models with smartest/fastest gpt-oss-120b first
        found.sort(key=lambda s: (0 if "120b" in s.lower() else (1 if "qwen" in s.lower() else 2), s))
        with self._lock:
            self._discovered_groq_models = found[:6]
        return found[:6]

    def _parse_json(self, raw_text: str) -> dict:
        text = (raw_text or "").strip()
        if "```" in text:
            m = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
            text = m.group(1).strip() if m else text.replace("```json", "").replace("```", "").strip()
        if not text.startswith("{"):
            m = re.search(r"(\{[\s\S]*\})", text)
            if m:
                text = m.group(1).strip()
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                raw_reply = parsed.get("reply") or parsed.get("thought") or "Done."
                parsed["reply"] = sanitize_bilingual_repetition(str(raw_reply))
                if isinstance(parsed.get("action"), str) and parsed["action"].strip():
                    parsed["action"] = {"action": parsed["action"].strip()}
                elif not isinstance(parsed.get("action"), dict):
                    parsed["action"] = {"action": "none"}
                if not isinstance(parsed.get("steps"), list):
                    parsed["steps"] = []
                if not isinstance(parsed.get("plan"), list):
                    parsed["plan"] = [str(parsed["plan"])] if parsed.get("plan") else []
                parsed["analysis"] = str(parsed.get("analysis") or "").strip()
                parsed["verify"] = str(parsed.get("verify") or "").strip()
                # Normalize alternate target key names from LLMs
                for item in [parsed["action"]] + [x for x in parsed["steps"] if isinstance(x, dict)]:
                    if not item.get("target"):
                        for alt in ("app", "name", "window", "application", "program"):
                            if item.get(alt):
                                item["target"] = item[alt]
                                break
                if "done" not in parsed:
                    act_type = str(parsed["action"].get("action", "none")).lower().strip()
                    parsed["done"] = (act_type in ("none", "", "stop")) and len(parsed["steps"]) == 0
                return parsed
        except Exception:
            pass
        raw_clean = (raw_text or "").strip()
        if raw_clean.startswith("{"):
            rm = re.search(r'"reply"\s*:\s*"((?:\\.|[^"\\])*)"', raw_clean)
            if rm:
                try:
                    extracted = json.loads(f'"{rm.group(1)}"')
                except Exception:
                    extracted = rm.group(1)
                return {
                    "thought": "Recovered reply from truncated JSON",
                    "done": True,
                    "reply": sanitize_bilingual_repetition(str(extracted)),
                    "action": {"action": "none"},
                    "steps": [],
                }
        return {
            "thought": "Text response fallback",
            "done": True,
            "reply": sanitize_bilingual_repetition(raw_clean if raw_clean and not raw_clean.startswith("{") else "Hey, I'm here — tell me again?"),
            "action": {"action": "none"},
            "steps": [],
        }

    def _call_gemini(self, prompt_text: str, screenshot_bytes: bytes, gemini_key: str, attach_image: bool, user_model: str = "", temperature: float = 0.35) -> dict | None:
        from google.genai import types
        try:
            client = self._get_gemini_client(gemini_key)
        except Exception as e:
            self.last_error = f"Gemini init error: {e}"
            return None

        contents = []
        has_img = bool(attach_image and screenshot_bytes and len(screenshot_bytes) > 100)
        if has_img:
            contents.append(types.Part.from_bytes(data=screenshot_bytes, mime_type="image/jpeg"))
        contents.append(prompt_text)

        candidates = ([user_model] if user_model else []) + [
            m for m in DEFAULT_GEMINI_MODELS + self._discovered_gemini_models if m and m != user_model
        ]
        safety = [
            types.SafetySetting(category="HARM_CATEGORY_HATE_SPEECH", threshold="BLOCK_ONLY_HIGH"),
            types.SafetySetting(category="HARM_CATEGORY_HARASSMENT", threshold="BLOCK_ONLY_HIGH"),
            types.SafetySetting(category="HARM_CATEGORY_SEXUALLY_EXPLICIT", threshold="BLOCK_ONLY_HIGH"),
            types.SafetySetting(category="HARM_CATEGORY_DANGEROUS_CONTENT", threshold="BLOCK_ONLY_HIGH"),
        ]

        tried_discovery = False
        idx = 0
        while idx < len(candidates):
            model_name = candidates[idx]
            idx += 1
            if time.time() < self._gemini_cooldowns.get(model_name, 0.0):
                continue
            try:
                cfg = types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    response_mime_type="application/json",
                    temperature=temperature,
                    safety_settings=safety,
                )
                resp = client.models.generate_content(model=model_name, contents=contents, config=cfg)
                if resp and resp.text:
                    self._gemini_cooldowns[model_name] = 0.0
                    res = self._parse_json(resp.text)
                    res["_vision_used"] = has_img
                    res["_engine"] = f"GEMINI ({model_name})"
                    self.last_engine_used = res["_engine"]
                    return res
            except Exception as e:
                err_msg = str(e)
                self.last_error = f"Gemini {model_name}: {err_msg[:110]}"
                print(f"[BRAIN] {self.last_error}")
                if "404" in err_msg or "NOT_FOUND" in err_msg:
                    self._gemini_cooldowns[model_name] = time.time() + 600.0
                    if not tried_discovery:
                        tried_discovery = True
                        for dm in self._discover_gemini_models(client):
                            if dm not in candidates:
                                candidates.append(dm)
                elif any(code in err_msg for code in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED", "timed out")):
                    self._gemini_cooldowns[model_name] = time.time() + 20.0
                elif any(code in err_msg for code in ("401", "403", "API_KEY_INVALID")):
                    self._gemini_cooldowns[model_name] = time.time() + 120.0
                    break
        return None

    def _call_groq(self, prompt_text: str, groq_key: str, user_model: str = "", temperature: float = 0.30) -> dict | None:
        try:
            client = self._get_groq_client(groq_key)
        except Exception as e:
            self.last_error = f"Groq init error: {e}"
            return None

        candidates = ([user_model] if user_model else []) + [
            m for m in GROQ_MODELS + self._discovered_groq_models if m and m != user_model
        ]
        tried_discovery = False
        idx = 0
        while idx < len(candidates):
            m = candidates[idx]
            idx += 1
            if time.time() < self._groq_cooldowns.get(m, 0.0):
                continue
            try:
                kwargs = {
                    "model": m,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": prompt_text},
                    ],
                    "temperature": temperature,
                    "max_tokens": 900 if "gpt-oss" in m.lower() else 560,
                }
                if "qwen" in m.lower():
                    kwargs["response_format"] = {"type": "json_object"}
                    kwargs["reasoning_effort"] = "low"
                elif "gpt-oss" in m.lower():
                    kwargs["reasoning_effort"] = "low"
                resp = client.chat.completions.create(**kwargs)
                if resp and resp.choices and resp.choices[0].message.content:
                    self._groq_cooldowns[m] = 0.0
                    res = self._parse_json(resp.choices[0].message.content)
                    res["_vision_used"] = False
                    res["_engine"] = f"GROQ ({m})"
                    self.last_engine_used = res["_engine"]
                    return res
            except Exception as inner_e:
                err_s = str(inner_e)
                self.last_error = f"Groq {m}: {err_s[:110]}"
                print(f"[BRAIN] {self.last_error}")
                if "404" in err_s or "decommissioned" in err_s.lower() or "does not exist" in err_s.lower():
                    self._groq_cooldowns[m] = time.time() + 600.0
                    if not tried_discovery:
                        tried_discovery = True
                        for dm in self._discover_groq_models(client):
                            if dm not in candidates:
                                candidates.append(dm)
                elif "429" in err_s or "rate limit" in err_s.lower():
                    self._groq_cooldowns[m] = time.time() + 28.0
                elif "401" in err_s or "invalid_api_key" in err_s.lower():
                    self._groq_cooldowns[m] = time.time() + 120.0
                    break
        return None

    def _call_deepseek(self, prompt_text: str, deepseek_key: str, user_model: str = "", temperature: float = 0.35) -> dict | None:
        try:
            client = self._get_deepseek_client(deepseek_key)
        except Exception as e:
            self.last_error = f"DeepSeek init error: {e}"
            return None
        for m in ([user_model] if user_model else DEEPSEEK_MODELS):
            if time.time() < self._deepseek_cooldowns.get(m, 0.0):
                continue
            try:
                resp = client.chat.completions.create(
                    model=m,
                    messages=[
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": prompt_text},
                    ],
                    response_format={"type": "json_object"},
                    temperature=temperature,
                )
                if resp and resp.choices and resp.choices[0].message.content:
                    self._deepseek_cooldowns[m] = 0.0
                    res = self._parse_json(resp.choices[0].message.content)
                    res["_vision_used"] = False
                    res["_engine"] = f"DEEPSEEK ({m})"
                    self.last_engine_used = res["_engine"]
                    return res
            except Exception as e:
                err_s = str(e)
                self.last_error = f"DeepSeek {m}: {err_s[:110]}"
                if "402" in err_s or "insufficient balance" in err_s.lower():
                    self._deepseek_cooldowns[m] = time.time() + 900.0
                elif "429" in err_s:
                    self._deepseek_cooldowns[m] = time.time() + 20.0
                elif "401" in err_s:
                    self._deepseek_cooldowns[m] = time.time() + 120.0
        return None

    def think(
        self,
        user_request: str,
        memory_context: str,
        step_log: str,
        screenshot_bytes: bytes,
        system_snapshot: str = "",
        attach_image: bool | None = None,
        last_visual_age_sec: float = 999.0,
        ui_map: str = "",
        active_plan: str = "",
        active_section: str = "",
        fg_win: str = "",
    ) -> dict:
        env = load_env_dict()
        provider = env.get("AI_PROVIDER", "auto").strip().lower()
        gemini_key = env.get("GEMINI_API_KEY", "").strip()
        deepseek_key = env.get("DEEPSEEK_API_KEY", "").strip()
        groq_key = env.get("GROQ_API_KEY", "").strip()
        tone_key, tone_desc, tone_temp = get_tone_profile(env.get("XOVIX_TONE", "natural"))

        lang = detect_command_language(user_request)
        lang_rule = (
            "HINDI (Reply naturally in Indian Hindi/Hinglish ONLY!)"
            if lang == "HINDI"
            else "ENGLISH (Reply naturally in pure everyday English ONLY — no Hindi words!)"
        )

        if attach_image is None:
            attach_image = needs_screen_image(user_request, step_log, last_visual_age_sec)

        has_img = bool(attach_image and screenshot_bytes and len(screenshot_bytes) > 100)
        vision_tag = "[LIVE SCREENSHOT ATTACHED]" if has_img else "[TEXT ONLY]"

        sec_block = f"\nACTIVE_SECTION: {active_section}" if active_section else ""
        plan_block = f"\n\n=== ACTIVE PLAN (FOLLOW TO COMPLETION!) ===\n{active_plan}" if active_plan else ""
        ui_block = f"\n\n=== LIVE UI ELEMENTS ===\n{ui_map}" if ui_map else ""
        prompt_text = (
            f"=== MEMORY ===\n{memory_context}\n\n"
            f"=== PC ===\n{system_snapshot or 'None'}{sec_block}{ui_block}{plan_block}\n\n"
            f"=== DONE SO FAR ===\n{step_log or 'None (Step 1 — analyze FG_WIN & ACTIVE_SECTION FIRST before acting!)'}\n\n"
            f"=== USER ({vision_tag}) ===\n{user_request}\n\n"
            f"[LANG]: {lang_rule}\n"
            f"[STRICT TALKING STYLE — {tone_key.upper()}]: {tone_desc}\n"
            "Output ONE valid JSON object."
        )
        text_fallback_prompt = prompt_text + (
            "\n[NO IMAGE]: Never guess click(x,y); prefer click_element using LIVE UI ELEMENTS, focus_window, open_url, hotkeys, or action='request_vision'."
            if attach_image else ""
        )

        order: list[str] = []
        if has_img:
            if provider == "gemini" and gemini_key:
                order.append("gemini")
            elif provider in ("groq", "deepseek") and gemini_key:
                # Only Gemini reads screenshots; still put Gemini first for vision accuracy
                order.append("gemini")
            for p, k in (("gemini", gemini_key), ("groq", groq_key), ("deepseek", deepseek_key)):
                if k and p not in order:
                    order.append(p)
        else:
            if provider == "gemini" and gemini_key:
                order.append("gemini")
            elif provider == "deepseek" and deepseek_key:
                order.append("deepseek")
            elif provider == "groq" and groq_key:
                order.append("groq")
            for p, k in (("groq", groq_key), ("gemini", gemini_key), ("deepseek", deepseek_key)):
                if k and p not in order:
                    order.append(p)

        def _invoke(eng_name: str) -> dict | None:
            if eng_name == "gemini":
                return self._call_gemini(prompt_text, screenshot_bytes, gemini_key, has_img, env.get("GEMINI_MODEL", ""), temperature=tone_temp)
            if eng_name == "groq":
                return self._call_groq(text_fallback_prompt, groq_key, env.get("GROQ_MODEL", ""), temperature=tone_temp)
            return self._call_deepseek(text_fallback_prompt, deepseek_key, env.get("DEEPSEEK_MODEL", ""), temperature=tone_temp)

        # Use full Council on Step 1 of complex/multi-step tasks AND after any failure/critic rejection/retry!
        is_retry_or_fail = bool(step_log) and any(k in step_log.lower() for k in ("failed", "screen_unchanged", "validation", "auto-retry", "blocked_premature", "blocked_junk", "critic rejected"))
        run_council = len(order) >= 2 and provider == "auto" and self._is_complex_task(user_request, step_log, has_img) and (not step_log or is_retry_or_fail)
        if run_council:
            # Skip engines currently in cooldown so we don't even spawn pointless threads
            now_ts = time.time()
            active_order = [
                eng for eng in order
                if not (
                    (eng == "deepseek" and all(now_ts < self._deepseek_cooldowns.get(m, 0.0) for m in DEEPSEEK_MODELS))
                    or (eng == "groq" and all(now_ts < self._groq_cooldowns.get(m, 0.0) for m in GROQ_MODELS))
                    or (eng == "gemini" and all(now_ts < self._gemini_cooldowns.get(m, 0.0) for m in DEFAULT_GEMINI_MODELS))
                )
            ] or order
            results: list[dict] = []
            pool = concurrent.futures.ThreadPoolExecutor(max_workers=len(active_order))
            try:
                futs = {pool.submit(_invoke, eng): eng for eng in active_order}
                pending = set(futs.keys())
                deadline = time.time() + 5.5
                grace_deadline = None
                while pending:
                    now_loop = time.time()
                    cap = min(deadline, grace_deadline) if grace_deadline else deadline
                    rem = cap - now_loop
                    if rem <= 0:
                        break
                    done_set, pending = concurrent.futures.wait(
                        pending, timeout=rem, return_when=concurrent.futures.FIRST_COMPLETED
                    )
                    for fut in done_set:
                        try:
                            r = fut.result()
                            if r:
                                results.append(r)
                        except Exception:
                            pass
                    if results and grace_deadline is None:
                        has_vis = any(bool(r.get("_vision_used")) for r in results)
                        # If we need vision and Gemini hasn't returned yet, give it up to 2.0s; otherwise 0.75s grace!
                        grace_deadline = time.time() + (2.0 if (has_img and not has_vis and "gemini" in active_order) else 0.75)
                    elif results and has_img and any(bool(r.get("_vision_used")) for r in results):
                        # Already have vision result + at least one reviewer or short wait
                        grace_deadline = min(grace_deadline, time.time() + 0.35) if grace_deadline else time.time() + 0.35
            finally:
                # Never block waiting on hung HTTP sockets!
                pool.shutdown(wait=False, cancel_futures=True)

            if results:
                primary = next((r for r in results if r.get("_vision_used")), results[0])
                reviewers = [r for r in results if r is not primary]
                out = self._synthesize_council(
                    primary,
                    reviewers,
                    has_img,
                    ui_map=ui_map,
                    user_request=user_request,
                    fg_win=fg_win,
                )
                if out.get("done") and out.get("reply"):
                    out["reply"] = _apply_short_trim(str(out["reply"]), tone_key)
                return out

        primary_err = ""
        for idx_eng, eng in enumerate(order):
            res = _invoke(eng)
            if res:
                if idx_eng > 0 and provider != "auto" and not has_img:
                    err_show = (primary_err or self.last_error)[:95]
                    self._emit_notice(
                        f"fb_{provider}",
                        f"{provider.upper()} Fallback",
                        f"{provider.upper()} unavailable ({err_show}) — answered via {eng.upper()}.",
                        cooldown=120.0,
                    )
                if res.get("done") and res.get("reply"):
                    res["reply"] = _apply_short_trim(str(res["reply"]), tone_key)
                return res
            if idx_eng == 0:
                primary_err = self.last_error

        return {
            "thought": f"All engines failed ({self.last_error})",
            "done": True,
            "reply": (
                "I couldn't reach any AI server right now. Check your internet or API keys in Settings."
                if lang == "ENGLISH"
                else "Abhi AI server respond nahi kar raha. Settings mein API keys ya internet check karo."
            ),
            "action": {"action": "none"},
            "steps": [],
            "_vision_used": False,
        }

    def build_failure_reflection(self, command: str, failed_action: str, error: str) -> dict:
        err_l = (error or "").lower()
        act_l = (failed_action or "").lower()
        if "blocked" in err_l:
            rule = f"User disabled AI access for that app — never try to touch it unless they re-enable it."
        elif "protected xovix" in err_l:
            rule = "Never send close_window (Alt+F4) to XOVIX itself."
        elif "timed out" in err_l or "recursive scan" in err_l:
            rule = "Never run broad recursive USERPROFILE scans; inspect screen or exact path instead."
        elif "blind screen click" in err_l:
            rule = "Capture live screenshot via Gemini before attempting click(x,y)."
        elif "screen_unchanged" in err_l:
            rule = f"'{act_l}' left screen unchanged — use keyboard shortcut or focus_window instead."
        else:
            rule = f"After '{act_l}' failed ({error[:80]}), avoid repeating it blindly."
        return {"action": failed_action, "error": error[:200], "root_cause": error[:160], "avoid_rule": rule}

    def verify_goal_completion(
        self,
        user_request: str,
        step_log: str,
        fg_win: str = "",
        active_section: str = "",
        ui_map: str = "",
    ) -> dict:
        """Fast Critic Gate (~0.35s) checks if the user's real goal is genuinely finished — stops fake 'done' replies!"""
        env = load_env_dict()
        groq_key = env.get("GROQ_API_KEY", "").strip()
        gemini_key = env.get("GEMINI_API_KEY", "").strip()
        sys_msg = (
            "You are a STRICT task-completion verifier for an autonomous Windows AI agent. "
            "Given USER_GOAL, EXECUTED_STEPS, ACTIVE_WINDOW, ACTIVE_SECTION, and UI_ELEMENTS, decide if EVERY part of USER_GOAL is genuinely completed (not merely searched, focused, opened without acting, or clicked on an unrelated button like Subtitles/Captions/Mute). "
            "Return ONLY valid JSON: {\"complete\": true/false, \"reason\": \"short proof or missing step\", \"next_hint\": \"concrete next action if false\"}"
        )
        user_msg = (
            f"USER_GOAL: {user_request}\n"
            f"ACTIVE_WINDOW: {fg_win or 'Unknown'}\n"
            f"ACTIVE_SECTION: {active_section or 'Unknown'}\n"
            f"EXECUTED_STEPS:\n{step_log[-1800:]}\n"
            f"UI_ELEMENTS:\n{(ui_map or '')[:600]}"
        )
        raw_txt = ""
        if groq_key:
            client = None
            try:
                client = self._get_groq_client(groq_key)
            except Exception as e:
                print(f"[CRITIC GROQ NOTE] {str(e)[:80]}")
            if client is not None:
                for m in GROQ_MODELS:
                    if time.time() < self._groq_cooldowns.get(m, 0.0):
                        continue
                    try:
                        kwargs = {
                            "model": m,
                            "messages": [{"role": "system", "content": sys_msg}, {"role": "user", "content": user_msg}],
                            "temperature": 0.0,
                            "max_tokens": 220,
                        }
                        if "qwen" in m.lower():
                            kwargs["response_format"] = {"type": "json_object"}
                            kwargs["reasoning_effort"] = "low"
                        elif "gpt-oss" in m.lower():
                            kwargs["reasoning_effort"] = "low"
                        r = client.chat.completions.create(**kwargs)
                        if r and r.choices and r.choices[0].message.content:
                            raw_txt = r.choices[0].message.content
                            break
                    except Exception as e:
                        es = str(e)
                        if "429" in es or "rate limit" in es.lower():
                            self._groq_cooldowns[m] = time.time() + 28.0
                        print(f"[CRITIC GROQ {m}] {es[:70]}")
        if not raw_txt and gemini_key:
            try:
                from google.genai import types
                client = self._get_gemini_client(gemini_key)
                for m in DEFAULT_GEMINI_MODELS[:2]:
                    if time.time() < self._gemini_cooldowns.get(m, 0.0):
                        continue
                    cfg = types.GenerateContentConfig(
                        system_instruction=sys_msg,
                        response_mime_type="application/json",
                        temperature=0.0,
                    )
                    r = client.models.generate_content(model=m, contents=[user_msg], config=cfg)
                    if r and r.text:
                        raw_txt = r.text
                        break
            except Exception as e:
                print(f"[CRITIC GEMINI NOTE] {str(e)[:80]}")
        if not raw_txt:
            return {"complete": True, "reason": "Verifier unavailable", "next_hint": ""}
        try:
            m = re.search(r"(\{[\s\S]*\})", raw_txt)
            obj = json.loads(m.group(1) if m else raw_txt)
            if isinstance(obj, dict) and "complete" in obj:
                return {
                    "complete": bool(obj.get("complete")),
                    "reason": str(obj.get("reason") or "")[:160],
                    "next_hint": str(obj.get("next_hint") or "")[:160],
                }
        except Exception:
            pass
        return {"complete": True, "reason": "", "next_hint": ""}
