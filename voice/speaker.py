import asyncio
import os
import queue
import re
import tempfile
import threading
import time
from dotenv import load_dotenv
import edge_tts
import pygame

from core.paths import get_env_path

DEFAULT_ENGLISH_VOICE = "en-US-ChristopherNeural"
DEFAULT_HINDI_VOICE = "hi-IN-MadhurNeural"

HINDI_KEYWORDS = {
    "bhai", "kya", "kaise", "karo", "kar", "raha", "rahi", "rahe",
    "hoon", "haan", "nahi", "theek", "namaste", "aap", "tum",
    "mera", "meri", "mere", "apna", "apni", "badhiya", "shukriya",
    "dost", "bolo", "batao", "kaun", "kab", "kyun", "kahan", "acha",
    "accha", "suno", "samajh", "aaya", "aayi", "gaya", "gayi",
    "karenge", "karta", "karti", "dekho", "chal", "chalo", "shivam",
    "kijiye", "dekh", "liye", "aur", "toh", "ab", "lekin"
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
        self._is_speaking = False
        self._speaking_start_time = 0.0
        self.thread = threading.Thread(target=self._worker, daemon=True)
        self.thread.start()

    @property
    def is_speaking(self) -> bool:
        # Watchdog: if speaking has been active for over 10 seconds, force reset to prevent permanent listener mute
        if self._is_speaking and (time.time() - self._speaking_start_time > 10.0):
            print("[SPEAKER WATCHDOG] Speaking timed out (>10s), auto-resetting is_speaking.")
            self._is_speaking = False
            self._notify_change(False)
        return self._is_speaking

    def _notify_change(self, active: bool):
        if self.on_speaking_change:
            try:
                self.on_speaking_change(active)
            except Exception:
                pass

    def speak(self, text: str):
        clean = (text or "").strip()
        if clean:
            self.queue.put(clean)

    def _resolve_voice(self, text: str):
        env_file = get_env_path()
        if os.path.exists(env_file):
            load_dotenv(env_file, override=True)
        hindi_voice = os.getenv("DIABLO_HINDI_VOICE", DEFAULT_HINDI_VOICE).strip() or DEFAULT_HINDI_VOICE
        english_voice = os.getenv("DIABLO_VOICE", DEFAULT_ENGLISH_VOICE).strip() or DEFAULT_ENGLISH_VOICE
        rate = os.getenv("DIABLO_VOICE_RATE", "+0%").strip() or "+0%"
        pitch = os.getenv("DIABLO_VOICE_PITCH", "-8Hz").strip() or "-8Hz"

        if is_hindi_text(text):
            return hindi_voice, "+0%", "-4Hz"
        return english_voice, rate, pitch

    async def _synthesize(self, text: str, voice: str, rate: str, pitch: str, out_path: str):
        comm = edge_tts.Communicate(text, voice=voice, rate=rate, pitch=pitch)
        await asyncio.wait_for(comm.save(out_path), timeout=5.0)

    def _play_mp3(self, mp3_path: str):
        try:
            pygame.mixer.init()
            pygame.mixer.music.load(mp3_path)
            pygame.mixer.music.play()
            start_t = time.time()
            while pygame.mixer.music.get_busy() and (time.time() - start_t < 15.0):
                pygame.time.Clock().tick(25)
            pygame.mixer.music.unload()
        except Exception as e:
            print(f"[PLAYBACK ERROR] {e}")

    def _fallback_speak_pyttsx3(self, text: str):
        try:
            import pyttsx3
            engine = pyttsx3.init()
            engine.setProperty("rate", 175)
            engine.say(text)
            engine.runAndWait()
        except Exception as e:
            print(f"[VOICE FALLBACK ERROR] {e}")

    def _worker(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        while True:
            text = self.queue.get()
            tmp_file = os.path.join(tempfile.gettempdir(), f"diablo_voice_{os.getpid()}_{int(time.time()*1000)}.mp3")
            try:
                self._is_speaking = True
                self._speaking_start_time = time.time()
                self._notify_change(True)

                voice, rate, pitch = self._resolve_voice(text)
                try:
                    loop.run_until_complete(self._synthesize(text, voice, rate, pitch, tmp_file))
                    self._play_mp3(tmp_file)
                except Exception as net_err:
                    print(f"[EDGE-TTS WARN] {net_err}, using system voice fallback...")
                    self._fallback_speak_pyttsx3(text)
            except Exception as e:
                print(f"[VOICE ERROR] {e}")
            finally:
                if os.path.exists(tmp_file):
                    try:
                        os.remove(tmp_file)
                    except Exception:
                        pass
                self._is_speaking = False
                self._notify_change(False)
                self.queue.task_done()
