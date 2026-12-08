import ctypes
import os
import time
from ctypes import wintypes


class _FileTime(ctypes.Structure):
    _fields_ = [
        ("dwLowDateTime", wintypes.DWORD),
        ("dwHighDateTime", wintypes.DWORD),
    ]


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class _SystemPowerStatus(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", wintypes.BYTE),
        ("BatteryFlag", wintypes.BYTE),
        ("BatteryLifePercent", wintypes.BYTE),
        ("SystemStatusFlag", wintypes.BYTE),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    ]


def _kernel32():
    if os.name != "nt":
        raise OSError("Windows system metrics are available only on Windows.")
    return ctypes.WinDLL("kernel32", use_last_error=True)


def _filetime_value(value: _FileTime) -> int:
    return (value.dwHighDateTime << 32) | value.dwLowDateTime


def _read_cpu_times() -> tuple[int, int, int]:
    kernel32 = _kernel32()
    idle, kernel, user = _FileTime(), _FileTime(), _FileTime()
    kernel32.GetSystemTimes.argtypes = [
        ctypes.POINTER(_FileTime),
        ctypes.POINTER(_FileTime),
        ctypes.POINTER(_FileTime),
    ]
    kernel32.GetSystemTimes.restype = wintypes.BOOL
    if not kernel32.GetSystemTimes(
        ctypes.byref(idle),
        ctypes.byref(kernel),
        ctypes.byref(user),
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    return _filetime_value(idle), _filetime_value(kernel), _filetime_value(user)


def calculate_cpu_percent(
    previous: tuple[int, int, int],
    current: tuple[int, int, int],
) -> float:
    idle_delta = current[0] - previous[0]
    total_delta = (current[1] - previous[1]) + (current[2] - previous[2])
    if total_delta <= 0 or idle_delta < 0 or idle_delta > total_delta:
        raise ValueError("Windows returned an invalid CPU time sample.")
    return round((total_delta - idle_delta) * 100 / total_delta, 1)


def _read_memory() -> dict[str, int | float]:
    kernel32 = _kernel32()
    status = _MemoryStatusEx()
    status.dwLength = ctypes.sizeof(status)
    kernel32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(_MemoryStatusEx)]
    kernel32.GlobalMemoryStatusEx.restype = wintypes.BOOL
    if not kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise ctypes.WinError(ctypes.get_last_error())
    if status.ullTotalPhys <= 0 or status.ullAvailPhys > status.ullTotalPhys:
        raise RuntimeError("Windows returned an invalid memory status.")
    used = status.ullTotalPhys - status.ullAvailPhys
    return {
        "total_bytes": status.ullTotalPhys,
        "available_bytes": status.ullAvailPhys,
        "used_percent": round(used * 100 / status.ullTotalPhys, 1),
    }


def _read_battery() -> dict[str, bool | int | None | str]:
    kernel32 = _kernel32()
    status = _SystemPowerStatus()
    kernel32.GetSystemPowerStatus.argtypes = [ctypes.POINTER(_SystemPowerStatus)]
    kernel32.GetSystemPowerStatus.restype = wintypes.BOOL
    if not kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        raise ctypes.WinError(ctypes.get_last_error())

    has_battery = status.BatteryFlag != 255 and not (status.BatteryFlag & 0x80)
    percent = (
        status.BatteryLifePercent
        if has_battery and status.BatteryLifePercent != 255
        else None
    )
    charging = (
        status.ACLineStatus == 1
        if has_battery and status.ACLineStatus != 255
        else None
    )
    power_source = (
        "ac"
        if status.ACLineStatus == 1
        else "battery"
        if status.ACLineStatus == 0
        else "unknown"
    )
    return {
        "available": has_battery,
        "percent": percent,
        "charging": charging,
        "power_source": power_source,
    }


def get_system_status() -> dict[str, object]:
    previous = _read_cpu_times()
    time.sleep(0.25)
    current = _read_cpu_times()

    return {
        "cpu_percent": calculate_cpu_percent(previous, current),
        "memory": _read_memory(),
        "battery": _read_battery(),
        "gpu": {
            "available": False,
            "reason": "GPU telemetry is not implemented yet.",
        },
        "temperature": {
            "available": False,
            "reason": "Temperature telemetry is not implemented yet.",
        },
    }
