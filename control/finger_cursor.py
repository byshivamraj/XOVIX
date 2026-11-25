import ctypes
import math
import threading
import time
import cv2
import mediapipe as mp

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

user32 = ctypes.windll.user32
SCREEN_W = user32.GetSystemMetrics(0)
SCREEN_H = user32.GetSystemMetrics(1)

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800

# Curated 3D FaceMesh contour indices (jaw, cheekbones, forehead, brows, eyes, nose, lips)
FACE_CONTOUR_INDICES = (
    # Outer jawline & temples
    10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377,
    152, 148, 176, 149, 150, 136, 172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109,
    # Brows & eye sockets
    70, 63, 105, 66, 107, 336, 296, 334, 293, 300,
    33, 160, 158, 133, 153, 144, 362, 385, 387, 263, 373, 380,
    # Nose bridge, tip & wings
    168, 6, 197, 195, 5, 4, 1, 98, 327,
    # Lips contour
    61, 146, 91, 181, 84, 17, 314, 405, 321, 375, 291, 409, 270, 269, 267, 0, 37, 39, 40, 185,
    # Cheekbones & forehead fullness
    123, 50, 205, 352, 280, 425, 151, 9, 8, 199, 428, 208,
)


class _OneEuro1D:
    """Speed-adaptive One-Euro filter: eliminates hand jitter when steady, zero rubber-band lag when fast."""

    def __init__(self, min_cutoff: float = 1.35, beta: float = 0.055, d_cutoff: float = 1.0):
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
    """Unified high-FPS native C++ MediaPipe controller driving both:
    - mode == 'sword': 2-hand 3D sword mimic, water flow, 2-hand square + live 3D face mesh, Devil Face
    - mode == 'cursor': Low-latency whole-screen ergonomic Air Cursor with One-Euro smoothing
    """

    def __init__(self):
        self.running = False
        self.mode = "cursor"  # "cursor" | "sword"
        self.thread = None
        self.latest_jpeg = None
        self.latest_hands_state = {
            "hands": [],
            "closed": False,
            "gesture": "STANDBY",
            "face": [],
        }
        self.init_error = ""
        self.init_event = threading.Event()

        # Air Cursor tracking state
        self._filter_x = _OneEuro1D(min_cutoff=1.35, beta=0.055)
        self._filter_y = _OneEuro1D(min_cutoff=1.35, beta=0.055)
        self.smooth_x = float(SCREEN_W // 2)
        self.smooth_y = float(SCREEN_H // 2)
        self.left_down = False
        self.right_down = False
        self.left_touch_time = 0.0
        self.left_frames = 0
        self.right_frames = 0
        self.prev_scroll_y = None

        # Sword hand smoothing & persistence state
        self._smoothed_hands = []
        self._last_valid_time = 0.0
        self._last_two_hand_time = 0.0
        self._closed_streak = 0

    def start(self, mode: str = "cursor") -> tuple[bool, str]:
        target_mode = "sword" if mode == "sword" else "cursor"
        if self.running:
            if self.mode != target_mode:
                self._release_buttons()
                self.mode = target_mode
                if target_mode == "cursor":
                    self.latest_hands_state = {"hands": [], "closed": False, "gesture": "STANDBY"}
            return True, ""

        self.mode = target_mode
        self.init_error = ""
        self.init_event.clear()
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
        self.init_event.wait(timeout=4.5)
        if not self.running:
            return False, (self.init_error or "Could not start webcam hand tracker.")
        return True, ""

    def stop_mode(self, mode: str):
        if self.running and self.mode == mode:
            self.stop()

    def _release_buttons(self):
        if self.left_down:
            user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
            self.left_down = False
        self.right_down = False
        self.left_frames = 0
        self.right_frames = 0
        self.prev_scroll_y = None
        self._filter_x.reset()
        self._filter_y.reset()

    def stop(self):
        self.running = False
        self.latest_jpeg = None
        self.latest_hands_state = {"hands": [], "closed": False, "gesture": "STANDBY", "face": []}
        self._smoothed_hands = []
        self._release_buttons()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=2.0)

    @staticmethod
    def _dist2d(a, b) -> float:
        return math.hypot(a.x - b.x, a.y - b.y)

    @staticmethod
    def _fingers_up(lm):
        wrist = lm[0]
        tips = [8, 12, 16, 20]
        pips = [6, 10, 14, 18]
        res = []
        for t, p in zip(tips, pips):
            tip_w = math.hypot(lm[t].x - wrist.x, lm[t].y - wrist.y)
            pip_w = math.hypot(lm[p].x - wrist.x, lm[p].y - wrist.y)
            res.append(tip_w > pip_w * 1.05)
        return res

    @staticmethod
    def _is_hand_closed(lm) -> bool:
        wrist = lm[0]
        palm = lm[9]
        palm_size = max(0.05, math.hypot(palm.x - wrist.x, palm.y - wrist.y))
        fingers = [(8, 6), (12, 10), (16, 14), (20, 18)]
        curled = 0
        idx_curled = False
        mid_curled = False
        for i, (tip_i, pip_i) in enumerate(fingers):
            tip_w = math.hypot(lm[tip_i].x - wrist.x, lm[tip_i].y - wrist.y)
            pip_w = math.hypot(lm[pip_i].x - wrist.x, lm[pip_i].y - wrist.y)
            tip_p = math.hypot(lm[tip_i].x - palm.x, lm[tip_i].y - palm.y)
            is_c = (tip_w < pip_w * 1.03) or (tip_p < palm_size * 0.56)
            if is_c:
                curled += 1
                if i == 0:
                    idx_curled = True
                elif i == 1:
                    mid_curled = True
        return curled >= 4 or (curled >= 3 and idx_curled and mid_curled)

    def _smooth_landmarks(self, raw_hands: list) -> list:
        sorted_hands = sorted(raw_hands, key=lambda lm: lm[9].x)
        if len(self._smoothed_hands) != len(sorted_hands):
            self._smoothed_hands = [
                [{"x": pt.x, "y": pt.y, "z": pt.z} for pt in lm]
                for lm in sorted_hands
            ]
            return self._smoothed_hands

        alpha = 0.56
        out = []
        for h_idx, lm in enumerate(sorted_hands):
            prev = self._smoothed_hands[h_idx]
            h_out = []
            for k, pt in enumerate(lm):
                px, py, pz = prev[k]["x"], prev[k]["y"], prev[k]["z"]
                h_out.append({
                    "x": px + (pt.x - px) * alpha,
                    "y": py + (pt.y - py) * alpha,
                    "z": pz + (pt.z - pz) * alpha,
                })
            out.append(h_out)
        self._smoothed_hands = out
        return out

    def _open_camera(self):
        for idx in (0, 1, 2):
            for backend in (cv2.CAP_DSHOW, None):
                try:
                    c = cv2.VideoCapture(idx, backend) if backend is not None else cv2.VideoCapture(idx)
                    if c.isOpened():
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
                        for _ in range(5):
                            ret, test_frame = c.read()
                            if ret and test_frame is not None and test_frame.size > 0:
                                return c
                            time.sleep(0.03)
                    c.release()
                except Exception:
                    pass
        return None

    def _extract_face_3d(self, frame, rgb, face_mesh):
        """Captures compact normalized 3D face landmarks when 2-Hand Square mode is active."""
        if face_mesh is None:
            return []
        fres = face_mesh.process(rgb)
        if not fres or not fres.multi_face_landmarks:
            return []
        flm = fres.multi_face_landmarks[0].landmark
        # Anchor around upper nose bridge (168) / tip (1) and scale by cheekbone span (234 <-> 454)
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

    def _process_sword_mode(self, frame, rgb, res, mp_draw, mp_hands, face_mesh=None):
        now = time.time()
        face_pts = []
        if res.multi_hand_landmarks:
            for h_lms in res.multi_hand_landmarks:
                mp_draw.draw_landmarks(frame, h_lms, mp_hands.HAND_CONNECTIONS)

            raw_list = [h_lms.landmark for h_lms in res.multi_hand_landmarks]
            smoothed = self._smooth_landmarks(raw_list)
            self._last_valid_time = now

            closed_now = any(self._is_hand_closed(lm) for lm in raw_list)
            self._closed_streak = (self._closed_streak + 1) if closed_now else 0

            if self._closed_streak >= 2:
                gesture = "DEVIL FACE"
                closed_flag = True
            elif len(smoothed) >= 2:
                self._last_two_hand_time = now
                closed_flag = False
                u0 = self._fingers_up(raw_list[0])
                u1 = self._fingers_up(raw_list[1])
                p0 = self._dist2d(raw_list[0][4], raw_list[0][8]) / max(0.06, self._dist2d(raw_list[0][0], raw_list[0][9]))
                p1 = self._dist2d(raw_list[1][4], raw_list[1][8]) / max(0.06, self._dist2d(raw_list[1][0], raw_list[1][9]))

                if (u0[0] and not u0[1] and not u0[2]) and (u1[0] and not u1[1] and not u1[2]) and p0 > 0.30 and p1 > 0.30:
                    gesture = "TWO HAND SQUARE"
                    face_pts = self._extract_face_3d(frame, rgb, face_mesh)
                elif u0[0] and u0[1] and not u0[2] and u1[0] and u1[1] and not u1[2] and p0 > 0.32 and p1 > 0.32:
                    gesture = "TWO HAND VORTEX"
                elif p0 < 0.32 and p1 < 0.32 and u0[1] and u1[1]:
                    gesture = "TWO HAND SPHERE"
                else:
                    gesture = "WATER FLOW"
            elif (now - self._last_two_hand_time) < 0.30:
                gesture = "WATER FLOW"
                closed_flag = False
            else:
                gesture = "HAND MIMIC"
                closed_flag = False

            # Mirror X back to JS (1.0 - x) so physical right hand moves 3D swords right
            exported = [
                [
                    {"x": round(1.0 - pt["x"], 4), "y": round(pt["y"], 4), "z": round(pt["z"], 4)}
                    for pt in hand
                ]
                for hand in smoothed
            ]
            self.latest_hands_state = {
                "hands": exported,
                "closed": closed_flag,
                "gesture": gesture,
                "face": face_pts,
            }
            cv2.putText(frame, gesture, (10, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (50, 70, 255), 2)
        else:
            if self._smoothed_hands and (now - self._last_valid_time) < 0.38:
                return
            self._smoothed_hands = []
            self._closed_streak = 0
            self.latest_hands_state = {"hands": [], "closed": False, "gesture": "STANDBY", "face": []}
            cv2.putText(frame, "SHOW 1 OR 2 HANDS", (10, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (180, 180, 190), 2)

    def _process_cursor_mode(self, frame, res, mp_draw, mp_hands, draw_overlay: bool = True):
        h, w, _ = frame.shape
        # Balanced center control box for full-screen reach + steady icon-level precision
        box_left, box_right = 0.18, 0.82
        box_top, box_bottom = 0.16, 0.78

        if draw_overlay:
            cv2.rectangle(
                frame,
                (int(box_left * w), int(box_top * h)),
                (int(box_right * w), int(box_bottom * h)),
                (53, 26, 255),
                2,
            )

        LEFT_IN, LEFT_OUT = 0.22, 0.30
        RIGHT_IN, RIGHT_OUT = 0.25, 0.34

        if res.multi_hand_landmarks:
            hand_lms = res.multi_hand_landmarks[0]
            if draw_overlay:
                mp_draw.draw_landmarks(frame, hand_lms, mp_hands.HAND_CONNECTIONS)
            lm = hand_lms.landmark
            up = self._fingers_up(lm)
            index_up, middle_up, ring_up, pinky_up = up

            thumb_tip = lm[4]
            index_tip = lm[8]
            middle_tip = lm[12]

            # Knuckle-weighted pointer anchor: steady during pinch clicks, zero teleport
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
                    cv2.putText(frame, "LOCKED", (10, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 200, 255), 2)

            elif index_up and middle_up and not ring_up and not pinky_up and left_ratio > 0.35 and right_ratio > 0.35 and not self.left_down:
                if self.prev_scroll_y is not None:
                    dy = self.prev_scroll_y - anchor_y
                    if abs(dy) > 0.008:
                        user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, int(dy * 2600), 0)
                self.prev_scroll_y = anchor_y
                if draw_overlay:
                    cv2.putText(frame, "SCROLL", (10, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 0), 2)

            else:
                self.prev_scroll_y = None
                now = time.time()

                # LEFT CLICK / HOLD DRAG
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
                else:
                    if left_ratio > LEFT_OUT:
                        self.left_down = False
                        user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)

                # RIGHT CLICK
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

                # Freeze briefly right at touch onset so cursor stays dead-center on target
                about_to_click = (not self.left_down and (left_ratio < 0.27 or right_ratio < 0.29))
                click_freeze = (self.left_down and (now - self.left_touch_time < 0.16)) or self.right_down

                if not about_to_click and not click_freeze:
                    nx = max(0.0, min(1.0, (anchor_x - box_left) / (box_right - box_left)))
                    ny = max(0.0, min(1.0, (anchor_y - box_top) / (box_bottom - box_top)))

                    fx = self._filter_x.filter(nx, now)
                    fy = self._filter_y.filter(ny, now)
                    target_x = max(0.0, min(float(SCREEN_W - 1), fx * (SCREEN_W - 1)))
                    target_y = max(0.0, min(float(SCREEN_H - 1), fy * (SCREEN_H - 1)))

                    if math.hypot(target_x - self.smooth_x, target_y - self.smooth_y) >= 2.0:
                        self.smooth_x = target_x
                        self.smooth_y = target_y
                        user32.SetCursorPos(int(target_x), int(target_y))

                if draw_overlay:
                    if self.left_down:
                        tag = "DRAG" if (now - self.left_touch_time >= 0.18) else "CLICK"
                        cv2.putText(frame, tag, (10, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
                    elif self.right_down:
                        cv2.putText(frame, "RIGHT CLICK", (10, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 140, 255), 2)
                    else:
                        cv2.putText(frame, "AIR CURSOR", (10, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 255, 120), 2)
        else:
            self._release_buttons()

    def _loop(self):
        cap = None
        hands = None
        face_mesh = None
        try:
            cap = self._open_camera()
            if not cap or not cap.isOpened():
                self.init_error = "No active webcam detected or webcam is busy."
                print(f"[VISION ERROR] {self.init_error}")
                self.running = False
                self.init_event.set()
                return

            try:
                mp_hands = mp.solutions.hands
                mp_draw = mp.solutions.drawing_utils
                hands = mp_hands.Hands(
                    max_num_hands=2,
                    model_complexity=0,
                    min_detection_confidence=0.58,
                    min_tracking_confidence=0.52,
                )
            except Exception as ex:
                self.init_error = f"Hand tracker init failed: {ex}"
                print(f"[VISION ERROR] {self.init_error}")
                self.running = False
                self.init_event.set()
                return

            self.init_event.set()
            frame_idx = 0

            while self.running and cap.isOpened():
                ok, frame = cap.read()
                if not ok or frame is None:
                    time.sleep(0.004)
                    continue

                frame_idx += 1
                small = cv2.resize(frame, (320, 240), interpolation=cv2.INTER_LINEAR)
                small = cv2.flip(small, 1)
                rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
                res = hands.process(rgb)

                if self.mode == "sword":
                    if face_mesh is None and res.multi_hand_landmarks and len(res.multi_hand_landmarks) >= 2:
                        try:
                            face_mesh = mp.solutions.face_mesh.FaceMesh(
                                max_num_faces=1,
                                refine_landmarks=False,
                                min_detection_confidence=0.5,
                                min_tracking_confidence=0.5,
                            )
                        except Exception:
                            face_mesh = None
                    self._process_sword_mode(small, rgb, res, mp_draw, mp_hands, face_mesh=face_mesh)
                    ok_jpg, buf = cv2.imencode(".jpg", small, [int(cv2.IMWRITE_JPEG_QUALITY), 65])
                    if ok_jpg:
                        self.latest_jpeg = buf.tobytes()
                else:
                    encode_now = (frame_idx % 2 == 0) or (self.latest_jpeg is None)
                    self._process_cursor_mode(small, res, mp_draw, mp_hands, draw_overlay=encode_now)
                    if encode_now:
                        ok_jpg, buf = cv2.imencode(".jpg", small, [int(cv2.IMWRITE_JPEG_QUALITY), 60])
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
            self.latest_hands_state = {"hands": [], "closed": False, "gesture": "STANDBY", "face": []}
            if hands is not None:
                try:
                    hands.close()
                except Exception:
                    pass
            if face_mesh is not None:
                try:
                    face_mesh.close()
                except Exception:
                    pass
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass
