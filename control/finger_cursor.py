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


class FingerCursorController:
    @staticmethod
    def _make_standby_frame(msg: str = "INITIALIZING CAMERA...") -> bytes:
        import numpy as np
        img = np.zeros((240, 320, 3), dtype=np.uint8)
        img[:] = (12, 10, 20)
        cv2.rectangle(img, (6, 6), (314, 234), (53, 26, 255), 2)
        cv2.putText(img, "DIABLO AI", (14, 38), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
        cv2.putText(img, msg, (14, 125), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (220, 220, 220), 1)
        ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
        return buf.tobytes() if ok else b""

    def __init__(self):
        self.running = False
        self.cursor_enabled = True
        self.thread = None
        self.latest_jpeg = self._make_standby_frame()
        self.smooth_x = float(SCREEN_W // 2)
        self.smooth_y = float(SCREEN_H // 2)
        self.last_x = SCREEN_W // 2
        self.last_y = SCREEN_H // 2
        self.left_down = False
        self.right_down = False
        self.left_touch_time = 0.0
        self.left_frames = 0
        self.right_frames = 0
        self.prev_scroll_y = None

    def start(self, enable_cursor: bool = True) -> bool:
        self.cursor_enabled = enable_cursor
        if self.running:
            return True
        self.running = True
        self.latest_jpeg = self._make_standby_frame("STARTING WEBCAM...")
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
        return True

    def set_cursor_mode(self, enable: bool):
        self.cursor_enabled = enable
        if enable and not self.running:
            self.start(enable_cursor=True)
        elif not enable and self.left_down:
            user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
            self.left_down = False
        self.right_down = False

    def stop(self):
        self.running = False
        self.cursor_enabled = False
        self.latest_jpeg = self._make_standby_frame("CAMERA OFFLINE")
        if self.left_down:
            user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
            self.left_down = False
        self.right_down = False
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=1.5)

    @staticmethod
    def _dist2d(a, b) -> float:
        return math.hypot(a.x - b.x, a.y - b.y)

    @staticmethod
    def _fingers_up(lm):
        tips = [8, 12, 16, 20]
        pips = [6, 10, 14, 18]
        return [lm[t].y < lm[p].y for t, p in zip(tips, pips)]

    def _open_camera(self):
        """Attempts to open an active webcam device with retries."""
        for idx in (0, 1, 2):
            for backend in (cv2.CAP_DSHOW, None):
                try:
                    c = cv2.VideoCapture(idx, backend) if backend is not None else cv2.VideoCapture(idx)
                    if c.isOpened():
                        # Wait for sensor to warm up
                        for _ in range(8):
                            ret, test_frame = c.read()
                            if ret and test_frame is not None and test_frame.size > 0:
                                try:
                                    c.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                                except Exception:
                                    pass
                                c.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                                c.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                                c.set(cv2.CAP_PROP_FPS, 30)
                                print(f"[WEBCAM] Successfully opened camera index {idx} (backend: {backend})")
                                return c
                            time.sleep(0.08)
                        c.release()
                except Exception as ex:
                    print(f"[WEBCAM PROBE NOTE] index {idx}: {ex}")
        return None

    def _loop(self):
        cap = self._open_camera()
        if cap is None:
            print("[AIR CURSOR] Warning: No active webcam device detected.")
            self.latest_jpeg = self._make_standby_frame("NO WEBCAM DETECTED")
            self.running = False
            return

        mp_hands = None
        hands = None
        mp_draw = None
        try:
            mp_hands = mp.solutions.hands
            mp_draw = mp.solutions.drawing_utils
            hands = mp_hands.Hands(
                max_num_hands=1,
                model_complexity=0,
                min_detection_confidence=0.45,
                min_tracking_confidence=0.45,
            )
        except Exception as e:
            print(f"[AIR CURSOR] MediaPipe init note: {e}")

        box_left, box_right = 0.10, 0.90
        box_top, box_bottom = 0.10, 0.90

        LEFT_IN, LEFT_OUT = 0.22, 0.30
        RIGHT_IN, RIGHT_OUT = 0.25, 0.35

        try:
            while self.running and cap.isOpened():
                ok, frame = cap.read()
                if not ok or frame is None:
                    time.sleep(0.01)
                    continue

                frame = cv2.flip(frame, 1)
                h, w, _ = frame.shape
                cv2.rectangle(
                    frame,
                    (int(box_left * w), int(box_top * h)),
                    (int(box_right * w), int(box_bottom * h)),
                    (53, 26, 255),
                    2,
                )

                if hands:
                    try:
                        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                        res = hands.process(rgb)

                        if res.multi_hand_landmarks:
                            hand_lms = res.multi_hand_landmarks[0]
                            if mp_draw and mp_hands:
                                mp_draw.draw_landmarks(frame, hand_lms, mp_hands.HAND_CONNECTIONS)
                            lm = hand_lms.landmark
                            up = self._fingers_up(lm)
                            index_up, middle_up, ring_up, pinky_up = up

                            thumb_tip = lm[4]
                            index_tip = lm[8]
                            middle_tip = lm[12]

                            # Fingertip pointing tracking
                            if index_up:
                                anchor_x = lm[8].x * 0.75 + lm[5].x * 0.25
                                anchor_y = lm[8].y * 0.75 + lm[5].y * 0.25
                            else:
                                anchor_x = (lm[0].x + lm[5].x + lm[9].x + lm[17].x) * 0.25
                                anchor_y = (lm[0].y + lm[5].y + lm[9].y + lm[17].y) * 0.25

                            cv2.circle(frame, (int(anchor_x * w), int(anchor_y * h)), 8, (0, 255, 0), -1)
                            cv2.circle(frame, (int(anchor_x * w), int(anchor_y * h)), 12, (0, 255, 120), 2)

                            palm_size = max(0.06, self._dist2d(lm[0], lm[9]))
                            left_ratio = self._dist2d(thumb_tip, index_tip) / palm_size
                            right_ratio = self._dist2d(thumb_tip, middle_tip) / palm_size

                            pt_t = (int(thumb_tip.x * w), int(thumb_tip.y * h))
                            pt_i = (int(index_tip.x * w), int(index_tip.y * h))
                            pt_m = (int(middle_tip.x * w), int(middle_tip.y * h))
                            cv2.line(frame, pt_t, pt_i, (0, 255, 0) if self.left_down else (160, 160, 160), 2)
                            cv2.line(frame, pt_t, pt_m, (0, 140, 255) if self.right_down else (120, 120, 120), 2)

                            # 1. CLOSED FIST -> LOCK CURSOR
                            if not self.cursor_enabled:
                                cv2.putText(frame, "CAM LIVE (STANDBY)", (14, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 220, 255), 2)
                            elif not any(up) and not self.left_down:
                                self.prev_scroll_y = None
                                self.left_frames = 0
                                self.right_frames = 0
                                cv2.putText(frame, "LOCKED", (14, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 200, 255), 2)

                            # 2. PEACE SIGN (Scroll mode)
                            elif self.cursor_enabled and index_up and middle_up and not ring_up and not pinky_up and left_ratio > 0.35 and right_ratio > 0.35 and not self.left_down:
                                if self.prev_scroll_y is not None:
                                    dy = self.prev_scroll_y - anchor_y
                                    if abs(dy) > 0.008:
                                        user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, int(dy * 2400), 0)
                                self.prev_scroll_y = anchor_y
                                cv2.putText(frame, "SCROLL", (14, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 0), 2)

                            elif self.cursor_enabled:
                                self.prev_scroll_y = None
                                now = time.time()

                                # LEFT CLICK / DRAG (Thumb + Index pinch)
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

                                # RIGHT CLICK (Thumb + Middle pinch)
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

                                about_to_click = (not self.left_down and (left_ratio < 0.24 or right_ratio < 0.27))
                                click_freeze = (self.left_down and (now - self.left_touch_time < 0.20)) or self.right_down

                                if not about_to_click and not click_freeze:
                                    nx = max(0.0, min(1.0, (anchor_x - box_left) / (box_right - box_left)))
                                    ny = max(0.0, min(1.0, (anchor_y - box_top) / (box_bottom - box_top)))

                                    target_x = nx * (SCREEN_W - 1)
                                    target_y = ny * (SCREEN_H - 1)

                                    dist = math.hypot(target_x - self.smooth_x, target_y - self.smooth_y)
                                    if dist > 6.0:
                                        alpha = 0.18 if dist < 35 else (0.35 if dist < 120 else 0.65)
                                        self.smooth_x += (target_x - self.smooth_x) * alpha
                                        self.smooth_y += (target_y - self.smooth_y) * alpha
                                        self.last_x = int(self.smooth_x)
                                        self.last_y = int(self.smooth_y)
                                        user32.SetCursorPos(self.last_x, self.last_y)

                                if self.left_down:
                                    tag = "DRAG HOLD" if (now - self.left_touch_time >= 0.20) else "LEFT CLICK"
                                    cv2.putText(frame, tag, (14, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2)
                                elif self.right_down:
                                    cv2.putText(frame, "RIGHT CLICK", (14, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 140, 255), 2)
                                else:
                                    cv2.putText(frame, "AIR CURSOR", (14, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 120), 2)
                        else:
                            self.prev_scroll_y = None
                            self.left_frames = 0
                            self.right_frames = 0
                            if self.left_down:
                                user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
                                self.left_down = False
                            self.right_down = False
                            cv2.putText(frame, "DIABLO AIR OPTICAL", (14, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 180, 255), 2)
                    except Exception as loop_e:
                        print(f"[TRACKING LOOP WARN] {loop_e}")
                else:
                    cv2.putText(frame, "LIVE CAMERA FEED", (14, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)

                preview = cv2.resize(frame, (320, 240))
                ok_jpg, buf = cv2.imencode(".jpg", preview, [int(cv2.IMWRITE_JPEG_QUALITY), 65])
                if ok_jpg:
                    self.latest_jpeg = buf.tobytes()
        finally:
            if self.left_down:
                user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
                self.left_down = False
            self.latest_jpeg = self._make_standby_frame("CAMERA OFFLINE")
            if hands:
                try:
                    hands.close()
                except Exception:
                    pass
            if cap and cap.isOpened():
                cap.release()
