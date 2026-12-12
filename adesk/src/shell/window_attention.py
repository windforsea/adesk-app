# -*- coding: utf-8 -*-
from __future__ import annotations

import ctypes
import sys
import threading

FLASHW_TRAY = 0x00000002
FLASHW_TIMERNOFG = 0x0000000C


class FLASHWINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("hwnd", ctypes.c_void_p), ("dwFlags", ctypes.c_ulong),
                ("uCount", ctypes.c_uint), ("dwTimeout", ctypes.c_ulong)]


def user32():
    library = ctypes.windll.user32
    library.GetForegroundWindow.restype = ctypes.c_void_p
    library.GetForegroundWindow.argtypes = []
    library.FlashWindowEx.restype = ctypes.c_int
    library.FlashWindowEx.argtypes = [ctypes.POINTER(FLASHWINFO)]
    return library


def foreground_window(hwnd, post):
    if sys.platform != "win32" or not hwnd or post is None:
        return None
    done = threading.Event()
    foreground = None

    def read():
        nonlocal foreground
        try:
            foreground = user32().GetForegroundWindow() == hwnd
        except Exception:
            pass
        finally:
            done.set()

    try:
        post(read)
    except Exception:
        return None
    return foreground if done.wait(0.5) else None


def is_background_window(hwnd):
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        return user32().GetForegroundWindow() != hwnd
    except Exception:
        return False


def flash_taskbar(hwnd):
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        api = user32()
        if api.GetForegroundWindow() == hwnd:
            return False
        info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, FLASHW_TRAY | FLASHW_TIMERNOFG, 0, 0)
        api.FlashWindowEx(ctypes.byref(info))
        return True
    except Exception:
        return False
