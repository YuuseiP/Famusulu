"""Synthetic hand landmarks for tests: a kinematic hand posed by joint flex angles."""
from __future__ import annotations

import numpy as np

from famu_gesture.hand import Hand

W, H = 640, 480

# MCP base positions (metres; x right, y up, z towards camera) and segment lengths.
_BASES = {
    "index": ((-0.030, 0.090, 0.0), (0.040, 0.025, 0.020)),
    "middle": ((-0.005, 0.095, 0.0), (0.045, 0.028, 0.022)),
    "ring": ((0.018, 0.088, 0.0), (0.042, 0.026, 0.021)),
    "pinky": ((0.038, 0.075, 0.0), (0.032, 0.020, 0.018)),
}
_ORDER = ("index", "middle", "ring", "pinky")
EXTENDED = (5.0, 5.0, 5.0)
CURLED = (70.0, 100.0, 70.0)
PINCHING = (40.0, 45.0, 25.0)

POSES = {
    "open": dict(index=EXTENDED, middle=EXTENDED, ring=EXTENDED, pinky=EXTENDED),
    "fist": dict(index=CURLED, middle=CURLED, ring=CURLED, pinky=CURLED),
    "point": dict(index=EXTENDED, middle=CURLED, ring=CURLED, pinky=CURLED),
    "victory": dict(index=EXTENDED, middle=EXTENDED, ring=CURLED, pinky=CURLED),
    "pinch": dict(index=PINCHING, middle=EXTENDED, ring=EXTENDED, pinky=EXTENDED),
    # thumb pressed on the middle fingertip, middle reaching forward, ring and pinky folded (the glove's frames 0-2)
    "snap_ready": dict(index=(10.0, 20.0, 10.0), middle=(20.0, 30.0, 20.0), ring=CURLED, pinky=CURLED),
    # loose grip, as if holding a glass: every finger bent ~85 degrees, far from a tight fist
    "grip": dict(index=(45.0, 70.0, 40.0), middle=(45.0, 70.0, 40.0), ring=(45.0, 70.0, 40.0), pinky=(45.0, 70.0, 40.0)),
    # half-closed, relaxed hand (~85 degrees a finger): neither open nor a grip
    "half": dict(index=(30.0, 55.0, 30.0), middle=(30.0, 55.0, 30.0), ring=(30.0, 55.0, 30.0), pinky=(30.0, 55.0, 30.0)),
    # after the flick: middle finger in the palm, index up (the glove's frames 3-4); same shape as "point"
    "snap_after": dict(index=EXTENDED, middle=CURLED, ring=CURLED, pinky=CURLED),
}


def _chain(start, d0, lengths, flex):
    d0 = np.asarray(d0, float) / np.linalg.norm(d0)
    back = np.array([0.0, 0.0, -1.0])
    pts, p, acc = [np.asarray(start, float)], np.asarray(start, float), 0.0
    for length, ang in zip(lengths, flex):
        acc += np.radians(ang)
        d = np.cos(acc) * d0 + np.sin(acc) * back
        p = p + d / np.linalg.norm(d) * length
        pts.append(p)
    return pts


def world_landmarks(pose: str) -> np.ndarray:
    spec = POSES[pose]
    pts = np.zeros((21, 3))
    thumb = _chain((-0.025, 0.025, 0.0), (-0.7, 0.7, 0.1), (0.030, 0.030, 0.025), (10.0, 10.0, 10.0))
    pts[1:5] = thumb[:4] if len(thumb) == 4 else thumb[1:5]
    for i, name in enumerate(_ORDER):
        base, lengths = _BASES[name]
        chain = _chain(base, (0, 1, 0), lengths, spec[name])
        pts[5 + 4 * i: 9 + 4 * i] = chain
    if pose == "pinch":
        pts[4] = pts[8] + np.array([0.004, 0.0, 0.003])
    if pose == "snap_ready":
        tip = pts[12] + np.array([0.0, -0.004, 0.006])
        for k, frac in ((2, 0.4), (3, 0.72), (4, 1.0)):
            pts[k] = pts[1] + (tip - pts[1]) * frac
    return pts


def make_hand(pose: str, label: str = "Right", cx: float = 320, cy: float = 300, scale: float = 1500.0,
              thumb_near_index: bool = False) -> Hand:
    world = world_landmarks(pose)
    if thumb_near_index:
        world[4] = world[8] + np.array([0.004, 0.0, 0.003])
    if label == "Left":
        world = world * np.array([-1.0, 1.0, 1.0])
    image = np.zeros((21, 3))
    image[:, 0] = (cx + world[:, 0] * scale) / W
    image[:, 1] = (cy - world[:, 1] * scale) / H
    return Hand(label, 0.95, image, world)


def timeline(*segments, fps: float = 30.0):
    """segments: (duration_s, fn(progress 0..1) -> list[Hand]). Yields (t, hands)."""
    t = 0.0
    for duration, fn in segments:
        n = max(1, int(round(duration * fps)))
        for k in range(n):
            yield t, fn(k / max(n - 1, 1))
            t += 1.0 / fps
