import ctypes
import math
import os
import queue
import threading
import time
import tkinter as tk

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageTk
from core.paths import get_ui_file

THEMES = {
    "xovix":   {"panel": (9, 16, 29, 246),  "c1": (56, 232, 255),  "c2": (168, 85, 247),  "soft": (156, 236, 255), "bg_hex": "#09101d", "accent_hex": "#38e8ff"},
    "astra":   {"panel": (5, 16, 30, 246),  "c1": (0, 240, 255),   "c2": (59, 130, 246),  "soft": (165, 243, 252), "bg_hex": "#05101e", "accent_hex": "#00f0ff"},
    "nexus":   {"panel": (15, 14, 12, 246), "c1": (253, 230, 138), "c2": (245, 158, 11),  "soft": (254, 240, 138), "bg_hex": "#0f0e0c", "accent_hex": "#ffd166"},
    "emerald": {"panel": (4, 18, 15, 246),  "c1": (45, 212, 191),  "c2": (16, 185, 129),  "soft": (153, 246, 228), "bg_hex": "#04120f", "accent_hex": "#2dd4bf"},
    "plasma":  {"panel": (14, 7, 26, 246),  "c1": (129, 140, 248), "c2": (244, 114, 182), "soft": (233, 213, 255), "bg_hex": "#0e071a", "accent_hex": "#c084fc"},
}

KEY_BG = "#010203"
W, H = 206, 246

_user32 = ctypes.windll.user32
HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_FRAMECHANGED = 0x0020
SW_SHOWNOACTIVATE = 4
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080


def _get_toplevel_hwnd(tk_root) -> int:
    try:
        wid = int(tk_root.winfo_id())
        parent = int(_user32.GetParent(wid) or 0)
        return parent if parent else wid
    except Exception:
        return 0


def _enforce_always_on_top(tk_root, apply_exstyle: bool = False):
    hwnd = _get_toplevel_hwnd(tk_root)
    if not hwnd:
        return
    try:
        if apply_exstyle:
            get_long = getattr(_user32, "GetWindowLongPtrW", _user32.GetWindowLongW)
            set_long = getattr(_user32, "SetWindowLongPtrW", _user32.SetWindowLongW)
            cur = get_long(hwnd, GWL_EXSTYLE)
            want = cur | WS_EX_TOPMOST | WS_EX_TOOLWINDOW
            if want != cur:
                set_long(hwnd, GWL_EXSTYLE, want)
                _user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED)
                return
        _user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
    except Exception:
        pass


def _load_font(size: int, bold: bool = False):
    cands = (
        [r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf"]
        if bold else [r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf"]
    )
    for c in cands:
        if os.path.exists(c):
            try:
                return ImageFont.truetype(c, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _load_logo_emblem(size: int = 128) -> Image.Image:
    """Loads the clean circular XOVIX logo PNG (or generates a crisp fallback emblem if missing)."""
    p = get_ui_file(os.path.join("assets", "xovix_logo.png"))
    if os.path.exists(p):
        try:
            return Image.open(p).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
        except Exception:
            pass
    # Fallback procedural X medallion
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([2, 2, size - 3, size - 3], fill=(9, 16, 29, 255), outline=(56, 232, 255, 255), width=4)
    pad = int(size * 0.25)
    d.line([(pad, pad), (size - pad, size - pad)], fill=(56, 232, 255, 255), width=max(4, size // 14))
    d.line([(size - pad, pad), (pad, size - pad)], fill=(168, 85, 247, 255), width=max(4, size // 14))
    return img


def _render_card_base(theme_key: str) -> Image.Image:
    th = THEMES.get(theme_key, THEMES["xovix"])
    c1, c2 = th["c1"], th["c2"]
    ss = 2
    img = Image.new("RGBA", (W * ss, H * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # Soft outer cyan/violet ambient glow
    glow = Image.new("RGBA", (W * ss, H * ss), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.rounded_rectangle([12 * ss, 10 * ss, (W - 12) * ss, (H - 12) * ss], radius=28 * ss, fill=(*c1, 36), outline=(*c2, 95), width=4 * ss)
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(7 * ss)))
    d = ImageDraw.Draw(img)
    # Dark obsidian slate rounded card with gradient hairline rim
    d.rounded_rectangle([12 * ss, 10 * ss, (W - 12) * ss, (H - 12) * ss], radius=26 * ss, fill=th["panel"])
    rim = Image.new("RGBA", (W * ss, H * ss), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rim)
    rd.rounded_rectangle([12 * ss, 10 * ss, (W - 12) * ss, (H - 12) * ss], radius=26 * ss, outline=(*c1, 210), width=2 * ss)
    # Gradient tint right half violet
    for x in range(W * ss):
        t = x / max(1, W * ss - 1)
        if t > 0.35:
            pass
    img = Image.alpha_composite(img, rim)
    d = ImageDraw.Draw(img)
    # Speech bubble header plate
    d.rounded_rectangle([24 * ss, 20 * ss, (W - 24) * ss, 46 * ss], radius=12 * ss, fill=(6, 12, 24, 210), outline=(*c1, 95), width=ss)
    # Bottom dock plate
    d.rounded_rectangle([32 * ss, 194 * ss, (W - 32) * ss, 224 * ss], radius=15 * ss, fill=(6, 12, 24, 220), outline=(*c2, 110), width=ss)
    return img.resize((W, H), Image.Resampling.LANCZOS)


class NativeMiniAvatar:
    """Floating always-on-top XOVIX Logo Medallion (zero lag, Win32 HWND_TOPMOST + WS_EX_TOOLWINDOW)."""

    def __init__(self, on_restore=None, on_toggle_mic=None, on_command=None):
        self.on_restore = on_restore
        self.on_toggle_mic = on_toggle_mic
        self.on_command = on_command
        self._cmd_q: queue.Queue = queue.Queue()
        self._theme = "xovix"
        self._state = "idle"
        self._text = "XOVIX ready."
        self._mic_on = False
        self._visible = False
        self._running = True
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run_tk, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)

    def _enqueue(self, fn):
        if self._running:
            try:
                self._cmd_q.put_nowait(fn)
            except Exception:
                pass

    def show(self, reset_corner: bool = False):
        self._enqueue(lambda: self._do_show(reset_corner))

    def hide(self):
        self._enqueue(lambda: self._do_hide())

    def stop(self):
        self._running = False
        self._enqueue(lambda: self._do_stop())

    def set_theme(self, theme: str):
        t = (theme or "xovix").lower().strip()
        if t not in THEMES:
            t = "xovix"
        self._theme = t
        self._enqueue(lambda: self._rebuild_theme())

    def set_state(self, state: str, bubble: str | None = None):
        self._state = state or "idle"
        if bubble is not None:
            self._text = str(bubble)[:40]

    def set_text(self, text: str):
        self._text = str(text or "")[:40]

    def set_mic(self, on: bool):
        self._mic_on = bool(on)

    def _run_tk(self):
        root = tk.Tk()
        self._root = root
        root.title("XOVIX AVATAR")
        root.overrideredirect(True)
        root.configure(bg=KEY_BG)
        root.attributes("-topmost", True)
        try:
            root.wm_attributes("-transparentcolor", KEY_BG)
        except Exception:
            pass

        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        self._pos_x = max(12, sw - W - 24)
        self._pos_y = max(12, sh - H - 72)
        root.geometry(f"{W}x{H}+{self._pos_x}+{self._pos_y}")

        canvas = tk.Canvas(root, width=W, height=H, bg=KEY_BG, highlightthickness=0, bd=0)
        canvas.pack()
        self._canvas = canvas
        self._logo_src = _load_logo_emblem(112)
        self._logo_tk = ImageTk.PhotoImage(self._logo_src)
        self._base_tk = ImageTk.PhotoImage(_render_card_base(self._theme))
        self._img_base = canvas.create_image(0, 0, anchor="nw", image=self._base_tk)
        self._img_logo = canvas.create_image(W // 2, 114, anchor="center", image=self._logo_tk)

        # Animated concentric HUD arcs around the XOVIX logo
        self._arc1 = canvas.create_arc(W // 2 - 64, 114 - 64, W // 2 + 64, 114 + 64, start=0, extent=84, style="arc", outline="#38e8ff", width=2)
        self._arc2 = canvas.create_arc(W // 2 - 64, 114 - 64, W // 2 + 64, 114 + 64, start=180, extent=84, style="arc", outline="#a855f7", width=2)
        self._txt_id = canvas.create_text(W // 2, 33, text=self._text[:28], fill="#e6f6ff", font=("Segoe UI", 8, "bold"), width=W - 58)
        self._bars = [
            canvas.create_line(W // 2 - 36 + i * 9, 182, W // 2 - 36 + i * 9, 186, fill="#38e8ff" if i < 5 else "#a855f7", width=3, capstyle="round")
            for i in range(9)
        ]

        # Sleek vector dock buttons: Mic, Quick Command, Restore
        self._btn_mic_txt = canvas.create_text(62, 209, text="MIC", fill="#9cecff", font=("Segoe UI", 7, "bold"))
        self._btn_cmd_txt = canvas.create_text(103, 209, text="CMD", fill="#e9d5ff", font=("Segoe UI", 7, "bold"))
        self._btn_exp_txt = canvas.create_text(146, 209, text="OPEN", fill="#38e8ff", font=("Segoe UI", 7, "bold"))

        # Drag + click bindings
        self._drag = {"x": 0, "y": 0, "moved": False}
        canvas.bind("<ButtonPress-1>", self._on_press)
        canvas.bind("<B1-Motion>", self._on_drag)
        canvas.bind("<ButtonRelease-1>", self._on_release)
        canvas.bind("<Double-Button-1>", lambda e: self.on_restore and self.on_restore())
        canvas.bind("<Button-3>", self._on_right_click)

        # Quick command inline popup
        self._cmd_win = None
        self._menu = tk.Menu(root, tearoff=0, bg="#0d1729", fg="#edf6ff", activebackground="#38e8ff", activeforeground="#040812")
        self._menu.add_command(label="Open XOVIX", command=lambda: self.on_restore and self.on_restore())
        self._menu.add_command(label="Toggle Mic", command=lambda: self.on_toggle_mic and self.on_toggle_mic(not self._mic_on))
        self._menu.add_command(label="Send Command...", command=self._open_cmd_box)
        self._menu.add_separator()
        self._menu.add_command(label="Hide Avatar", command=self._do_hide)

        root.withdraw()
        self._tick_n = 0
        self._last_topmost = 0.0
        self._ready.set()
        self._tick()
        root.mainloop()

    def _rebuild_theme(self):
        th = THEMES.get(self._theme, THEMES["xovix"])
        self._base_tk = ImageTk.PhotoImage(_render_card_base(self._theme))
        self._canvas.itemconfig(self._img_base, image=self._base_tk)
        c1_hex = f"#{th['c1'][0]:02x}{th['c1'][1]:02x}{th['c1'][2]:02x}"
        c2_hex = f"#{th['c2'][0]:02x}{th['c2'][1]:02x}{th['c2'][2]:02x}"
        self._canvas.itemconfig(self._arc1, outline=c1_hex)
        self._canvas.itemconfig(self._arc2, outline=c2_hex)
        self._canvas.itemconfig(self._btn_exp_txt, fill=c1_hex)
        for i, b in enumerate(self._bars):
            self._canvas.itemconfig(b, fill=c1_hex if i < 5 else c2_hex)

    def _do_show(self, reset_corner: bool):
        if reset_corner:
            sw = self._root.winfo_screenwidth()
            sh = self._root.winfo_screenheight()
            self._pos_x = max(12, sw - W - 24)
            self._pos_y = max(12, sh - H - 72)
            self._root.geometry(f"{W}x{H}+{self._pos_x}+{self._pos_y}")
        self._visible = True
        self._root.deiconify()
        self._root.lift()
        _enforce_always_on_top(self._root, apply_exstyle=True)

    def _do_hide(self):
        self._visible = False
        self._root.withdraw()

    def _do_stop(self):
        self._visible = False
        try:
            self._root.destroy()
        except Exception:
            pass

    def _on_press(self, e):
        self._drag = {"x": e.x_root - self._pos_x, "y": e.y_root - self._pos_y, "moved": False, "sx": e.x, "sy": e.y}

    def _on_drag(self, e):
        nx = e.x_root - self._drag["x"]
        ny = e.y_root - self._drag["y"]
        if abs(nx - self._pos_x) + abs(ny - self._pos_y) > 2:
            self._drag["moved"] = True
        self._pos_x = nx
        self._pos_y = ny
        self._root.geometry(f"{W}x{H}+{nx}+{ny}")

    def _on_release(self, e):
        if not self._drag.get("moved"):
            x, y = e.x, e.y
            if 194 <= y <= 228:
                if 34 <= x < 84:
                    self._mic_on = not self._mic_on
                    if self.on_toggle_mic:
                        threading.Thread(target=self.on_toggle_mic, args=(self._mic_on,), daemon=True).start()
                    return
                if 84 <= x < 126:
                    self._open_cmd_box()
                    return
                if 126 <= x <= 174:
                    if self.on_restore:
                        threading.Thread(target=self.on_restore, daemon=True).start()
                    return

    def _on_right_click(self, e):
        try:
            self._menu.tk_popup(e.x_root, e.y_root)
        finally:
            self._menu.grab_release()

    def _open_cmd_box(self):
        if self._cmd_win is not None and self._cmd_win.winfo_exists():
            self._cmd_win.focus_force()
            return
        w = tk.Toplevel(self._root)
        self._cmd_win = w
        w.title("XOVIX Command")
        w.configure(bg="#09101d")
        w.attributes("-topmost", True)
        w.geometry(f"290x46+{max(10, self._pos_x - 84)}+{max(10, self._pos_y - 52)}")
        ent = tk.Entry(w, bg="#0d1729", fg="#f0f9ff", insertbackground="#38e8ff", font=("Segoe UI", 10), relief="flat")
        ent.pack(fill="both", expand=True, padx=8, pady=8)
        ent.focus_force()
        def _send(_=None):
            txt = ent.get().strip()
            w.destroy()
            if txt and self.on_command:
                threading.Thread(target=self.on_command, args=(txt,), daemon=True).start()
        ent.bind("<Return>", _send)
        ent.bind("<Escape>", lambda _: w.destroy())

    def _tick(self):
        while not self._cmd_q.empty():
            try:
                fn = self._cmd_q.get_nowait()
                fn()
            except Exception:
                pass
        if not self._running:
            return
        if self._visible:
            self._tick_n += 1
            now = time.monotonic()
            if now - self._last_topmost >= 0.42:
                self._last_topmost = now
                hwnd = _get_toplevel_hwnd(self._root)
                if hwnd and not _user32.IsWindowVisible(hwnd):
                    _user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
                _enforce_always_on_top(self._root, apply_exstyle=False)

            # Rotate sleek cyan/violet HUD arcs around logo medallion
            spd = 6 if self._state in ("speaking", "thinking") else (3 if self._state == "listening" else 1.5)
            ang = (self._tick_n * spd) % 360
            self._canvas.itemconfig(self._arc1, start=ang)
            self._canvas.itemconfig(self._arc2, start=(ang + 180) % 360)

            # Equalizer bars pulse with speaking/listening state
            active = self._state in ("speaking", "listening", "thinking")
            for i, b in enumerate(self._bars):
                amp = (3 + abs(math.sin(self._tick_n * 0.45 + i * 0.9)) * (11 if self._state == "speaking" else 6)) if active else 2.2
                cx = W // 2 - 36 + i * 9
                self._canvas.coords(b, cx, 184 - amp, cx, 184 + amp * 0.35)

            lbl = self._text if len(self._text) <= 28 else (self._text[:26] + "..")
            self._canvas.itemconfig(self._txt_id, text=lbl)
            self._canvas.itemconfig(self._btn_mic_txt, text="ON" if self._mic_on else "MIC", fill="#34d399" if self._mic_on else "#9cecff")

        self._root.after(45 if self._visible else 120, self._tick)
