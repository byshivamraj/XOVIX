import json
import os
import re
import time
from dotenv import load_dotenv
from core.paths import get_env_path
from core.prompts import SYSTEM_PROMPT

# Active Gemini vision models (ordered fast-first with automatic failover)
DEFAULT_GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
]

# Ultra-fast Groq LPU model
GROQ_MODELS = [
    "qwen/qwen3.8-27b",
]

# Uncensored / adult / casual roast triggers routed via Groq cleanly
UNRESTRICTED_KEYWORDS = {
    "18+", "adult", "nsfw", "gaali", "curse", "swear", "bad word", "roast",
    "fuck", "shit", "bitch", "ass", "dick", "pussy", "bastard", "cunt", "damn",
    "bhenchod", "madarchod", "chutiya", "gand", "lund", "choot", "bhosdike", "harami", "kutta"
}

# Distinct Hindi/Hinglish words (strictly whole-word matched so English never false-triggers)
HINDI_COMMAND_WORDS = {
    "kya", "kaise", "kaisa", "kaisi", "kholo", "khol", "karo", "karna", "band",
    "chalo", "chalao", "bhej", "bhejo", "batao", "bata", "sunao", "likho", "dekho", "dekh",
    "bhai", "yaar", "haan", "nahi", "hoon", "hai", "raha", "rahi", "rahe", "mera", "meri",
    "mere", "tum", "aap", "mujhe", "humne", "maine", "dijiye", "kijiye", "thoda", "mast",
    "badhiya", "abhi", "phir", "fir", "aur", "liye", "toh", "kaun", "kab", "kyun", "kahan",
    "accha", "acha", "suno", "samajh", "aaya", "gaya", "karunga", "karke", "upar", "niche", "dabao"
}


def detect_command_language(user_request: str) -> str:
    """Accurately classifies current command as HINDI or ENGLISH per turn."""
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


def is_unrestricted_request(user_request: str) -> bool:
    req = (user_request or "").lower()
    for kw in UNRESTRICTED_KEYWORDS:
        if re.search(rf"\b{re.escape(kw)}\b", req):
            return True
    return False


def is_instant_hotkey_command(user_request: str, step_log: str) -> bool:
    """Single-step mechanical hotkeys need zero slow screenshot upload."""
    if step_log and step_log.strip():
        return False
    req = (user_request or "").lower().strip()
    # Compound commands with conjunctions are NOT single instant hotkeys
    if any(c in req for c in (" and ", " aur ", " then ", " fir ", " phir ", " after ", "&")):
        return False
    instant_patterns = (
        "scroll down", "scroll up", "page down", "page up",
        "minimize all", "show desktop", "close tab", "close this tab",
        "close window", "close app", "volume up", "volume down", "mute", "unmute"
    )
    return any(p in req for p in instant_patterns)


def needs_screen_vision(user_request: str, step_log: str) -> bool:
    if step_log and step_log.strip():
        return True
    if is_instant_hotkey_command(user_request, step_log):
        return False
    req = (user_request or "").lower()
    screen_keywords = (
        "screen", "look", "see", "read", "tab", "window", "close", "click",
        "open", "search", "whatsapp", "telegram", "discord", "instagram", "spotify",
        "youtube", "chrome", "brave", "notepad", "vscode", "code", "type", "find",
        "minimize", "scroll", "press", "inspect", "check", "missing", "installed",
        "download", "install", "dekho", "dekh", "band", "chalao", "kholo", "khol",
        "likho", "daba", "dabao", "bhejo", "bhej", "send", "message", "msg", "chat",
        "play", "sunao", "shutdown", "file", "save", "and", "aur", "then", "fir", "phir"
    )
    return any(re.search(rf"\b{re.escape(w)}\b", req) for w in screen_keywords)


def sanitize_bilingual_repetition(text: str) -> str:
    """Removes accidental bilingual echoes like 'Opened Notepad. Notepad khol diya hai.'"""
    if not text:
        return ""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?।])\s+", text.strip()) if s.strip()]
    if len(sentences) <= 1:
        return text.strip()

    s1 = sentences[0].lower()
    s2 = sentences[1].lower()
    echo_pairs = [
        ("open", "khol"), ("done", "ho gaya"), ("done", "kar diya"),
        ("closed", "band"), ("sent", "bhej"), ("playing", "chala"), ("scrolled", "scroll"),
    ]
    for eng, hin in echo_pairs:
        if (eng in s1 and hin in s2) or (hin in s1 and eng in s2):
            return sentences[0]
    return text.strip()


class DiabloBrain:
    def __init__(self):
        self._gemini_cooldown_until = 0.0

    def _load_env(self):
        env_file = get_env_path()
        if os.path.exists(env_file):
            load_dotenv(env_file, override=True)
        provider = os.getenv("AI_PROVIDER", "gemini").strip().lower()
        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        deepseek_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
        groq_key = os.getenv("GROQ_API_KEY", "").strip()
        return provider, gemini_key, deepseek_key, groq_key

    def _parse_json(self, raw_text: str) -> dict:
        text = (raw_text or "").strip()
        if "```" in text:
            match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
            if match:
                text = match.group(1).strip()
            else:
                text = text.replace("```json", "").replace("```", "").strip()

        if not text.startswith("{"):
            match = re.search(r"(\{[\s\S]*\})", text)
            if match:
                text = match.group(1).strip()

        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                raw_reply = parsed.get("reply") or parsed.get("thought") or "Understood."
                parsed["reply"] = sanitize_bilingual_repetition(str(raw_reply))
                if not isinstance(parsed.get("action"), dict):
                    parsed["action"] = {"action": "none"}
                if not isinstance(parsed.get("steps"), list):
                    parsed["steps"] = []
                if "done" not in parsed:
                    act_type = str(parsed["action"].get("action", "none")).lower().strip()
                    parsed["done"] = (act_type in ("none", "", "stop")) and len(parsed["steps"]) == 0
                return parsed
        except Exception:
            pass

        clean_fallback = sanitize_bilingual_repetition(raw_text.strip() if raw_text else "I am online and listening.")
        return {
            "thought": "Text response fallback",
            "done": True,
            "reply": clean_fallback,
            "action": {"action": "none"},
            "steps": []
        }

    def _call_gemini(self, prompt_text: str, screenshot_bytes: bytes, gemini_key: str, attach_image: bool) -> dict | None:
        if time.time() < self._gemini_cooldown_until:
            return None

        from google import genai
        from google.genai import types

        try:
            client = genai.Client(
                api_key=gemini_key,
                http_options=types.HttpOptions(
                    client_args={"timeout": 7.0},
                    retry_options=types.HttpRetryOptions(attempts=1),
                )
            )
        except Exception as e:
            print(f"[BRAIN] Gemini client init error: {e}")
            return None

        contents = []
        if attach_image and screenshot_bytes and len(screenshot_bytes) > 100:
            contents.append(types.Part.from_bytes(data=screenshot_bytes, mime_type="image/jpeg"))
        contents.append(prompt_text)

        user_model = os.getenv("GEMINI_MODEL", "").strip()
        models_to_try = [user_model] if user_model else []
        for m in DEFAULT_GEMINI_MODELS:
            if m not in models_to_try:
                models_to_try.append(m)

        safety = [
            types.SafetySetting(category="HARM_CATEGORY_HATE_SPEECH", threshold="BLOCK_ONLY_HIGH"),
            types.SafetySetting(category="HARM_CATEGORY_HARASSMENT", threshold="BLOCK_ONLY_HIGH"),
            types.SafetySetting(category="HARM_CATEGORY_SEXUALLY_EXPLICIT", threshold="BLOCK_ONLY_HIGH"),
            types.SafetySetting(category="HARM_CATEGORY_DANGEROUS_CONTENT", threshold="BLOCK_ONLY_HIGH"),
        ]

        transient_failures = 0
        for model_name in models_to_try:
            try:
                cfg = types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    response_mime_type="application/json",
                    temperature=0.25,
                    safety_settings=safety,
                )
                response = client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=cfg,
                )
                if response and response.text:
                    self._gemini_cooldown_until = 0.0
                    return self._parse_json(response.text)
            except Exception as e:
                err_msg = str(e)
                print(f"[BRAIN] Gemini note ({model_name}): {err_msg[:80]}")
                if any(code in err_msg for code in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED", "timed out")):
                    transient_failures += 1
                continue

        if transient_failures >= len(models_to_try):
            # Short 45s cooldown so consecutive steps don't re-wait on overloaded Gemini endpoints
            self._gemini_cooldown_until = time.time() + 45.0
        return None

    def _call_groq(self, prompt_text: str, groq_key: str) -> dict | None:
        from openai import OpenAI
        try:
            client = OpenAI(api_key=groq_key, base_url="https://api.groq.com/openai/v1", timeout=10.0)
            for m in GROQ_MODELS:
                try:
                    resp = client.chat.completions.create(
                        model=m,
                        messages=[
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": prompt_text},
                        ],
                        response_format={"type": "json_object"},
                        temperature=0.3,
                    )
                    if resp and resp.choices and resp.choices[0].message.content:
                        return self._parse_json(resp.choices[0].message.content)
                except Exception as inner_e:
                    print(f"[BRAIN] Groq {m} note: {inner_e}")
                    continue
        except Exception as e:
            print(f"[BRAIN] Groq API failed: {e}")
        return None

    def _call_deepseek(self, prompt_text: str, deepseek_key: str) -> dict | None:
        from openai import OpenAI
        try:
            client = OpenAI(api_key=deepseek_key, base_url="https://api.deepseek.com", timeout=6.0)
            resp = client.chat.completions.create(
                model="deepseek-chat",
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt_text},
                ],
                response_format={"type": "json_object"},
                temperature=0.3,
            )
            return self._parse_json(resp.choices[0].message.content)
        except Exception as e:
            print(f"[BRAIN] DeepSeek API note: {e}")
            return None

    def think(
        self,
        user_request: str,
        memory_context: str,
        step_log: str,
        screenshot_bytes: bytes,
        system_snapshot: str = "",
    ) -> dict:
        provider, gemini_key, deepseek_key, groq_key = self._load_env()
        lang = detect_command_language(user_request)
        lang_rule = (
            "HINDI (Reply naturally in Indian Hindi/Hinglish ONLY — no English echoing!)"
            if lang == "HINDI"
            else "ENGLISH (Reply 100% in pure natural English ONLY — ZERO Hindi/Hinglish words allowed even if history had Hindi!)"
        )

        prompt_text = (
            f"=== CONTEXT & SELF-IMPROVING MEMORY ===\n{memory_context}\n\n"
            f"=== LIVE PC TELEMETRY (REAL WINDOWS STATE) ===\n{system_snapshot or 'Not captured'}\n\n"
            f"=== ACTIONS ALREADY EXECUTED IN THIS TASK ===\n{step_log or 'None yet (Step 1)'}\n\n"
            f"=== CURRENT OPERATOR COMMAND ===\n{user_request}\n\n"
            f"[STRICT LANGUAGE LOCK]: {lang_rule}\n"
            "Analyze the live PC telemetry, screenshot (if attached), and memory carefully. "
            "If an app is missing on this PC, give logical options (Web or Download/Store). "
            "If doing a multi-step UI task, verify foreground focus and set 'done': false until the final goal is truly completed. "
            "Output ONE valid JSON decision."
        )

        attach_image = needs_screen_vision(user_request, step_log)

        # 1. 18+ / uncensored commands -> Ultra-fast Groq execution
        if groq_key and is_unrestricted_request(user_request):
            res_groq = self._call_groq(prompt_text, groq_key)
            if res_groq:
                return res_groq

        # 2. Fast Text / Mechanical / Code queries -> Ultra-fast Groq LPU (sub-1s)
        if not attach_image and groq_key:
            res_groq = self._call_groq(prompt_text, groq_key)
            if res_groq:
                return res_groq

        # 3. Vision & PC Automation -> Gemini with live screenshot + live PC telemetry
        if gemini_key:
            res = self._call_gemini(prompt_text, screenshot_bytes, gemini_key, attach_image)
            if res:
                return res

        # 4. Failover -> Groq LPU + Live PC Telemetry
        if groq_key:
            print("[BRAIN] Rapid failover to Groq LPU engine...")
            res_groq = self._call_groq(prompt_text, groq_key)
            if res_groq:
                return res_groq

        # 5. Final Failover -> DeepSeek
        if deepseek_key:
            print("[BRAIN] Falling back to DeepSeek engine...")
            res_ds = self._call_deepseek(prompt_text, deepseek_key)
            if res_ds:
                return res_ds

        return {
            "thought": "All AI engines failed",
            "done": True,
            "reply": "I am having trouble reaching the AI servers right now. Please check your internet or API key.",
            "action": {"action": "none"},
            "steps": [],
        }
