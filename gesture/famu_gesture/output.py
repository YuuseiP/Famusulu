"""Delivers actions to the game: key messages to its window, and commands to the optional in-game mod."""
from __future__ import annotations

import ctypes
import logging
import os
import queue
import threading
import time
from ctypes import wintypes
from pathlib import Path

log = logging.getLogger(__name__)

GAME_EXE = "PUKEY_GODDESS_SHOT_TRICK-Win64-Shipping.exe"
WINDOW_CLASS = "UnrealWindow"

VK = {
    "SPACE": 0x20, "ENTER": 0x0D, "TAB": 0x09, "ESCAPE": 0x1B, "BACKSPACE": 0x08,
    "LEFT": 0x25, "UP": 0x26, "RIGHT": 0x27, "DOWN": 0x28,
    **{chr(c): c for c in range(ord("A"), ord("Z") + 1)},
    **{str(d): 0x30 + d for d in range(10)},
}
_EXTENDED = {0x25, 0x26, 0x27, 0x28}

WM_KEYDOWN, WM_KEYUP = 0x0100, 0x0101
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.PostMessageW.restype = wintypes.BOOL
_user32.IsWindow.argtypes = [wintypes.HWND]
_user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
_EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_user32.EnumWindows.argtypes = [_EnumProc, wintypes.LPARAM]
_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


def _process_name(pid: int) -> str:
    h = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if _kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value)
        return ""
    finally:
        _kernel32.CloseHandle(h)


def find_game_window() -> int | None:
    """Top-level UnrealWindow owned by the game's process (other UE games are ignored)."""
    found: list[int] = []

    def cb(hwnd, _):
        cls = ctypes.create_unicode_buffer(64)
        _user32.GetClassNameW(hwnd, cls, 64)
        if cls.value == WINDOW_CLASS:
            pid = wintypes.DWORD()
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if _process_name(pid.value).lower() == GAME_EXE.lower():
                found.append(hwnd)
                return False
        return True

    _user32.EnumWindows(_EnumProc(cb), 0)
    return found[0] if found else None


class KeySender:
    """Posts key down/up messages to the game window from a worker thread. Needs no focus and no driver."""

    def __init__(self, keys: dict[str, str], hold_s: float = 0.06):
        self.keys = keys
        self.hold_s = hold_s
        self._hwnd: int | None = None
        self._last_lookup = 0.0
        self._q: queue.Queue[tuple[str, float]] = queue.Queue()
        threading.Thread(target=self._worker, name="keys", daemon=True).start()

    def window(self) -> int | None:
        now = time.monotonic()
        if self._hwnd and _user32.IsWindow(self._hwnd):
            return self._hwnd
        if now - self._last_lookup > 1.0:
            self._last_lookup = now
            self._hwnd = find_game_window()
        return self._hwnd

    def send(self, action: str, delay: float = 0.0) -> bool:
        """Queue a key press; `delay` waits first (keys are sent one after another, in order)."""
        if action not in self.keys:
            return False
        self._q.put((action, delay))
        return True

    def _post(self, hwnd: int, vk: int, down: bool) -> None:
        scan = _user32.MapVirtualKeyW(vk, 0)
        lparam = 1 | (scan << 16) | ((1 << 24) if vk in _EXTENDED else 0)
        if not down:
            lparam |= (1 << 30) | (1 << 31)
        _user32.PostMessageW(hwnd, WM_KEYDOWN if down else WM_KEYUP, vk, lparam)

    def _worker(self) -> None:
        while True:
            action, delay = self._q.get()
            if delay > 0:
                time.sleep(delay)
            hwnd = self.window()
            vk = VK.get(self.keys[action].upper())
            if not hwnd or vk is None:
                log.info("drop %s (window=%s vk=%s)", action, hwnd, vk)
                continue
            self._post(hwnd, vk, True)
            time.sleep(self.hold_s)
            self._post(hwnd, vk, False)


class ModBridge:
    """File-based link to the FamuGesture UE4SS mod (the mod's Lua has no sockets)."""

    def __init__(self, directory: Path | None = None):
        d = directory or Path(os.environ.get("TEMP", "."))
        self.cmd_path = d / "famugesture_cmd.txt"
        self.state_path = d / "famugesture_state.txt"
        self.cmd_path.write_text("", encoding="utf-8")  # mod resets its read offset when the file shrinks
        self._seq = 0
        self._next_poll = 0.0
        self.state: dict[str, str] = {}
        self._lock = threading.Lock()

    def send(self, line: str) -> None:
        with self._lock:
            self._seq += 1
            with self.cmd_path.open("a", encoding="utf-8") as f:
                f.write(f"{self._seq} {line}\n")

    def poll(self) -> None:
        now = time.monotonic()
        if now < self._next_poll:
            return
        self._next_poll = now + 0.1  # the mod rewrites the file within ~0.1 s of a screen change
        try:
            text = self.state_path.read_text(encoding="utf-8")
        except OSError:
            self.state = {}
            return
        self.state = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)

    @property
    def connected(self) -> bool:
        try:
            return time.time() - float(self.state.get("heartbeat", 0)) < 3.5
        except ValueError:
            return False

    @property
    def mode(self) -> str | None:
        """Match screen reported by the mod (choice / cards / discard / glass / menu / other), None if offline."""
        return self.state.get("mode") if self.connected else None

    @property
    def in_match(self) -> bool:
        return self.connected and self.state.get("match") == "1"

    @property
    def cards(self) -> int:
        """Number of hand cards on the trick-card / discard screen (0 elsewhere)."""
        try:
            return int(self.state.get("cards", 0)) if self.connected else 0
        except ValueError:
            return 0

    @property
    def contexts(self) -> str:
        return self.state.get("contexts", "")

    def look(self, x: float, y: float) -> None:
        self.send(f"look {x:.1f} {y:.1f}")
