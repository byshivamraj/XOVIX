import ctypes
import threading
import time


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_uint32),
        ("dwMemoryLoad", ctypes.c_uint32),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_ubyte),
        ("BatteryFlag", ctypes.c_ubyte),
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_ubyte),
        ("BatteryLifeTime", ctypes.c_uint32),
        ("BatteryFullLifeTime", ctypes.c_uint32),
    ]


_LOCK = threading.Lock()
_PREV_IDLE = 0
_PREV_KERNEL = 0
_PREV_USER = 0
_LAST_CPU = 0.0
_LAST_CHECK = 0.0


def _ft_to_int(ft: _FILETIME) -> int:
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


def get_system_stats() -> dict:
    """Zero-dependency real Windows CPU, RAM, Battery, and Network stats via ctypes."""
    global _PREV_IDLE, _PREV_KERNEL, _PREV_USER, _LAST_CPU, _LAST_CHECK
    now = time.time()

    with _LOCK:
        if now - _LAST_CHECK >= 0.45:
            try:
                idle, kernel, user = _FILETIME(), _FILETIME(), _FILETIME()
                if ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
                    i_v, k_v, u_v = _ft_to_int(idle), _ft_to_int(kernel), _ft_to_int(user)
                    if _PREV_KERNEL > 0:
                        d_idle = max(0, i_v - _PREV_IDLE)
                        d_total = max(1, (k_v - _PREV_KERNEL) + (u_v - _PREV_USER))
                        _LAST_CPU = max(0.0, min(100.0, (1.0 - (d_idle / d_total)) * 100.0))
                    _PREV_IDLE, _PREV_KERNEL, _PREV_USER = i_v, k_v, u_v
                    _LAST_CHECK = now
            except Exception:
                pass
        cpu_pct = int(round(_LAST_CPU))

    ram_pct = 0
    ram_used_gb = 0.0
    ram_total_gb = 0.0
    try:
        mem = _MEMORYSTATUSEX()
        mem.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            ram_pct = int(mem.dwMemoryLoad)
            ram_total_gb = round(mem.ullTotalPhys / (1024 ** 3), 1)
            ram_used_gb = round((mem.ullTotalPhys - mem.ullAvailPhys) / (1024 ** 3), 1)
    except Exception:
        pass

    battery_pct = None
    charging = None
    try:
        pw = _SYSTEM_POWER_STATUS()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(pw)):
            if pw.BatteryLifePercent <= 100:
                battery_pct = int(pw.BatteryLifePercent)
            if pw.ACLineStatus in (0, 1):
                charging = pw.ACLineStatus == 1
    except Exception:
        pass

    online = True
    try:
        flags = ctypes.c_uint32(0)
        online = bool(ctypes.windll.wininet.InternetGetConnectedState(ctypes.byref(flags), 0))
    except Exception:
        pass

    return {
        "cpu": cpu_pct,
        "ram": ram_pct,
        "ram_used_gb": ram_used_gb,
        "ram_total_gb": ram_total_gb,
        "battery": battery_pct,
        "charging": charging,
        "online": online,
    }
