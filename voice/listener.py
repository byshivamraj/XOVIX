from array import array
import io
import math
import re
import threading
import time
import wave
import numpy as np
import speech_recognition as sr
from core.env_store import load_env_dict

INTERRUPT_KEYWORDS = {"stop", "wait", "cancel", "ruko", "bas", "chup", "band", "abort"}
WAKE_RE = re.compile(
    r"(?:\b(?:hey|ok|okay|yo|hi|hello|sun|oye)\s+)?(?:\b(?:xovix|zovix|xobix|sovix|eksovix|zoviks|xovics|exovix|xovis|xovik|zovik)\b|ज़ोविक्स|एक्सोविक्स|जोविक्स|क्सोविक्स)",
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


def _get_native_mic_rate() -> int:
    """Queries the Windows default mic's real sample rate (e.g. 44100/48000 Hz) to avoid ugly MME decimation."""
    try:
        import pyaudio
        pa = pyaudio.PyAudio()
        try:
            info = pa.get_default_input_device_info()
            sr_val = int(round(float(info.get("defaultSampleRate", 16000) or 16000)))
            if 8000 <= sr_val <= 96000:
                return sr_val
        finally:
            pa.terminate()
    except Exception:
        pass
    return 16000


def _enhance_speech_pcm(raw_pcm: bytes, in_rate: int, out_rate: int = 16000, media_active: bool = False) -> bytes:
    """NumPy voice-clarity filter: FFT bandpass cuts music bass (<130Hz) & hiss (>4200Hz) + clean resample to 16kHz."""
    if not raw_pcm or len(raw_pcm) < 4:
        return raw_pcm
    try:
        trimmed = raw_pcm[: len(raw_pcm) - (len(raw_pcm) % 2)]
        x = np.frombuffer(trimmed, dtype=np.int16).astype(np.float32)
        if x.size < 256:
            return raw_pcm
        # Remove DC offset
        x -= float(np.mean(x))
        # Real FFT speech bandpass (stronger bass cut during music playback to suppress beats!)
        n = x.size
        spec = np.fft.rfft(x)
        freqs = np.fft.rfftfreq(n, d=1.0 / float(max(8000, in_rate)))
        low_cut = 185.0 if media_active else 120.0
        high_cut = 4200.0
        mask = np.ones_like(freqs, dtype=np.float32)
        # Smooth cosine roll-off so there is zero metallic ringing
        low_band = freqs < low_cut
        mask[low_band] = 0.0
        trans_lo = (freqs >= low_cut) & (freqs < low_cut + 80.0)
        mask[trans_lo] = 0.5 - 0.5 * np.cos(np.pi * (freqs[trans_lo] - low_cut) / 80.0)
        high_band = freqs > high_cut + 600.0
        mask[high_band] = 0.0
        trans_hi = (freqs > high_cut) & (freqs <= high_cut + 600.0)
        mask[trans_hi] = 0.5 + 0.5 * np.cos(np.pi * (freqs[trans_hi] - high_cut) / 600.0)
        y = np.fft.irfft(spec * mask, n=n).astype(np.float32)

        # Clean linear resample after anti-aliasing low-pass above 4200Hz
        if in_rate != out_rate and in_rate > 0:
            out_n = max(1, int(round(y.size * (float(out_rate) / float(in_rate)))))
            src_idx = np.linspace(0.0, float(y.size - 1), out_n, dtype=np.float32)
            y = np.interp(src_idx, np.arange(y.size, dtype=np.float32), y).astype(np.float32)

        # Gentle speech pre-emphasis boosts consonants ("low volume", "louder", "play", "close")
        y[1:] = y[1:] - 0.18 * y[:-1]
        y = np.clip(y, -32767.0, 32767.0)
        return y.astype(np.int16).tobytes()
    except Exception:
        return raw_pcm


def _normalize_pcm_wav(raw_pcm: bytes, sample_rate: int = 16000, media_active: bool = False) -> bytes:
    """Voice-band filtered + gentle peak normalized WAV (max 3.5x gain so hiss never distorts Intel arrays!)."""
    filtered_pcm = _enhance_speech_pcm(raw_pcm, in_rate=sample_rate, out_rate=16000, media_active=media_active)
    try:
        samples = array("h")
        samples.frombytes(filtered_pcm[: len(filtered_pcm) - (len(filtered_pcm) % 2)])
        if samples:
            peak = max(abs(min(samples)), abs(max(samples)))
            if 240 <= peak < 16000:
                gain = min(3.5, 20000.0 / float(peak))
                samples = array("h", (max(-32767, min(32767, int(s * gain))) for s in samples))
                filtered_pcm = samples.tobytes()
    except Exception:
        pass
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(filtered_pcm)
    return buf.getvalue()


def _audio_has_real_speech(raw_pcm: bytes, sample_rate: int, ambient_rms: float, media_active: bool = False) -> bool:
    """Balanced local VAD: skips short coughs/taps (<0.32s) while catching normal quiet speech."""
    if not raw_pcm or len(raw_pcm) < int(sample_rate * 2 * 0.32):
        return False
    step = max(640, int(sample_rate * 2 * 0.05))
    chunks = [_pcm_rms(raw_pcm[i : i + step]) for i in range(0, len(raw_pcm) - step + 1, step)]
    if not chunks:
        return False
    peak_rms = max(chunks)
    if media_active:
        return peak_rms >= 260.0 and sum(1 for r in chunks if r >= 180.0) >= 2
    min_frame = max(290.0, ambient_rms * 1.65)
    active_frames = sum(1 for r in chunks if r >= min_frame)
    return peak_rms >= min_frame * 1.05 and active_frames >= 2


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
            # Skip 0.42s speaker attack pop; require clearer sustained voice so noise doesn't cut XOVIX mid-reply!
            if speaking and (now - self._speak_started_at) < 0.42:
                self._loud_streak = 0
                return data
            trigger_lvl = (
                max(base_energy * 2.0, self.ambient_rms * 3.0, 850.0)
                if speaking
                else (
                    max(base_energy * 2.1, self.ambient_rms * 3.1, 900.0)
                    if media_playing
                    else max(base_energy * 1.65, self.ambient_rms * 2.6, 720.0)
                )
            )
            if rms > trigger_lvl:
                self._loud_streak += 1
                if self._loud_streak >= 4 and (now - self._last_trigger) > 0.95:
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


class XovixListener:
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
            for wm in ("whisper-large-v3", "whisper-large-v3-turbo"):
                try:
                    buf = io.BytesIO(audio_bytes)
                    buf.name = filename
                    res = client.audio.transcriptions.create(
                        model=wm,
                        file=buf,
                        temperature=0.0,
                        prompt=(
                            "Xovix. Low volume, high volume, lower the volume, raise the volume, louder, quieter, "
                            "lower the sound, mute, unmute, pause, play, stop, resume, next song, close, open. "
                            "Open YouTube and play Hindi songs in low volume. "
                            "WhatsApp, Discord, Brave, Chrome, archived chats, settings, Bhaijan, Rahul. "
                            "Schedule, remind me at 2:25 AM, at 6:30 PM, at 11:55."
                        ),
                    )
                    txt = (getattr(res, "text", "") or "").strip()
                    if txt.lower().strip(" .,!?") in WHISPER_NOISE_PHRASES:
                        return ""
                    return txt
                except Exception as e:
                    print(f"[STT {wm} NOTE] {str(e)[:80]}")
        return ""

    def _transcribe_audio(self, recognizer: sr.Recognizer, audio: sr.AudioData, media_active: bool = False) -> str:
        src_rate = int(getattr(audio, "sample_rate", 16000) or 16000)
        raw_native = audio.get_raw_data(convert_rate=src_rate, convert_width=2)
        wav_bytes = _normalize_pcm_wav(raw_native, sample_rate=src_rate, media_active=media_active)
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
            # Song lyrics BEFORE "Xovix" were already stripped by extract_after_wake()!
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
        recognizer.energy_threshold = 340
        recognizer.dynamic_energy_threshold = False
        # 0.95s pause lets humans breathe mid-sentence without chopping 'open' and 'WhatsApp' into 2 commands!
        recognizer.pause_threshold = 0.95
        recognizer.phrase_threshold = 0.20
        recognizer.non_speaking_duration = 0.38

        native_rate = _get_native_mic_rate()
        retries = 0
        while self.running and retries < 3:
            try:
                # Open mic at native rate (e.g. 44100/48000Hz) so Windows doesn't garble audio via MME resampling!
                try:
                    mic = sr.Microphone(sample_rate=native_rate)
                except Exception:
                    mic = sr.Microphone(sample_rate=16000)
                with mic as source:
                    retries = 0
                    media_at_start = self._is_media_playing_now()
                    recognizer.adjust_for_ambient_noise(source, duration=0.45)
                    # Cap threshold so noisy rooms or music never make XOVIX deaf!
                    max_init = 720.0 if media_at_start else 960.0
                    recognizer.energy_threshold = max(300.0, min(max_init, recognizer.energy_threshold * 1.15))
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
                    print(f"[MIC] Active rate={source.SAMPLE_RATE}Hz threshold={recognizer.energy_threshold:.0f}, wake_only={self.wake_only}, media_at_start={media_at_start}")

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
                            # 6.0s chunk during songs lets full natural wake commands finish without chopping mid-sentence!
                            limit_sec = 6.0 if (media_before and not in_wake_window) else 11.0
                            audio = recognizer.listen(source, timeout=1.5, phrase_time_limit=limit_sec)
                            if not self.running:
                                continue

                            # Skip 0.38s post-speech reverb tail so XOVIX doesn't interrupt/echo itself!
                            if self.get_spoken_text_fn:
                                _sp_txt, _ended_at = self.get_spoken_text_fn()
                                speaking_now = bool(self.is_speaking_fn and self.is_speaking_fn())
                                if not speaking_now and _ended_at > 0 and (time.time() - _ended_at) < 0.38:
                                    continue

                            media_active = (media_before or self._is_media_playing_now(barge_stream)) and not in_wake_window
                            raw_pcm = audio.get_raw_data(convert_rate=16000, convert_width=2)
                            if not _audio_has_real_speech(raw_pcm, 16000, barge_stream.ambient_rms, media_active=media_active):
                                continue

                            clean = (self._transcribe_audio(recognizer, audio, media_active=media_active) or "").strip()
                            # Semantic echo filter rejects XOVIX's own voice while letting user interrupt/talk immediately!
                            if not clean or self._is_self_echo(clean):
                                continue

                            # If XOVIX was still speaking when user gave a real command, cut speech IMMEDIATELY!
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
                                # Immediately pause/duck playing song on "Xovix" wake word!
                                if self.on_wake_fn:
                                    try:
                                        self.on_wake_fn(filtered or "")
                                    except Exception:
                                        pass
                                if not filtered:
                                    self._wake_window_until = time.time() + 8.0
                                    print("[VOICE WAKE] XOVIX activated — song paused/ducked, listening for command...")
                                    time.sleep(0.12)
                                    continue

                            # Received full command (either "Xovix <cmd>" or inside wake window)
                            if in_wake_window:
                                self._wake_window_until = 0.0
                            # Ignore 1-word non-stop background blips ("Do", "Uh", etc.) while executing a real task!
                            f_words = re.findall(r"\b[a-zA-Z0-9\u0900-\u097F]+\b", (filtered or "").lower())
                            is_busy_now = bool(self.is_busy_fn and self.is_busy_fn())
                            if is_busy_now and len(f_words) <= 1 and not (set(f_words) & INTERRUPT_KEYWORDS) and not woke:
                                continue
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
