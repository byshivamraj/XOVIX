import json
import os
import re
import time
from dotenv import load_dotenv
from core.paths import get_env_path
from core.prompts import SYSTEM_PROMPT

# Primary Vision-capable Gemini Flash models with fast model-by-model failover
DEFAULT_GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-3.5-flash",
]

GROQ_MODELS = [
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
]

UNRESTRICTED_KEYWORDS = {
    "18+", "adult", "nsfw", "gaali", "curse", "swear", "bad word", "roast",
    "fuck", "shit", "bitch", "ass", "dick", "pussy", "bastard", "cunt", "damn",
    "bhenchod", "madarchod", "chutiya", "gand", "lund", "choot", "bhosdike", "harami", "kutta"
}

HINDI_COMMAND_WORDS = {
    "kya", "kaise", "kaisa", "kaisi", "kholo", "khol", "karo", "karna", "band",
    "chalo", "chalao", "bhej", "bhejo", "batao", "bata", "sunao", "likho", "dekho", "dekh",
    "bhai", "yaar", "haan", "nahi", "hoon", "hai", "raha", "rahi", "rahe", "mera", "meri",
    "mere", "tum", "aap", "mujhe", "humne", "maine", "dijiye", "kijiye", "thoda", "mast",
    "badhiya", "abhi", "phir", "fir", "aur", "liye", "toh", "kaun", "kab", "kyun", "kahan",
    "accha", "acha", "suno", "samajh", "aaya", "gaya", "karunga", "karke", "upar", "niche", "dabao"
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


def is_unrestricted_request(user_request: str) -> bool:
    req = (user_request or "").lower()
    return any(re.search(rf"\b{re.escape(kw)}\b", req) for kw in UNRESTRICTED_KEYWORDS)


def needs_screen_image(user_request: str, step_log: str) -> bool:
    """Uploads live screenshot whenever visual inspection is actually required (Step 2+ or screen-reading requests)."""
    if step_log and step_log.strip():
        return True
    req = (user_request or "").lower()
    visual_words = (
        "screen", "look", "see", "read", "what is on", "what's on", "click", "select",
        "tab", "this tab", "that tab", "window", "dekho", "dekh", "kahan", "hover",
        "search on screen", "close this", "close the tab", "close tab"
    )
    return any(w in req for w in visual_words)


def needs_system_telemetry(user_request: str, step_log: str) -> bool:
    """Attaches fast local OS state (active window, audio volume/mute, installed/missing apps) without network latency."""
    if step_log and step_log.strip():
        return True
    req = (user_request or "").lower()
    os_words = (
        "screen", "look", "see", "read", "tab", "window", "close", "click", "open",
        "search", "whatsapp", "telegram", "discord", "instagram", "spotify", "youtube",
        "chrome", "brave", "notepad", "vscode", "code", "type", "find", "minimize",
        "scroll", "press", "inspect", "check", "missing", "installed", "download",
        "install", "dekho", "dekh", "band", "chalao", "kholo", "khol", "likho",
        "daba", "dabao", "bhejo", "bhej", "send", "message", "msg", "chat", "play",
        "sunao", "shutdown", "file", "save",
        "volume", "sound", "audio", "mute", "unmute", "speaker", "headphone",
        "mic", "brightness", "dim", "awaz", "aawaz", "kam", "zyada", "jyada",
        "badhao", "ghatao", "chup", "pause", "resume", "next", "previous", "song", "gana"
    )
    return any(re.search(rf"\b{re.escape(w)}\b", req) for w in os_words)


def sanitize_bilingual_repetition(text: str) -> str:
    if not text:
        return ""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?।])\s+", text.strip()) if s.strip()]
    if len(sentences) <= 1:
        return text.strip()
    s1, s2 = sentences[0].lower(), sentences[1].lower()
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
        self._gemini_cooldowns = {}
        self._groq_cooldowns = {}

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
                if isinstance(parsed.get("action"), str) and parsed["action"].strip():
                    parsed["action"] = {"action": parsed["action"].strip()}
                elif not isinstance(parsed.get("action"), dict):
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
            "steps": [],
        }

    def _call_gemini(self, prompt_text: str, screenshot_bytes: bytes, gemini_key: str, attach_image: bool) -> dict | None:
        from google import genai
        from google.genai import types

        try:
            client = genai.Client(
                api_key=gemini_key,
                http_options=types.HttpOptions(
                    client_args={"timeout": 9.0},
                    retry_options=types.HttpRetryOptions(attempts=1),
                )
            )
        except Exception as e:
            print(f"[BRAIN] Gemini client init error: {e}")
            return None

        contents = []
        has_img = bool(attach_image and screenshot_bytes and len(screenshot_bytes) > 100)
        if has_img:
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

        now = time.time()
        for model_name in models_to_try:
            if now < self._gemini_cooldowns.get(model_name, 0.0):
                continue
            try:
                cfg = types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    response_mime_type="application/json",
                    temperature=0.2,
                    safety_settings=safety,
                )
                response = client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=cfg,
                )
                if response and response.text:
                    self._gemini_cooldowns[model_name] = 0.0
                    res = self._parse_json(response.text)
                    res["_vision_used"] = has_img
                    return res
            except Exception as e:
                err_msg = str(e)
                print(f"[BRAIN] Gemini note ({model_name}): {err_msg[:90]}")
                if any(code in err_msg for code in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED", "timed out", "404", "NOT_FOUND")):
                    self._gemini_cooldowns[model_name] = time.time() + (60.0 if ("404" in err_msg or "NOT_FOUND" in err_msg) else 25.0)
                continue

        return None

    def _call_groq(self, prompt_text: str, groq_key: str) -> dict | None:
        from openai import OpenAI
        try:
            client = OpenAI(
                api_key=groq_key,
                base_url="https://api.groq.com/openai/v1",
                timeout=6.5,
                max_retries=0,
            )
            for m in GROQ_MODELS:
                if time.time() < self._groq_cooldowns.get(m, 0.0):
                    continue
                try:
                    kwargs = {
                        "model": m,
                        "messages": [
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": prompt_text},
                        ],
                        "temperature": 0.25,
                    }
                    if "qwen" in m:
                        kwargs["response_format"] = {"type": "json_object"}
                        kwargs["reasoning_effort"] = "low"
                    resp = client.chat.completions.create(**kwargs)
                    if resp and resp.choices and resp.choices[0].message.content:
                        return self._parse_json(resp.choices[0].message.content)
                except Exception as inner_e:
                    err_s = str(inner_e)
                    print(f"[BRAIN] Groq {m} note: {err_s[:90]}")
                    if "429" in err_s or "rate limit" in err_s.lower():
                        self._groq_cooldowns[m] = time.time() + 12.0
                    continue
        except Exception as e:
            print(f"[BRAIN] Groq API failed: {e}")
        return None

    def _call_deepseek(self, prompt_text: str, deepseek_key: str) -> dict | None:
        from openai import OpenAI
        try:
            client = OpenAI(api_key=deepseek_key, base_url="https://api.deepseek.com", timeout=5.0, max_retries=0)
            resp = client.chat.completions.create(
                model="deepseek-chat",
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt_text},
                ],
                response_format={"type": "json_object"},
                temperature=0.25,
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
            "HINDI (Reply naturally in Indian Hindi/Hinglish ONLY!)"
            if lang == "HINDI"
            else "ENGLISH (Reply 100% in pure natural English ONLY — ZERO Hindi words!)"
        )

        attach_image = needs_screen_image(user_request, step_log)
        vision_tag = "[LIVE SCREENSHOT ATTACHED]" if (attach_image and screenshot_bytes) else "[TEXT TELEMETRY ONLY]"

        prompt_text = (
            f"=== MEMORY ===\n{memory_context}\n\n"
            f"=== LIVE PC TELEMETRY ===\n{system_snapshot or 'None'}\n\n"
            f"=== ACTIONS ALREADY EXECUTED ===\n{step_log or 'None yet (Step 1)'}\n\n"
            f"=== USER COMMAND ({vision_tag}) ===\n{user_request}\n\n"
            f"[STRICT LANGUAGE LOCK]: {lang_rule}\n"
            "Verify what steps have ALREADY succeeded above before planning ONLY the remaining step(s). Output ONE valid JSON object."
        )
        text_fallback_prompt = prompt_text + (
            "\n\n[VISION NOTICE]: Live screenshot is unavailable in text mode — NEVER guess click(x, y) coordinates! Use focus_window, open_url, hotkeys, volume/media tools, or run_powershell."
            if attach_image else ""
        )

        # 1. Uncensored / 18+ -> Groq instant
        if groq_key and is_unrestricted_request(user_request):
            res_groq = self._call_groq(text_fallback_prompt, groq_key)
            if res_groq:
                res_groq["_vision_used"] = False
                return res_groq

        # 2. Fast Text / Step 1 App, Sound & Telemetry Decisions (~0.5s via Groq!)
        if not attach_image and groq_key:
            res_groq = self._call_groq(prompt_text, groq_key)
            if res_groq:
                res_groq["_vision_used"] = False
                return res_groq

        # 3. Multimodal Screen Vision (~1.5s via Gemini Vision)
        if gemini_key:
            res = self._call_gemini(prompt_text, screenshot_bytes, gemini_key, attach_image)
            if res:
                return res

        # 4. Failover -> Groq LPU + Live Telemetry (without blind click coordinates)
        if groq_key:
            print("[BRAIN] Rapid failover to Groq LPU engine...")
            res_groq = self._call_groq(text_fallback_prompt, groq_key)
            if res_groq:
                res_groq["_vision_used"] = False
                return res_groq

        # 5. DeepSeek Fallback
        if deepseek_key:
            print("[BRAIN] Falling back to DeepSeek engine...")
            res_ds = self._call_deepseek(text_fallback_prompt, deepseek_key)
            if res_ds:
                res_ds["_vision_used"] = False
                return res_ds

        return {
            "thought": "All AI engines failed",
            "done": True,
            "reply": "I am having trouble reaching the AI servers right now. Please check your internet or API key.",
            "action": {"action": "none"},
            "steps": [],
        }
