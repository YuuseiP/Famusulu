"""In-game HUD: a borderless, transparent, click-through layer over the game window.

Only the hand skeletons, the aiming slots (cards / glasses) and short labels are drawn; everything else is fully
transparent, so the game shows through. The window never takes focus or mouse input (the game keeps both), so the
HUD is controlled with global hotkeys: Ctrl+Alt+P pause / resume output, Ctrl+Alt+R record, Ctrl+Alt+X quit.

Rendering (`render_hud`) is plain numpy / OpenCV / Pillow and is tested on its own; `GameHud` puts the picture on
screen with a Win32 layered window (UpdateLayeredWindow with per-pixel alpha), which needs no extra package.
"""
from __future__ import annotations

import ctypes
import logging
import threading
import time
from ctypes import wintypes
from types import SimpleNamespace

import cv2
import numpy as np
from PIL import Image, ImageDraw

from .gestures import Event, GestureEngine
from .hand import CONNECTIONS, HandFeatures
from .overlay import ACTION_LABELS, HAND_COLORS, HAND_LABELS, POSE_LABELS, SCREEN_LABELS, _load_font

# Ctrl+Alt+<key> -> the key code app.py acts on. None of P / R / X is bound by the game (its menu uses Q).
HOTKEYS = {ord("P"): ord("P"), ord("R"): ord("R"), ord("X"): ord("Q")}
HINT = "Ctrl+Alt+P 暂停    Ctrl+Alt+R 录制    Ctrl+Alt+X 退出"
GLASS_NAMES = ("左杯", "中杯", "右杯")
GRIP_LABELS = {"open": "张开", "mid": "半握", "closed": "握住"}
AIM_SCREENS = ("cards", "discard", "glass")


# -- rendering (premultiplied BGRA, drawn only where something is) ------------------------------------------------

class _Painter:
    """Draws into a premultiplied BGRA canvas, touching only small patches, and remembers what it touched so the
    next frame clears just those rectangles (a full-screen canvas is 16 MB; clearing or blending all of it every
    frame would cost more than the hand tracking)."""

    def __init__(self, canvas: np.ndarray):
        self.canvas = canvas
        self.h, self.w = canvas.shape[:2]
        self.dirty: list[tuple[int, int, int, int]] = []
        self._text_cache: dict[tuple[int, str], tuple[np.ndarray, np.ndarray, int, int]] = {}

    def clear(self) -> None:
        for x0, y0, x1, y1 in self.dirty:
            self.canvas[y0:y1, x0:x1] = 0
        self.dirty = []

    def blend(self, x0: int, y0: int, cov: np.ndarray, bgr, opacity: float) -> None:
        """Colour `bgr` through coverage patch `cov` (uint8) placed at (x0, y0), 'over' what is there.
        Premultiplied: out = colour * a + dst * (1 - a), alpha likewise; integer SIMD ops via OpenCV."""
        ph, pw = cov.shape
        cx0, cy0, cx1, cy1 = max(x0, 0), max(y0, 0), min(x0 + pw, self.w), min(y0 + ph, self.h)
        if cx1 <= cx0 or cy1 <= cy0:
            return
        a = cov[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0]
        if opacity < 1.0:
            a = cv2.convertScaleAbs(a, alpha=opacity)
        region = self.canvas[cy0:cy1, cx0:cx1]
        a4 = cv2.merge((a, a, a, a))
        kept = cv2.multiply(region, cv2.bitwise_not(a4), scale=1 / 255.0)
        src = cv2.multiply(a4, (float(bgr[0]), float(bgr[1]), float(bgr[2]), 255.0), scale=1 / 255.0)
        region[:] = cv2.add(kept, src)
        self.dirty.append((cx0, cy0, cx1, cy1))

    def rect(self, x0: int, y0: int, x1: int, y1: int, bgr, opacity: float) -> None:
        """Solid rectangle at constant opacity (no coverage mask needed)."""
        cx0, cy0, cx1, cy1 = max(x0, 0), max(y0, 0), min(x1, self.w), min(y1, self.h)
        if cx1 <= cx0 or cy1 <= cy0:
            return
        region = self.canvas[cy0:cy1, cx0:cx1]
        kept = cv2.multiply(region, (1.0 - opacity,) * 4)
        region[:] = cv2.add(kept, (bgr[0] * opacity, bgr[1] * opacity, bgr[2] * opacity, 255.0 * opacity))
        self.dirty.append((cx0, cy0, cx1, cy1))

    def _text_mask(self, text: str, font) -> tuple[np.ndarray, np.ndarray, int, int]:
        key = (id(font), text)
        hit = self._text_cache.get(key)
        if hit is None:
            l, t, r, b = font.getbbox(text)
            pad = 4
            img = Image.new("L", (r - l + 2 * pad, b - t + 2 * pad), 0)
            ImageDraw.Draw(img).text((pad - l, pad - t), text, font=font, fill=255)
            m = np.asarray(img).copy()
            hit = (m, cv2.dilate(m, np.ones((3, 3), np.uint8), iterations=2), r - l, b - t)
            if len(self._text_cache) > 96:
                self._text_cache.clear()
            self._text_cache[key] = hit
        return hit

    def text(self, xy, text: str, font, bgr, opacity: float = 1.0, backdrop: float = 0.0) -> tuple[int, int]:
        """Text with a soft dark outline, or on a dark backdrop; (x, y) is the top-left of the glyphs."""
        m, halo, tw, th = self._text_mask(text, font)
        x, y = int(xy[0]) - 4, int(xy[1]) - 4
        if backdrop > 0:
            pad = max(4, th // 3)
            self.rect(x + 4 - pad, y + 4 - pad, x + 4 + tw + pad, y + 4 + th + pad, (20, 16, 16), backdrop)
        else:
            self.blend(x, y, halo, (0, 0, 0), 0.55 * opacity)
        self.blend(x, y, m, bgr, opacity)
        return tw, th

    def text_size(self, text: str, font) -> tuple[int, int]:
        _, _, tw, th = self._text_mask(text, font)
        return tw, th


class HudFonts:
    def __init__(self, scale: float):
        self.small = _load_font(max(14, int(18 * scale)))
        self.label = _load_font(max(16, int(22 * scale)))
        self.big = _load_font(max(28, int(48 * scale)))


def draw_hud(pt: _Painter, feats: list[HandFeatures], engine: GestureEngine | None, status: dict,
             events: list[tuple[float, str]], paused: bool, fonts: HudFonts, now: float, show_hint: bool) -> None:
    """Clear the last frame's marks and draw this frame's HUD into the painter's canvas."""
    pt.clear()
    w, h = pt.w, pt.h
    unit = max(1.0, h / 720.0)

    # aiming slots: thin borders, the current slot lightly filled, slot names along the bottom
    aim = status.get("aim")
    if aim:
        (lo, hi), n, zone = aim
        xs = [int((lo + (hi - lo) * k / n) * w) for k in range(n + 1)]
        top, bottom = int(h * 0.08), int(h * 0.92)
        if zone is not None and 0 <= zone < n:
            pt.rect(xs[zone], top, xs[zone + 1], bottom, (90, 90, 230), 0.22)
        lw = max(1, int(2 * unit))
        for x in xs:
            pt.rect(x - lw // 2, top, x - lw // 2 + lw, bottom, (200, 200, 240), 0.45)
        names = GLASS_NAMES if n == 3 and status.get("mode") == "glass" else [str(k + 1) for k in range(n)]
        for k, name in enumerate(names):
            tw, th = pt.text_size(name, fonts.label)
            on = k == zone
            pt.text(((xs[k] + xs[k + 1] - tw) // 2, bottom - th - int(8 * unit)), name, fonts.label,
                    (255, 255, 255) if on else (220, 220, 235), 1.0 if on else 0.6)

    # hand skeletons: dark halo first, then the coloured bones and white joints, all in a patch around the hand
    thick = max(2, int(3 * unit))
    margin = thick * 4 + 4
    for f in feats:
        pts = (f.image[:, :2] * [w, h]).astype(np.int32)
        x0, y0 = pts.min(axis=0) - margin
        x1, y1 = pts.max(axis=0) + margin
        local = pts - [x0, y0]
        bones = np.zeros((y1 - y0, x1 - x0), np.uint8)
        for a, b in CONNECTIONS:
            cv2.line(bones, tuple(local[a]), tuple(local[b]), 255, thick, cv2.LINE_AA)
        joints = np.zeros_like(bones)
        for p in local:
            cv2.circle(joints, tuple(p), thick + 1, 255, -1, cv2.LINE_AA)
        halo = cv2.dilate(np.maximum(bones, joints), np.ones((3, 3), np.uint8), iterations=max(2, thick))
        color = HAND_COLORS.get(f.label, (200, 200, 200))
        pt.blend(x0, y0, halo, (0, 0, 0), 0.35)
        pt.blend(x0, y0, bones, color, 0.95)
        pt.blend(x0, y0, joints, (255, 255, 255), 0.95)
        st = engine.hands.get(f.label) if engine else None
        grip = getattr(st, "grip", "") if st is not None else ""
        if status.get("mode") in AIM_SCREENS and grip:
            pose = GRIP_LABELS.get(grip, grip)  # what aiming and grabbing look at on these screens
        else:
            pose = POSE_LABELS.get(st.pose if st else f.pose, f.pose)
        extra = " · 响指就绪" if st is not None and st.snap_loaded else ""
        wx, wy = pts[0]
        pt.text((wx - int(40 * unit), min(wy + int(14 * unit), h - int(30 * unit))),
                f"{HAND_LABELS.get(f.label, f.label)} {pose}{extra}", fonts.small, color)

    # status line (top left) and what just happened (top right, fading)
    mode = status.get("mode") or "generic"
    screen = SCREEN_LABELS.get(mode, mode)
    if mode not in ("choice", "cards", "discard", "glass") and not status.get("in_match"):
        screen = "对局外"
    parts = ["手势", screen]
    if not status.get("mod"):
        parts.append("mod 未连接")
    if paused:
        parts.append("已暂停")
    if status.get("recording"):
        parts.append("● 录制中")
    pt.text((int(16 * unit), int(12 * unit)), "  ·  ".join(parts), fonts.small, (235, 235, 235), 0.9, backdrop=0.45)
    y = int(60 * unit)
    for t, text in reversed(events):
        alpha = max(0.0, 1.0 - (now - t) / 2.5)
        if alpha <= 0:
            continue
        tw, th = pt.text_size(text, fonts.big)
        pt.text((w - tw - int(40 * unit), y), text, fonts.big, (110, 220, 255), alpha)
        y += th + int(18 * unit)
    if show_hint:
        pt.text((int(16 * unit), h - int(40 * unit)), HINT, fonts.small, (220, 220, 220), 0.85, backdrop=0.45)


def render_hud(size: tuple[int, int], feats: list[HandFeatures], engine: GestureEngine | None,
               status: dict, events: list[tuple[float, str]], paused: bool, fonts: HudFonts,
               now: float, show_hint: bool) -> np.ndarray:
    """One frame on a fresh canvas (premultiplied BGRA; untouched pixels are fully transparent)."""
    w, h = size
    pt = _Painter(np.zeros((h, w, 4), np.uint8))
    draw_hud(pt, feats, engine, status, events, paused, fonts, now, show_hint)
    return pt.canvas


# -- Win32 layered window -----------------------------------------------------------------------------------------

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

WS_POPUP = 0x80000000
WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOPMOST = 0x80000, 0x20, 0x8
WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80, 0x8000000
SW_SHOWNOACTIVATE, SW_HIDE = 4, 0
ULW_ALPHA = 2
HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x1, 0x2, 0x10
PM_REMOVE = 1
VK_CONTROL, VK_MENU = 0x11, 0x12


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HICON)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


_user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.DefWindowProcW.restype = LRESULT
_user32.CreateWindowExW.restype = wintypes.HWND
_user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
_user32.GetDC.restype = wintypes.HDC
_user32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                        ctypes.POINTER(wintypes.SIZE), wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                        wintypes.COLORREF, ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD]
_user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, wintypes.UINT]
_gdi32.CreateCompatibleDC.restype = wintypes.HDC
_gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
_gdi32.CreateDIBSection.restype = wintypes.HBITMAP
_gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.POINTER(BITMAPINFOHEADER), wintypes.UINT,
                                    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
_gdi32.SelectObject.restype = wintypes.HGDIOBJ
_gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
_gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
_gdi32.DeleteDC.argtypes = [wintypes.HDC]
_kernel32.GetModuleHandleW.restype = wintypes.HMODULE
_user32.GetForegroundWindow.restype = wintypes.HWND
for _name, _args in {"ShowWindow": [wintypes.HWND, ctypes.c_int], "IsWindow": [wintypes.HWND],
                     "IsIconic": [wintypes.HWND], "DestroyWindow": [wintypes.HWND],
                     "GetClientRect": [wintypes.HWND, ctypes.POINTER(wintypes.RECT)],
                     "ClientToScreen": [wintypes.HWND, ctypes.POINTER(wintypes.POINT)],
                     "ReleaseDC": [wintypes.HWND, wintypes.HDC], "GetDC": [wintypes.HWND],
                     "UnregisterClassW": [wintypes.LPCWSTR, wintypes.HINSTANCE]}.items():
    getattr(_user32, _name).argtypes = _args


def make_dpi_aware() -> None:
    """Physical pixels everywhere, so the HUD lines up with the game on scaled displays."""
    try:
        _user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
    except (AttributeError, OSError):
        try:
            _user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


def client_rect_on_screen(hwnd: int) -> tuple[int, int, int, int] | None:
    """(x, y, w, h) of a window's client area in screen pixels; None if minimised or gone."""
    if not hwnd or not _user32.IsWindow(hwnd) or _user32.IsIconic(hwnd):
        return None
    r = wintypes.RECT()
    if not _user32.GetClientRect(hwnd, ctypes.byref(r)):
        return None
    p = wintypes.POINT(0, 0)
    _user32.ClientToScreen(hwnd, ctypes.byref(p))
    w, h = r.right - r.left, r.bottom - r.top
    return (p.x, p.y, w, h) if w > 0 and h > 0 else None


log = logging.getLogger(__name__)


class GameHud:
    """Same interface as overlay.Overlay (add_events / draw / poll_key / closed / close).

    The window lives on its own thread, which paints at up to FPS frames a second from the latest snapshot that
    draw() hands over, so painting never slows the hand tracking. It is shown only while the game is the
    foreground window (or, before the game is found, over the primary screen)."""

    CLASS_NAME = "FamuGestureHud"
    HINT_SECONDS = 12.0
    FPS = 30.0

    def __init__(self, find_window):
        self._find_window = find_window
        self._lock = threading.Lock()
        self._snapshot: tuple | None = None
        self._events: list[tuple[float, str]] = []
        self._keys_down: set[int] = set()
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._error: BaseException | None = None
        self._thread = threading.Thread(target=self._run, name="FamuGestureHud", daemon=True)
        self._thread.start()
        self._ready.wait(5.0)
        if self._error is not None:
            raise OSError(f"HUD window: {self._error}")

    # -- called from the tracking thread ----------------------------------------------------------------------
    def add_events(self, events: list[Event], labels: list[str] | None = None) -> None:
        now = time.monotonic()
        texts = labels if labels is not None else [ACTION_LABELS.get(e.action, e.action) for e in events]
        with self._lock:
            self._events = [(t, e) for t, e in self._events + [(now, t) for t in texts] if now - t < 2.5][-4:]

    def draw(self, frame, size, feats: list[HandFeatures], engine: GestureEngine, status: dict, paused: bool) -> None:
        # only plain values cross threads: the engine keeps mutating its own hand states
        hands = {k: SimpleNamespace(pose=st.pose, snap_loaded=st.snap_loaded, grip=st.grip)
                 for k, st in engine.hands.items()}
        with self._lock:
            self._snapshot = (list(feats), SimpleNamespace(hands=hands), dict(status), paused)

    def poll_key(self) -> int:
        """Global Ctrl+Alt+<key> (the HUD never has focus); returns the key code once per press, else 0."""
        down = lambda vk: bool(_user32.GetAsyncKeyState(vk) & 0x8000)
        mods = down(VK_CONTROL) and down(VK_MENU)
        for vk, code in HOTKEYS.items():
            if mods and down(vk):
                if vk not in self._keys_down:
                    self._keys_down.add(vk)
                    return code
            else:
                self._keys_down.discard(vk)
        return 0

    def closed(self) -> bool:
        return False  # no frame to close it by; quit with Ctrl+Alt+X (if the HUD thread fails, tracking goes on)

    def close(self) -> None:
        self._stop.set()
        self._thread.join(2.0)

    # -- the HUD thread ---------------------------------------------------------------------------------------
    def _placement(self) -> tuple[tuple[int, int, int, int] | None, bool]:
        """(rect, visible): the game's client area while the game is in front; the primary screen until the game
        shows up; hidden while the game is minimised or another window is in front."""
        hwnd = self._find_window()
        if not hwnd:
            return (0, 0, _user32.GetSystemMetrics(0), _user32.GetSystemMetrics(1)), True
        rect = client_rect_on_screen(hwnd)
        return rect, rect is not None and _user32.GetForegroundWindow() == hwnd

    def _run(self) -> None:
        hinst = _kernel32.GetModuleHandleW(None)
        proc = WNDPROC(lambda h, m, w, l: _user32.DefWindowProcW(h, m, w, l))  # referenced until the thread ends
        screen_dc = mem_dc = bmp = hwnd = None
        try:
            wc = WNDCLASSEXW(cbSize=ctypes.sizeof(WNDCLASSEXW), lpfnWndProc=proc, hInstance=hinst,
                             lpszClassName=self.CLASS_NAME)
            _user32.RegisterClassExW(ctypes.byref(wc))
            rect, visible = self._placement()
            x, y, w, h = rect or (0, 0, 1, 1)
            ex = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
            hwnd = _user32.CreateWindowExW(ex, self.CLASS_NAME, "FamuGesture", WS_POPUP, x, y, w, h,
                                           None, None, hinst, None)
            if not hwnd:
                raise OSError(f"CreateWindowExW failed ({ctypes.get_last_error()})")
            screen_dc = _user32.GetDC(None)
            mem_dc = _gdi32.CreateCompatibleDC(screen_dc)
        except BaseException as e:  # noqa: BLE001 - reported to the constructor
            self._error = e
            self._ready.set()
            return
        self._ready.set()

        bits = ctypes.c_void_p()
        bmp_size = (0, 0)
        painter: _Painter | None = None
        fonts: HudFonts | None = None
        fonts_h = 0
        shown = False
        start = time.monotonic()
        next_place = 0.0
        msg = wintypes.MSG()
        try:
            while not self._stop.is_set():
                t0 = time.monotonic()
                while _user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                    _user32.TranslateMessage(ctypes.byref(msg))
                    _user32.DispatchMessageW(ctypes.byref(msg))
                if t0 >= next_place:
                    next_place = t0 + 0.5
                    rect, visible = self._placement()
                    if visible != shown:
                        _user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE if visible else SW_HIDE)
                        shown = visible
                    if shown:
                        _user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
                with self._lock:
                    snap, events = self._snapshot, list(self._events)
                if shown and snap is not None and rect is not None:
                    x, y, w, h = rect
                    if bmp_size != (w, h):
                        if bmp:
                            _gdi32.DeleteObject(bmp)
                        bmi = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=w, biHeight=-h,
                                               biPlanes=1, biBitCount=32, biCompression=0)
                        bmp = _gdi32.CreateDIBSection(mem_dc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
                        _gdi32.SelectObject(mem_dc, bmp)
                        buf = (ctypes.c_uint8 * (w * h * 4)).from_address(bits.value)
                        painter = _Painter(np.frombuffer(buf, np.uint8).reshape(h, w, 4))  # drawn in place
                        bmp_size = (w, h)
                    if fonts is None or fonts_h != h:
                        fonts, fonts_h = HudFonts(max(1.0, h / 720.0)), h
                    feats, engine, status, paused = snap
                    draw_hud(painter, feats, engine, status, events, paused, fonts, t0, t0 - start < self.HINT_SECONDS)
                    _gdi32.GdiFlush()
                    blend = BLENDFUNCTION(0, 0, 255, 1)  # AC_SRC_OVER, per-pixel AC_SRC_ALPHA
                    _user32.UpdateLayeredWindow(hwnd, screen_dc, ctypes.byref(wintypes.POINT(x, y)),
                                                ctypes.byref(wintypes.SIZE(w, h)), mem_dc,
                                                ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(blend), ULW_ALPHA)
                time.sleep(max(0.002, 1.0 / self.FPS - (time.monotonic() - t0)))
        except Exception:  # noqa: BLE001 - the tracker keeps working without the HUD
            log.exception("HUD thread failed")
        finally:
            if bmp:
                _gdi32.DeleteObject(bmp)
            if mem_dc:
                _gdi32.DeleteDC(mem_dc)
            if screen_dc:
                _user32.ReleaseDC(None, screen_dc)
            if hwnd:
                _user32.DestroyWindow(hwnd)
            _user32.UnregisterClassW(self.CLASS_NAME, hinst)
