from array import array
import math
import re
import threading
import time
import speech_recognition as sr


INTERRUPT_KEYWORDS = {"stop", "wait", "cancel", "ruko", "bas", "chup", "band", "no", "nahi", "wrong", "galat"}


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


class _BargeInStream:
    """Wraps SpeechRecognition MicrophoneStream to detect user speech onset in real-time (~190ms)
    and interrupt active speech/work immediately without losing the beginning of the user's phrase.
    """

    def __init__(self, inner_stream, is_speaking_fn, is_busy_fn, on_barge_in, energy_getter):
        self._inner = inner_stream
        self._is_speaking_fn = is_speaking_fn
        self._is_busy_fn = is_busy_fn
        self._on_barge_in = on_barge_in
        self._energy_getter = energy_getter
        self._ambient_rms = 140.0
        self._loud_streak = 0
        self._last_trigger = 0.0

    def read(self, size):
        data = self._inner.read(size)
        speaking = self._is_speaking_fn() if self._is_speaking_fn else False
        busy = self._is_busy_fn() if self._is_busy_fn else False

        rms = _pcm_rms(data)
        base_energy = max(220.0, float(self._energy_getter() or 320.0))
        # When quiet and idle, adapt ambient noise baseline smoothly
        if not speaking and rms < base_energy * 1.1:
            self._ambient_rms = self._ambient_rms * 0.94 + rms * 0.06

        if (speaking or busy) and self._on_barge_in:
            # Higher trigger margin while speakers are actively playing so self-echo doesn't false-trigger
            trigger_lvl = (
                max(base_energy * 1.95, self._ambient_rms * 3.2, 540.0)
                if speaking
                else max(base_energy * 1.25, self._ambient_rms * 2.2, 300.0)
            )
            if rms > trigger_lvl:
                self._loud_streak += 1
                now = time.time()
                if self._loud_streak >= 3 and (now - self._last_trigger) > 0.9:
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
    ):
        self.on_heard = on_heard
        self.is_speaking_fn = is_speaking_fn
        self.on_barge_in = on_barge_in
        self.is_busy_fn = is_busy_fn
        self.get_spoken_text_fn = get_spoken_text_fn
        self.running = False
        self.thread = None
        self._last_heard_text = ""
        self._last_heard_time = 0.0

    def start(self):
        if self.running:
            return
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False

    def _is_self_echo(self, heard_text: str) -> bool:
        """Filters speaker-bleed phrases that closely match what Diablo just spoke."""
        if not self.get_spoken_text_fn:
            return False
        spoken_text, ended_at = self.get_spoken_text_fn()
        speaking_now = self.is_speaking_fn() if self.is_speaking_fn else False
        if not speaking_now and (time.time() - ended_at > 2.0):
            return False
        if not spoken_text:
            return False

        heard_words = set(re.findall(r"\b[a-zA-Z0-9\u0900-\u097F]+\b", heard_text.lower()))
        if not heard_words or (heard_words & INTERRUPT_KEYWORDS):
            return False

        spoken_low = spoken_text.lower()
        if len(heard_text.strip()) >= 6 and heard_text.lower().strip() in spoken_low:
            return True

        spoken_words = set(re.findall(r"\b[a-zA-Z0-9\u0900-\u097F]+\b", spoken_low))
        if not spoken_words:
            return False
        overlap = len(heard_words & spoken_words) / max(1, len(heard_words))
        return overlap >= 0.68 and len(heard_words) >= 2

    def _loop(self):
        recognizer = sr.Recognizer()
        recognizer.energy_threshold = 300
        recognizer.dynamic_energy_threshold = True
        recognizer.dynamic_energy_adjustment_damping = 0.15
        recognizer.dynamic_energy_ratio = 1.6
        # Snappy thresholds so barge-in & complete multi-step commands respond fast
        recognizer.pause_threshold = 0.85
        recognizer.phrase_threshold = 0.22
        recognizer.non_speaking_duration = 0.35

        try:
            with sr.Microphone() as source:
                recognizer.adjust_for_ambient_noise(source, duration=0.55)
                source.stream = _BargeInStream(
                    source.stream,
                    is_speaking_fn=self.is_speaking_fn,
                    is_busy_fn=self.is_busy_fn,
                    on_barge_in=self.on_barge_in,
                    energy_getter=lambda: recognizer.energy_threshold,
                )
                print("[MIC] Active with live barge-in listening (English & Hindi)...")
                while self.running:
                    try:
                        audio = recognizer.listen(source, timeout=2.5, phrase_time_limit=18)
                        if not self.running:
                            continue
                        # en-IN accurately captures Indian English, Hindi, and Hinglish together
                        text = recognizer.recognize_google(audio, language="en-IN")
                        clean = (text or "").strip()
                        if len(clean) < 2:
                            continue
                        if self._is_self_echo(clean):
                            print(f"[MIC ECHO IGNORED] {clean}")
                            continue
                        now = time.time()
                        if clean != self._last_heard_text or (now - self._last_heard_time > 2.0):
                            self._last_heard_text = clean
                            self._last_heard_time = now
                            print(f"[VOICE HEARD] {clean}")
                            self.on_heard(clean)
                    except sr.WaitTimeoutError:
                        continue
                    except sr.UnknownValueError:
                        continue
                    except Exception:
                        time.sleep(0.20)
        except Exception as e:
            print(f"[MIC ERROR] Could not initialize microphone: {e}")
            self.running = False
