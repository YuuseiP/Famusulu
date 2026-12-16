"""Finger glitch guard: rejects implausible per-finger jumps before smoothing.

MediaPipe gives no per-landmark confidence, and when fingers are occluded it guesses, so a finger can flick
between poses from one frame to the next. A One Euro filter does not help there (a jump raises its speed
estimate, so it follows the jump). This guard looks at each finger in the hand-centred world coordinates:
if it moved faster than a hand plausibly can, or its bone lengths no longer match the hand's usual ones,
the finger keeps its last good shape for a short while. A change that persists is accepted after that.
"""
from __future__ import annotations

from collections import deque

import numpy as np

from .config import Config

FINGERS = ((1, 2, 3, 4), (5, 6, 7, 8), (9, 10, 11, 12), (13, 14, 15, 16), (17, 18, 19, 20))


def finger_bone_lengths(world: np.ndarray) -> np.ndarray:
    """(5, 4) lengths: wrist->base, then the three segments, for each finger."""
    out = np.empty((5, 4))
    for i, chain in enumerate(FINGERS):
        pts = world[[0, *chain]]
        out[i] = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    return out


class FingerGuard:
    """One per tracked hand; call reset() when the hand is lost."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.reset()

    def reset(self) -> None:
        self._img: np.ndarray | None = None
        self._world: np.ndarray | None = None
        self._t: float | None = None
        self._bones: deque[np.ndarray] = deque(maxlen=30)
        self._held = np.zeros(5)  # seconds each finger has been held
        self.rejected = 0  # finger-frames replaced so far (for logging)

    def __call__(self, t: float, image: np.ndarray, world: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        c = self.cfg
        if self._world is None or self._t is None or t <= self._t:
            self._accept(t, image, world, all_fresh=True)
            return image, world
        dt = t - self._t
        lengths = finger_bone_lengths(world)
        ref = np.median(np.stack(self._bones), axis=0) if len(self._bones) >= 5 else None
        img_out, world_out = image.copy(), world.copy()
        any_held = False
        for i, chain in enumerate(FINGERS):
            idx = list(chain)
            speed = float(np.linalg.norm(world[idx] - self._world[idx], axis=1).max()) / dt
            deviation = float(np.abs(lengths[i] / np.maximum(ref[i], 1e-4) - 1.0).max()) if ref is not None else 0.0
            implausible = speed > c.guard_max_speed or deviation > c.guard_bone_tolerance
            if implausible and self._held[i] + dt <= c.guard_max_hold_s:
                self._held[i] += dt
                world_out[idx] = self._world[idx]
                # keep the finger's last shape, carried along with the wrist in the image
                img_out[idx] = image[0] + (self._img[idx] - self._img[0])
                self.rejected += 1
                any_held = True
            else:
                self._held[i] = 0.0
        self._accept(t, img_out, world_out, all_fresh=not any_held)
        return img_out, world_out

    def _accept(self, t: float, image: np.ndarray, world: np.ndarray, all_fresh: bool) -> None:
        self._img, self._world, self._t = image.copy(), world.copy(), t
        if all_fresh:
            self._bones.append(finger_bone_lengths(world))
