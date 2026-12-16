"""The in-game HUD picture: transparent except for skeletons, aiming slots and labels."""
import time

import numpy as np

from famu_gesture.config import Config
from famu_gesture.gestures import GestureEngine
from famu_gesture.hand import compute_features
from famu_gesture.hud import HudFonts, render_hud

from synth import H, W, make_hand

SIZE = (1280, 720)


def _render(feats=(), status=None, events=()):
    status = status or {"mode": "other", "in_match": True, "mod": True}
    return render_hud(SIZE, list(feats), GestureEngine(Config()), status, list(events), False, HudFonts(1.0),
                      time.monotonic(), False)


def test_empty_hud_is_transparent_except_the_status_line():
    pic = _render()
    assert pic.shape == (720, 1280, 4)
    assert pic[200:, :, 3].max() == 0  # below the status line nothing at all
    assert pic[:60, :400, 3].max() > 0  # the status line itself


def test_skeleton_is_opaque_where_the_hand_is():
    f = compute_features(make_hand("open", cx=640, cy=500), W, H)
    pic = _render([f])
    x, y = (f.image[8, :2] * SIZE).astype(int)  # index fingertip
    assert pic[y, x, 3] > 200
    assert pic[700, 40, 3] == 0 and pic[100, 1200, 3] == 0


def test_glass_slots_are_drawn_in_the_right_half_only():
    status = {"mode": "glass", "in_match": True, "mod": True, "aim": (Config().glass_aim_range, 3, 1)}
    pic = _render(status=status)
    mid = pic[300:400]
    assert mid[:, : SIZE[0] // 2 - 5, 3].max() == 0
    assert mid[:, SIZE[0] // 2:, 3].max() > 0


def test_picture_is_premultiplied():
    f = compute_features(make_hand("fist", cx=400, cy=400), W, H)
    pic = _render([f], events=[(time.monotonic(), "选定右杯")]).astype(int)
    assert (pic[..., :3] <= pic[..., 3:4]).all()


def test_win32_calls_taking_handles_declare_argtypes():
    # handles (HDC, HWND, HINSTANCE) can exceed a C int; without argtypes ctypes raises OverflowError at random
    import re

    from famu_gesture import hud

    no_handles = {"GdiFlush", "DispatchMessageW", "GetAsyncKeyState", "GetForegroundWindow", "GetSystemMetrics",
                  "PeekMessageW", "RegisterClassExW", "SetProcessDPIAware", "SetProcessDpiAwarenessContext",
                  "TranslateMessage"}
    src = open(hud.__file__, encoding="utf-8").read()
    for lib, name in set(re.findall(r"_(user32|gdi32)\.([A-Za-z]+)\(", src)):
        if name not in no_handles:
            assert getattr(getattr(hud, "_" + lib), name).argtypes is not None, name
