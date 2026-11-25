from array import array
import io
import math
import os
import re
import threading
import time
from dotenv import load_dotenv
import speech_recognition as sr

from core.paths import get_env_path


INTERRUPT_KEYWORDS = {"stop", "wait", "cancel", "ruko", "bas", "chup", "band", "no", "nahi", "wrong", "galat"}

WAKE_RE = re.compile(r"\b(diablo|dyablo|diabolo|diavelo|deablo|diable)\b", re.IGNORECASE)

MUSIC_ALLOWED_INTENTS = (
    "stop", "wait", "cancel", "pause", "resume", "play", "next", "previous",
    "mute", "unmute", "volume", "sound", "quiet", "louder", "ruko", "bas",
    "chup", "band", "awaz", "aawaz", "kam", "zyada", "jyada"
)

WHISPER_SILENCE_HALLUCINATIONS = {
    "thank you", "thank you.", "thanks", "thanks for watching", "thanks for watching.",
    "you", "bye", "bye.", "okay", "ok", "oh", "hmm", "uh", "...", ".", "subtitles by", "amara.org"
}


def _pcm_rms(chunk: bytes) -> float:
    if not chunk or len(chunk) < 4:
        return 0.0
    try:
        samples = array("h")
        samples.frombytes(chunk[: len(chunk) - (len(chunk) % 2)])
        if not samples:
            return 0.0
        sq = sum(s * s for s in samples)
        return math.sqrt(sq / len(samples))
    except Exception:
        return 0.0


def _audio_has_real_speech(raw_pcm: bytes, sample_rate: int, ambient_rms: float) -> bool:
    """Rejects short clicks, fan hum, and ambient noise locally before calling cloud STT."""
    if not raw_pcm or len(raw_pcm) < int(sample_rate * 2 * 0.28):
        return False
    step = max(640, int(sample_rate * 2 * 0.04))
    chunk_rms = [_pcm_rms(raw_pcm[i : i + step]) for i in range(0, len(raw_pcm) - step + 1, step)]
    if not chunk_rms:
        return False
    peak_rms = max(chunk_rms)
    min_req = max(520.0, ambient_rms * 2.25)
    return peak_rms >= min_req


class _BargeInStream:
    """Wraps SpeechRecognition MicrophoneStream cleanly for low-false-positive barge-in
    and music-output tracking without dropping opening syllables.
    """

    def __init__(self, inner_stream, is_speaking_fn, is_busy_fn, on_barge_in, energy_getter, get_media_peak_fn=None):
        self._inner = inner_stream
        self._is_speaking_fn = is_speaking_fn
        self._is_busy_fn = is_busy_fn
        self._on_barge_in = on_barge_in
        self._energy_getter = energy_getter
        self._get_media_peak_fn = get_media_peak_fn
        self.ambient_rms = 180.0
        self.media_last_seen = 0.0
        self._loud_streak = 0
        self._last_trigger = 0.0
        self._chunk_idx = 0

    def read(self, size):
        data = self._inner.read(size)
        speaking = self._is_speaking_fn() if self._is_speaking_fn else False
        busy = self._is_busy_fn() if self._is_busy_fn else False

        self._chunk_idx += 1
        if self._get_media_peak_fn and (self._chunk_idx % 4 == 0):
            try:
                if float(self._get_media_peak_fn()) > 0.025:
                    self.media_last_seen = time.time()
            except Exception:
                pass

        media_playing = (time.time() - self.media_last_seen) < 1.2
        rms = _pcm_rms(data)
        base_energy = max(360.0, float(self._energy_getter() or 440.0))

        # Adapt noise baseline only during quiet idle moments
        if not speaking and not media_playing and rms < base_energy * 0.95:
            self.ambient_rms = self.ambient_rms * 0.95 + rms * 0.05

        if (speaking or busy) and self._on_barge_in:
            # High margin during active playback so fan noise or song bleed doesn't false-trigger HUD
            trigger_lvl = (
                max(base_energy * 2.15, self.ambient_rms * 3.8, 760.0)
                if (speaking or media_playing)
                else max(base_energy * 1.45, self.ambient_rms * 2.8, 560.0)
            )
            if rms > trigger_lvl:
                self._loud_streak += 1
                now = time.time()
                if self._loud_streak >= 4 and (now - self._last_trigger) > 1.0:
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
    ):
        self.on_heard = on_heard
        self.is_speaking_fn = is_speaking_fn
        self.on_barge_in = on_barge_in
        self.is_busy_fn = is_busy_fn
        self.get_spoken_text_fn = get_spoken_text_fn
        self.get_media_peak_fn = get_media_peak_fn
        self.running = False
        self.thread = None
        self._last_heard_text = ""
        self._last_heard_time = 0.0
        self._groq_client = None
        self._groq_key_cached = ""

    def start(self):
        if self.running:
            return
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False

    def _get_groq_client(self):
        env_file = get_env_path()
        if os.path.exists(env_file):
            load_dotenv(env_file, override=False)
        key = os.getenv("GROQ_API_KEY", "").strip()
        if len(key) < 15:
            return None
        if self._groq_client is None or self._groq_key_cached != key:
            from openai import OpenAI
            self._groq_key_cached = key
            self._groq_client = OpenAI(
                api_key=key,
                base_url="https://api.groq.com/openai/v1",
                timeout=4.5,
                max_retries=0,
            )
        return self._groq_client

    def _transcribe_audio(self, recognizer: sr.Recognizer, audio: sr.AudioData) -> str:
        """Primary: Groq whisper-large-v3-turbo (~0.25s, domain-prompted for English+Hindi+Diablo).
        Fallback: Google Web Speech (en-IN).
        """
        client = self._get_groq_client()
        if client is not None:
            try:
                wav_bytes = audio.get_wav_data(convert_rate=16000, convert_width=2)
                buf = io.BytesIO(wav_bytes)
                buf.name = "voice.wav"
                res = client.audio.transcriptions.create(
                    model="whisper-large-v3-turbo",
                    file=buf,
                    temperature=0.0,
                    prompt="Diablo, hey Diablo, stop, pause, WhatsApp, YouTube, Spotify, Chrome, Notepad, VS Code, volume, mute, scroll, click, Hindi, Hinglish, Rahul, Shivam.",
                )
                txt = (getattr(res, "text", "") or "").strip()
                if txt.lower() in WHISPER_SILENCE_HALLUCINATIONS:
                    return ""
                if txt:
                    return txt
            except Exception as e:
                print(f"[STT WHISPER FALLBACK] {str(e)[:80]}")

        return (recognizer.recognize_google(audio, language="en-IN") or "").strip()

    def _is_self_echo(self, heard_text: str) -> bool:
        """Filters speaker-bleed phrases that closely match what Diablo just spoke."""
        if not self.get_spoken_text_fn:
            return False
        spoken_text, ended_at = self.get_spoken_text_fn()
        speaking_now = self.is_speaking_fn() if self.is_speaking_fn else False
        if not speaking_now and (time.time() - ended_at > 2.2):
            return False
        if not spoken_text:
            return False

        heard_words = set(re.findall(r"\b[a-zA-Z0-9\u0900-\u097F]+\b", heard_text.lower()))
        if not heard_words or (heard_words & INTERRUPT_KEYWORDS) or WAKE_RE.search(heard_text):
            return False

        spoken_low = spoken_text.lower()
        if len(heard_text.strip()) >= 6 and heard_text.lower().strip() in spoken_low:
            return True

        spoken_words = set(re.findall(r"\b[a-zA-Z0-9\u0900-\u097F]+\b", spoken_low))
        if not spoken_words:
            return False
        overlap = len(heard_words & spoken_words) / max(1, len(heard_words))
        return overlap >= 0.65 and len(heard_words) >= 2

    @staticmethod
    def _filter_music_bleed(text: str, media_was_playing: bool) -> str | None:
        """When a song/video is actively playing out of PC speakers, discard random song lyrics
        unless the speaker invoked 'Diablo' or issued a direct playback/volume/stop command.
        """
        clean = text.strip()
        if not media_was_playing:
            # Normalize single phonetic slip on wake greeting only
            return re.sub(r"^(?:hey\s+|ok\s+)?yellow\b", "Diablo", clean, flags=re.IGNORECASE)

        if WAKE_RE.search(clean):
            # Cleanly fix minor phonetic spelling variants to Diablo
            fixed = WAKE_RE.sub("Diablo", clean)
            stripped = re.sub(r"^(?:hey|ok|yo)?\s*diablo[\s,:\-]*", "", fixed, flags=re.IGNORECASE).strip()
            return stripped if len(stripped) >= 2 else fixed

        low = clean.lower()
        words = re.findall(r"\b[a-zA-Z0-9\u0900-\u097F]+\b", low)
        if len(words) <= 5 and any(re.search(rf"\b{w}\b", low) for w in MUSIC_ALLOWED_INTENTS):
            return clean

        return None

    def _loop(self):
        recognizer = sr.Recognizer()
        recognizer.energy_threshold = 440
        recognizer.dynamic_energy_threshold = False
        recognizer.pause_threshold = 0.78
        recognizer.phrase_threshold = 0.25
        recognizer.non_speaking_duration = 0.30

        try:
            with sr.Microphone(sample_rate=16000) as source:
                recognizer.adjust_for_ambient_noise(source, duration=0.8)
                recognizer.energy_threshold = max(440.0, min(2600.0, recognizer.energy_threshold * 1.40))
                barge_stream = _BargeInStream(
                    source.stream,
                    is_speaking_fn=self.is_speaking_fn,
                    is_busy_fn=self.is_busy_fn,
                    on_barge_in=self.on_barge_in,
                    energy_getter=lambda: recognizer.energy_threshold,
                    get_media_peak_fn=self.get_media_peak_fn,
                )
                barge_stream.ambient_rms = max(140.0, recognizer.energy_threshold * 0.45)
                source.stream = barge_stream
                print(f"[MIC] Calibrated threshold={recognizer.energy_threshold:.0f} (Whisper+Echo+Music Guard active)")

                while self.running:
                    try:
                        audio = recognizer.listen(source, timeout=2.5, phrase_time_limit=16)
                        if not self.running:
                            continue

                        raw_pcm = audio.get_raw_data(convert_rate=16000, convert_width=2)
                        if not _audio_has_real_speech(raw_pcm, 16000, barge_stream.ambient_rms):
                            continue

                        media_playing_now = False
                        if self.get_media_peak_fn:
                            try:
                                media_playing_now = float(self.get_media_peak_fn()) > 0.025
                            except Exception:
                                pass
                        media_active = media_playing_now or ((time.time() - barge_stream.media_last_seen) < 2.2)

                        text = self._transcribe_audio(recognizer, audio)
                        clean = (text or "").strip()
                        if len(clean) < 2:
                            continue
                        if self._is_self_echo(clean):
                            print(f"[MIC SELF-ECHO IGNORED] {clean}")
                            continue

                        filtered = self._filter_music_bleed(clean, media_active and not (self.is_speaking_fn() if self.is_speaking_fn else False))
                        if filtered is None:
                            print(f"[MIC SONG LYRICS IGNORED] {clean}")
                            continue

                        now = time.time()
                        if filtered != self._last_heard_text or (now - self._last_heard_time > 2.0):
                            self._last_heard_text = filtered
                            self._last_heard_time = now
                            print(f"[VOICE HEARD] {filtered}")
                            self.on_heard(filtered)
                    except sr.WaitTimeoutError:
                        continue
                    except sr.UnknownValueError:
                        continue
                    except Exception:
                        time.sleep(0.20)
        except Exception as e:
            print(f"[MIC ERROR] Could not initialize microphone: {e}")
            self.running = False
