import base64
import ctypes
import math
import threading
import time
import cv2
import mediapipe as mp
from core.env_store import get_env_val

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

user32 = ctypes.windll.user32
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800

FACE_CONTOUR_INDICES = (
    10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377,
    152, 148, 176, 149, 150, 136, 172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109,
    70, 63, 105, 66, 107, 336, 296, 334, 293, 300,
    33, 160, 158, 133, 153, 144, 362, 385, 387, 263, 373, 380,
    168, 6, 197, 195, 5, 4, 1, 98, 327,
    61, 146, 91, 181, 84, 17, 314, 405, 321, 375, 291, 409, 270, 269, 267, 0, 37, 39, 40, 185,
    123, 50, 205, 352, 280, 425, 151, 9, 8, 199, 428, 208,
)


def _get_screen_size() -> tuple[int, int]:
    try:
        return max(640, int(user32.GetSystemMetrics(0))), max(480, int(user32.GetSystemMetrics(1)))
    except Exception:
        return 1920, 1080


def probe_cameras(max_index: int = 3, active_index: int = -1) -> list[dict]:
    """Lists working camera indices without hijacking an already-active camera."""
    found = []
    for idx in range(max_index + 1):
        if idx == active_index and active_index >= 0:
            found.append({"index": idx, "label": f"Camera {idx} (Active)", "ok": True})
            continue
        cap = None
        try:
            cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
            if cap is not None and cap.isOpened():
                ok, frame = cap.read()
                if ok and frame is not None and frame.size > 0:
                    h, w = frame.shape[:2]
                    found.append({"index": idx, "label": f"Camera {idx} ({w}x{h})", "ok": True})
        except Exception:
            pass
        finally:
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass
    if not found:
        found.append({"index": 0, "label": "Camera 0 (Default)", "ok": False})
    return found


class _OneEuro1D:
    """Speed-adaptive One-Euro filter: eliminates hand jitter when steady, zero rubber-band lag when fast."""

    def __init__(self, min_cutoff: float = 1.4, beta: float = 0.06, d_cutoff: float = 1.0):
        self.min_cutoff = min_cutoff
        self.beta = beta
        self.d_cutoff = d_cutoff
        self.x_prev = None
        self.dx_prev = 0.0
        self.t_prev = None

    def reset(self):
        self.x_prev = None
        self.dx_prev = 0.0
        self.t_prev = None

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / (2.0 * math.pi * max(0.01, cutoff))
        return 1.0 / (1.0 + tau / max(1e-4, dt))

    def filter(self, x: float, t: float) -> float:
        if self.x_prev is None or self.t_prev is None:
            self.x_prev = x
            self.dx_prev = 0.0
            self.t_prev = t
            return x
        dt = max(1e-3, min(0.2, t - self.t_prev))
        self.t_prev = t
        a_d = self._alpha(self.d_cutoff, dt)
        dx = (x - self.x_prev) / dt
        dx_hat = a_d * dx + (1.0 - a_d) * self.dx_prev
        self.dx_prev = dx_hat
        cutoff = self.min_cutoff + self.beta * abs(dx_hat) * 60.0
        a = self._alpha(cutoff, dt)
        x_hat = a * x + (1.0 - a) * self.x_prev
        self.x_prev = x_hat
        return x_hat


class FingerCursorController:
    """Thread-safe high-FPS native MediaPipe controller for:
    - mode == 'sword': 12+ 3D hand gestures, fluid energy flow, 2-hand holo cube + FaceMesh, XOVIX Neural Core
    - mode == 'cursor': Low-latency whole-screen ergonomic Air Cursor with One-Euro smoothing
    """

    def __init__(self):
        self._state_lock = threading.RLock()
        self.running = False
        self.mode = "cursor"
        self.thread = None
        self.latest_jpeg = None
        self.latest_hands_state = {
            "hands": [],
            "closed": False,
            "gesture": "STANDBY",
            "face": [],
            "fps": 0,
        }
        self.init_error = ""
        self.init_event = threading.Event()
        self.cam_index_active = -1
        self._frame_seq = 0
        self._fps_ema = 0.0

        # Air Cursor tracking state
        sw, sh = _get_screen_size()
        self._filter_x = _OneEuro1D(min_cutoff=1.4, beta=0.06)
        self._filter_y = _OneEuro1D(min_cutoff=1.4, beta=0.06)
        self.smooth_x = float(sw // 2)
        self.smooth_y = float(sh // 2)
        self.left_down = False
        self.right_down = False
        self.left_touch_time = 0.0
        self.left_frames = 0
        self.right_frames = 0
        self.prev_scroll_y = None

        # Sword hand smoothing & gesture debounce state
        self._smoothed_hands = []
        self._last_valid_time = 0.0
        self._last_two_hand_time = 0.0
        self._closed_streak = 0
        self._last_gesture = "STANDBY"
        self._gesture_hold_streak = 0

    def list_cameras(self) -> list[dict]:
        return probe_cameras(max_index=3, active_index=self.cam_index_active if self.running else -1)

    def test_camera(self, idx: int = 0) -> dict:
        """Captures one test preview JPEG from camera `idx` (reuses active stream if already open)."""
        if self.running and self.cam_index_active == idx and self.latest_jpeg:
            b64 = base64.b64encode(self.latest_jpeg).decode("ascii")
            return {"ok": True, "width": 320 if self.mode == "cursor" else 448, "height": 240 if self.mode == "cursor" else 336, "note": "Live stream active", "preview_data_url": f"data:image/jpeg;base64,{b64}"}
        cap = None
        for backend in (cv2.CAP_DSHOW, cv2.CAP_ANY):
            try:
                cap = cv2.VideoCapture(int(idx), backend)
                if cap is not None and cap.isOpened():
                    for _ in range(4):
                        ok, frame = cap.read()
                        if ok and frame is not None and frame.size > 0:
                            h, w = frame.shape[:2]
                            thumb = cv2.flip(cv2.resize(frame, (240, 180)), 1)
                            ok_j, buf = cv2.imencode(".jpg", thumb, [int(cv2.IMWRITE_JPEG_QUALITY), 65])
                            b64 = base64.b64encode(buf.tobytes()).decode("ascii") if ok_j else ""
                            return {
                                "ok": True, "width": int(w), "height": int(h),
                                "note": "", "preview_data_url": f"data:image/jpeg;base64,{b64}" if b64 else "",
                            }
                        time.sleep(0.03)
            except Exception as ex:
                last_err = str(ex)
            finally:
                if cap is not None:
                    try:
                        cap.release()
                    except Exception:
                        pass
                    cap = None
        return {"ok": False, "error": f"Camera {idx} could not open (busy or blocked in Windows Camera Privacy)."}

    def restart_if_running(self) -> bool:
        """Restarts active camera cleanly when CAMERA_INDEX changes in Settings."""
        with self._state_lock:
            if not self.running:
                return False
            cur_mode = self.mode
        self.stop()
        ok, _ = self.start(mode=cur_mode)
        return ok

    def start(self, mode: str = "cursor") -> tuple[bool, str]:
        target_mode = "sword" if mode == "sword" else "cursor"
        with self._state_lock:
            if self.running and self.thread and self.thread.is_alive():
                if self.mode != target_mode:
                    self._release_buttons()
                    self.mode = target_mode
                    self._closed_streak = 0
                    self._last_gesture = "STANDBY"
                    self.latest_hands_state = {"hands": [], "closed": False, "gesture": "STANDBY", "face": [], "fps": int(self._fps_ema)}
                return True, ""

            self.mode = target_mode
            self.init_error = ""
            self.init_event.clear()
            self.running = True
            self.thread = threading.Thread(target=self._loop, daemon=True)
            t = self.thread
            t.start()

        # Wait outside lock so stop() can never deadlock
        self.init_event.wait(timeout=7.5)
        if not self.running:
            return False, (self.init_error or "Could not start webcam hand tracker. Check camera privacy permissions or close apps using the webcam.")
        if not t.is_alive():
            return False, (self.init_error or "Webcam thread exited unexpectedly.")
        return True, ""

    def stop_mode(self, mode: str):
        with self._state_lock:
            if self.running and self.mode == mode:
                should_stop = True
            else:
                should_stop = False
        if should_stop:
            self.stop()

    def _release_buttons(self):
        if self.left_down:
            try:
                user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
            except Exception:
                pass
            self.left_down = False
        self.right_down = False
        self.left_frames = 0
        self.right_frames = 0
        self.prev_scroll_y = None
        self._filter_x.reset()
        self._filter_y.reset()

    def stop(self):
        with self._state_lock:
            self.running = False
            t = self.thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2.5)
        with self._state_lock:
            self.latest_jpeg = None
            self.latest_hands_state = {"hands": [], "closed": False, "gesture": "STANDBY", "face": [], "fps": 0}
            self._smoothed_hands = []
            self._closed_streak = 0
            self.cam_index_active = -1
            self._release_buttons()

    @staticmethod
    def _dist2d(a, b) -> float:
        return math.hypot(a.x - b.x, a.y - b.y)

    @staticmethod
    def _fingers_up(lm) -> list[bool]:
        wrist = lm[0]
        tips = [8, 12, 16, 20]
        pips = [6, 10, 14, 18]
        res = []
        for t, p in zip(tips, pips):
            tip_w = math.hypot(lm[t].x - wrist.x, lm[t].y - wrist.y)
            pip_w = math.hypot(lm[p].x - wrist.x, lm[p].y - wrist.y)
            res.append(tip_w > pip_w * 1.07)
        return res

    @staticmethod
    def _is_thumb_up(lm) -> bool:
        wrist = lm[0]
        pinky_mcp = lm[17]
        thumb_tip = lm[4]
        thumb_ip = lm[3]
        index_mcp = lm[5]
        palm_sz = max(0.05, math.hypot(lm[9].x - wrist.x, lm[9].y - wrist.y))
        return (
            thumb_tip.y < thumb_ip.y - palm_sz * 0.14
            and thumb_tip.y < index_mcp.y - palm_sz * 0.10
            and math.hypot(thumb_tip.x - pinky_mcp.x, thumb_tip.y - pinky_mcp.y) > palm_sz * 0.9
        )

    @staticmethod
    def _is_hand_closed(lm) -> bool:
        wrist = lm[0]
        palm = lm[9]
        palm_size = max(0.05, math.hypot(palm.x - wrist.x, palm.y - wrist.y))
        curled = 0
        for tip_i, pip_i in ((8, 6), (12, 10), (16, 14), (20, 18)):
            tip_w = math.hypot(lm[tip_i].x - wrist.x, lm[tip_i].y - wrist.y)
            pip_w = math.hypot(lm[pip_i].x - wrist.x, lm[pip_i].y - wrist.y)
            tip_p = math.hypot(lm[tip_i].x - palm.x, lm[tip_i].y - palm.y)
            if (tip_w < pip_w * 1.02) or (tip_p < palm_size * 0.56):
                curled += 1
        return curled >= 4

    def _smooth_landmarks(self, raw_hands: list) -> list:
        sorted_hands = sorted(raw_hands, key=lambda lm: lm[9].x)
        if len(self._smoothed_hands) != len(sorted_hands):
            self._smoothed_hands = [
                [{"x": pt.x, "y": pt.y, "z": pt.z} for pt in lm]
                for lm in sorted_hands
            ]
            return self._smoothed_hands

        alpha = 0.58
        out = []
        for h_idx, lm in enumerate(sorted_hands):
            prev = self._smoothed_hands[h_idx]
            out.append([
                {
                    "x": prev[k]["x"] + (pt.x - prev[k]["x"]) * alpha,
                    "y": prev[k]["y"] + (pt.y - prev[k]["y"]) * alpha,
                    "z": prev[k]["z"] + (pt.z - prev[k]["z"]) * alpha,
                }
                for k, pt in enumerate(lm)
            ])
        self._smoothed_hands = out
        return out

    def _open_camera(self):
        pref_raw = get_env_val("CAMERA_INDEX", "0")
        try:
            pref_idx = int(pref_raw)
        except ValueError:
            pref_idx = 0
        indices = [pref_idx] + [i for i in (0, 1, 2) if i != pref_idx]

        # Try CAP_DSHOW first (fast & reliable on Windows without MSMF hang)
        for backend in (cv2.CAP_DSHOW, cv2.CAP_ANY):
            for idx in indices:
                c = None
                try:
                    c = cv2.VideoCapture(idx, backend)
                    if c is not None and c.isOpened():
                        try:
                            c.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
                        except Exception:
                            pass
                        c.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                        c.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                        c.set(cv2.CAP_PROP_FPS, 30)
                        try:
                            c.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                        except Exception:
                            pass
                        for _ in range(6):
                            ret, test_frame = c.read()
                            if ret and test_frame is not None and test_frame.size > 0:
                                self.cam_index_active = idx
                                return c
                            time.sleep(0.03)
                except Exception:
                    pass
                if c is not None:
                    try:
                        c.release()
                    except Exception:
                        pass
        return None

    def _extract_face_3d(self, frame, rgb, face_mesh):
        if face_mesh is None:
            return []
        fres = face_mesh.process(rgb)
        if not fres or not fres.multi_face_landmarks:
            return []
        flm = fres.multi_face_landmarks[0].landmark
        ax = (flm[1].x + flm[168].x) * 0.5
        ay = (flm[1].y + flm[168].y) * 0.5
        az = (flm[1].z + flm[168].z) * 0.5
        face_span = max(0.06, math.hypot(flm[454].x - flm[234].x, flm[454].y - flm[234].y))

        h, w, _ = frame.shape
        pts = []
        for idx in FACE_CONTOUR_INDICES:
            p = flm[idx]
            nx = (p.x - ax) / face_span
            ny = -(p.y - ay) / face_span
            nz = -(p.z - az) / face_span
            pts.append([round(nx, 3), round(ny, 3), round(nz, 3)])
            px, py = int(p.x * w), int(p.y * h)
            if 0 <= px < w and 0 <= py < h:
                cv2.circle(frame, (px, py), 1, (80, 60, 255), -1)
        return pts

    def _classify_gesture(self, raw_list: list, now: float) -> tuple[str, bool]:
        if len(raw_list) >= 2:
            self._last_two_hand_time = now
            self._closed_streak = 0
            u0 = self._fingers_up(raw_list[0])
            u1 = self._fingers_up(raw_list[1])
            p0 = self._dist2d(raw_list[0][4], raw_list[0][8]) / max(0.06, self._dist2d(raw_list[0][0], raw_list[0][9]))
            p1 = self._dist2d(raw_list[1][4], raw_list[1][8]) / max(0.06, self._dist2d(raw_list[1][0], raw_list[1][9]))

            # Both hands pointing (index only) -> 3D Square + live 3D Face Mesh
            if (u0[0] and not u0[1] and not u0[2]) and (u1[0] and not u1[1] and not u1[2]) and p0 > 0.28 and p1 > 0.28:
                return "TWO HAND SQUARE", False
            # Both hands V-sign (peace) -> Spinning 3D Vortex
            if (u0[0] and u0[1] and not u0[2]) and (u1[0] and u1[1] and not u1[2]) and p0 > 0.30 and p1 > 0.30:
                return "TWO HAND VORTEX", False
            # Both hands Pinch -> Pulsing 3D Energy Sphere
            if p0 < 0.34 and p1 < 0.34 and u0[1] and u1[1]:
                return "TWO HAND SPHERE", False
            # Both fists -> Summon XOVIX Supernova Core
            if self._is_hand_closed(raw_list[0]) and self._is_hand_closed(raw_list[1]):
                return "SUPERNOVA", True
            return "ENERGY FLOW", False

        lm = raw_list[0]
        up = self._fingers_up(lm)
        index_up, middle_up, ring_up, pinky_up = up
        pinch_ratio = self._dist2d(lm[4], lm[8]) / max(0.06, self._dist2d(lm[0], lm[9]))

        # Single closed fist (4-frame debounce so transitions don't misfire!)
        if self._is_hand_closed(lm) and not self._is_thumb_up(lm):
            self._closed_streak += 1
            if self._closed_streak >= 4:
                return "XOVIX CORE", True
            return self._last_gesture if self._last_gesture != "STANDBY" else "HAND MIMIC", False

        self._closed_streak = 0
        if (now - self._last_two_hand_time) < 0.28:
            return "ENERGY FLOW", False

        # Expressive single-hand XOVIX gesture suite!
        if pinch_ratio < 0.28 and middle_up and ring_up:
            return "PRISM CORE", False
        if self._is_thumb_up(lm) and not any(up):
            return "CROWN HALO", False
        if index_up and middle_up and ring_up and not pinky_up:
            return "AEGIS SHIELD", False
        if index_up and pinky_up and not middle_up and not ring_up:
            return "MATRIX WAVE", False
        if index_up and middle_up and not ring_up and not pinky_up:
            return "DNA HELIX", False
        if index_up and not middle_up and not ring_up and not pinky_up:
            return "GALAXY", False
        return "HAND MIMIC", False

    def _process_sword_mode(self, frame, rgb, res, mp_draw, mp_hands, face_mesh=None):
        now = time.time()
        face_pts = []
        if res.multi_hand_landmarks:
            for h_lms in res.multi_hand_landmarks:
                mp_draw.draw_landmarks(frame, h_lms, mp_hands.HAND_CONNECTIONS)

            raw_list = [h_lms.landmark for h_lms in res.multi_hand_landmarks]
            smoothed = self._smooth_landmarks(raw_list)
            self._last_valid_time = now

            gesture, closed_flag = self._classify_gesture(raw_list, now)
            self._last_gesture = gesture

            if gesture == "TWO HAND SQUARE":
                face_pts = self._extract_face_3d(frame, rgb, face_mesh)

            # Frame is ALREADY mirrored horizontally via cv2.flip(small, 1).
            # Export normalized x in [0..1] directly so graphics.js maps left->left, right->right (no double flip!).
            exported = [
                [{"x": round(pt["x"], 4), "y": round(pt["y"], 4), "z": round(pt["z"], 4)} for pt in hand]
                for hand in smoothed
            ]
            self.latest_hands_state = {
                "hands": exported,
                "closed": closed_flag,
                "gesture": gesture,
                "face": face_pts,
                "fps": int(round(self._fps_ema)),
            }
            cv2.putText(frame, f"{gesture} | {int(round(self._fps_ema))}FPS", (10, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (60, 80, 255), 2)
        else:
            if self._smoothed_hands and (now - self._last_valid_time) < 0.35:
                return
            self._smoothed_hands = []
            self._closed_streak = 0
            self._last_gesture = "STANDBY"
            self.latest_hands_state = {"hands": [], "closed": False, "gesture": "STANDBY", "face": [], "fps": int(round(self._fps_ema))}
            cv2.putText(frame, "SHOW 1 OR 2 HANDS", (10, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (185, 185, 200), 2)

    def _process_cursor_mode(self, frame, res, mp_draw, mp_hands, draw_overlay: bool = True):
        h, w, _ = frame.shape
        sw, sh = _get_screen_size()
        box_left, box_right = 0.17, 0.83
        box_top, box_bottom = 0.15, 0.78

        if draw_overlay:
            cv2.rectangle(frame, (int(box_left * w), int(box_top * h)), (int(box_right * w), int(box_bottom * h)), (53, 26, 255), 2)

        LEFT_IN, LEFT_OUT = 0.22, 0.30
        RIGHT_IN, RIGHT_OUT = 0.25, 0.34

        if res.multi_hand_landmarks:
            hand_lms = res.multi_hand_landmarks[0]
            if draw_overlay:
                mp_draw.draw_landmarks(frame, hand_lms, mp_hands.HAND_CONNECTIONS)
            lm = hand_lms.landmark
            up = self._fingers_up(lm)
            index_up, middle_up, ring_up, pinky_up = up
            thumb_tip, index_tip, middle_tip = lm[4], lm[8], lm[12]

            anchor_x = lm[0].x * 0.15 + lm[5].x * 0.50 + lm[9].x * 0.35
            anchor_y = lm[0].y * 0.15 + lm[5].y * 0.50 + lm[9].y * 0.35
            palm_size = max(0.06, self._dist2d(lm[0], lm[9]))
            left_ratio = self._dist2d(thumb_tip, index_tip) / palm_size
            right_ratio = self._dist2d(thumb_tip, middle_tip) / palm_size

            if draw_overlay:
                cv2.circle(frame, (int(anchor_x * w), int(anchor_y * h)), 6, (0, 255, 120), -1)
                pt_t = (int(thumb_tip.x * w), int(thumb_tip.y * h))
                pt_i = (int(index_tip.x * w), int(index_tip.y * h))
                pt_m = (int(middle_tip.x * w), int(middle_tip.y * h))
                cv2.line(frame, pt_t, pt_i, (0, 255, 0) if self.left_down else (170, 170, 170), 2)
                cv2.line(frame, pt_t, pt_m, (0, 140, 255) if self.right_down else (120, 120, 120), 2)

            if not any(up) and not self.left_down:
                self.prev_scroll_y = None
                self.left_frames = 0
                self.right_frames = 0
                if draw_overlay:
                    cv2.putText(frame, "LOCKED", (10, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 200, 255), 2)
            elif index_up and middle_up and not ring_up and not pinky_up and left_ratio > 0.35 and right_ratio > 0.35 and not self.left_down:
                if self.prev_scroll_y is not None:
                    dy = self.prev_scroll_y - anchor_y
                    if abs(dy) > 0.008:
                        user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, int(dy * 2600), 0)
                self.prev_scroll_y = anchor_y
                if draw_overlay:
                    cv2.putText(frame, "SCROLL", (10, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 0), 2)
            else:
                self.prev_scroll_y = None
                now = time.time()

                if not self.left_down:
                    if left_ratio < LEFT_IN and left_ratio <= right_ratio:
                        self.left_frames += 1
                        if self.left_frames >= 2:
                            self.left_down = True
                            self.left_touch_time = now
                            self.left_frames = 0
                            user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
                    else:
                        self.left_frames = 0
                elif left_ratio > LEFT_OUT:
                    self.left_down = False
                    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)

                if not self.right_down and not self.left_down:
                    if right_ratio < RIGHT_IN and right_ratio < left_ratio:
                        self.right_frames += 1
                        if self.right_frames >= 2:
                            self.right_down = True
                            self.right_frames = 0
                            user32.mouse_event(MOUSEEVENTF_RIGHTDOWN, 0, 0, 0, 0)
                            user32.mouse_event(MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)
                    else:
                        self.right_frames = 0
                elif self.right_down and right_ratio > RIGHT_OUT:
                    self.right_down = False

                about_to_click = (not self.left_down and (left_ratio < 0.27 or right_ratio < 0.29))
                click_freeze = (self.left_down and (now - self.left_touch_time < 0.16)) or self.right_down
                if not about_to_click and not click_freeze:
                    nx = max(0.0, min(1.0, (anchor_x - box_left) / (box_right - box_left)))
                    ny = max(0.0, min(1.0, (anchor_y - box_top) / (box_bottom - box_top)))
                    fx = self._filter_x.filter(nx, now)
                    fy = self._filter_y.filter(ny, now)
                    target_x = max(0.0, min(float(sw - 1), fx * (sw - 1)))
                    target_y = max(0.0, min(float(sh - 1), fy * (sh - 1)))
                    if math.hypot(target_x - self.smooth_x, target_y - self.smooth_y) >= 1.8:
                        self.smooth_x = target_x
                        self.smooth_y = target_y
                        user32.SetCursorPos(int(target_x), int(target_y))

                if draw_overlay:
                    if self.left_down:
                        tag = "DRAG" if (now - self.left_touch_time >= 0.18) else "CLICK"
                        cv2.putText(frame, tag, (10, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 255, 0), 2)
                    elif self.right_down:
                        cv2.putText(frame, "RIGHT CLICK", (10, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 140, 255), 2)
                    else:
                        cv2.putText(frame, f"AIR CURSOR | {int(round(self._fps_ema))}FPS", (10, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.56, (0, 255, 120), 2)
        else:
            self._release_buttons()

    def _loop(self):
        cap = None
        hands = None
        hands_1 = None
        hands_2 = None
        face_mesh = None
        try:
            cap = self._open_camera()
            if not cap or not cap.isOpened():
                self.init_error = "No working webcam found (busy or blocked in Windows Privacy Settings)."
                print(f"[VISION ERROR] {self.init_error}")
                self.running = False
                self.init_event.set()
                return

            try:
                mp_hands = mp.solutions.hands
                mp_draw = mp.solutions.drawing_utils
                hands_2 = mp_hands.Hands(
                    max_num_hands=2,
                    model_complexity=0,
                    min_detection_confidence=0.56,
                    min_tracking_confidence=0.50,
                )
        # Dedicated 1-hand low-latency tracker for Air Cursor (35-45% faster & easier detection!)
                hands_1 = mp_hands.Hands(
                    max_num_hands=1,
                    model_complexity=0,
                    min_detection_confidence=0.48,
                    min_tracking_confidence=0.42,
                )
                hands = hands_2
            except Exception as ex:
                self.init_error = f"Hand tracker init failed: {ex}"
                self.running = False
                self.init_event.set()
                return

            # Lazy-create FaceMesh ONLY when TWO HAND SQUARE gesture is actually triggered!
            face_mesh = None

            self.init_event.set()
            frame_idx = 0
            last_t = time.time()
            bad_frames = 0

            while self.running:
                if cap is None or not cap.isOpened():
                    time.sleep(0.25)
                    cap = self._open_camera()
                    if cap is None:
                        continue

                ok, frame = cap.read()
                if not ok or frame is None:
                    bad_frames += 1
                    if bad_frames > 45:
                        print("[VISION] Camera stalled — attempting reconnect...")
                        try:
                            cap.release()
                        except Exception:
                            pass
                        cap = self._open_camera()
                        bad_frames = 0
                    time.sleep(0.01)
                    continue
                bad_frames = 0

                now_t = time.time()
                dt = max(0.001, now_t - last_t)
                last_t = now_t
                self._fps_ema = (1.0 / dt) if self._fps_ema == 0 else (self._fps_ema * 0.85 + (1.0 / dt) * 0.15)

                frame_idx += 1
                if self.mode == "sword":
                    small = cv2.resize(frame, (448, 336), interpolation=cv2.INTER_LINEAR)
                    small = cv2.flip(small, 1)
                    rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
                    res = hands_2.process(rgb)
                    # Lazy-init FaceMesh only if user actually makes TWO HAND SQUARE
                    if res.multi_hand_landmarks and len(res.multi_hand_landmarks) >= 2 and face_mesh is None:
                        try:
                            face_mesh = mp.solutions.face_mesh.FaceMesh(
                                max_num_faces=1, refine_landmarks=False,
                                min_detection_confidence=0.5, min_tracking_confidence=0.5,
                            )
                        except Exception:
                            face_mesh = None
                    self._process_sword_mode(small, rgb, res, mp_draw, mp_hands, face_mesh=face_mesh)
                    if (frame_idx % 2 == 0) or (self.latest_jpeg is None):
                        ok_jpg, buf = cv2.imencode(".jpg", small, [int(cv2.IMWRITE_JPEG_QUALITY), 58])
                        if ok_jpg:
                            self.latest_jpeg = buf.tobytes()
                else:
                    # 320x240 + 1-hand tracker for ultra-responsive zero-lag Air Cursor!
                    small = cv2.resize(frame, (320, 240), interpolation=cv2.INTER_LINEAR)
                    small = cv2.flip(small, 1)
                    rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
                    res = hands_1.process(rgb)
                    encode_now = (frame_idx % 2 == 0) or (self.latest_jpeg is None)
                    self._process_cursor_mode(small, res, mp_draw, mp_hands, draw_overlay=encode_now)
                    if encode_now:
                        ok_jpg, buf = cv2.imencode(".jpg", small, [int(cv2.IMWRITE_JPEG_QUALITY), 56])
                        if ok_jpg:
                            self.latest_jpeg = buf.tobytes()
        except Exception as e:
            self.init_error = f"Vision runtime error: {e}"
            print(f"[VISION ERROR] {self.init_error}")
            self.running = False
            self.init_event.set()
        finally:
            self.running = False
            self.init_event.set()
            self._release_buttons()
            self.latest_jpeg = None
            self.latest_hands_state = {"hands": [], "closed": False, "gesture": "STANDBY", "face": [], "fps": 0}
            for obj in (hands_1, hands_2, face_mesh, cap):
                if obj is not None:
                    try:
                        obj.close() if hasattr(obj, "close") else obj.release()
                    except Exception:
                        pass
