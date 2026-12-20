from array import array
import io
import math
import re
import threading
import time
import wave
import speech_recognition as sr
from core.env_store import load_env_dict

INTERRUPT_KEYWORDS = {"stop", "wait", "cancel", "ruko", "bas", "chup", "band", "abort"}
WAKE_RE = re.compile(
    r"(?:\b(?:hey|ok|okay|yo|hi|hello|sun|oye)\s+)?(?:\b(?:diablo|dyablo|diabolo|diavelo|deablo|diable|diavlo|diyablo|dablo)\b|डायब्लो|दियाब्लो|डियाब्लो)",
    re.IGNORECASE,
)
MUSIC_ALLOWED_INTENTS = (
    "stop", "wait", "cancel", "pause", "resume", "play", "next", "previous",
    "mute", "unmute", "volume", "sound", "quiet", "louder", "ruko", "bas",
    "chup", "band", "awaz", "aawaz", "kam", "zyada", "jyada",
)
WHISPER_NOISE_PHRASES = {
    "thank you", "thank you.", "thanks", "thanks for watching", "thanks for watching.",
    "you", "bye", "bye.", "okay", "ok", "oh", "hmm", "uh", "um", "ah", "the", "a",
    "...", ".", "subtitles by", "amara.org", "shh", "yeah", "huh", "wow",
}


def extract_after_wake(text: str) -> tuple[bool, str]:
    """Detects wake word anywhere in text (even after song lyrics!) and strips everything before it."""
    raw = (text or "").strip()
    matches = list(WAKE_RE.finditer(raw))
    if not matches:
        return False, raw
    tail = raw[matches[-1].end() :].lstrip(" ,.:;!?-–—।")
    return True, tail.strip()


def _pcm_rms(chunk: bytes) -> float:
    if not chunk or len(chunk) < 4:
        return 0.0
    try:
        samples = array("h")
        samples.frombytes(chunk[: len(chunk) - (len(chunk) % 2)])
        if not samples:
            return 0.0
        return math.sqrt(sum(s * s for s in samples) / len(samples))
    except Exception:
        return 0.0


def _normalize_pcm_wav(raw_pcm: bytes, sample_rate: int = 16000) -> bytes:
    """Boosts quiet mic audio cleanly (max 6x gain) before Whisper STT so Indian/Hinglish words are crystal clear."""
    try:
        samples = array("h")
        samples.frombytes(raw_pcm[: len(raw_pcm) - (len(raw_pcm) % 2)])
        if samples:
            peak = max(abs(min(samples)), abs(max(samples)))
            if 180 <= peak < 18000:
                gain = min(6.0, 22500.0 / float(peak))
                samples = array("h", (max(-32767, min(32767, int(s * gain))) for s in samples))
                raw_pcm = samples.tobytes()
    except Exception:
        pass
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(raw_pcm)
    return buf.getvalue()


def _audio_has_real_speech(raw_pcm: bytes, sample_rate: int, ambient_rms: float, media_active: bool = False) -> bool:
    """Strict local VAD in quiet rooms; relaxed enough during songs so 'Diablo' still reaches Whisper."""
    if not raw_pcm or len(raw_pcm) < int(sample_rate * 2 * 0.28):
        return False
    step = max(640, int(sample_rate * 2 * 0.05))
    chunks = [_pcm_rms(raw_pcm[i : i + step]) for i in range(0, len(raw_pcm) - step + 1, step)]
    if not chunks:
        return False
    peak_rms = max(chunks)
    if media_active:
        return peak_rms >= 290.0 and sum(1 for r in chunks if r >= 200.0) >= 3
    min_frame = max(460.0, ambient_rms * 2.1)
    active_frames = sum(1 for r in chunks if r >= min_frame)
    return peak_rms >= min_frame * 1.10 and active_frames >= 2


class _BargeInStream:
    def __init__(self, inner_stream, is_speaking_fn, is_busy_fn, on_barge_in, energy_getter, get_media_peak_fn=None):
        self._inner = inner_stream
        self._is_speaking_fn = is_speaking_fn
        self._is_busy_fn = is_busy_fn
        self._on_barge_in = on_barge_in
        self._energy_getter = energy_getter
        self._get_media_peak_fn = get_media_peak_fn
        self.ambient_rms = 200.0
        self.media_last_seen = 0.0
        self._loud_streak = 0
        self._last_trigger = 0.0
        self._speak_started_at = 0.0
        self._was_speaking = False
        self._chunk_idx = 0

    def read(self, size):
        data = self._inner.read(size)
        speaking = self._is_speaking_fn() if self._is_speaking_fn else False
        busy = self._is_busy_fn() if self._is_busy_fn else False
        now = time.time()
        if speaking and not self._was_speaking:
            self._speak_started_at = now
        self._was_speaking = speaking

        self._chunk_idx += 1
        if self._get_media_peak_fn and (self._chunk_idx % 4 == 0):
            try:
                if float(self._get_media_peak_fn()) > 0.02:
                    self.media_last_seen = now
            except Exception:
                pass

        media_playing = (now - self.media_last_seen) < 1.2
        rms = _pcm_rms(data)
        base_energy = max(420.0, float(self._energy_getter() or 500.0))

        if not speaking and not media_playing and rms < base_energy * 0.90:
            self.ambient_rms = self.ambient_rms * 0.94 + rms * 0.06

        if (speaking or busy) and self._on_barge_in:
            # Skip tiny 0.28s speaker attack pop; then stop Diablo immediately when user talks!
            if speaking and (now - self._speak_started_at) < 0.28:
                self._loud_streak = 0
                return data
            trigger_lvl = (
                max(base_energy * 1.55, self.ambient_rms * 2.6, 680.0)
                if speaking
                else (
                    max(base_energy * 1.75, self.ambient_rms * 2.8, 740.0)
                    if media_playing
                    else max(base_energy * 1.35, self.ambient_rms * 2.3, 560.0)
                )
            )
            if rms > trigger_lvl:
                self._loud_streak += 1
                if self._loud_streak >= 3 and (now - self._last_trigger) > 0.65:
                    self._last_trigger = now
                    self._loud_streak = 0
                    try:
                        self._on_barge_in()
                    except Exception:
                        pass
            else:
                self._loud_streak = max(0, self._loud_streak - 1)
        else:
            self._loud_streak = 0
        return data

    def close(self):
        return self._inner.close()


class DiabloListener:
    def __init__(
        self,
        on_heard,
        is_speaking_fn,
        on_barge_in=None,
        is_busy_fn=None,
        get_spoken_text_fn=None,
        get_media_peak_fn=None,
        on_wake_fn=None,
        on_wake_end_fn=None,
        on_error=None,
    ):
        self.on_heard = on_heard
        self.is_speaking_fn = is_speaking_fn
        self.on_barge_in = on_barge_in
        self.is_busy_fn = is_busy_fn
        self.get_spoken_text_fn = get_spoken_text_fn
        self.get_media_peak_fn = get_media_peak_fn
        self.on_wake_fn = on_wake_fn
        self.on_wake_end_fn = on_wake_end_fn
        self.on_error = on_error
        self.running = False
        self.wake_only = False
        self.thread = None
        self._last_heard_text = ""
        self._last_heard_time = 0.0
        self._wake_window_until = 0.0
        self._groq_client = None
        self._groq_key_cached = ""
        self._lock = threading.RLock()

    def set_wake_only(self, enabled: bool):
        self.wake_only = bool(enabled)

    def start(self):
        with self._lock:
            if self.running and self.thread and self.thread.is_alive():
                return
            self.running = True
            self.thread = threading.Thread(target=self._loop, daemon=True)
            self.thread.start()

    def stop(self):
        with self._lock:
            self.running = False
            self._wake_window_until = 0.0

    def _get_groq_client(self):
        key = load_env_dict().get("GROQ_API_KEY", "").strip()
        if len(key) < 15:
            return None
        if self._groq_client is None or self._groq_key_cached != key:
            from openai import OpenAI
            self._groq_key_cached = key
            self._groq_client = OpenAI(
                api_key=key,
                base_url="https://api.groq.com/openai/v1",
                timeout=4.0,
                max_retries=0,
            )
        return self._groq_client

    def transcribe_bytes(self, audio_bytes: bytes, filename: str = "voice.webm") -> str:
        if not audio_bytes:
            return ""
        client = self._get_groq_client()
        if client is not None:
            try:
                buf = io.BytesIO(audio_bytes)
                buf.name = filename
                res = client.audio.transcriptions.create(
                    model="whisper-large-v3",
                    file=buf,
                    temperature=0.0,
                    prompt="Diablo, hey Diablo, open, close, YouTube, WhatsApp, Discord, Chrome, Brave, SKlauncher, Antigravity, Bhojpuri, Hindi song, volume, pause, stop, mute.",
                )
                txt = (getattr(res, "text", "") or "").strip()
                if txt.lower().strip(" .,!?") in WHISPER_NOISE_PHRASES:
                    return ""
                return txt
            except Exception as e:
                print(f"[STT WHISPER NOTE] {str(e)[:80]}")
        return ""

    def _transcribe_audio(self, recognizer: sr.Recognizer, audio: sr.AudioData) -> str:
        raw_pcm = audio.get_raw_data(convert_rate=16000, convert_width=2)
        wav_bytes = _normalize_pcm_wav(raw_pcm, sample_rate=16000)
        txt = self.transcribe_bytes(wav_bytes, filename="voice.wav")
        if txt:
            return txt
        return (recognizer.recognize_google(audio, language="en-IN") or "").strip()

    def _is_self_echo(self, heard_text: str) -> bool:
        if not self.get_spoken_text_fn:
            return False
        spoken_text, ended_at = self.get_spoken_text_fn()
        speaking_now = self.is_speaking_fn() if self.is_speaking_fn else False
        if not speaking_now and (time.time() - ended_at > 3.2):
            return False
        if not spoken_text:
            return False

        heard_words = set(re.findall(r"\b[a-zA-Z0-9\u0900-\u097F]+\b", heard_text.lower()))
        cmd_override = {
            "open", "close", "click", "no", "nahi", "not", "said", "see", "look",
            "pause", "play", "volume", "kholo", "khol", "band", "sun", "archived", "archive",
            "button", "channel", "whatsapp", "youtube", "discord", "chrome", "brave", "wrong",
        }
        if not heard_words or (heard_words & INTERRUPT_KEYWORDS) or (heard_words & cmd_override) or WAKE_RE.search(heard_text):
            return False

        spoken_low = spoken_text.lower()
        if len(heard_text.strip()) >= 6 and heard_text.lower().strip() in spoken_low:
            return True
        spoken_words = set(re.findall(r"\b[a-zA-Z0-9\u0900-\u097F]+\b", spoken_low))
        if not spoken_words:
            return False
        return (len(heard_words & spoken_words) / max(1, len(heard_words))) >= 0.72

    def _is_media_playing_now(self, barge_stream=None) -> bool:
        playing = False
        if self.get_media_peak_fn:
            try:
                playing = float(self.get_media_peak_fn()) > 0.02
            except Exception:
                playing = False
        if playing and barge_stream is not None:
            barge_stream.media_last_seen = time.time()
        return playing or (barge_stream is not None and (time.time() - barge_stream.media_last_seen) < 1.6)

    def _apply_filters(self, text: str, media_active: bool, in_wake_window: bool = False) -> tuple[bool, str | None]:
        """Returns (triggered_wake, cleaned_command_or_None). Empty string means wake word spoken alone!"""
        clean = (text or "").strip()
        low = clean.lower().strip(" .,!?")
        if len(low) < 2 or low in WHISPER_NOISE_PHRASES:
            return False, None

        has_wake, tail = extract_after_wake(clean)
        if has_wake:
            # Song lyrics BEFORE "Diablo" were already stripped by extract_after_wake()!
            if len(tail) >= 2 and tail.lower().strip(" .,!?") not in WHISPER_NOISE_PHRASES:
                return True, tail
            return True, ""

        # Inside the clean 8s wake window (music paused/ducked), accept the user's command directly!
        if in_wake_window:
            if len(low) < 3:
                return False, None
            return False, clean

        if self.wake_only:
            if low in INTERRUPT_KEYWORDS:
                return False, clean
            return False, None

        if media_active:
            words = re.findall(r"\b[a-zA-Z0-9\u0900-\u097F]+\b", low)
            if len(words) <= 5 and any(re.search(rf"\b{w}\b", low) for w in MUSIC_ALLOWED_INTENTS):
                return False, clean
            return False, None

        return False, clean

    def _loop(self):
        recognizer = sr.Recognizer()
        recognizer.energy_threshold = 440
        recognizer.dynamic_energy_threshold = False
        recognizer.pause_threshold = 0.42
        recognizer.phrase_threshold = 0.14
        recognizer.non_speaking_duration = 0.16

        retries = 0
        while self.running and retries < 3:
            try:
                with sr.Microphone(sample_rate=16000) as source:
                    retries = 0
                    media_at_start = self._is_media_playing_now()
                    recognizer.adjust_for_ambient_noise(source, duration=0.5)
                    # Don't let music playing at startup lock mic threshold deaf!
                    max_init = 820.0 if media_at_start else 1400.0
                    recognizer.energy_threshold = max(420.0, min(max_init, recognizer.energy_threshold * 1.25))
                    barge_stream = _BargeInStream(
                        source.stream,
                        is_speaking_fn=self.is_speaking_fn,
                        is_busy_fn=self.is_busy_fn,
                        on_barge_in=self.on_barge_in,
                        energy_getter=lambda: recognizer.energy_threshold,
                        get_media_peak_fn=self.get_media_peak_fn,
                    )
                    barge_stream.ambient_rms = max(140.0, min(460.0, recognizer.energy_threshold * 0.45))
                    source.stream = barge_stream
                    print(f"[MIC] Active threshold={recognizer.energy_threshold:.0f}, wake_only={self.wake_only}, media_at_start={media_at_start}")

                    while self.running:
                        try:
                            now_check = time.time()
                            in_wake_window = now_check < self._wake_window_until
                            if not in_wake_window and self._wake_window_until > 0:
                                self._wake_window_until = 0.0
                                if self.on_wake_end_fn:
                                    try:
                                        self.on_wake_end_fn()
                                    except Exception:
                                        pass

                            media_before = self._is_media_playing_now(barge_stream)
                            # Short 3.5s chunks during songs so 'Diablo' triggers fast!
                            limit_sec = 3.5 if (media_before and not in_wake_window) else 10.0
                            audio = recognizer.listen(source, timeout=1.5, phrase_time_limit=limit_sec)
                            if not self.running:
                                continue

                            # Only skip tiny 0.18s post-speech reverb tail — instant listening after executions!
                            if self.get_spoken_text_fn:
                                _sp_txt, _ended_at = self.get_spoken_text_fn()
                                speaking_now = bool(self.is_speaking_fn and self.is_speaking_fn())
                                if not speaking_now and _ended_at > 0 and (time.time() - _ended_at) < 0.18:
                                    continue

                            media_active = (media_before or self._is_media_playing_now(barge_stream)) and not in_wake_window
                            raw_pcm = audio.get_raw_data(convert_rate=16000, convert_width=2)
                            if not _audio_has_real_speech(raw_pcm, 16000, barge_stream.ambient_rms, media_active=media_active):
                                continue

                            clean = (self._transcribe_audio(recognizer, audio) or "").strip()
                            # Semantic echo filter rejects Diablo's own voice while letting user interrupt/talk immediately!
                            if not clean or self._is_self_echo(clean):
                                continue

                            # If Diablo was still speaking when user gave a real command, cut speech IMMEDIATELY!
                            if self.is_speaking_fn and self.is_speaking_fn() and self.on_barge_in:
                                try:
                                    self.on_barge_in()
                                except Exception:
                                    pass

                            in_wake_window = time.time() < self._wake_window_until
                            woke, filtered = self._apply_filters(clean, media_active, in_wake_window=in_wake_window)
                            if not woke and filtered is None:
                                continue

                            if woke:
                                # Immediately pause/duck playing song on "Diablo" wake word!
                                if self.on_wake_fn:
                                    try:
                                        self.on_wake_fn(filtered or "")
                                    except Exception:
                                        pass
                                if not filtered:
                                    self._wake_window_until = time.time() + 8.0
                                    print("[VOICE WAKE] Diablo activated — song paused/ducked, listening for command...")
                                    time.sleep(0.12)
                                    continue

                            # Received full command (either "Diablo <cmd>" or inside wake window)
                            if in_wake_window:
                                self._wake_window_until = 0.0
                            now = time.time()
                            if filtered and (filtered != self._last_heard_text or (now - self._last_heard_time > 1.2)):
                                self._last_heard_text = filtered
                                self._last_heard_time = now
                                print(f"[VOICE HEARD] {filtered}")
                                self.on_heard(filtered)
                        except sr.WaitTimeoutError:
                            if self._wake_window_until > 0 and time.time() >= self._wake_window_until:
                                self._wake_window_until = 0.0
                                if self.on_wake_end_fn:
                                    try:
                                        self.on_wake_end_fn()
                                    except Exception:
                                        pass
                            continue
                        except sr.UnknownValueError:
                            continue
                        except Exception:
                            time.sleep(0.18)
            except Exception as e:
                retries += 1
                msg = f"Microphone error ({retries}/3): {e}"
                print(f"[MIC ERROR] {msg}")
                if self.on_error and retries >= 3:
                    try:
                        self.on_error(msg)
                    except Exception:
                        pass
                time.sleep(1.0)
        self.running = False
