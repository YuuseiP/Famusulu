"""Camera capture and MediaPipe hand tracking."""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

from .config import Config
from .filters import OneEuroFilter
from .guard import FingerGuard
from .hand import Hand

log = logging.getLogger(__name__)


class Camera:
    """Grabs frames on a background thread; read() returns the newest frame only."""

    def __init__(self, index: int, width: int, height: int, fps: int):
        self.cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        if not self.cap.isOpened():
            self.cap = cv2.VideoCapture(index, cv2.CAP_MSMF)
        if not self.cap.isOpened():
            raise RuntimeError(f"cannot open camera {index}")
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter.fourcc(*"MJPG"))
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        self.cap.set(cv2.CAP_PROP_FPS, fps)
        self._frame: np.ndarray | None = None
        self._seq = 0
        self._cond = threading.Condition()
        self._running = True
        threading.Thread(target=self._loop, name="camera", daemon=True).start()
        log.info("camera %d opened: %dx%d @ %.0f", index, self.cap.get(cv2.CAP_PROP_FRAME_WIDTH),
                 self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT), self.cap.get(cv2.CAP_PROP_FPS))

    def _loop(self) -> None:
        while self._running:
            ok, frame = self.cap.read()
            if not ok:
                time.sleep(0.01)
                continue
            with self._cond:
                self._frame = frame
                self._seq += 1
                self._cond.notify_all()

    def read(self, last_seq: int, timeout: float = 1.0) -> tuple[int, np.ndarray | None]:
        with self._cond:
            self._cond.wait_for(lambda: self._seq != last_seq, timeout=timeout)
            return self._seq, self._frame

    def close(self) -> None:
        self._running = False
        self.cap.release()


def user_hand_label(model_label: str, swap: bool = False) -> str:
    """The user's own hand ("Left"/"Right") from MediaPipe's handedness label.

    The frame is mirrored before detection, and MediaPipe's label then comes out reversed relative to the
    user's real hands. MediaPipe's own reference says so ("Passing a horizontally mirrored image will invert
    these outputs", HandLandmarkerResult), and it matched a live test on 2026-12-13. `swap` flips the result
    again for cameras that already mirror their image themselves."""
    label = "Left" if model_label == "Right" else "Right"
    if swap:
        label = "Left" if label == "Right" else "Right"
    return label


class HandTracker:
    def __init__(self, model_path: Path, cfg: Config):
        options = vision.HandLandmarkerOptions(
            # the bytes, not the path: MediaPipe cannot open a file whose path has non-ASCII characters
            base_options=BaseOptions(model_asset_buffer=model_path.read_bytes()),
            running_mode=vision.RunningMode.VIDEO,
            num_hands=2,
            min_hand_detection_confidence=cfg.min_detection_confidence,
            min_hand_presence_confidence=cfg.min_presence_confidence,
            min_tracking_confidence=cfg.min_tracking_confidence,
        )
        self.landmarker = vision.HandLandmarker.create_from_options(options)
        self.swap = cfg.swap_hands
        self._last_ts = -1

    def detect(self, bgr_mirrored: np.ndarray, t: float) -> list[Hand]:
        rgb = cv2.cvtColor(bgr_mirrored, cv2.COLOR_BGR2RGB)
        ts = max(int(t * 1000), self._last_ts + 1)
        self._last_ts = ts
        result = self.landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)
        hands = []
        for lms, world, handed in zip(result.hand_landmarks, result.hand_world_landmarks, result.handedness):
            label = user_hand_label(handed[0].category_name, self.swap)
            hands.append(Hand(
                label=label,
                score=handed[0].score,
                image=np.array([[p.x, p.y, p.z] for p in lms]),
                world=np.array([[p.x, p.y, p.z] for p in world]),
            ))
        return hands

    def close(self) -> None:
        self.landmarker.close()


class HandSmoother:
    """Per hand label: finger glitch guard, then One Euro filtering; both reset when a hand disappears."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._filters: dict[str, tuple[OneEuroFilter, OneEuroFilter, FingerGuard]] = {}
        self._seen: dict[str, float] = {}

    def __call__(self, t: float, hands: list[Hand]) -> list[Hand]:
        out = []
        for h in hands:
            if t - self._seen.get(h.label, -1e9) > 0.3 or h.label not in self._filters:
                self._filters[h.label] = (
                    OneEuroFilter(self.cfg.filter_min_cutoff, self.cfg.filter_beta),
                    OneEuroFilter(self.cfg.filter_min_cutoff, self.cfg.filter_beta),
                    FingerGuard(self.cfg),
                )
            self._seen[h.label] = t
            fi, fw, guard = self._filters[h.label]
            image, world = guard(t, h.image, h.world) if self.cfg.guard_enabled else (h.image, h.world)
            out.append(Hand(h.label, h.score, fi(t, image), fw(t, world)))
        return out

    def rejected(self) -> int:
        """Finger-frames the glitch guard has replaced so far (current hands)."""
        return sum(g.rejected for _, _, g in self._filters.values())
