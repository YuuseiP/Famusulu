"""Tunable settings. Defaults live here; a famugesture.yaml next to the exe overrides any field."""
from __future__ import annotations

import dataclasses
import logging
from dataclasses import dataclass, field
from pathlib import Path

import yaml

log = logging.getLogger(__name__)


@dataclass
class Config:
    # Camera
    camera_index: int = 0
    width: int = 1280  # more pixels in the hand crop the landmark model sees
    height: int = 720
    fps: int = 30
    swap_hands: bool = False  # set if MediaPipe reports left/right reversed for this camera

    # Detection
    min_detection_confidence: float = 0.6
    min_presence_confidence: float = 0.5
    min_tracking_confidence: float = 0.5

    # Finger glitch guard (before smoothing): a finger that jumps implausibly keeps its last shape for a moment
    guard_enabled: bool = True
    guard_max_speed: float = 2.0  # metres per second, finger joints relative to the hand centre
    guard_bone_tolerance: float = 0.35  # allowed relative change of a finger's bone lengths
    guard_max_hold_s: float = 0.2  # a change that lasts longer than this is real and gets through

    # Smoothing (One Euro)
    filter_min_cutoff: float = 1.5
    filter_beta: float = 0.02

    # Pose classification (finger bend in degrees)
    finger_extended_max_bend: float = 60.0
    finger_curled_min_bend: float = 100.0
    pose_stable_s: float = 0.12

    # Snap (打响指, the glove's "yes"): thumb on the middle fingertip, then the middle finger flicks into the palm.
    # Distances are in palm lengths (wrist to middle knuckle).
    snap_ready_dist: float = 0.5  # thumb tip to middle tip while loaded
    snap_ready_reach: float = 1.0  # middle tip to wrist while loaded (a fist is shorter)
    snap_ready_s: float = 0.03  # hold the loaded pose at least this long
    snap_release_dist: float = 0.45  # thumb tip to middle tip after the flick
    snap_release_reach: float = 1.1  # middle tip to wrist after the flick (finger in the palm)
    snap_window_s: float = 0.5  # the flick must follow the loaded pose within this time

    # Wag (摇食指, the glove's "no"): index finger up, the others curled, wagged left and right
    wag_window_s: float = 1.5
    wag_min_swing: float = 0.5  # each leg: fingertip moves at least this far sideways (palm lengths)
    wag_max_swing: float = 2.5  # ... and at most this far (longer = moving the hand somewhere, not wagging)
    wag_max_leg_s: float = 0.6  # ... within this time
    wag_min_leg_s: float = 0.06  # ... and taking at least this long (a one-frame jump is tracking noise)
    wag_settle_s: float = 0.3  # hold the pointing pose this long before wagging: raising the hand never counts
    wag_min_reversals: int = 2  # left-right-left = 2 changes of direction
    wag_max_tilt: float = 70.0  # finger at most this many degrees from straight up
    wag_min_index_len: float = 0.5  # finger visible at least this long in the image (palm lengths)

    # Grab (抓取): the hand closed into a grip from any state (palm facing any way), judged on the
    # mean bend of the four fingers (~10 flat palm, ~110 holding a glass, ~170 tight fist), not on the pose.
    # Glass screen: a loose grip is enough.
    grab_open_max_curl: float = 70.0  # HUD label "open": mean finger bend at most this
    grab_close_min_curl: float = 100.0  # "closed": mean finger bend at least this ...
    grab_close_min_bend: float = 70.0  # ... and every finger bent at least this
    # Card / discard screens: playing a card needs a real fist
    card_grab_open_max_curl: float = 45.0  # HUD label only
    card_grab_close_min_curl: float = 130.0
    card_grab_close_min_bend: float = 100.0
    grab_hold_s: float = 0.08  # keep the grip this long
    grab_other_hand_quiet_s: float = 0.6  # no grab while the other hand is snapping or just fired a gesture
    aim_max_curl: float = 90.0  # card / glass screens: the hand moves the pick while its mean bend is below this

    cooldown_s: float = 0.6

    # Match (needs the in-game mod): the mod moves the focus, then the confirm key follows after this delay
    mod_key_delay_s: float = 0.12
    # Aiming: where the open palm is across the camera frame picks the card (left hand) / glass (right hand)
    glass_aim_hand: str = "Right"  # open palm aims, closing it into a fist takes the glass; the other hand's wag = back
    glass_aim_range: list[float] = field(default_factory=lambda: [0.5, 0.95])  # right half of the frame, in thirds
    card_aim_hand: str = "Left"  # open palm aims, closing it into a fist uses / marks the card; right snap = 对决 / 弃牌
    card_aim_range: list[float] = field(default_factory=lambda: [0.05, 0.5])  # left half, one slot per hand card
    aim_hysteresis: float = 0.04  # how far past a border the hand must go to switch

    # Output: key sent to the game window for each action
    key_hold_s: float = 0.06
    keys: dict[str, str] = field(
        default_factory=lambda: {
            "confirm": "SPACE",
            "back": "TAB",
            "up": "W",
            "down": "S",
            "left": "A",
            "right": "D",
            "tab_next": "E",
            "tab_prev": "Q",
            "menu": "ESCAPE",
        }
    )


def load_config(path: Path | None) -> Config:
    cfg = Config()
    if path is None or not path.exists():
        return cfg
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    known = {f.name for f in dataclasses.fields(Config)}
    unknown = sorted(set(data) - known)
    if unknown:
        log.warning("ignoring unknown config keys: %s", ", ".join(unknown))
    updates = {k: v for k, v in data.items() if k in known}
    if "keys" in updates:
        updates["keys"] = {**cfg.keys, **updates["keys"]}
    log.info("loaded config overrides from %s: %s", path, ", ".join(updates))
    return dataclasses.replace(cfg, **updates)
