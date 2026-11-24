import json
import os
import re
import time
from dotenv import load_dotenv
from core.paths import get_env_path
from core.prompts import SYSTEM_PROMPT

# Active Gemini models with valid quota and fallback
DEFAULT_GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-2.5-flash"
]

# Ultra-fast Groq LPU models (sub-200ms latency)
GROQ_MODELS = [
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b"
]

# Keywords indicating adult, 18+, swear words, bad words, or unrestricted queries
UNRESTRICTED_KEYWORDS = {
    "18+", "adult", "nsfw", "gaali", "curse", "swear", "bad word", "roast",
    "fuck", "shit", "bitch", "ass", "dick", "pussy", "bastard", "cunt", "damn",
    "bhenchod", "madarchod", "chutiya", "gand", "lund", "choot", "bhosdike", "harami", "kutta"
}


def is_unrestricted_request(user_request: str) -> bool:
    req = (user_request or "").lower()
    for kw in UNRESTRICTED_KEYWORDS:
        if re.search(rf"\b{re.escape(kw)}\b", req):
            return True
    return False


def needs_screen_vision(user_request: str, step_log: str) -> bool:
    req = (user_request or "").lower()
    explicit_vision_keywords = (
        "screen", "screenshot", "dekho", "dekh", "kya likha", "read screen",
        "read what", "look at", "what is on", "click on the", "click button",
        "select on screen", "find button", "icon"
    )
    return any(w in req for w in explicit_vision_keywords)


def sanitize_bilingual_repetition(text: str) -> str:
    """Removes bilingual echoing like 'Opened Notepad. Notepad khol diya hai.'"""
    if not text:
        return ""
    sentences = [s.strip() for s in re.split(r"[.!?।]\s*", text) if s.strip()]
    if len(sentences) <= 1:
        return text.strip()

    s1 = sentences[0].lower()
    s2 = sentences[1].lower()
    echo_pairs = [
        ("open", "khol"),
        ("done", "ho gaya"),
        ("done", "kar diya"),
        ("closed", "band"),
        ("sent", "bhej"),
        ("playing", "chala"),
        ("scrolled", "scroll"),
    ]
    for eng, hin in echo_pairs:
        if (eng in s1 and hin in s2) or (hin in s1 and eng in s2):
            return sentences[0] + "."

    return text.strip()


class DiabloBrain:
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
                parsed["reply"] = sanitize_bilingual_repetition(raw_reply)
                if "done" not in parsed:
                    act = parsed.get("action", {})
                    act_type = str(act.get("action", "none")).lower().strip()
                    parsed["done"] = act_type in ("none", "", "stop")
                if "action" not in parsed or not isinstance(parsed["action"], dict):
                    parsed["action"] = {"action": "none"}
                return parsed
        except Exception:
            pass

        clean_fallback = sanitize_bilingual_repetition(raw_text.strip() if raw_text else "I am online and listening.")
        return {
            "thought": "Text response fallback",
            "done": True,
            "reply": clean_fallback,
            "action": {"action": "none"}
        }

    def _call_gemini(self, prompt_text: str, screenshot_bytes: bytes, gemini_key: str, attach_image: bool) -> dict | None:
        from google import genai
        from google.genai import types

        try:
            client = genai.Client(
                api_key=gemini_key,
                http_options=types.HttpOptions(
                    retry_options=types.HttpRetryOptions(attempts=1)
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

        for model_name in models_to_try:
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_PROMPT,
                        response_mime_type="application/json",
                        temperature=0.3,
                    ),
                )
                if response and response.text:
                    return self._parse_json(response.text)
            except Exception as e:
                err_msg = str(e)
                print(f"[BRAIN] Gemini note ({model_name}): {err_msg[:75]}")
                # Quick retry on transient 503 unavailable / overload
                if "503" in err_msg or "overloaded" in err_msg.lower():
                    time.sleep(0.4)
                    try:
                        retry_resp = client.models.generate_content(
                            model=model_name,
                            contents=contents,
                            config=types.GenerateContentConfig(
                                system_instruction=SYSTEM_PROMPT,
                                response_mime_type="application/json",
                                temperature=0.3,
                            ),
                        )
                        if retry_resp and retry_resp.text:
                            return self._parse_json(retry_resp.text)
                    except Exception:
                        pass
                continue
        return None

    def _call_groq(self, prompt_text: str, groq_key: str) -> dict | None:
        from openai import OpenAI
        try:
            client = OpenAI(api_key=groq_key, base_url="https://api.groq.com/openai/v1", timeout=5.0)
            for m in GROQ_MODELS:
                try:
                    resp = client.chat.completions.create(
                        model=m,
                        messages=[
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": prompt_text},
                        ],
                        response_format={"type": "json_object"},
                        temperature=0.35,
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
                temperature=0.35,
            )
            return self._parse_json(resp.choices[0].message.content)
        except Exception as e:
            print(f"[BRAIN] DeepSeek API note: {e}")
            return None

    def think(self, user_request: str, memory_context: str, step_log: str, screenshot_bytes: bytes) -> dict:
        # Fast interception for hardware system volume (never opens Windows Settings app)
        low_req = (user_request or "").lower().strip()
        if any(w in low_req for w in ("volume up", "sound up", "awaz badhao", "volume badhao", "sound badha", "increase volume", "volume increase")):
            return {"thought": "System volume up", "done": True, "reply": "Volume increased.", "action": {"action": "volume_up", "steps": 6}}
        if any(w in low_req for w in ("volume down", "sound down", "awaz kam", "volume kam", "sound kam", "decrease volume", "volume decrease")):
            return {"thought": "System volume down", "done": True, "reply": "Volume decreased.", "action": {"action": "volume_down", "steps": 6}}
        if any(w in low_req for w in ("mute", "unmute", "volume mute", "sound band", "awaz band", "shant")):
            return {"thought": "System mute toggle", "done": True, "reply": "Mute toggled.", "action": {"action": "mute"}}

        provider, gemini_key, deepseek_key, groq_key = self._load_env()
        now_str = time.strftime("%Y-%m-%d %I:%M %p")
        prompt_text = (
            f"=== SYSTEM TELEMETRY ===\nCurrent Time: {now_str}\n\n"
            f"=== CONTEXT & MEMORY ===\n{memory_context}\n\n"
            f"=== CURRENT USER COMMAND ===\n{user_request}\n\n"
            f"=== ACTIONS TAKEN IN CURRENT TASK ===\n{step_log or 'None yet (Step 1)'}\n\n"
            "Determine the next OS action or natural reply. "
            "If the user requested a multi-step task and parts remain unfulfilled, keep 'done': false. "
            "Output your single valid JSON decision."
        )

        attach_image = needs_screen_vision(user_request, step_log)

        # 1. Check for 18+ / adult / uncensored commands -> Ultra-fast Groq execution
        if groq_key and is_unrestricted_request(user_request):
            res_groq = self._call_groq(prompt_text, groq_key)
            if res_groq:
                return res_groq

        # 2. Ultra-Fast Text Execution & OS Command Planning:
        # For all conversational queries and OS actions without explicit visual OCR, Groq executes in sub-200ms
        if not attach_image and groq_key:
            res_groq = self._call_groq(prompt_text, groq_key)
            if res_groq:
                return res_groq

        # 3. Vision & Operating System Automation (Gemini with screen vision)
        if gemini_key and attach_image:
            res = self._call_gemini(prompt_text, screenshot_bytes, gemini_key, True)
            if res:
                return res

        # 4. Instant Failover: Groq LPU engine (sub-200ms)
        if groq_key:
            res_groq = self._call_groq(prompt_text, groq_key)
            if res_groq:
                return res_groq

        # 5. Failover: Gemini text mode
        if gemini_key:
            res = self._call_gemini(prompt_text, b"", gemini_key, False)
            if res:
                return res

        # 6. Failover: DeepSeek engine
        if deepseek_key:
            res_ds = self._call_deepseek(prompt_text, deepseek_key)
            if res_ds:
                return res_ds

        return {
            "thought": "All AI engines failed",
            "done": True,
            "reply": "I am having trouble reaching the AI servers right now. Please check your internet or API key.",
            "action": {"action": "none"}
        }
