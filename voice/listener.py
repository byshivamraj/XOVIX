import threading
import time
import speech_recognition as sr


class DiabloListener:
    def __init__(self, on_heard, is_speaking_fn):
        self.on_heard = on_heard
        self.is_speaking_fn = is_speaking_fn
        self.running = False
        self.thread = None
        self._last_heard_text = ""
        self._last_heard_time = 0.0
        self._was_speaking = False
        self._speaking_ended_at = 0.0

    def start(self):
        if self.running:
            return
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False

    def _loop(self):
        recognizer = sr.Recognizer()
        recognizer.energy_threshold = 320
        recognizer.dynamic_energy_threshold = True
        recognizer.dynamic_energy_adjustment_damping = 0.15
        recognizer.dynamic_energy_ratio = 1.65
        # Patient thresholds so multi-step & natural commands are captured completely without chopping
        recognizer.pause_threshold = 1.45
        recognizer.phrase_threshold = 0.25
        recognizer.non_speaking_duration = 0.50

        try:
            with sr.Microphone() as source:
                recognizer.adjust_for_ambient_noise(source, duration=0.6)
                print("[MIC] Active and patiently listening for complete English & Hindi commands...")
                while self.running:
                    speaking_now = self.is_speaking_fn()
                    if speaking_now:
                        self._was_speaking = True
                        time.sleep(0.10)
                        continue
                    if self._was_speaking:
                        self._was_speaking = False
                        self._speaking_ended_at = time.time()

                    # Tail cooldown after Diablo stops talking to prevent speaker echo capture
                    if time.time() - self._speaking_ended_at < 0.55:
                        time.sleep(0.10)
                        continue

                    try:
                        audio = recognizer.listen(source, timeout=4.0, phrase_time_limit=25)
                        if not self.running or self.is_speaking_fn():
                            continue
                        # en-IN accurately captures Indian English, Hindi, and Hinglish together
                        text = recognizer.recognize_google(audio, language="en-IN")
                        clean = (text or "").strip()
                        now = time.time()
                        if len(clean) >= 2 and (clean != self._last_heard_text or (now - self._last_heard_time > 2.2)):
                            self._last_heard_text = clean
                            self._last_heard_time = now
                            print(f"[VOICE HEARD] {clean}")
                            self.on_heard(clean)
                    except sr.WaitTimeoutError:
                        continue
                    except sr.UnknownValueError:
                        continue
                    except Exception:
                        time.sleep(0.25)
        except Exception as e:
            print(f"[MIC ERROR] Could not initialize microphone: {e}")
            self.running = False
