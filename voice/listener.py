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
        recognizer.energy_threshold = 280
        recognizer.dynamic_energy_threshold = True
        # Ultra-fast turnaround after user finishes talking
        recognizer.pause_threshold = 0.42
        recognizer.phrase_threshold = 0.2
        recognizer.non_speaking_duration = 0.3

        try:
            with sr.Microphone() as source:
                recognizer.adjust_for_ambient_noise(source, duration=0.5)
                print("[MIC] Active and listening for English & Hindi commands...")
                while self.running:
                    # Do not listen while Diablo is speaking
                    if self.is_speaking_fn():
                        time.sleep(0.12)
                        continue
                    try:
                        audio = recognizer.listen(source, timeout=1.5, phrase_time_limit=12)
                        if not self.running or self.is_speaking_fn():
                            continue
                        # Use en-IN which natively captures both Indian English and Hindi/Hinglish flawlessly
                        text = recognizer.recognize_google(audio, language="en-IN")
                        clean = (text or "").strip()
                        now = time.time()
                        # Anti-spam duplicate filter
                        if clean and (clean != self._last_heard_text or (now - self._last_heard_time > 1.8)):
                            self._last_heard_text = clean
                            self._last_heard_time = now
                            print(f"[VOICE HEARD] {clean}")
                            self.on_heard(clean)
                    except sr.WaitTimeoutError:
                        continue
                    except sr.UnknownValueError:
                        continue
                    except Exception as e:
                        time.sleep(0.2)
        except Exception as e:
            print(f"[MIC ERROR] Could not initialize microphone: {e}")
            self.running = False
