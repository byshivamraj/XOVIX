import asyncio
import base64
import io
import os
import queue
import re
import tempfile
import threading
import time
import uuid
import wave
import edge_tts
import requests
from core.env_store import load_env_dict

DEFAULT_ENGLISH_VOICE = "en-US-BrianMultilingualNeural"
DEFAULT_HINDI_VOICE = "hi-IN-MadhurNeural"
DEFAULT_GEMINI_TTS_MODEL = "gemini-3.8-flash-lite-tts"
DEFAULT_GEMINI_TTS_VOICE = "Charon"

GEMINI_TTS_MODELS = (
    "gemini-3.8-flash-lite-tts",
    "gemini-3.8-flash-tts",
)

EDGE_ENGLISH_VOICES = {
    "en-US-BrianMultilingualNeural": "Brian (Deep Male)",
    "en-IN-PrabhatNeural": "Prabhat (Indian Male)",
    "en-IN-NeerjaExpressiveNeural": "Neerja (Indian Female)",
}

EDGE_HINDI_VOICES = {
    "hi-IN-MadhurNeural": "Madhur (Hindi Male)",
    "hi-IN-SwaraNeural": "Swara (Hindi Female)",
}

GEMINI_TTS_VOICES = {
    "Charon": "Charon (Deep Male)",
    "Fenrir": "Fenrir (Energetic Male)",
    "Algenib": "Algenib (Gravelly Dark Male)",
    "Aoede": "Aoede (Warm Female)",
}

HINDI_KEYWORDS = {
    "bhai", "kya", "kaise", "kaisa", "kaisi", "karo", "karna", "kar", "raha", "rahi", "rahe",
    "hoon", "haan", "nahi", "theek", "thik", "namaste", "aap", "tum", "mera", "meri", "mere",
    "apna", "apni", "badhiya", "shukriya", "dost", "bolo", "batao", "bata", "kaun", "kab",
    "kyun", "kahan", "acha", "accha", "suno", "samajh", "aaya", "aayi", "gaya", "gayi",
    "mast", "yaar", "karenge", "karta", "karti", "dekho", "chal", "chalo", "khol", "kholo",
    "kijiye", "dekh", "liye", "aur", "toh", "ab", "lekin", "bhej", "bhejo", "band", "chalao",
    "sunao", "likho", "mujhe", "humne", "maine", "diya", "ruko", "abhi", "awaz", "aawaz",
}


def is_hindi_text(text: str) -> bool:
    if not text:
        return False
    for ch in text:
        if "\u0900" <= ch <= "\u097F":
            return True
    words = [w.lower() for w in re.findall(r"\b[a-zA-Z]+\b", text)]
    if not words:
        return False
    matched = [w for w in words if w in HINDI_KEYWORDS]
    # Stricter threshold so one casual word like "Done bhai" never unexpectedly swaps the user's voice!
    return len(matched) >= 2 and (len(matched) / len(words) >= 0.30)


def _pcm_to_wav(pcm_bytes: bytes, sample_rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


class XovixSpeaker:
    def __init__(self, on_speaking_change=None, on_notice=None):
        self.on_speaking_change = on_speaking_change
        self.on_notice = on_notice
        self.queue = queue.Queue()
        self.is_speaking = False
        self.speech_epoch = 0
        self.current_spoken_text = ""
        self.last_spoken_text = ""
        self.speaking_ended_at = 0.0
        self.last_provider_used = "EDGE-TTS"
        self.last_error = ""
        self.last_gemini_error = ""
        self._gemini_tts_cooldown_until = 0.0
        self._last_limit_notice_at = 0.0
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._pyttsx_engine = None
        self._pygame = None  # Lazy-imported only when speaking (faster app startup!)
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": "Xovix/1.0 (Windows NT 10.0)"})
        self.thread = threading.Thread(target=self._worker, daemon=True)
        self.thread.start()

    def get_recent_spoken_text(self) -> tuple[str, float]:
        with self._lock:
            return f"{self.current_spoken_text} {self.last_spoken_text}".strip(), self.speaking_ended_at

    def _get_pygame(self):
        if self._pygame is None:
            import pygame
            self._pygame = pygame
        return self._pygame

    def _ensure_mixer(self):
        pg = self._get_pygame()
        if not pg.mixer.get_init():
            pg.mixer.init()
        return pg

    def stop_now(self):
        with self._lock:
            self.speech_epoch += 1
            self._stop_event.set()
            if self.current_spoken_text:
                self.last_spoken_text = self.current_spoken_text
                self.current_spoken_text = ""
            self.is_speaking = False
        while not self.queue.empty():
            try:
                old = self.queue.get_nowait()
                if isinstance(old, tuple) and len(old) >= 5 and old[3] is not None:
                    old[4].setdefault("provider", "CANCELLED")
                    old[3].set()
                self.queue.task_done()
            except Exception:
                break
        if self._pygame is not None:
            try:
                if self._pygame.mixer.get_init():
                    self._pygame.mixer.music.stop()
                    self._pygame.mixer.music.unload()
            except Exception:
                pass
        if self._pyttsx_engine is not None:
            try:
                self._pyttsx_engine.stop()
            except Exception:
                pass
        if self.on_speaking_change:
            try:
                self.on_speaking_change(False)
            except Exception:
                pass

    def speak_and_report(self, text: str, timeout: float = 18.0, overrides: dict | None = None) -> tuple[bool, str, str]:
        """Speaks text (optionally testing unsaved voice settings) and reports exact provider/error (race-free)."""
        done_event = threading.Event()
        result_box: dict[str, str] = {}
        self.speak(text, overrides=overrides, _done_event=done_event, _result_box=result_box)
        if not done_event.wait(timeout=timeout):
            return (False, "TIMEOUT", "Voice test timed out.")
        prov = result_box.get("provider", "")
        err = result_box.get("error", "")
        return (bool(prov and prov != "CANCELLED"), prov or "ERROR", err)

    def speak(self, text: str, overrides: dict | None = None, _done_event=None, _result_box=None):
        clean = re.sub(r"[`*_#]{1,3}", "", (text or "").strip())
        if clean:
            while not self.queue.empty():
                try:
                    old = self.queue.get_nowait()
                    if isinstance(old, tuple) and len(old) >= 5 and old[3] is not None:
                        old[4].setdefault("provider", "CANCELLED")
                        old[3].set()
                    self.queue.task_done()
                except Exception:
                    break
            with self._lock:
                self._stop_event.clear()
                epoch = self.speech_epoch
            self.queue.put((epoch, clean, overrides, _done_event, _result_box if _result_box is not None else {}))
        elif _done_event is not None:
            _done_event.set()

    @staticmethod
    def _clean_voice_name(raw: str, default: str) -> str:
        s = re.sub(r"[^a-zA-Z0-9_-]", "", str(raw or "").strip())
        return s or default

    def _synthesize_gemini_tts(self, text: str, api_key: str, voice_name: str, model_id: str, out_path: str) -> str:
        vname = self._clean_voice_name(voice_name, DEFAULT_GEMINI_TTS_VOICE)
        models_to_try = []
        for m in (model_id, DEFAULT_GEMINI_TTS_MODEL, "gemini-3.8-flash-tts"):
            m = str(m or "").strip()
            if m and m not in models_to_try:
                models_to_try.append(m)

        last_err = ""
        for mid in models_to_try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{mid}:generateContent?key={api_key}"
            payload = {
                "contents": [{"parts": [{"text": text}]}],
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    "speechConfig": {
                        "voiceConfig": {
                            "prebuiltVoiceConfig": {"voiceName": vname}
                        }
                    },
                },
            }
            resp = self._session.post(url, json=payload, timeout=8)
            if resp.status_code == 200:
                j = resp.json()
                cands = j.get("candidates") or []
                parts = (cands[0].get("content") or {}).get("parts") or [] if cands else []
                inline = next((p.get("inlineData") for p in parts if isinstance(p, dict) and p.get("inlineData")), None)
                if inline and inline.get("data"):
                    raw = base64.b64decode(inline["data"])
                    mime = str(inline.get("mimeType") or "").lower()
                    if not raw.startswith(b"RIFF") and ("l16" in mime or "pcm" in mime):
                        m_rate = re.search(r"rate=(\d+)", mime)
                        raw = _pcm_to_wav(raw, int(m_rate.group(1)) if m_rate else 24000)
                    if len(raw) > 256:
                        with open(out_path, "wb") as f:
                            f.write(raw)
                        self.last_gemini_error = ""
                        return f"GEMINI-TTS ({vname})"
                last_err = f"Gemini TTS ({mid}) returned empty audio."
                continue

            detail = resp.text[:160].replace("\n", " ")
            try:
                err_obj = resp.json().get("error") or {}
                if isinstance(err_obj, dict):
                    detail = str(err_obj.get("message") or err_obj.get("status") or detail)[:140]
            except Exception:
                pass
            if resp.status_code == 429:
                self._gemini_tts_cooldown_until = time.time() + 60.0
                last_err = "Gemini TTS free limit hit (429) — using your Edge-TTS voice."
                now_n = time.time()
                if self.on_notice and (now_n - self._last_limit_notice_at) >= 300.0:
                    self._last_limit_notice_at = now_n
                    try:
                        self.on_notice("Voice Fallback", last_err)
                    except Exception:
                        pass
                break
            last_err = f"Gemini TTS HTTP {resp.status_code} ({mid}): {detail}"
            if resp.status_code in (400, 401, 403):
                break
        raise RuntimeError(last_err or "Gemini TTS synthesis failed.")

    async def _synthesize_edge(self, text: str, voice: str, rate: str, pitch: str, out_path: str):
        await edge_tts.Communicate(text, voice=voice, rate=rate, pitch=pitch).save(out_path)

    def synthesize_to_file(self, text: str, out_path: str = "") -> tuple[bool, str, str]:
        """Synthesizes XOVIX's real voice directly to an audio file (.mp3/.wav) WITHOUT playing on speakers!"""
        clean = re.sub(r"[`*_#]{1,3}", "", (text or "").strip())
        if not clean:
            return False, "", "Empty text"
        env = load_env_dict()
        hindi = is_hindi_text(clean)
        raw_pref = (env.get("VOICE_PROVIDER", "auto") or "auto").lower().strip()
        voice_pref = "auto" if raw_pref in ("", "elevenlabs") else raw_pref
        gem_key = env.get("GEMINI_API_KEY", "").strip()
        gem_voice = (env.get("GEMINI_TTS_VOICE", "") or DEFAULT_GEMINI_TTS_VOICE).strip()
        gem_model = (env.get("GEMINI_TTS_MODEL", "") or DEFAULT_GEMINI_TTS_MODEL).strip()

        uid = f"{os.getpid()}_{uuid.uuid4().hex[:8]}"
        want_mp3 = (not out_path) or out_path.lower().endswith(".mp3")
        mp3_path = out_path if (out_path and want_mp3) else os.path.join(tempfile.gettempdir(), f"xovix_file_{uid}.mp3")
        wav_path = out_path if (out_path and not want_mp3) else os.path.join(tempfile.gettempdir(), f"xovix_file_{uid}.wav")

        # Try Gemini TTS first ONLY if explicitly preferred or not in 429 cooldown
        gem_err = ""
        if voice_pref in ("auto", "gemini") and len(gem_key) >= 12 and (voice_pref == "gemini" or time.time() >= self._gemini_tts_cooldown_until):
            try:
                used = self._synthesize_gemini_tts(clean, gem_key, gem_voice, gem_model, wav_path)
                self._gemini_tts_cooldown_until = 0.0
                if want_mp3 and os.path.exists(wav_path):
                    # Convert WAV -> compact MP3 via PyAV (universal WhatsApp/Telegram/Discord attachment!)
                    try:
                        import av
                        inp = av.open(wav_path)
                        in_st = inp.streams.audio[0]
                        out = av.open(mp3_path, mode="w")
                        out_st = out.add_stream("mp3", rate=24000)
                        resampler = av.AudioResampler(format="fltp", layout="mono", rate=24000)
                        for frame in inp.decode(in_st):
                            for rf in resampler.resample(frame):
                                for pkt in out_st.encode(rf):
                                    out.mux(pkt)
                        for pkt in out_st.encode(None):
                            out.mux(pkt)
                        out.close()
                        inp.close()
                        try:
                            os.remove(wav_path)
                        except Exception:
                            pass
                        if os.path.exists(mp3_path) and os.path.getsize(mp3_path) > 256:
                            return True, mp3_path, used
                    except Exception:
                        return True, wav_path, used
                if os.path.exists(wav_path) and os.path.getsize(wav_path) > 256:
                    return True, wav_path, used
            except Exception as ge:
                gem_err = str(ge)[:120]

        # Fast, universal native MP3 via Edge-TTS using user's locked Hindi/English voice!
        edge_voice = (
            (env.get("XOVIX_HINDI_VOICE", "") or DEFAULT_HINDI_VOICE)
            if hindi
            else (env.get("XOVIX_VOICE", "") or DEFAULT_ENGLISH_VOICE)
        ).strip()
        is_multi_or_hi = hindi or ("Multilingual" in edge_voice)
        rate = env.get("XOVIX_VOICE_RATE", "") or ("+0%" if is_multi_or_hi else "+2%")
        pitch = "+0Hz" if is_multi_or_hi else (env.get("XOVIX_VOICE_PITCH", "") or "+0Hz")
        last_e = gem_err
        for ev in (edge_voice, DEFAULT_HINDI_VOICE if hindi else "en-US-BrianMultilingualNeural"):
            try:
                tmp_loop = asyncio.new_event_loop()
                try:
                    tmp_loop.run_until_complete(self._synthesize_edge(clean, ev, rate, pitch, mp3_path))
                finally:
                    tmp_loop.close()
                if os.path.exists(mp3_path) and os.path.getsize(mp3_path) > 256:
                    short_name = ev.split("-")[-1].replace("MultilingualNeural", "").replace("Neural", "")
                    return True, mp3_path, f"EDGE-TTS ({short_name})"
            except Exception as ee:
                last_e = str(ee)[:120]
        return False, "", last_e or "Voice synthesis failed"

    def _play_audio(self, audio_path: str, expected_epoch: int):
        if expected_epoch != self.speech_epoch or self._stop_event.is_set():
            return
        pg = self._ensure_mixer()
        pg.mixer.music.load(audio_path)
        pg.mixer.music.play()
        clock = pg.time.Clock()
        while pg.mixer.music.get_busy():
            if expected_epoch != self.speech_epoch or self._stop_event.is_set():
                pg.mixer.music.stop()
                break
            clock.tick(35)
        try:
            pg.mixer.music.unload()
        except Exception:
            pass

    def _fallback_speak_pyttsx3(self, text: str, expected_epoch: int):
        if expected_epoch != self.speech_epoch or self._stop_event.is_set():
            return
        try:
            import pyttsx3
            engine = pyttsx3.init()
            self._pyttsx_engine = engine
            engine.setProperty("rate", 172)
            engine.say(text)
            engine.runAndWait()
            self.last_provider_used = "SYSTEM"
        except Exception as e:
            self.last_error = str(e)[:120]
        finally:
            self._pyttsx_engine = None

    def _worker(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        while True:
            item = self.queue.get()
            if isinstance(item, tuple) and len(item) == 5:
                expected_epoch, text, ov, done_evt, res_box = item
            elif isinstance(item, tuple) and len(item) == 3:
                expected_epoch, text, ov, done_evt, res_box = item[0], item[1], item[2], None, {}
            else:
                expected_epoch, text, ov, done_evt, res_box = self.speech_epoch, str(item), None, None, {}
            if expected_epoch != self.speech_epoch or self._stop_event.is_set():
                if done_evt is not None:
                    res_box.setdefault("provider", "CANCELLED")
                    done_evt.set()
                self.queue.task_done()
                continue

            uid = f"{os.getpid()}_{uuid.uuid4().hex[:8]}"
            tmp_wav = os.path.join(tempfile.gettempdir(), f"xovix_g_{uid}.wav")
            tmp_mp3 = os.path.join(tempfile.gettempdir(), f"xovix_v_{uid}.mp3")
            gem_err_local = ""
            err_local = ""
            prov_local = ""
            try:
                with self._lock:
                    self.is_speaking = True
                    self.current_spoken_text = text
                if self.on_speaking_change:
                    self.on_speaking_change(True)

                env = load_env_dict()
                ov = ov if isinstance(ov, dict) else {}
                hindi = is_hindi_text(text)

                raw_pref = (ov.get("voice_provider") or env.get("VOICE_PROVIDER", "auto")).lower().strip()
                # Gracefully migrate removed legacy ElevenLabs setting -> auto
                voice_pref = "auto" if raw_pref in ("", "elevenlabs") else raw_pref
                if voice_pref not in ("auto", "gemini", "edge"):
                    voice_pref = "auto"

                gem_key = (ov.get("gemini_key") or env.get("GEMINI_API_KEY", "")).strip()
                gem_voice = (ov.get("gemini_tts_voice") or env.get("GEMINI_TTS_VOICE", "") or DEFAULT_GEMINI_TTS_VOICE).strip()
                gem_model = (ov.get("gemini_tts_model") or env.get("GEMINI_TTS_MODEL", "") or DEFAULT_GEMINI_TTS_MODEL).strip()
                spoken_ok = False

                if voice_pref in ("auto", "gemini"):
                    if not gem_key or len(gem_key) < 12:
                        if voice_pref == "gemini":
                            gem_err_local = "Gemini API key missing! Add your Gemini key in Settings → Account & Keys."
                            self.last_gemini_error = gem_err_local
                            self.last_error = gem_err_local
                    elif voice_pref == "auto" and time.time() < self._gemini_tts_cooldown_until:
                        # Skip Gemini TTS cleanly during 429 cooldown so replies stay instant!
                        gem_err_local = ""
                    else:
                        try:
                            used_label = self._synthesize_gemini_tts(text, gem_key, gem_voice, gem_model, tmp_wav)
                            self._gemini_tts_cooldown_until = 0.0
                            prov_local = used_label
                            self.last_provider_used = used_label
                            self.last_gemini_error = ""
                            res_box["provider"] = prov_local
                            res_box["error"] = ""
                            if done_evt is not None:
                                done_evt.set()
                            if expected_epoch == self.speech_epoch and not self._stop_event.is_set():
                                self._play_audio(tmp_wav, expected_epoch)
                            spoken_ok = True
                        except Exception as g_err:
                            gem_err_local = str(g_err)[:160]
                            self.last_gemini_error = gem_err_local
                            self.last_error = gem_err_local
                            print(f"[SPEAKER GEMINI-TTS WARN] {gem_err_local}")

                if not spoken_ok and expected_epoch == self.speech_epoch and not self._stop_event.is_set():
                    edge_voice = (
                        (ov.get("edge_voice_hi") or env.get("XOVIX_HINDI_VOICE", "") or DEFAULT_HINDI_VOICE)
                        if hindi
                        else (ov.get("edge_voice_en") or env.get("XOVIX_VOICE", "") or DEFAULT_ENGLISH_VOICE)
                    ).strip()
                    # Voice lock: retry the user's EXACT chosen Edge voice once before ever switching!
                    candidates = [edge_voice, edge_voice]
                    safe_fb = DEFAULT_HINDI_VOICE if hindi else "en-US-BrianMultilingualNeural"
                    if safe_fb != edge_voice:
                        candidates.append(safe_fb)

                    for attempt_i, ev in enumerate(candidates):
                        if attempt_i == 1:
                            time.sleep(0.22)
                        is_multi_or_hi = hindi or ("Multilingual" in ev)
                        rate = env.get("XOVIX_VOICE_RATE", "") or ("+0%" if is_multi_or_hi else "+2%")
                        pitch = "+0Hz" if is_multi_or_hi else (env.get("XOVIX_VOICE_PITCH", "") or "+0Hz")
                        try:
                            loop.run_until_complete(self._synthesize_edge(text, ev, rate, pitch, tmp_mp3))
                            short_name = ev.split("-")[-1].replace("MultilingualNeural", "").replace("Neural", "")
                            prov_local = f"EDGE-TTS ({short_name})"
                            self.last_provider_used = prov_local
                            res_box["provider"] = prov_local
                            res_box["error"] = gem_err_local
                            if done_evt is not None:
                                done_evt.set()
                            if expected_epoch == self.speech_epoch and not self._stop_event.is_set():
                                self._play_audio(tmp_mp3, expected_epoch)
                            spoken_ok = True
                            break
                        except Exception as net_err:
                            err_local = str(net_err)[:120]
                            self.last_error = err_local

                if not spoken_ok and expected_epoch == self.speech_epoch and not self._stop_event.is_set():
                    self._fallback_speak_pyttsx3(text, expected_epoch)
                    prov_local = self.last_provider_used or "SYSTEM"
                    res_box["provider"] = prov_local
                    res_box["error"] = gem_err_local or err_local
                    if done_evt is not None:
                        done_evt.set()
            except Exception as e:
                err_local = str(e)[:120]
                self.last_error = err_local
            finally:
                for p in (tmp_wav, tmp_mp3):
                    if os.path.exists(p):
                        try:
                            os.remove(p)
                        except Exception:
                            pass
                with self._lock:
                    if self.current_spoken_text:
                        self.last_spoken_text = self.current_spoken_text
                        self.current_spoken_text = ""
                    self.speaking_ended_at = time.time()
                    self.is_speaking = False
                if self.on_speaking_change:
                    self.on_speaking_change(False)
                if done_evt is not None and not done_evt.is_set():
                    res_box.setdefault("provider", prov_local or "ERROR")
                    res_box.setdefault("error", gem_err_local or err_local)
                    done_evt.set()
                self.queue.task_done()
