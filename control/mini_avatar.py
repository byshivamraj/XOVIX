import ctypes
import gc
import math
import os
import queue
import threading
import time
import tkinter as tk

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageTk

THEMES = {
    "abyss": {
        "panel": (14, 6, 9, 246),
        "orb": (10, 4, 7, 255),
        "accent": (255, 34, 66),
        "soft": (255, 132, 148),
        "bone_hi": (176, 162, 152),
        "bone_lo": (30, 22, 22),
        "horn_hi": (182, 160, 142),
        "horn_lo": (28, 18, 16),
        "bg_hex": "#0e0609",
        "accent_hex": "#ff2242",
    },
    "cyber": {
        "panel": (5, 14, 24, 246),
        "orb": (4, 10, 20, 255),
        "accent": (0, 229, 255),
        "soft": (179, 136, 255),
        "bone_hi": (190, 212, 224),
        "bone_lo": (32, 46, 58),
        "horn_hi": (160, 216, 240),
        "horn_lo": (22, 42, 60),
        "bg_hex": "#050e18",
        "accent_hex": "#00e5ff",
    },
    "obsidian": {
        "panel": (18, 14, 8, 246),
        "orb": (12, 9, 5, 255),
        "accent": (255, 209, 102),
        "soft": (255, 236, 180),
        "bone_hi": (220, 204, 172),
        "bone_lo": (50, 42, 30),
        "horn_hi": (232, 202, 138),
        "horn_lo": (48, 36, 20),
        "bg_hex": "#120e08",
        "accent_hex": "#ffd166",
    },
    "emerald": {
        "panel": (4, 18, 11, 246),
        "orb": (3, 12, 8, 255),
        "accent": (0, 255, 136),
        "soft": (132, 255, 196),
        "bone_hi": (186, 212, 198),
        "bone_lo": (28, 44, 36),
        "horn_hi": (160, 235, 194),
        "horn_lo": (20, 46, 32),
        "bg_hex": "#04120b",
        "accent_hex": "#00ff88",
    },
    "inferno": {
        "panel": (22, 9, 3, 246),
        "orb": (15, 6, 2, 255),
        "accent": (255, 115, 0),
        "soft": (255, 212, 132),
        "bone_hi": (224, 192, 166),
        "bone_lo": (54, 34, 24),
        "horn_hi": (244, 186, 114),
        "horn_lo": (56, 28, 16),
        "bg_hex": "#160903",
        "accent_hex": "#ff7300",
    },
}

KEY_BG = "#010203"
KEY_RGB = np.array([1, 2, 3], dtype=np.uint8)
W, H = 204, 246
SS = 2

_BASE_CACHE: dict[tuple, Image.Image] = {}
_SKULL_CACHE: dict[tuple, Image.Image] = {}

# Win32 Z-Order constants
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
    """Bypasses Tk's cached -topmost flag using real Win32 SetWindowPos so NO app/Win+D can bury the avatar!"""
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
                _user32.SetWindowPos(
                    hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
                )
        if _user32.IsIconic(hwnd) or not _user32.IsWindowVisible(hwnd):
            _user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
        _user32.SetWindowPos(
            hwnd, HWND_TOPMOST, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )
    except Exception:
        pass


def _load_font(size: int, bold: bool = True):
    candidates = (
        [r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf"]
        if bold
        else [r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf"]
    )
    for p in candidates:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _mix(c1, c2, t: float):
    t = max(0.0, min(1.0, t))
    return tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))


def _state_colors(theme_name: str, state: str):
    th = THEMES.get(theme_name, THEMES["abyss"])
    if state == "success":
        return th, (0, 232, 128), (150, 255, 200)
    if state == "error":
        return th, (255, 58, 58), (255, 160, 160)
    if state == "listening":
        return th, (0, 229, 255), (140, 244, 255)
    if state == "alert":
        return th, (255, 196, 0), (255, 235, 145)
    return th, th["accent"], th["soft"]


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_w: int, max_lines: int = 2) -> list[str]:
    words = (text or "").split()
    if not words:
        return ["Diablo ready"]
    lines = []
    cur = words[0]
    for w in words[1:]:
        cand = cur + " " + w
        bbox = draw.textbbox((0, 0), cand, font=font)
        if bbox[2] - bbox[0] <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = w
            if len(lines) == max_lines - 1:
                break
    lines.append(cur)
    if len(lines) == max_lines and len(" ".join(words)) > len(" ".join(lines)):
        last = lines[-1]
        while len(last) > 3 and draw.textbbox((0, 0), last + "…", font=font)[2] > max_w:
            last = last[:-1]
        lines[-1] = last.rstrip() + "…"
    return lines


def _smin(a, b, k: float):
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return b * (1.0 - h) + a * h - k * h * (1.0 - h)


def _smax(a, b, k: float):
    return -_smin(-a, -b, k)


def _render_realistic_skull(size_px: int, bone_hi, bone_lo, horn_hi, horn_lo, accent) -> Image.Image:
    """Sculpts a realistic 3D normal-shaded dark human-demon skull + ridged curved horns using NumPy heightmaps!"""
    key = (size_px, bone_hi, bone_lo, horn_hi, horn_lo, accent)
    cached = _SKULL_CACHE.get(key)
    if cached is not None:
        return cached

    n = size_px
    ys, xs = np.mgrid[-1.0:1.0:complex(n), -1.0:1.0:complex(n)].astype(np.float32)
    ax = np.abs(xs)

    # Shift skull slightly down so horns have room inside the medallion
    y = ys - 0.10

    # --- 1. Anatomical Skull Silhouette SDF (taut human cranium + smooth cheekbones + strong square mandible) ---
    cr_r = np.sqrt((ax / 0.44) ** 2 + ((y + 0.22) / 0.44) ** 2) - 1.0
    temple_pinch = 0.045 * np.exp(-((ax - 0.42) / 0.11) ** 2 - ((y + 0.05) / 0.15) ** 2)
    cranium_sdf = cr_r + temple_pinch

    # Tucked realistic zygomatic arches (smooth contour, no puffy ear-lobes!)
    cheek_sdf = np.sqrt(((ax - 0.17) / 0.26) ** 2 + ((y - 0.10) / 0.16) ** 2) - 1.0
    # Compact upper jaw / maxilla
    maxilla_sdf = np.sqrt((ax / 0.28) ** 2 + ((y - 0.26) / 0.18) ** 2) - 1.0
    # Strong squared masculine human jaw (wider chin, clean jaw angle!)
    jaw_w = np.clip(0.30 - 0.12 * np.clip((y - 0.30) / 0.29, 0.0, 1.0) ** 1.6, 0.16, 0.30)
    jaw_y = (y - 0.38) / 0.21
    mandible_sdf = np.sqrt((ax / jaw_w) ** 3.8 + np.abs(jaw_y) ** 3.4) - 1.0
    cheek_hollow_sil = 0.055 * np.exp(-((ax - 0.33) / 0.09) ** 2 - ((y - 0.25) / 0.10) ** 2)

    skull_sdf = _smin(_smin(cranium_sdf, cheek_sdf, 0.22), maxilla_sdf, 0.18)
    skull_sdf = _smin(skull_sdf, mandible_sdf, 0.14) + cheek_hollow_sil

    skull_alpha = np.clip(1.0 - np.clip((skull_sdf + 0.015) / 0.032, 0.0, 1.0), 0.0, 1.0)

    # --- 2. 3D Heightmap z(x, y) for genuine bone relief & lighting ---
    dome = np.sqrt(np.clip(1.0 - (ax / 0.48) ** 2 - ((y + 0.21) / 0.48) ** 2, 0.0, 1.0)) * 0.86
    frontal = 0.12 * np.exp(-((ax - 0.13) / 0.18) ** 2 - ((y + 0.32) / 0.17) ** 2)
    brow_y = -0.10 + 0.095 * np.exp(-(ax / 0.18) ** 2) - 0.03 * np.clip((ax - 0.14) / 0.22, 0.0, 1.0)
    brow = 0.29 * np.exp(-((y - brow_y) / 0.052) ** 2) * np.exp(-((ax - 0.15) / 0.25) ** 2)
    glabella = -0.095 * np.exp(-(ax / 0.030) ** 2 - ((y + 0.04) / 0.072) ** 2)
    cheekbone = 0.26 * np.exp(-((ax - 0.23) / 0.115) ** 2 - ((y - 0.12) / 0.068) ** 2)
    hollow = -0.26 * np.exp(-((ax - 0.27) / 0.095) ** 2 - ((y - 0.25) / 0.088) ** 2)
    nose_bridge = 0.21 * np.exp(-(ax / 0.046) ** 2 - ((y - 0.02) / 0.11) ** 2)
    muzzle = 0.30 * np.exp(-(ax / 0.22) ** 2 - ((y - 0.30) / 0.13) ** 2)
    chin = 0.26 * np.exp(-(ax / 0.16) ** 2 - ((y - 0.51) / 0.075) ** 2)
    jaw_rim = 0.19 * np.exp(-((ax - 0.24) / 0.062) ** 2 - ((y - 0.42) / 0.12) ** 2)
    temple_dip = -0.17 * np.exp(-((ax - 0.35) / 0.09) ** 2 - ((y + 0.11) / 0.14) ** 2)

    z = dome + frontal + brow + glabella + cheekbone + hollow + nose_bridge + muzzle + chin + jaw_rim + temple_dip

    # --- 3. Deep Recessed Eye Sockets (menacing angular orbits) ---
    eye_cy = 0.030 - 0.065 * np.clip((ax - 0.08) / 0.22, 0.0, 1.0)
    eye_dx = (ax - 0.175) / 0.122
    eye_dy = (y - eye_cy) / 0.090
    orbit_d = np.sqrt(np.abs(eye_dx) ** 2.6 + np.abs(eye_dy) ** 2.4)
    orbit_mask = np.clip(1.0 - np.clip((orbit_d - 0.74) / 0.30, 0.0, 1.0), 0.0, 1.0)
    orbit_rim = 0.14 * np.exp(-((orbit_d - 1.06) / 0.17) ** 2)
    z = z + orbit_rim - orbit_mask * 0.92

    # --- 4. Carved Inverted-Heart Nasal Cavity + Thin Central Septum ---
    ny_norm = (y - 0.17) / 0.11
    half_w = np.clip(0.026 + 0.062 * np.clip((ny_norm + 0.55) / 1.35, 0.0, 1.0), 0.015, 0.094)
    nose_d = np.sqrt((ax / half_w) ** 2 + np.maximum(np.abs(ny_norm) - 0.10, 0.0) ** 2 * 1.15)
    septum = np.clip(1.0 - ax / 0.013, 0.0, 1.0) * np.clip((y - 0.11) / 0.075, 0.0, 1.0)
    nose_mask = np.clip(1.0 - np.clip((nose_d - 0.72) / 0.24, 0.0, 1.0), 0.0, 1.0) * (1.0 - septum * 0.74)
    z = z - nose_mask * 0.76

    # --- 5. Realistic Compact Mouth Slit + Sculpted Short Square Human Teeth ---
    mouth_y = 0.375 + 0.018 * (ax / 0.22) ** 2
    teeth_band = np.clip(1.0 - (np.abs(y - mouth_y) / 0.062) ** 2.8, 0.0, 1.0) * np.clip(1.0 - (ax / 0.195) ** 6, 0.0, 1.0)
    slit_mask = np.exp(-((y - mouth_y) / 0.011) ** 2) * np.clip(1.0 - (ax / 0.188) ** 6, 0.0, 1.0)
    tooth_u = np.sin(ax * (math.pi / 0.048)) ** 2
    tooth_gap = (1.0 - tooth_u) ** 3.2 * teeth_band
    tooth_bump = (tooth_u ** 0.38) * teeth_band * (1.0 - slit_mask)
    z = z + tooth_bump * 0.12 - tooth_gap * 0.11 - slit_mask * 0.45

    # --- 6. Subtle Weathered Bone Texture & Fine Jagged Hairline Fissure ---
    rng = np.random.default_rng(7)
    grain = rng.normal(0.0, 0.022, (n // 2, n // 2)).astype(np.float32)
    grain = np.array(Image.fromarray(((grain * 0.5 + 0.5) * 255).clip(0, 255).astype(np.uint8)).resize((n, n), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0 - 0.5
    # Subtle fine jagged fissure on right-upper brow (low-contrast realism, no noodle curve!)
    jag = 0.016 * np.sign(np.sin(y * 46.0)) * np.sin(y * 31.0)
    crack_path = np.abs(xs + 0.15 + jag - 0.28 * (y + 0.34))
    crack = np.exp(-(crack_path / 0.0045) ** 2) * np.clip(1.0 - np.abs(y + 0.30) / 0.15, 0.0, 1.0)
    z = z + grain * 0.036 - crack * 0.065

    # --- 7. Surface Normals & Cinematic Dark-Bone Multi-Light Shading ---
    gy, gx = np.gradient(z)
    scale = 20.0 * (n / 280.0)
    nx, ny, nz = -gx * scale, -gy * scale, np.ones_like(z)
    nl = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-6
    nx, ny, nz = nx / nl, ny / nl, nz / nl

    lx, ly, lz = -0.34, -0.58, 0.74
    diff_key = np.clip(nx * lx + ny * ly + nz * lz, 0.0, 1.0)
    hx, hy, hz = lx, ly, lz + 1.0
    hl = math.sqrt(hx * hx + hy * hy + hz * hz)
    spec = np.clip((nx * hx + ny * hy + nz * hz) / hl, 0.0, 1.0) ** 26

    rx, ry, rz = 0.76, -0.15, 0.38
    rl = math.sqrt(rx * rx + ry * ry + rz * rz)
    diff_rim = np.clip(nx * (rx / rl) + ny * (ry / rl) + nz * (rz / rl), 0.0, 1.0)
    fresnel = np.clip(1.0 - nz, 0.0, 1.0) ** 2.1

    ao = np.clip(1.0 - orbit_mask * 0.96 - nose_mask * 0.95 - slit_mask * 0.88 - tooth_gap * 0.50 - crack * 0.45, 0.03, 1.0)
    ao *= np.clip(1.0 - np.clip((-hollow) * 1.65, 0.0, 0.52), 0.36, 1.0)
    ao *= np.clip(0.80 + 0.28 * np.clip(1.0 - (y - 0.12) * 0.9, 0.0, 1.0), 0.58, 1.0)

    lo = np.array(bone_lo, dtype=np.float32)
    hi = np.array(bone_hi, dtype=np.float32)
    ac = np.array(accent, dtype=np.float32)

    shade = np.clip((0.10 + 0.68 * diff_key) * ao, 0.0, 1.0)
    rgb = lo[None, None, :] * (1.0 - shade[..., None]) + hi[None, None, :] * shade[..., None]
    rgb = rgb + tooth_bump[..., None] * np.array([26, 22, 16], dtype=np.float32)[None, None, :] * ao[..., None]
    rgb = rgb + spec[..., None] * 62.0 * ao[..., None]
    rgb = rgb + (diff_rim * 0.30 + fresnel * 0.38)[..., None] * ac[None, None, :] * np.clip(ao + 0.12, 0.0, 1.0)[..., None]
    eye_bounce = np.exp(-((orbit_d - 0.84) / 0.26) ** 2) * np.clip((y - eye_cy + 0.04) / 0.12, 0.0, 1.0)
    rgb = rgb + eye_bounce[..., None] * ac[None, None, :] * 0.48
    cavity = np.clip(orbit_mask * 0.97 + nose_mask * 0.96 + slit_mask * 0.90, 0.0, 0.98)
    rgb = rgb * (1.0 - cavity[..., None]) + np.array([5, 2, 4], dtype=np.float32)[None, None, :] * cavity[..., None]

    skull_rgba = np.zeros((n, n, 4), dtype=np.uint8)
    skull_rgba[:, :, :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    skull_rgba[:, :, 3] = np.clip(skull_alpha * 255.0, 0, 255).astype(np.uint8)
    skull_img = Image.fromarray(skull_rgba, mode="RGBA")

    # --- 8. Sculpted 3D Ridged Curved Demon Horns (swept neatly inside the halo!) ---
    horns_layer = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    hd = ImageDraw.Draw(horns_layer)
    for s in (-1, 1):
        p0 = (n * (0.5 + s * 0.14), n * 0.32)
        p1 = (n * (0.5 + s * 0.34), n * 0.29)
        p2 = (n * (0.5 + s * 0.40), n * 0.14)
        p3 = (n * (0.5 + s * 0.27), n * 0.06)
        segs = 28
        pts = []
        for i in range(segs + 1):
            u = i / segs
            m = 1.0 - u
            bx = m**3 * p0[0] + 3 * m**2 * u * p1[0] + 3 * m * u**2 * p2[0] + u**3 * p3[0]
            by = m**3 * p0[1] + 3 * m**2 * u * p1[1] + 3 * m * u**2 * p2[1] + u**3 * p3[1]
            tx = 3 * m**2 * (p1[0] - p0[0]) + 6 * m * u * (p2[0] - p1[0]) + 3 * u**2 * (p3[0] - p2[0])
            ty = 3 * m**2 * (p1[1] - p0[1]) + 6 * m * u * (p2[1] - p1[1]) + 3 * u**2 * (p3[1] - p2[1])
            tl = max(1e-3, math.hypot(tx, ty))
            nx_h, ny_h = -ty / tl, tx / tl
            # Subtle keratin growth rings along the horn!
            ridge = 1.0 + 0.08 * math.sin(u * math.pi * 15.0) * (1.0 - u * 0.7)
            r_h = (((1.0 - u) ** 0.78) * 0.068 + 0.004) * n * ridge
            pts.append((bx, by, nx_h * s, ny_h * s, r_h, u))
        # Paint cylindrical shaded discs back-to-front for real 3D tube volume + ribs
        for i in range(len(pts) - 1):
            bx, by, nx_h, ny_h, r_h, u = pts[i]
            ring_hi = 0.5 + 0.5 * math.sin(u * math.pi * 15.0)
            base_col = _mix(horn_lo, horn_hi, u * 0.72 + ring_hi * 0.16)
            edge_col = _mix(base_col, accent, 0.32 * (0.25 + u * 0.75))
            hd.ellipse([bx - r_h, by - r_h, bx + r_h, by + r_h], fill=base_col + (255,), outline=edge_col + (180,), width=1)
            # Specular top crest highlight
            hx_p, hy_p = bx + nx_h * r_h * 0.42, by + ny_h * r_h * 0.42 - r_h * 0.15
            hr = max(1.0, r_h * 0.36)
            hd.ellipse([hx_p - hr, hy_p - hr, hx_p + hr, hy_p + hr], fill=_mix(horn_hi, (255, 255, 255), 0.25) + (190,))

    # Composite skull in front of horns cleanly
    out = Image.alpha_composite(horns_layer, skull_img)
    _SKULL_CACHE[key] = out
    return out


def _build_static_layer(theme_name: str, state: str, text: str, mic_on: bool, hover_btn: int, cmd_open: bool, bubble_font=None) -> Image.Image:
    """Renders speech bubble + obsidian medallion + 3D realistic skull + vector dock ONCE and caches it."""
    th, accent, soft = _state_colors(theme_name, state)
    sw, sh = W * SS, H * SS
    img = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 1. Glass Speech Bubble
    font = bubble_font or _load_font(10 * SS, bold=True)
    lines = _wrap_text(draw, text or "Diablo ready", font, max_w=(W - 34) * SS, max_lines=2)
    lh = 13 * SS
    b_h = max(27 * SS, len(lines) * lh + 12 * SS)
    b_top, b_bot = 4 * SS, 4 * SS + b_h
    b_l, b_r = 10 * SS, (W - 10) * SS
    draw.rounded_rectangle([b_l, b_top, b_r, b_bot], radius=13 * SS, fill=th["panel"], outline=accent + (215,), width=2)
    mid_x = sw // 2
    draw.polygon([(mid_x - 6 * SS, b_bot - 1), (mid_x + 6 * SS, b_bot - 1), (mid_x, b_bot + 6 * SS)], fill=th["panel"], outline=accent + (200,))
    draw.line([mid_x - 5 * SS, b_bot - 1, mid_x + 5 * SS, b_bot - 1], fill=th["panel"], width=3)
    ty = b_top + (b_h - len(lines) * lh) // 2 - SS
    for ln in lines:
        tw = draw.textbbox((0, 0), ln, font=font)[2]
        draw.text(((sw - tw) // 2, ty), ln, font=font, fill=(246, 246, 252, 255))
        ty += lh

    # 2. Obsidian Medallion Orb + ambient aura behind the realistic skull
    cx, cy = sw // 2, 121 * SS
    orb_r = 62 * SS
    draw.ellipse([cx - orb_r - 4 * SS, cy - orb_r - 4 * SS, cx + orb_r + 4 * SS, cy + orb_r + 4 * SS],
                 fill=(5, 3, 5, 255), outline=accent + (125,), width=2)
    draw.ellipse([cx - orb_r, cy - orb_r, cx + orb_r, cy + orb_r], fill=th["orb"])
    glow = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gr = int(orb_r * 0.78)
    gd.ellipse([cx - gr, cy - gr - 3 * SS, cx + gr, cy + gr - 3 * SS], fill=accent + (92,))
    gd.ellipse([cx - gr // 2, cy - gr // 2 + 4 * SS, cx + gr // 2, cy + gr // 2 + 4 * SS], fill=soft + (52,))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=14 * SS))
    mask = Image.new("L", (sw, sh), 0)
    ImageDraw.Draw(mask).ellipse([cx - orb_r + 2, cy - orb_r + 2, cx + orb_r - 2, cy + orb_r - 2], fill=255)
    img.paste(glow, (0, 0), mask=Image.composite(glow.split()[3], Image.new("L", (sw, sh), 0), mask))

    # 3. 3D Sculpted Realistic Dark Human-Demon Skull (cached per theme/accent!)
    skull_sz = int(orb_r * 1.98)
    skull = _render_realistic_skull(skull_sz, th["bone_hi"], th["bone_lo"], th["horn_hi"], th["horn_lo"], accent)
    img.alpha_composite(skull, (cx - skull_sz // 2, cy - skull_sz // 2 - 4 * SS))

    # Status indicator gem
    dx, dy = cx + 44 * SS, cy + 43 * SS
    draw.ellipse([dx - 6 * SS, dy - 6 * SS, dx + 6 * SS, dy + 6 * SS], fill=(8, 6, 8, 255), outline=accent + (240,), width=2)
    draw.ellipse([dx - 3 * SS, dy - 3 * SS, dx + 3 * SS, dy + 3 * SS], fill=accent + (255,))

    # 4. Sleek glass pill dock (vector Mic / Keyboard / Restore)
    d_l, d_r = 30 * SS, (W - 30) * SS
    d_t, d_b = 200 * SS, 234 * SS
    draw.rounded_rectangle([d_l, d_t, d_r, d_b], radius=17 * SS, fill=th["panel"], outline=accent + (185,), width=2)
    bw = (d_r - d_l) / 3.0
    for idx in range(3):
        bx1 = d_l + idx * bw
        bx2 = bx1 + bw
        bcx, bcy = (bx1 + bx2) / 2.0, (d_t + d_b) / 2.0
        is_act = (idx == 0 and mic_on) or (idx == 1 and cmd_open)
        if is_act or hover_btn == idx:
            fc = (0, 229, 255, 225) if (idx == 0 and mic_on) else accent + (95 if not is_act else 215,)
            draw.rounded_rectangle([bx1 + 4 * SS, d_t + 4 * SS, bx2 - 4 * SS, d_b - 4 * SS], radius=13 * SS, fill=fc)
        ic = (10, 12, 16, 255) if is_act else (240, 240, 248, 255)
        lw = int(2.0 * SS)
        if idx == 0:
            draw.rounded_rectangle([bcx - 3.5 * SS, bcy - 7 * SS, bcx + 3.5 * SS, bcy + 1.5 * SS], radius=3.5 * SS, outline=ic, width=lw)
            draw.arc([bcx - 6 * SS, bcy - 3.5 * SS, bcx + 6 * SS, bcy + 5.5 * SS], start=10, end=170, fill=ic, width=lw)
            draw.line([bcx, bcy + 5.5 * SS, bcx, bcy + 9 * SS], fill=ic, width=lw)
            draw.line([bcx - 4 * SS, bcy + 9 * SS, bcx + 4 * SS, bcy + 9 * SS], fill=ic, width=lw)
        elif idx == 1:
            draw.rounded_rectangle([bcx - 8 * SS, bcy - 5 * SS, bcx + 8 * SS, bcy + 5 * SS], radius=2 * SS, outline=ic, width=lw)
            for kx in (-4.5, -1.5, 1.5, 4.5):
                draw.rectangle([bcx + kx * SS - SS, bcy - 2 * SS, bcx + kx * SS + SS, bcy - 0.5 * SS], fill=ic)
            draw.line([bcx - 4 * SS, bcy + 2 * SS, bcx + 4 * SS, bcy + 2 * SS], fill=ic, width=max(1, int(1.4 * SS)))
        else:
            draw.line([bcx - 6 * SS, bcy + 6 * SS, bcx + 6 * SS, bcy - 6 * SS], fill=ic, width=lw)
            draw.line([bcx + 1.5 * SS, bcy - 6 * SS, bcx + 6 * SS, bcy - 6 * SS, bcx + 6 * SS, bcy - 1.5 * SS], fill=ic, width=lw)
            draw.line([bcx - 1.5 * SS, bcy + 6 * SS, bcx - 6 * SS, bcy + 6 * SS, bcx - 6 * SS, bcy + 1.5 * SS], fill=ic, width=lw)

    return img.resize((W, H), Image.Resampling.LANCZOS)


def render_avatar_frame(
    theme_name: str = "abyss",
    state: str = "idle",
    text: str = "Diablo ready",
    t: float = 0.0,
    mic_on: bool = False,
    hover_btn: int = -1,
    cmd_open: bool = False,
    bubble_font=None,
) -> Image.Image:
    """Ultra-fast (<2ms) cached + NumPy-vectorized realistic skull Mini-Avatar frame renderer."""
    key = (theme_name, state, text, mic_on, hover_btn, cmd_open)
    base = _BASE_CACHE.get(key)
    if base is None:
        if len(_BASE_CACHE) > 24:
            _BASE_CACHE.clear()
        base = _build_static_layer(theme_name, state, text, mic_on, hover_btn, cmd_open, bubble_font=bubble_font)
        _BASE_CACHE[key] = base

    th, accent, soft = _state_colors(theme_name, state)
    frame = base.copy()
    d = ImageDraw.Draw(frame)

    cx, cy = W // 2, 121
    orb_r = 63
    # Dynamic spinning arcane halo arcs
    ang = (t * (125 if state == "thinking" else 36)) % 360
    d.arc([cx - orb_r, cy - orb_r, cx + orb_r, cy + orb_r], start=ang, end=ang + 96, fill=accent + (245,), width=2)
    d.arc([cx - orb_r, cy - orb_r, cx + orb_r, cy + orb_r], start=ang + 180, end=ang + 252, fill=soft + (210,), width=1)

    # Dynamic glowing irises tucked DEEP inside the sculpted eye sockets (NOT cartoon circles!)
    blink = (t % 7.5) > 7.26 and state == "idle"
    pulse = 0.85 + 0.15 * math.sin(t * (8.0 if state == "speaking" else 3.0))
    gx = math.sin(t * 0.65) * 0.7
    # Exact orbit centers mapped from skull heightmap (skull_sz = 1.98*62 = 122.7px @ 1x)
    skull_sz_1x = 122.7
    sk_cy = cy - 4 + skull_sz_1x * 0.05  # matches y = ys - 0.10
    for s in (-1, 1):
        ex = cx + s * (skull_sz_1x * 0.088) + gx
        ey = sk_cy + skull_sz_1x * 0.015
        if blink:
            d.line([ex - 3.6, ey, ex + 3.6, ey], fill=accent + (235,), width=1)
        else:
            r_glow = 4.6 * pulse
            d.ellipse([ex - r_glow, ey - r_glow * 0.62, ex + r_glow, ey + r_glow * 0.62], fill=accent + (155,))
            d.ellipse([ex - 2.6, ey - 1.8, ex + 2.6, ey + 1.8], fill=accent + (255,))
            d.ellipse([ex - 1.1, ey - 0.9, ex + 1.1, ey + 0.9], fill=(255, 248, 242, 255))

    # Clean equalizer bars below the jaw (keeps the sculpted teeth 100% visible!)
    if state in ("speaking", "listening"):
        col = (0, 238, 255, 255) if state == "listening" else accent + (255,)
        for i in range(-4, 5):
            bh = 2.0 + abs(math.sin(t * (7.5 if state == "listening" else 11.0) + i * 0.85)) * 6.0
            bx = cx + i * 4.5
            by = cy + 50
            d.rectangle([bx - 1.2, by - bh / 2, bx + 1.2, by + bh / 2], fill=col)

    # Vectorized NumPy alpha flatten onto KEY_BG (<0.25ms!)
    arr = np.asarray(frame, dtype=np.uint8)
    rgb = arr[:, :, :3].astype(np.float32)
    a = arr[:, :, 3:4].astype(np.float32) / 255.0
    blended = (rgb * a + 5.0 * (1.0 - a)).astype(np.uint8)
    out = np.where(arr[:, :, 3:4] >= 135, blended, KEY_RGB)
    return Image.fromarray(out, mode="RGB")


class NativeMiniAvatar:
    """Ultra-lightweight always-on-top realistic skull Mini-Avatar (Win32 HWND_TOPMOST enforced!)."""

    def __init__(self, on_restore=None, on_toggle_mic=None, on_command=None, on_cycle_theme=None):
        self.on_restore = on_restore
        self.on_toggle_mic = on_toggle_mic
        self.on_command = on_command
        self.on_cycle_theme = on_cycle_theme

        self._cmd_q: queue.Queue = queue.Queue()
        self._ready = threading.Event()
        self._done = threading.Event()
        self._visible = False
        self._stop = False
        self._theme_name = "abyss"
        self._state = "idle"
        self._text = "Diablo ready"
        self._mic_on = False
        self._cmd_open = False
        self._saved_pos = None
        self._drag_off = (0, 0)
        self._hover_btn = -1
        self._dirty = True
        self._t = 0.0
        self._success_until = 0.0

        self._thread = threading.Thread(target=self._run_tk, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)

    def show(self, reset_corner: bool = False):
        self._visible = True
        self._dirty = True
        if reset_corner:
            self._saved_pos = None
        self._cmd_q.put(("show", None))

    def hide(self):
        self._visible = False
        self._cmd_q.put(("hide", None))

    def set_theme(self, name: str):
        self._theme_name = name if name in THEMES else "abyss"
        self._dirty = True

    def set_state(self, state: str, text: str | None = None):
        self._state = state or "idle"
        if state == "success":
            self._success_until = time.time() + 2.2
        if text is not None and text != "":
            self.set_text(text)
        self._dirty = True

    def set_text(self, text: str):
        clean = str(text or "").strip()
        for pfx in ("DIABLO: ", "YOU: "):
            if clean.upper().startswith(pfx):
                clean = clean[len(pfx):]
        self._text = clean[:60] + ("…" if len(clean) > 60 else "")
        self._dirty = True

    def set_mic(self, active: bool):
        self._mic_on = bool(active)
        self._dirty = True

    def stop(self):
        self._stop = True
        self._cmd_q.put(("stop", None))
        self._done.wait(timeout=1.5)
        if threading.current_thread() is not self._thread:
            self._thread.join(timeout=0.5)

    def _place_corner(self, root):
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        if self._saved_pos:
            x, y = self._saved_pos
            x = max(8, min(sw - W - 8, x))
            y = max(8, min(sh - H - 48, y))
        else:
            x = sw - W - 26
            y = sh - H - 72
        root.geometry(f"{W}x{H}+{x}+{y}")

    def _hit_dock_btn(self, x: int, y: int) -> int:
        if 198 <= y <= 236 and 30 <= x <= W - 30:
            return min(2, max(0, int((x - 30) // ((W - 60) / 3.0))))
        return -1

    def _run_tk(self):
        root = None
        cv = None
        img_item = None
        tk_img = None
        cmd_frame = None
        cmd_entry = None
        send_btn = None
        menu = None
        bubble_font = None
        try:
            root = tk.Tk()
            root.title("DIABLO AVATAR")
            root.overrideredirect(True)
            root.configure(bg=KEY_BG)
            try:
                root.attributes("-transparentcolor", KEY_BG)
            except Exception:
                pass
            root.attributes("-topmost", True)
            root.withdraw()

            bubble_font = _load_font(10 * SS, bold=True)
            cv = tk.Canvas(root, width=W, height=H, bg=KEY_BG, highlightthickness=0, bd=0, cursor="fleur")
            cv.place(x=0, y=0)
            init_pil = render_avatar_frame(self._theme_name, self._state, self._text, 0.0, self._mic_on, -1, False, bubble_font)
            tk_img = ImageTk.PhotoImage(init_pil)
            img_item = cv.create_image(0, 0, anchor="nw", image=tk_img)

            cmd_frame = tk.Frame(root, bg="#0e0609", highlightbackground="#ff2242", highlightthickness=1, bd=0)
            cmd_entry = tk.Entry(cmd_frame, bg="#080305", fg="#ffffff", insertbackground="#ffffff", relief="flat", font=("Segoe UI", 8))
            cmd_entry.pack(side="left", fill="x", expand=True, padx=5, pady=3)

            def _send_cmd(event=None):
                val = cmd_entry.get().strip()
                if not val:
                    return
                cmd_entry.delete(0, "end")
                self._cmd_open = False
                self._dirty = True
                cmd_frame.place_forget()
                self.set_state("thinking", val)
                if self.on_command:
                    threading.Thread(target=self.on_command, args=(val,), daemon=True).start()

            cmd_entry.bind("<Return>", _send_cmd)
            cmd_entry.bind("<Escape>", lambda e: (setattr(self, "_cmd_open", False), setattr(self, "_dirty", True), cmd_frame.place_forget()))
            send_btn = tk.Button(cmd_frame, text="↵", command=_send_cmd, bg="#ff2242", fg="#050203",
                                 relief="flat", font=("Segoe UI", 8, "bold"), padx=6, bd=0, cursor="hand2")
            send_btn.pack(side="right", fill="y")

            menu = tk.Menu(root, tearoff=0, bg="#12080c", fg="#f4f4f8", activebackground="#ff2242", activeforeground="#000")
            menu.add_command(label="Open Diablo AI", command=lambda: self.on_restore and threading.Thread(target=self.on_restore, daemon=True).start())
            menu.add_command(label="Toggle Mic", command=lambda: _toggle_mic())
            menu.add_separator()
            menu.add_command(label="Hide Avatar", command=lambda: self.hide())

            def _toggle_mic():
                self._mic_on = not self._mic_on
                self._dirty = True
                if self.on_toggle_mic:
                    threading.Thread(target=self.on_toggle_mic, args=(self._mic_on,), daemon=True).start()
                self.set_state("listening" if self._mic_on else "idle", "Listening..." if self._mic_on else "Mic off")

            def _toggle_cmd():
                self._cmd_open = not self._cmd_open
                self._dirty = True
                if self._cmd_open:
                    th = THEMES.get(self._theme_name, THEMES["abyss"])
                    cmd_frame.configure(bg=th["bg_hex"], highlightbackground=th["accent_hex"])
                    send_btn.configure(bg=th["accent_hex"])
                    cmd_frame.place(x=12, y=168, width=W - 24, height=26)
                    cmd_entry.focus_set()
                else:
                    cmd_frame.place_forget()

            def _on_press(e):
                hit = self._hit_dock_btn(e.x, e.y)
                self._press_btn = hit
                self._drag_off = (e.x_root - root.winfo_x(), e.y_root - root.winfo_y())

            def _on_motion(e):
                hv = self._hit_dock_btn(e.x, e.y)
                if hv != self._hover_btn:
                    self._hover_btn = hv
                    self._dirty = True
                    cv.configure(cursor="hand2" if hv >= 0 else "fleur")

            def _on_drag(e):
                if getattr(self, "_press_btn", -1) >= 0:
                    return
                nx = e.x_root - self._drag_off[0]
                ny = e.y_root - self._drag_off[1]
                root.geometry(f"+{nx}+{ny}")
                self._saved_pos = (nx, ny)

            def _on_release(e):
                hit = getattr(self, "_press_btn", -1)
                self._press_btn = -1
                if hit >= 0 and self._hit_dock_btn(e.x, e.y) == hit:
                    if hit == 0:
                        _toggle_mic()
                    elif hit == 1:
                        _toggle_cmd()
                    elif hit == 2 and self.on_restore:
                        threading.Thread(target=self.on_restore, daemon=True).start()

            def _on_double(e):
                if self._hit_dock_btn(e.x, e.y) < 0 and self.on_restore:
                    threading.Thread(target=self.on_restore, daemon=True).start()

            def _on_rclick(e):
                try:
                    menu.tk_popup(e.x_root, e.y_root)
                finally:
                    menu.grab_release()

            cv.bind("<ButtonPress-1>", _on_press)
            cv.bind("<B1-Motion>", _on_drag)
            cv.bind("<ButtonRelease-1>", _on_release)
            cv.bind("<Motion>", _on_motion)
            cv.bind("<Leave>", lambda e: (setattr(self, "_hover_btn", -1), setattr(self, "_dirty", True)))
            cv.bind("<Double-Button-1>", _on_double)
            cv.bind("<Button-3>", _on_rclick)

            self._ready.set()
            last_topmost_ts = 0.0

            def _tick():
                nonlocal last_topmost_ts, tk_img
                while True:
                    try:
                        cmd, _ = self._cmd_q.get_nowait()
                    except queue.Empty:
                        break
                    if cmd == "stop":
                        self._stop = True
                    elif cmd == "show":
                        self._place_corner(root)
                        root.deiconify()
                        root.update_idletasks()
                        root.attributes("-topmost", True)
                        _enforce_always_on_top(root, apply_exstyle=True)
                        last_topmost_ts = time.time()
                        self._dirty = True
                    elif cmd == "hide":
                        self._cmd_open = False
                        cmd_frame.place_forget()
                        root.withdraw()
                if self._stop:
                    try:
                        root.quit()
                    except Exception:
                        pass
                    return

                delay = 140 if self._state == "idle" else 55
                if self._visible:
                    self._t += 0.16 if self._state in ("thinking", "speaking") else 0.10
                    if self._state == "success" and time.time() > self._success_until:
                        self._state = "listening" if self._mic_on else "idle"
                        self._dirty = True
                    frame = render_avatar_frame(
                        theme_name=self._theme_name,
                        state=self._state,
                        text=self._text,
                        t=self._t,
                        mic_on=self._mic_on,
                        hover_btn=self._hover_btn,
                        cmd_open=self._cmd_open,
                        bubble_font=bubble_font,
                    )
                    tk_img = ImageTk.PhotoImage(frame)
                    cv.itemconfig(img_item, image=tk_img)
                    self._dirty = False
                    # Re-assert real Win32 HWND_TOPMOST every ~0.4s (never steals focus!)
                    now_ts = time.time()
                    if now_ts - last_topmost_ts >= 0.40:
                        _enforce_always_on_top(root, apply_exstyle=False)
                        last_topmost_ts = now_ts
                root.after(delay, _tick)

            root.after(55, _tick)
            root.mainloop()
        except Exception as e:
            print(f"[NATIVE AVATAR ERR] {e}")
            self._ready.set()
        finally:
            if root is not None:
                try:
                    root.destroy()
                except Exception:
                    pass
            _BASE_CACHE.clear()
            _SKULL_CACHE.clear()
            menu = send_btn = cmd_entry = cmd_frame = tk_img = img_item = cv = root = bubble_font = None
            gc.collect()
            self._done.set()
