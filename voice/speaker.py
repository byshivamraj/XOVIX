import asyncio
import os
import queue
import re
import tempfile
import threading
from dotenv import load_dotenv
import edge_tts
import pygame

from core.paths import get_env_path

DEFAULT_ENGLISH_VOICE = "en-US-ChristopherNeural"
DEFAULT_HINDI_VOICE = "hi-IN-MadhurNeural"

HINDI_KEYWORDS = {
    "bhai", "kya", "kaise", "kaisa", "kaisi", "karo", "karna", "kar", "raha", "rahi", "rahe",
    "hoon", "haan", "nahi", "theek", "thik", "namaste", "aap", "tum",
    "mera", "meri", "mere", "apna", "apni", "badhiya", "shukriya",
    "dost", "bolo", "batao", "bata", "kaun", "kab", "kyun", "kahan", "acha",
    "accha", "suno", "samajh", "aaya", "aayi", "gaya", "gayi", "mast", "yaar",
    "karenge", "karta", "karti", "dekho", "chal", "chalo", "khol", "kholo",
    "kijiye", "dekh", "liye", "aur", "toh", "ab", "lekin", "bhej", "bhejo",
    "band", "chalao", "sunao", "likho", "mujhe", "humne", "maine", "diya", "gayi"
}


def is_hindi_text(text: str) -> bool:
    if not text:
        return False
    # 1. Any Devanagari character (U+0900 to U+097F)
    for ch in text:
        if '\u0900' <= ch <= '\u097F':
            return True
    # 2. Hinglish romanized words detection
    words = [w.lower() for w in re.findall(r"\b[a-zA-Z]+\b", text)]
    if not words:
        return False
    matched = [w for w in words if w in HINDI_KEYWORDS]
    if len(words) <= 4:
        return len(matched) >= 1
    return len(matched) >= 2 or (len(matched) / len(words) > 0.18)


class DiabloSpeaker:
    def __init__(self, on_speaking_change=None):
        self.on_speaking_change = on_speaking_change
        self.queue = queue.Queue()
        self.is_speaking = False
        self.speech_epoch = 0
        self.current_spoken_text = ""
        self.last_spoken_text = ""
        self.speaking_ended_at = 0.0
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._pyttsx_engine = None
        self.thread = threading.Thread(target=self._worker, daemon=True)
        self.thread.start()

    def get_recent_spoken_text(self) -> tuple[str, float]:
        with self._lock:
            combined = f"{self.current_spoken_text} {self.last_spoken_text}".strip()
            return combined, self.speaking_ended_at

    def stop_now(self):
        """Immediately stops current playback and drops queued utterances."""
        with self._lock:
            self.speech_epoch += 1
            self._stop_event.set()
            if self.current_spoken_text:
                self.last_spoken_text = self.current_spoken_text
                self.current_spoken_text = ""
            self.is_speaking = False
        while not self.queue.empty():
            try:
                self.queue.get_nowait()
                self.queue.task_done()
            except Exception:
                break
        try:
            if pygame.mixer.get_init():
                pygame.mixer.music.stop()
                pygame.mixer.music.unload()
        except Exception:
            pass
        try:
            if self._pyttsx_engine is not None:
                self._pyttsx_engine.stop()
        except Exception:
            pass
        if self.on_speaking_change:
            try:
                self.on_speaking_change(False)
            except Exception:
                pass

    def speak(self, text: str):
        clean = (text or "").strip()
        if clean:
            with self._lock:
                self._stop_event.clear()
                epoch = self.speech_epoch
            self.queue.put((epoch, clean))

    def _resolve_voice(self, text: str):
        env_file = get_env_path()
        if os.path.exists(env_file):
            load_dotenv(env_file, override=True)
        hindi_voice = os.getenv("DIABLO_HINDI_VOICE", DEFAULT_HINDI_VOICE).strip() or DEFAULT_HINDI_VOICE
        english_voice = os.getenv("DIABLO_VOICE", DEFAULT_ENGLISH_VOICE).strip() or DEFAULT_ENGLISH_VOICE
        rate = os.getenv("DIABLO_VOICE_RATE", "+0%").strip() or "+0%"
        pitch = os.getenv("DIABLO_VOICE_PITCH", "-8Hz").strip() or "-8Hz"

        if is_hindi_text(text):
            # Use authentic Indian Hindi male voice
            return hindi_voice, "+0%", "-4Hz"
        return english_voice, rate, pitch

    async def _synthesize(self, text: str, voice: str, rate: str, pitch: str, out_path: str):
        comm = edge_tts.Communicate(text, voice=voice, rate=rate, pitch=pitch)
        await comm.save(out_path)

    def _play_mp3(self, mp3_path: str, expected_epoch: int):
        if expected_epoch != self.speech_epoch or self._stop_event.is_set():
            return
        pygame.mixer.init()
        pygame.mixer.music.load(mp3_path)
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            if expected_epoch != self.speech_epoch or self._stop_event.is_set():
                pygame.mixer.music.stop()
                break
            pygame.time.Clock().tick(40)
        try:
            pygame.mixer.music.unload()
        except Exception:
            pass

    def _fallback_speak_pyttsx3(self, text: str, expected_epoch: int):
        if expected_epoch != self.speech_epoch or self._stop_event.is_set():
            return
        try:
            import pyttsx3
            engine = pyttsx3.init()
            self._pyttsx_engine = engine
            engine.setProperty("rate", 170)
            engine.say(text)
            engine.runAndWait()
        except Exception as e:
            print(f"[VOICE FALLBACK ERROR] {e}")
        finally:
            self._pyttsx_engine = None

    def _worker(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        while True:
            item = self.queue.get()
            expected_epoch, text = item if isinstance(item, tuple) else (self.speech_epoch, str(item))
            if expected_epoch != self.speech_epoch or self._stop_event.is_set():
                self.queue.task_done()
                continue

            tmp_file = os.path.join(tempfile.gettempdir(), f"diablo_voice_{os.getpid()}_{id(text)}.mp3")
            try:
                with self._lock:
                    self.is_speaking = True
                    self.current_spoken_text = text
                if self.on_speaking_change:
                    self.on_speaking_change(True)

                voice, rate, pitch = self._resolve_voice(text)
                try:
                    loop.run_until_complete(self._synthesize(text, voice, rate, pitch, tmp_file))
                    if expected_epoch == self.speech_epoch and not self._stop_event.is_set():
                        self._play_mp3(tmp_file, expected_epoch)
                except Exception as net_err:
                    if expected_epoch == self.speech_epoch and not self._stop_event.is_set():
                        print(f"[EDGE-TTS WARN] {net_err}, using system voice fallback...")
                        self._fallback_speak_pyttsx3(text, expected_epoch)
            except Exception as e:
                print(f"[VOICE ERROR] {e}")
            finally:
                if os.path.exists(tmp_file):
                    try:
                        os.remove(tmp_file)
                    except Exception:
                        pass
                with self._lock:
                    if self.current_spoken_text:
                        self.last_spoken_text = self.current_spoken_text
                        self.current_spoken_text = ""
                    self.speaking_ended_at = os.times()[4] if False else __import__("time").time()
                    self.is_speaking = False
                if self.on_speaking_change:
                    self.on_speaking_change(False)
                self.queue.task_done()
