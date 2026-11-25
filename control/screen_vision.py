import io
from PIL import Image
import mss


def capture_screen_bytes(max_width: int = 1366) -> tuple[bytes, int, int]:
    """Captures the screen and returns (jpeg_bytes, screen_w, screen_h).
    Optimized for crisp text/UI legibility and fast multimodal inference.
    """
    img = None
    screen_w, screen_h = 1920, 1080

    # 1. Primary: MSS (High-performance multi-monitor capture)
    try:
        with mss.mss() as sct:
            mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            raw = sct.grab(mon)
            screen_w, screen_h = raw.width, raw.height
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    except Exception:
        pass

    # 2. Secondary fallback: PIL ImageGrab
    if img is None:
        try:
            from PIL import ImageGrab
            grabbed = ImageGrab.grab(all_screens=True)
            screen_w, screen_h = grabbed.size
            img = grabbed.convert("RGB")
        except Exception:
            pass

    # 3. Tertiary fallback: PyAutoGUI screenshot
    if img is None:
        try:
            import pyautogui
            shot = pyautogui.screenshot()
            screen_w, screen_h = shot.size
            img = shot.convert("RGB")
        except Exception:
            pass

    # 4. Final safety fallback: Query screen dimensions via win32api or pyautogui
    if img is None:
        try:
            import win32api
            import win32con
            screen_w = win32api.GetSystemMetrics(win32con.SM_CXSCREEN)
            screen_h = win32api.GetSystemMetrics(win32con.SM_CYSCREEN)
        except Exception:
            try:
                import pyautogui
                screen_w, screen_h = pyautogui.size()
            except Exception:
                screen_w, screen_h = 1920, 1080
        img = Image.new("RGB", (screen_w, screen_h), color=(20, 20, 25))

    # Resize for faster transmission to vision model while preserving aspect ratio
    if img.width > max_width:
        ratio = max_width / float(img.width)
        target_h = int(img.height * ratio)
        img = img.resize((max_width, target_h), Image.Resampling.BILINEAR)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=72)
    return buf.getvalue(), screen_w, screen_h
