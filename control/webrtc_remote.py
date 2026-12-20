import asyncio
import fractions
import threading
import time

import cv2
import numpy as np

from control.screen_vision import (
    _draw_arrow_cv2,
    _get_cursor_xy,
    acquire_fast_capture,
    release_fast_capture,
)


def _grab_bgr_frame(monitor_index: int = 1, max_width: int = 1280):
    """Grabs crisp BGR ndarray from shared DXCam (fallback MSS), draws arrow cursor."""
    from control import screen_vision as sv

    arr = None
    sw, sh, ox, oy = 1920, 1080, 0, 0
    if monitor_index == 1 and sv._DXCAM_OBJ is not None:
        try:
            fr = sv._DXCAM_OBJ.get_latest_frame()
            if fr is not None:
                arr = fr
                sh, sw = arr.shape[0], arr.shape[1]
        except Exception:
            pass

    if arr is None:
        try:
            sct = sv._get_sct()
            mi = monitor_index if 0 < monitor_index < len(sct.monitors) else 1
            mon = sct.monitors[mi]
            ox, oy = int(mon["left"]), int(mon["top"])
            sw, sh = int(mon["width"]), int(mon["height"])
            raw = sct.grab(mon)
            arr = np.frombuffer(raw.bgra, dtype=np.uint8).reshape(raw.height, raw.width, 4)[:, :, :3]
        except Exception:
            sv._reset_sct()
            arr = np.zeros((720, 1280, 3), dtype=np.uint8)
            sw, sh = 1280, 720

    # Even dimensions required by H.264 / yuv420p encoders
    if max_width and arr.shape[1] > max_width:
        tw = max_width & ~1
        th = max(2, int(arr.shape[0] * tw / arr.shape[1]) & ~1)
        out = cv2.resize(arr, (tw, th), interpolation=cv2.INTER_LINEAR)
    else:
        tw = arr.shape[1] & ~1
        th = arr.shape[0] & ~1
        out = arr[:th, :tw].copy()

    px, py, ok = _get_cursor_xy()
    if ok:
        nx = (px - ox) / max(1.0, float(sw))
        ny = (py - oy) / max(1.0, float(sh))
        if 0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0:
            _draw_arrow_cv2(out, int(nx * (out.shape[1] - 1)), int(ny * (out.shape[0] - 1)))
    return out


class WebRTCScreenManager:
    """Lazy-started asyncio loop hosting aiortc H.264/VP8 screen tracks (zero idle cost!)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._loop = None
        self._thread = None
        self._pcs = set()

    def _ensure_loop(self):
        with self._lock:
            if self._loop is not None and self._thread and self._thread.is_alive():
                return self._loop
            ready = threading.Event()

            def _runner():
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                self._loop = loop
                ready.set()
                loop.run_forever()

            self._thread = threading.Thread(target=_runner, daemon=True)
            self._thread.start()
            ready.wait(timeout=2.0)
            return self._loop

    def handle_offer(self, sdp: str, sdp_type: str = "offer", monitor_index: int = 1, fps: int = 30) -> dict:
        try:
            loop = self._ensure_loop()
            fut = asyncio.run_coroutine_threadsafe(
                self._create_answer(sdp, sdp_type, int(monitor_index or 1), max(10, min(60, int(fps or 30)))),
                loop,
            )
            return fut.result(timeout=8.0)
        except Exception as e:
            return {"ok": False, "error": str(e)[:140]}

    async def _create_answer(self, sdp: str, sdp_type: str, monitor_index: int, fps: int) -> dict:
        from aiortc import RTCPeerConnection, RTCSessionDescription, VideoStreamTrack
        from aiortc.rtcrtpsender import RTCRtpSender
        import av

        class _DesktopTrack(VideoStreamTrack):
            kind = "video"

            def __init__(self):
                super().__init__()
                self._t0 = time.monotonic()
                self._frame_interval = 1.0 / float(fps)
                self._last_emit = 0.0
                self._closed = False
                acquire_fast_capture()

            async def recv(self):
                now = time.monotonic()
                wait = self._frame_interval - (now - self._last_emit)
                if wait > 0.001:
                    await asyncio.sleep(wait)
                self._last_emit = time.monotonic()
                bgr = _grab_bgr_frame(monitor_index=monitor_index, max_width=1280)
                vf = av.VideoFrame.from_ndarray(bgr, format="bgr24")
                pts = int((self._last_emit - self._t0) * 90000)
                vf.pts = pts
                vf.time_base = fractions.Fraction(1, 90000)
                return vf

            def stop(self):
                if not self._closed:
                    self._closed = True
                    release_fast_capture()
                super().stop()

        pc = RTCPeerConnection()
        track = _DesktopTrack()
        sender = pc.addTrack(track)
        self._pcs.add(pc)

        # Prefer H.264 hardware/fast codec on phone browsers; fallback VP8 automatically
        try:
            caps = RTCRtpSender.getCapabilities("video")
            preferred = [c for c in caps.codecs if c.mimeType.lower() == "video/h264"]
            others = [c for c in caps.codecs if c.mimeType.lower() != "video/h264" and "rtx" not in c.mimeType.lower() and "red" not in c.mimeType.lower() and "ulpfec" not in c.mimeType.lower()]
            trans = next((t for t in pc.getTransceivers() if t.sender == sender), None)
            if trans and preferred:
                trans.setCodecPreferences(preferred + others)
        except Exception:
            pass

        @pc.on("connectionstatechange")
        async def _on_state():
            if pc.connectionState in ("failed", "closed", "disconnected"):
                track.stop()
                self._pcs.discard(pc)
                try:
                    await pc.close()
                except Exception:
                    pass

        offer = RTCSessionDescription(sdp=sdp, type=sdp_type or "offer")
        await pc.setRemoteDescription(offer)
        answer = await pc.createAnswer()
        await pc.setLocalDescription(answer)
        return {"ok": True, "sdp": pc.localDescription.sdp, "type": pc.localDescription.type}

    def close_all(self):
        if self._loop is None:
            return
        try:
            async def _kill():
                for pc in list(self._pcs):
                    try:
                        await pc.close()
                    except Exception:
                        pass
                self._pcs.clear()
            asyncio.run_coroutine_threadsafe(_kill(), self._loop).result(timeout=2.0)
        except Exception:
            pass
