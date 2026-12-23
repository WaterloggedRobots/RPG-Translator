"""Screen capture and (on Windows) finding a game window."""

from __future__ import annotations

import sys
from dataclasses import dataclass

from PIL import Image, ImageChops, ImageStat


@dataclass
class Rect:
    x: int
    y: int
    w: int
    h: int

    @classmethod
    def parse(cls, s: str) -> "Rect":
        parts = [int(float(p)) for p in s.replace(" ", "").split(",")]
        if len(parts) != 4 or parts[2] <= 0 or parts[3] <= 0:
            raise ValueError("region must be x,y,width,height")
        return cls(*parts)

    def offset(self, dx: int, dy: int) -> "Rect":
        return Rect(self.x + dx, self.y + dy, self.w, self.h)

    def __str__(self) -> str:
        return f"{self.x},{self.y},{self.w},{self.h}"


class Grabber:
    def __init__(self):
        import mss
        self._mss = mss.MSS() if hasattr(mss, "MSS") else mss.mss()

    def grab(self, r: Rect) -> Image.Image:
        shot = self._mss.grab({"left": r.x, "top": r.y, "width": r.w, "height": r.h})
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def difference(a: Image.Image | None, b: Image.Image | None) -> float:
    """Mean pixel difference of two thumbnails (0-255)."""
    if a is None or b is None or a.size != b.size:
        return 255.0
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3


def thumbnail(img: Image.Image) -> Image.Image:
    w, h = img.size
    return img.convert("L").resize((max(1, w // 4), max(1, h // 4)))


# --------------------------------------------------------------------------
# Windows: follow a window by title, keep the overlay out of screenshots.

def make_dpi_aware() -> None:
    if sys.platform != "win32":
        return
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


def find_window(title_part: str):
    """Handle of the first visible window whose title contains ``title_part``."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found = []
    want = title_part.lower()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if want in buf.value.lower() and "rpgtl" not in buf.value.lower():
                    found.append(hwnd)
                    return False
        return True

    user32.EnumWindows(cb, 0)
    return found[0] if found else None


def window_client_rect(hwnd) -> Rect | None:
    """The window's client area in screen pixels, or None if minimised/gone."""
    if sys.platform != "win32" or not hwnd:
        return None
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    if not user32.IsWindow(hwnd) or user32.IsIconic(hwnd):
        return None
    rc = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rc))
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    if rc.right <= 0 or rc.bottom <= 0:
        return None
    return Rect(pt.x, pt.y, rc.right, rc.bottom)


def exclude_from_capture(hwnd: int) -> bool:
    """Hide a window from screenshots (Windows 10 2004+), so the overlay can sit
    on top of the text it reads without reading itself."""
    if sys.platform != "win32":
        return False
    import ctypes
    WDA_EXCLUDEFROMCAPTURE = 0x11
    try:
        return bool(ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE))
    except (AttributeError, OSError):
        return False
