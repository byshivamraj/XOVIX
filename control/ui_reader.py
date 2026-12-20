import ctypes
import difflib
import re
import threading
import time

try:
    import comtypes
    from comtypes.client import CreateObject, GetModule
except Exception:
    comtypes = None

try:
    import pyautogui
except Exception:
    pyautogui = None

_UIA_LOCK = threading.Lock()
_CACHE_LOCK = threading.RLock()
_UIA_MOD = None
# (hwnd, title) -> (timestamp, list[element_dict], scan_ms)
_WIN_CACHE: dict[tuple[int, str], tuple[float, list[dict], int]] = {}
_WARMING: set[int] = set()

_UIA_CTL_TYPES = {
    50000: "BTN",
    50004: "EDIT",
    50005: "LINK",
    50011: "MENU",
    50018: "TAB",
    50019: "TAB",
}
_STOP_WORDS = {
    "open", "click", "press", "tap", "hit", "the", "on", "in", "my", "to", "a", "an",
    "this", "that", "please", "and", "or", "is", "are", "for", "with", "of", "go", "see",
    "button", "icon", "option", "item", "menu", "tab", "window", "app", "karo", "kholo",
    "khol", "dabao", "par", "mein", "pe", "bhai", "yaar", "diablo", "hey", "ok", "said",
    "achieved", "our", "cheap", "chats", "channel", "channels",
}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def _get_uia():
    global _UIA_MOD
    if comtypes is None:
        return None
    try:
        comtypes.CoInitialize()
    except Exception:
        pass
    with _UIA_LOCK:
        try:
            if _UIA_MOD is None:
                _UIA_MOD = GetModule("UIAutomationCore.dll")
            return CreateObject("{ff48dba4-60ef-4201-aa87-54103eef594e}", interface=_UIA_MOD.IUIAutomation)
        except Exception:
            return None


def _get_screen_bounds() -> tuple[int, int, int, int]:
    try:
        u = ctypes.windll.user32
        vx = int(u.GetSystemMetrics(76))
        vy = int(u.GetSystemMetrics(77))
        vw = int(u.GetSystemMetrics(78)) or int(u.GetSystemMetrics(0)) or 1920
        vh = int(u.GetSystemMetrics(79)) or int(u.GetSystemMetrics(1)) or 1080
        return vx, vy, max(1, vw), max(1, vh)
    except Exception:
        return 0, 0, 1920, 1080


def _score_label(label: str, query_tokens: list[str], raw_query: str) -> float:
    if not label:
        return 0.0
    nl = _norm(label)
    nq = _norm(raw_query)
    if not nl:
        return 0.0
    best = 0.0
    if nq and len(nq) >= 3:
        if nl == nq:
            return 1.0
        if nq in nl or (len(nl) >= 4 and nl in nq):
            best = max(best, 0.90)
        else:
            best = max(best, difflib.SequenceMatcher(None, nq, nl).ratio())
    for tok in query_tokens:
        nt = _norm(tok)
        if len(nt) < 3:
            continue
        if nt == nl:
            best = max(best, 0.96)
        elif nt in nl:
            best = max(best, 0.86)
        elif len(nl) >= 4:
            r = difflib.SequenceMatcher(None, nt, nl).ratio()
            if r >= 0.78:
                best = max(best, r)
    return best


def _get_hwnd_title(hwnd: int) -> str:
    try:
        u = ctypes.windll.user32
        ln = int(u.GetWindowTextLengthW(int(hwnd)) or 0)
        if ln <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(ln + 1)
        u.GetWindowTextW(int(hwnd), buf, ln + 1)
        return buf.value.strip()
    except Exception:
        return ""


def _scan_hwnd_elements(hwnd: int, max_read: int = 160) -> tuple[str, list[dict], int]:
    t0 = time.perf_counter()
    uia = _get_uia()
    if uia is None:
        return _get_hwnd_title(hwnd), [], 0
    vx, vy, vw, vh = _get_screen_bounds()
    elements: list[dict] = []
    seen_keys: set[tuple[str, int, int]] = set()
    title = _get_hwnd_title(hwnd)
    try:
        el = uia.ElementFromHandle(int(hwnd))
        if not title:
            title = str(el.CurrentName or "").strip()
        conds = [uia.CreatePropertyCondition(30003, cid) for cid in _UIA_CTL_TYPES]
        or_cond = conds[0]
        for c in conds[1:]:
            or_cond = uia.CreateOrCondition(or_cond, c)
        found = el.FindAll(4, or_cond)  # Works across Electron, WebView2, Chrome, Brave, Win32, UWP!
        total = min(int(found.Length or 0), max_read)
        for i in range(total):
            try:
                it = found.GetElement(i)
                raw_name = re.sub(r"\s+", " ", str(it.CurrentName or "")).strip()
                if not raw_name or len(raw_name) > 64:
                    continue
                r = it.CurrentBoundingRectangle
                if r.right <= r.left + 4 or r.bottom <= r.top + 4:
                    continue
                if r.right <= vx or r.bottom <= vy or r.left >= vx + vw or r.top >= vy + vh:
                    continue
                cx_abs = (r.left + r.right) // 2
                cy_abs = (r.top + r.bottom) // 2
                nx = max(0, min(1000, int(((cx_abs - vx) / vw) * 1000)))
                ny = max(0, min(1000, int(((cy_abs - vy) / vh) * 1000)))
                dedup = (raw_name.lower(), nx // 12, ny // 12)
                if dedup in seen_keys:
                    continue
                seen_keys.add(dedup)
                ctype = int(it.CurrentControlType or 50000)
                elements.append({
                    "tag": _UIA_CTL_TYPES.get(ctype, "BTN"),
                    "name": raw_name[:42],
                    "x": nx,
                    "y": ny,
                    "abs_x": cx_abs,
                    "abs_y": cy_abs,
                })
            except Exception:
                continue
    except Exception:
        pass
    ms = int((time.perf_counter() - t0) * 1000)
    return title[:60], elements, ms


def warm_window_ui_cache(hwnd: int | None = None):
    """Pre-maps the target app's real UI buttons in a background thread so voice commands read it in <1ms!"""
    target = int(hwnd or ctypes.windll.user32.GetForegroundWindow() or 0)
    if not target:
        return
    with _CACHE_LOCK:
        if target in _WARMING:
            return
        _WARMING.add(target)

    def _job():
        try:
            title, els, ms = _scan_hwnd_elements(target, max_read=160)
            if els:
                with _CACHE_LOCK:
                    _WIN_CACHE[(target, title)] = (time.time(), els, ms)
                    if len(_WIN_CACHE) > 20:
                        oldest = sorted(_WIN_CACHE.items(), key=lambda kv: kv[1][0])[:8]
                        for k, _ in oldest:
                            _WIN_CACHE.pop(k, None)
        finally:
            with _CACHE_LOCK:
                _WARMING.discard(target)

    threading.Thread(target=_job, daemon=True).start()


def read_window_elements(
    hwnd: int | None = None,
    query: str = "",
    max_items: int = 44,
    ttl_sec: float = 35.0,
    force_refresh: bool = False,
) -> dict:
    """Returns exact normalized (0..1000) UI buttons/tabs/inputs (<1ms warm via TTL cache!)."""
    t0 = time.perf_counter()
    target = int(hwnd or ctypes.windll.user32.GetForegroundWindow() or 0)
    if not target:
        return {"ok": False, "title": "", "ms": 0, "elements": [], "cached": False}

    title = _get_hwnd_title(target)[:60]
    cache_key = (target, title)
    cached_hit = False
    els: list[dict] = []
    scan_ms = 0

    if not force_refresh:
        with _CACHE_LOCK:
            entry = _WIN_CACHE.get(cache_key)
            if entry and (time.time() - entry[0] < ttl_sec):
                els = entry[1]
                scan_ms = entry[2]
                cached_hit = True

    if not cached_hit:
        title, els, scan_ms = _scan_hwnd_elements(target, max_read=160)
        if els:
            with _CACHE_LOCK:
                _WIN_CACHE[(target, title)] = (time.time(), els, scan_ms)

    q_tokens = [w for w in re.findall(r"[a-zA-Z0-9]+", (query or "").lower()) if w not in _STOP_WORDS and len(w) >= 3]
    q_phrase = " ".join(q_tokens[:4])
    ranked = []
    for e in els:
        sc = _score_label(e["name"], q_tokens, q_phrase) if q_tokens else 0.0
        item = dict(e)
        item["score"] = round(sc, 3)
        ranked.append(item)
    ranked.sort(key=lambda e: (-e["score"], e["y"] // 25, e["x"] // 25))
    call_ms = round((time.perf_counter() - t0) * 1000, 2)
    return {
        "ok": bool(ranked),
        "title": title,
        "ms": call_ms if cached_hit else scan_ms,
        "cached": cached_hit,
        "elements": ranked[:max_items],
    }


def format_ui_map(info: dict, max_chars: int = 1050) -> str:
    if not info or not info.get("elements"):
        return ""
    tag = "cached" if info.get("cached") else "live"
    parts = [f"UI_ELEMENTS ({info.get('title', 'window')}, {info.get('ms', 0)}ms {tag}):"]
    row = []
    cur_len = len(parts[0])
    for el in info["elements"]:
        mark = "*" if el.get("score", 0) >= 0.78 else ""
        token = f"{mark}[{el['tag']}] \"{el['name']}\" @({el['x']},{el['y']})"
        if cur_len + len(token) + 3 > max_chars:
            break
        row.append(token)
        cur_len += len(token) + 3
    if not row:
        return ""
    parts.append(" | ".join(row))
    return "\n".join(parts)


def find_and_click_element(target_name: str, hwnd: int | None = None, double_click: bool = False, dry_run: bool = False) -> str:
    """Finds an exact/fuzzy UI button/tab/menu/input in the active window and clicks its exact center."""
    tgt = (target_name or "").strip()
    if not tgt:
        return "FAILED: click_element requires 'target' button/label name."
    info = read_window_elements(hwnd=hwnd, query=tgt, max_items=120, ttl_sec=35.0)
    if not info.get("elements"):
        return f"FAILED: No readable UI elements found for '{tgt}' (use live screenshot click instead)."

    q_tokens = [w for w in re.findall(r"[a-zA-Z0-9]+", tgt.lower()) if len(w) >= 2]
    best = None
    best_sc = 0.0
    for el in info["elements"]:
        sc = _score_label(el["name"], q_tokens, tgt)
        if sc > best_sc:
            best_sc, best = sc, el

    if best is None or best_sc < 0.72:
        top_names = ", ".join(f"'{e['name']}'" for e in info["elements"][:6])
        return f"FAILED: UI element '{tgt}' not found (visible: {top_names})."

    if dry_run:
        return f"MATCHED UI [{best['tag']}] '{best['name']}' @({best['x']},{best['y']}) score={best_sc:.2f} ms={info['ms']}"
    if pyautogui is None:
        return f"FAILED: Mouse control unavailable for '{best['name']}'."
    clicks = 2 if double_click else 1
    pyautogui.click(x=int(best["abs_x"]), y=int(best["abs_y"]), clicks=clicks, button="left")
    return f"Clicked UI [{best['tag']}] '{best['name']}' at ({best['abs_x']}, {best['abs_y']}) [norm=({best['x']},{best['y']})]."
