"""Hand data types and per-hand geometric features."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

WRIST = 0
THUMB = (1, 2, 3, 4)
INDEX = (5, 6, 7, 8)
MIDDLE = (9, 10, 11, 12)
RING = (13, 14, 15, 16)
PINKY = (17, 18, 19, 20)
FINGERS = {"index": INDEX, "middle": MIDDLE, "ring": RING, "pinky": PINKY}

CONNECTIONS = [
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (17, 18), (18, 19), (19, 20), (0, 17),
]


@dataclass
class Hand:
    """One detected hand. Image coords are normalised [0, 1] in the mirrored frame."""

    label: str  # "Left" / "Right": the user's own hand
    score: float
    image: np.ndarray  # (21, 3): x, y normalised, z relative depth
    world: np.ndarray  # (21, 3): metres, hand-centred

    def to_json(self) -> dict:
        return {
            "label": self.label,
            "score": round(float(self.score), 4),
            "image": np.round(self.image, 5).tolist(),
            "world": np.round(self.world, 5).tolist(),
        }

    @staticmethod
    def from_json(d: dict) -> "Hand":
        return Hand(d["label"], d["score"], np.asarray(d["image"], float), np.asarray(d["world"], float))


def _angle(u: np.ndarray, v: np.ndarray) -> float:
    nu, nv = np.linalg.norm(u), np.linalg.norm(v)
    if nu < 1e-9 or nv < 1e-9:
        return 0.0
    c = float(np.clip(np.dot(u, v) / (nu * nv), -1.0, 1.0))
    return float(np.degrees(np.arccos(c)))


def finger_bend(world: np.ndarray, chain: tuple[int, int, int, int]) -> float:
    """Total bend of a finger in degrees: ~0 straight, 180+ fully curled."""
    a, b, c, d = (world[i] for i in chain)
    return _angle(b - a, c - b) + _angle(c - b, d - c)


@dataclass
class HandFeatures:
    label: str
    score: float
    bend: dict[str, float]
    extended: dict[str, bool]
    curled: dict[str, bool]
    pinch_ratio: float  # thumb tip <-> index tip, in palm units (world)
    index_reach: float  # index tip <-> wrist, in palm units (world)
    thumb_middle: float  # thumb tip <-> middle tip, in palm units (world): ~0 while a snap is loaded
    middle_reach: float  # middle tip <-> wrist, in palm units (world): small once the middle finger is in the palm
    index_tilt: float  # index finger (knuckle -> tip) in the image, degrees from straight up; + = leaning right
    index_len: float  # index finger length in the image, in palm lengths (short when it points at the camera)
    palm_px: float  # wrist <-> middle MCP, pixels
    center_px: np.ndarray  # palm centre, pixels
    pointer: np.ndarray  # palm centre, normalised [0, 1]
    index_tip_px: np.ndarray  # index fingertip, pixels
    pose: str = "other"
    image: np.ndarray = field(default_factory=lambda: np.zeros((21, 3)))


def compute_features(hand: Hand, width: int, height: int, ext_max: float = 60.0, curl_min: float = 100.0) -> HandFeatures:
    w = hand.world
    palm_world = max(float(np.linalg.norm(w[MIDDLE[0]] - w[WRIST])), 1e-6)
    bend = {name: finger_bend(w, chain) for name, chain in FINGERS.items()}
    bend["thumb"] = finger_bend(w, THUMB)
    extended = {k: v < ext_max for k, v in bend.items()}
    curled = {k: v > curl_min for k, v in bend.items()}

    px = hand.image[:, :2] * np.array([width, height], dtype=float)
    palm_px = float(np.linalg.norm(px[MIDDLE[0]] - px[WRIST]))
    center = px[[WRIST, INDEX[0], MIDDLE[0], RING[0], PINKY[0]]].mean(axis=0)
    finger = px[INDEX[3]] - px[INDEX[0]]

    f = HandFeatures(
        label=hand.label,
        score=hand.score,
        bend=bend,
        extended=extended,
        curled=curled,
        pinch_ratio=float(np.linalg.norm(w[THUMB[3]] - w[INDEX[3]])) / palm_world,
        index_reach=float(np.linalg.norm(w[INDEX[3]] - w[WRIST])) / palm_world,
        thumb_middle=float(np.linalg.norm(w[THUMB[3]] - w[MIDDLE[3]])) / palm_world,
        middle_reach=float(np.linalg.norm(w[MIDDLE[3]] - w[WRIST])) / palm_world,
        index_tilt=float(np.degrees(np.arctan2(finger[0], -finger[1]))),
        index_len=float(np.linalg.norm(finger)) / max(palm_px, 1e-6),
        palm_px=palm_px,
        center_px=center,
        pointer=center / np.array([width, height], dtype=float),
        index_tip_px=px[INDEX[3]].copy(),
        image=hand.image,
    )
    f.pose = classify_pose(f)
    return f


def classify_pose(f: HandFeatures) -> str:
    e, c = f.extended, f.curled
    four = ("index", "middle", "ring", "pinky")
    if all(e[k] for k in four):
        return "open"
    if all(c[k] for k in four):
        return "fist"
    if e["index"] and e["middle"] and c["ring"] and c["pinky"]:
        return "victory"
    if e["index"] and c["middle"] and c["ring"] and c["pinky"]:
        return "point"
    return "other"


FOUR = ("index", "middle", "ring", "pinky")


def hand_curl(f: HandFeatures) -> float:
    """Mean bend of the four fingers in degrees (~10 open palm, ~110 holding a glass, ~170 tight fist).
    Computed from the 3D world landmarks, so it does not depend on which way the palm faces the camera."""
    return sum(f.bend[k] for k in FOUR) / 4.0
