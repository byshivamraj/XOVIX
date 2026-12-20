import io
import threading
import time
import mss
from PIL import Image

_TLS = threading.local()
_FRAME_CACHE_LOCK = threading.Lock()
_FRAME_CACHE: dict[tuple[int, int, int, bool], tuple[float, tuple[bytes, int, int, int, int]]] = {}


def _get_sct():
    """Returns a reusable thread-local MSS instance (avoids slow per-frame GDI allocation!)."""
    sct = getattr(_TLS, "sct", None)
    if sct is None:
        cls = getattr(mss, "MSS", mss.mss)
        sct = cls()
        _TLS.sct = sct
    return sct


def _reset_sct():
    sct = getattr(_TLS, "sct", None)
    if sct is not None:
        try:
            sct.close()
        except Exception:
            pass
        _TLS.sct = None


def list_monitors() -> list[dict]:
    """Lists connected monitors with origin offsets and dimensions."""
    out = []
    try:
        sct = _get_sct()
        for idx, mon in enumerate(sct.monitors):
            if idx == 0:
                continue
            out.append({
                "index": idx,
                "left": int(mon["left"]),
                "top": int(mon["top"]),
                "width": int(mon["width"]),
                "height": int(mon["height"]),
                "label": f"Display {idx} ({mon['width']}x{mon['height']})",
            })
    except Exception:
        _reset_sct()
    if not out:
        try:
            import ctypes
            w = ctypes.windll.user32.GetSystemMetrics(0)
            h = ctypes.windll.user32.GetSystemMetrics(1)
        except Exception:
            w, h = 1920, 1080
        out.append({"index": 1, "left": 0, "top": 0, "width": w, "height": h, "label": f"Display 1 ({w}x{h})"})
    return out


def _draw_arrow_cursor(img: Image.Image, cx: int, cy: int):
    """Draws a sharp, high-visibility Windows-style arrow pointer on the captured frame."""
    from PIL import ImageDraw
    draw = ImageDraw.Draw(img)
    s = max(1.0, img.width / 820.0)
    pts = [
        (cx, cy),
        (cx, cy + int(17 * s)),
        (cx + int(4.5 * s), cy + int(13 * s)),
        (cx + int(8 * s), cy + int(20 * s)),
        (cx + int(10.5 * s), cy + int(18.5 * s)),
        (cx + int(7 * s), cy + int(11.5 * s)),
        (cx + int(12.5 * s), cy + int(11.5 * s)),
    ]
    draw.polygon(pts, fill=(255, 255, 255), outline=(0, 0, 0))
    # Subtle crisp outer shadow rim so arrow stands out on white backgrounds too
    draw.line(pts + [pts[0]], fill=(0, 0, 0), width=max(1, int(round(1.4 * s))))


def _get_cursor_xy() -> tuple[int, int, bool]:
    try:
        import ctypes

        class _POINT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        pt = _POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            return int(pt.x), int(pt.y), True
    except Exception:
        pass
    return 0, 0, False


_DXCAM_LOCK = threading.Lock()
_DXCAM_OBJ = None
_DXCAM_USERS = 0
_DXCAM_FAILED = False


def acquire_fast_capture():
    """Starts shared 30-60 FPS DXGI GPU Desktop Duplication while a remote viewer is connected."""
    global _DXCAM_OBJ, _DXCAM_USERS, _DXCAM_FAILED
    with _DXCAM_LOCK:
        _DXCAM_USERS += 1
        if _DXCAM_OBJ is not None or _DXCAM_FAILED:
            return
        try:
            import dxcam
            cam = dxcam.create(output_color="BGR")
            if cam is not None:
                cam.start(target_fps=60, video_mode=True)
                _DXCAM_OBJ = cam
        except Exception:
            _DXCAM_FAILED = True
            _DXCAM_OBJ = None


def release_fast_capture():
    """Stops DXGI capture cleanly when last phone remote disconnects (0% idle GPU/CPU!)."""
    global _DXCAM_OBJ, _DXCAM_USERS
    with _DXCAM_LOCK:
        _DXCAM_USERS = max(0, _DXCAM_USERS - 1)
        if _DXCAM_USERS == 0 and _DXCAM_OBJ is not None:
            try:
                _DXCAM_OBJ.stop()
            except Exception:
                pass
            _DXCAM_OBJ = None


def _draw_arrow_cv2(arr, cx: int, cy: int):
    import cv2
    import numpy as np
    s = max(1.0, arr.shape[1] / 820.0)
    pts = np.array([
        [cx, cy],
        [cx, cy + int(17 * s)],
        [cx + int(4.5 * s), cy + int(13 * s)],
        [cx + int(8 * s), cy + int(20 * s)],
        [cx + int(10.5 * s), cy + int(18.5 * s)],
        [cx + int(7 * s), cy + int(11.5 * s)],
        [cx + int(12.5 * s), cy + int(11.5 * s)],
    ], dtype=np.int32)
    cv2.fillPoly(arr, [pts], (255, 255, 255))
    cv2.polylines(arr, [pts], True, (0, 0, 0), max(1, int(round(1.5 * s))))


def capture_screen_hd_with_sig(
    monitor_index: int = 1,
    max_width: int = 1280,
    quality: int = 58,
    prev_sig: int = -1,
) -> tuple[bytes | None, int]:
    """30-60 FPS DXGI (dxcam + OpenCV) capture with seamless MSS fallback + fast dirty check.
    Returns (jpeg_bytes_or_None_if_unchanged, current_sig).
    """
    import zlib

    # 1. Fast path: DXCam (DXGI GPU capture, ~15ms total incl. 1280px resize + JPEG!)
    if monitor_index == 1 and _DXCAM_OBJ is not None:
        try:
            import cv2
            import numpy as np
            fr = _DXCAM_OBJ.get_latest_frame()
            if fr is not None:
                px, py, c_ok = _get_cursor_xy()
                # Ultra-fast strided copy sample (~0.1ms!) + cursor coordinates
                sample = np.ascontiguousarray(fr[::32, ::32, 0])
                px_sig = zlib.adler32(sample.tobytes())
                sig = (px_sig << 16) ^ ((px & 0xFFFF) * 31) ^ (py & 0xFFFF) ^ 0x1
                if prev_sig != -1 and sig == prev_sig:
                    return None, sig

                sh, sw = fr.shape[0], fr.shape[1]
                if max_width and sw > max_width:
                    small = cv2.resize(fr, (max_width, max(1, int(sh * max_width / sw))), interpolation=cv2.INTER_LINEAR)
                else:
                    small = fr.copy()
                if c_ok:
                    nx = px / max(1.0, float(sw))
                    ny = py / max(1.0, float(sh))
                    if 0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0:
                        _draw_arrow_cv2(small, int(nx * (small.shape[1] - 1)), int(ny * (small.shape[0] - 1)))
                ok, enc = cv2.imencode(".jpg", small, [int(cv2.IMWRITE_JPEG_QUALITY), max(30, min(92, int(quality)))])
                if ok:
                    return enc.tobytes(), sig
        except Exception:
            pass

    # 2. Fallback: Persistent MSS (supports secondary monitors / hybrid GPUs!)
    for attempt in range(2):
        try:
            sct = _get_sct()
            if monitor_index < 0 or monitor_index >= len(sct.monitors):
                monitor_index = 1 if len(sct.monitors) > 1 else 0
            mon = sct.monitors[monitor_index]
            ox, oy = int(mon["left"]), int(mon["top"])
            sw, sh = int(mon["width"]), int(mon["height"])
            raw = sct.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

            px, py, c_ok = _get_cursor_xy()
            thumb = img.resize((32, 18), Image.Resampling.NEAREST)
            px_sig = zlib.adler32(thumb.tobytes())
            sig = (px_sig << 16) ^ ((px & 0xFFFF) * 31) ^ (py & 0xFFFF) ^ (monitor_index << 2)
            if prev_sig != -1 and sig == prev_sig:
                return None, sig

            if max_width and img.width > max_width:
                ratio = max_width / float(img.width)
                img = img.resize((max_width, max(1, int(img.height * ratio))), Image.Resampling.BILINEAR)
            if c_ok:
                nx = (px - ox) / max(1.0, float(sw))
                ny = (py - oy) / max(1.0, float(sh))
                if 0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0:
                    _draw_arrow_cursor(img, int(nx * (img.width - 1)), int(ny * (img.height - 1)))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=max(30, min(92, int(quality))), optimize=False)
            return buf.getvalue(), sig
        except Exception:
            _reset_sct()
            if attempt == 1:
                break
    jpg, *_ = capture_screen_region(max_width=max_width, quality=quality, monitor_index=monitor_index, draw_cursor=True)
    return jpg, prev_sig + 1


def capture_screen_region(
    max_width: int = 1366,
    quality: int = 72,
    monitor_index: int = 1,
    draw_cursor: bool = False,
) -> tuple[bytes, int, int, int, int]:
    """Captures monitor and returns (jpeg_bytes, origin_x, origin_y, width, height)."""
    cache_key = (int(max_width or 0), int(quality), int(monitor_index), bool(draw_cursor))
    now = time.monotonic()
    if draw_cursor:
        with _FRAME_CACHE_LOCK:
            hit = _FRAME_CACHE.get(cache_key)
            if hit and (now - hit[0] < 0.025):
                return hit[1]

    img = None
    ox, oy, sw, sh = 0, 0, 1920, 1080

    # 1. Primary: Persistent thread-local MSS (fast multi-monitor capture)
    for attempt in range(2):
        try:
            sct = _get_sct()
            if monitor_index < 0 or monitor_index >= len(sct.monitors):
                monitor_index = 1 if len(sct.monitors) > 1 else 0
            mon = sct.monitors[monitor_index]
            ox, oy = int(mon["left"]), int(mon["top"])
            sw, sh = int(mon["width"]), int(mon["height"])
            raw = sct.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            break
        except Exception:
            _reset_sct()
            if attempt == 1:
                break

    # 2. Secondary fallback: PIL ImageGrab
    if img is None:
        try:
            from PIL import ImageGrab
            grabbed = ImageGrab.grab(all_screens=False)
            ox, oy = 0, 0
            sw, sh = grabbed.size
            img = grabbed.convert("RGB")
        except Exception:
            pass

    # 3. Tertiary fallback: PyAutoGUI
    if img is None:
        try:
            import pyautogui
            shot = pyautogui.screenshot()
            ox, oy = 0, 0
            sw, sh = shot.size
            img = shot.convert("RGB")
        except Exception:
            pass

    # 4. Safety fallback
    if img is None:
        try:
            import ctypes
            sw = ctypes.windll.user32.GetSystemMetrics(0)
            sh = ctypes.windll.user32.GetSystemMetrics(1)
        except Exception:
            sw, sh = 1920, 1080
        img = Image.new("RGB", (sw, sh), color=(18, 18, 22))

    # Resize FIRST (faster cursor draw & smaller memory footprint!)
    if max_width and img.width > max_width:
        ratio = max_width / float(img.width)
        target_h = max(1, int(img.height * ratio))
        img = img.resize((max_width, target_h), Image.Resampling.BILINEAR)

    if draw_cursor:
        px, py, c_ok = _get_cursor_xy()
        if c_ok:
            nx = (px - ox) / max(1.0, float(sw))
            ny = (py - oy) / max(1.0, float(sh))
            if 0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0:
                _draw_arrow_cursor(img, int(nx * (img.width - 1)), int(ny * (img.height - 1)))

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=max(25, min(92, int(quality))), optimize=False)
    res = (buf.getvalue(), ox, oy, sw, sh)
    if draw_cursor:
        with _FRAME_CACHE_LOCK:
            _FRAME_CACHE[cache_key] = (now, res)
    return res


def capture_screen_bytes(max_width: int = 1366) -> tuple[bytes, int, int]:
    """Backward-compatible wrapper returning (jpeg_bytes, screen_w, screen_h)."""
    data, _ox, _oy, sw, sh = capture_screen_region(max_width=max_width, quality=72, monitor_index=1)
    return data, sw, sh


def compute_frame_hash(jpeg_bytes: bytes) -> str:
    """Computes a fast 64-bit average hash (hex) to detect whether the screen actually changed."""
    if not jpeg_bytes:
        return ""
    try:
        with Image.open(io.BytesIO(jpeg_bytes)) as im:
            small = im.convert("L").resize((8, 8), Image.Resampling.BILINEAR)
            pixels = list(small.getdata())
        avg = sum(pixels) / max(1, len(pixels))
        bits = 0
        for p in pixels:
            bits = (bits << 1) | (1 if p >= avg else 0)
        return f"{bits:016x}"
    except Exception:
        return ""


def hamming_distance(h1: str, h2: str) -> int:
    if not h1 or not h2 or len(h1) != len(h2):
        return 64
    try:
        return bin(int(h1, 16) ^ int(h2, 16)).count("1")
    except Exception:
        return 64


def save_screenshot(path: str, monitor_index: int = 1) -> str:
    data, _ox, _oy, sw, sh = capture_screen_region(max_width=0, quality=90, monitor_index=monitor_index)
    with open(path, "wb") as f:
        f.write(data)
    return f"Saved screenshot ({sw}x{sh}) to {path}."
