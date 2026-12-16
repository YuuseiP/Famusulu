"""Turns per-frame hand features into discrete gestures.

The gestures copy the player's gloves in a match, i.e. the game's own hand animations
(Art/Character/Player/Media/T2DArray_Choise_*), so a gesture fires only for the pose the glove shows:

  snap   打响指 (T2DArray_Choise_Yes): thumb pressed on the middle fingertip, then the middle finger
         snaps into the palm. The game plays it for accepting (就是它了 / 接受 / 对决 / 弃牌).
  wag    摇食指 (T2DArray_Choise_No): index finger up, the other fingers curled, wagged left and right.
         The game plays it for refusing (更改).
  An open palm (T2DArray_Choise_Wait) is the idle pose and never fires anything; neither does raising,
  lowering, moving or relaxing a hand.

Picking a card or a glass has no glove animation: the open palm aims (left hand: card, right hand: glass) and
closing it into a fist takes it:

  grab   抓取: an open-ish hand (held as long as you like, facing any way) closed into a grip, as if taking a
         glass; judged on the mean finger bend only, not on the pose (card and glass screens, see match.py).
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

import numpy as np

import logging

from .config import Config
from .hand import FOUR, HandFeatures, hand_curl

log = logging.getLogger(__name__)

# Which gestures are watched on each screen (any hand; match.py decides what each hand's gesture means).
# Fewer detectors on a screen means fewer accidental triggers; None (no screen known) watches everything.
SCENE_ACTIONS: dict[str | None, frozenset[str]] = {
    "choice": frozenset({"snap", "wag"}),
    "cards": frozenset({"grab", "snap"}),
    "discard": frozenset({"grab", "snap"}),
    "glass": frozenset({"grab", "wag"}),
}
DEFAULT_ACTIONS = frozenset({"snap", "wag"})  # menus, dialogue, anything else in a match: no grab

ACTIONS = ("snap", "wag", "grab")


@dataclass
class Event:
    action: str
    hand: str
    t: float
    detail: str = ""


@dataclass
class _Sample:
    t: float
    center: np.ndarray
    palm: float
    pose: str
    tip_x: float  # index fingertip x, pixels
    tilt: float
    index_len: float


@dataclass
class HandState:
    pose: str = "none"
    pose_candidate: str = "none"
    pose_since: float = 0.0
    snap_ready_since: float | None = None
    snap_loaded: bool = False  # thumb on the middle fingertip long enough: the next release is a snap
    snap_armed_until: float = -1e9  # after the loaded pose ends, the release must come before this
    snap_watch: bool = False  # a loaded snap is waiting for its flick: log it if the flick never comes
    snap_peak: float = 0.0  # largest thumb-middle distance seen while waiting
    snap_reach_min: float = 9.0  # smallest middle-finger reach seen while waiting
    grab_armed: bool = False  # seen not closed since the last grab: closing it now counts
    closed_since: float | None = None  # all four fingers bent into a grip since
    grip: str = ""  # "open" / "mid" / "closed" on screens that watch grabs, for the HUD
    last_fire: float = -1e9
    grip_logged: float = -1e9
    cooldown_until: float = 0.0
    last_seen: float = -1e9
    history: deque = field(default_factory=lambda: deque(maxlen=120))
    features: HandFeatures | None = None

    def reset(self) -> None:
        self.pose = self.pose_candidate = "none"
        self.snap_ready_since = None
        self.snap_loaded = False
        self.snap_armed_until = -1e9
        self.grab_armed = False
        self.closed_since = None
        self.grip = ""
        self.history.clear()
        self.features = None


def zigzag(xs: list[float], threshold: float) -> list[int]:
    """Indices of the turning points of a 1-D track, ignoring wiggles smaller than threshold.

    The first index is where the first real move started, the last one is the current extreme, so
    consecutive pairs are the legs of the movement (each at least threshold long)."""
    n = len(xs)
    if n < 2:
        return []
    lo = hi = 0
    direction = 0
    pivots: list[int] = []
    ext = 0
    for i in range(1, n):
        x = xs[i]
        if direction == 0:
            if x < xs[lo]:
                lo = i
            if x > xs[hi]:
                hi = i
            if xs[hi] - xs[lo] >= threshold:
                direction, pivots, ext = (1, [lo], hi) if hi > lo else (-1, [hi], lo)
            continue
        if direction == 1:
            if x > xs[ext]:
                ext = i
            elif xs[ext] - x >= threshold:
                pivots.append(ext)
                direction, ext = -1, i
        else:
            if x < xs[ext]:
                ext = i
            elif x - xs[ext] >= threshold:
                pivots.append(ext)
                direction, ext = 1, i
    if direction == 0:
        return []
    pivots.append(ext)
    return pivots


class GestureEngine:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.hands = {"Left": HandState(), "Right": HandState()}
        self.scene: str | None = None
        self.actions: frozenset[str] | None = None  # None: every detector

    def set_scene(self, scene: str | None) -> None:
        """Watch only the gestures that mean something on this screen (see SCENE_ACTIONS)."""
        if scene == self.scene:
            return
        self.scene = scene
        self.actions = SCENE_ACTIONS.get(scene, DEFAULT_ACTIONS) if scene else None
        for st in self.hands.values():
            st.snap_ready_since, st.snap_loaded, st.snap_armed_until = None, False, -1e9
            st.closed_since, st.grip, st.grab_armed = None, "", False
            st.history.clear()

    # -- public -----------------------------------------------------------------------------------
    def update(self, t: float, feats: list[HandFeatures]) -> list[Event]:
        by_label: dict[str, HandFeatures] = {}
        for f in feats:
            if f.label in self.hands and (f.label not in by_label or f.score > by_label[f.label].score):
                by_label[f.label] = f

        for label, st in self.hands.items():
            if label not in by_label and t - st.last_seen > 0.25:
                st.reset()

        events: list[Event] = []
        for label, f in by_label.items():
            st = self.hands[label]
            st.last_seen = t
            st.features = f
            self._update_pose(st, f, t)
            st.history.append(_Sample(t, f.center_px.copy(), f.palm_px, st.pose, float(f.index_tip_px[0]),
                                      f.index_tilt, f.index_len))
            for name, detect in (("snap", self._snap), ("wag", self._wag), ("grab", self._grab)):
                if self.actions is not None and name not in self.actions:
                    continue
                ev = detect(st, f, t)
                if ev:
                    events.append(Event(ev[0], label, t, ev[1]))
                    break
        return events

    # -- internals --------------------------------------------------------------------------------
    def _update_pose(self, st: HandState, f: HandFeatures, t: float) -> None:
        if f.pose != st.pose_candidate:
            st.pose_candidate = f.pose
            st.pose_since = t
        if t - st.pose_since >= self.cfg.pose_stable_s:
            st.pose = st.pose_candidate

    def _recent(self, st: HandState, t: float, window: float) -> list[_Sample]:
        # Motion recorded during a cooldown (e.g. the return stroke of a swipe) never counts.
        start = max(t - window, st.cooldown_until)
        return [s for s in st.history if s.t >= start]

    def _fire(self, st: HandState, t: float) -> None:
        st.last_fire = t
        st.cooldown_until = t + self.cfg.cooldown_s
        st.history.clear()

    def _snap(self, st: HandState, f: HandFeatures, t: float):
        """Loaded: thumb on the middle fingertip, middle finger reaching forward (not a fist), ring and pinky
        folded. Released: within a moment, the middle finger is in the palm and the thumb is away from it."""
        c = self.cfg
        folded = not f.extended["ring"] or not f.extended["pinky"]  # real snaps often leave one of them half open
        loaded = (f.thumb_middle < c.snap_ready_dist and f.middle_reach >= c.snap_ready_reach
                  and not f.curled["middle"] and folded)
        if loaded and t >= st.cooldown_until:
            if st.snap_ready_since is None:
                st.snap_ready_since = t
            if t - st.snap_ready_since >= c.snap_ready_s:
                st.snap_loaded = True
                st.snap_armed_until = t + c.snap_window_s
                st.snap_watch, st.snap_peak, st.snap_reach_min = True, 0.0, 9.0
            return None
        st.snap_ready_since = None
        st.snap_loaded = False
        if t > st.snap_armed_until:
            self._snap_missed(st, f, "no flick in time")
            return None
        released = (f.thumb_middle > c.snap_release_dist and folded
                    and (f.curled["middle"] or f.middle_reach < c.snap_release_reach))
        if not released:
            st.snap_peak = max(st.snap_peak, f.thumb_middle)
            st.snap_reach_min = min(st.snap_reach_min, f.middle_reach)
            if f.pose == "open":
                st.snap_armed_until = -1e9  # the hand opened instead of snapping
                self._snap_missed(st, f, "hand opened")
            return None
        st.snap_watch = False
        st.snap_armed_until = -1e9
        self._fire(st, t)
        return ("snap", f"thumb-middle {f.thumb_middle:.2f}, middle reach {f.middle_reach:.2f}")

    def _snap_missed(self, st: HandState, f: HandFeatures, why: str) -> None:
        """A loaded snap that never fired: log what the flick looked like, to tune the release thresholds."""
        if not st.snap_watch:
            return
        st.snap_watch = False
        c = self.cfg
        log.info("snap missed, %s hand (%s): thumb-middle reached %.2f (need > %.2f), middle reach down to %.2f "
                 "(need < %.2f or middle curled), ring/pinky folded %s", f.label, why, st.snap_peak,
                 c.snap_release_dist, st.snap_reach_min, c.snap_release_reach,
                 not f.extended["ring"] or not f.extended["pinky"])

    def _wag(self, st: HandState, f: HandFeatures, t: float):
        """Index finger up, the others curled, wagged left-right (the glove's "no"): the pose must be held still
        for wag_settle_s first (raising the hand into the pose never counts), then at least wag_min_reversals + 1
        legs of at least wag_min_swing palm widths, each taking between wag_min_leg_s and wag_max_leg_s."""
        c = self.cfg
        if st.pose != "point" or t < st.cooldown_until:
            return None
        recent = self._recent(st, t, c.wag_window_s + c.wag_settle_s)
        ok = [s.pose == "point" and s.index_len >= c.wag_min_index_len and abs(s.tilt) <= c.wag_max_tilt
              for s in recent]
        start = len(recent)  # the current unbroken run of the upright pointing pose
        while start > 0 and ok[start - 1]:
            start -= 1
        run = recent[start:]
        if not run or t - run[0].t < c.wag_settle_s:
            return None
        upright = [s for s in run if s.t >= run[0].t + c.wag_settle_s and s.t >= t - c.wag_window_s]
        if len(upright) < 6:
            return None
        xs = [s.tip_x / max(s.palm, 1e-3) for s in upright]
        pivots = zigzag(xs, c.wag_min_swing)
        legs = list(zip(pivots, pivots[1:]))
        need = c.wag_min_reversals + 1
        if len(legs) < need:
            return None
        count = 0
        for i, j in reversed(legs):
            amp, dur = abs(xs[j] - xs[i]), upright[j].t - upright[i].t
            if amp > c.wag_max_swing or not (c.wag_min_leg_s <= dur <= c.wag_max_leg_s):
                break
            count += 1
        if count < need:
            return None
        self._fire(st, t)
        return ("wag", f"{count} swings")

    def _grab_limits(self) -> tuple[float, float, float]:
        """(open max curl, closed min curl, closed min bend per finger) for the current screen: playing a card
        needs a clearly open hand and a real fist; taking a glass only needs a loose grip."""
        c = self.cfg
        if self.scene in ("cards", "discard"):
            return c.card_grab_open_max_curl, c.card_grab_close_min_curl, c.card_grab_close_min_bend
        return c.grab_open_max_curl, c.grab_close_min_curl, c.grab_close_min_bend

    def _other_hand_busy(self, label: str, t: float) -> bool:
        """The other hand is snapping (loaded, just released, or just fired): a hand that closes meanwhile is
        relaxing along with it, not grabbing."""
        o = self.hands["Right" if label == "Left" else "Left"]
        return (o.snap_ready_since is not None or o.snap_loaded or t < o.snap_armed_until
                or t - o.last_fire < self.cfg.grab_other_hand_quiet_s)

    def _grab(self, st: HandState, f: HandFeatures, t: float):
        """Any hand state closed into a grip (a fist), judged on the mean finger bend, whatever way the palm faces.
        "closed" = mean bend at least the screen's limit with every finger bent at least the per-finger limit, held
        grab_hold_s. The hand has to be seen not closed first (a hand that comes into view already a fist, or stays
        a fist after a grab, does not fire again). "open" / "mid" only label the hand for the HUD."""
        c = self.cfg
        open_max, close_curl, close_bend = self._grab_limits()
        curl = hand_curl(f)
        least = min(f.bend[k] for k in FOUR)
        if curl >= close_curl and least >= close_bend:
            grip = "closed"
        elif curl <= open_max:
            grip = "open"
        else:
            grip = "mid"
        if grip != st.grip and t - st.grip_logged > 0.3:
            st.grip_logged = t
            log.info("grip %s: %s -> %s (curl %.0f; %s)", "L" if f.label == "Left" else "R", st.grip or "-", grip,
                     curl, "/".join(f"{f.bend[k]:.0f}" for k in FOUR))
        st.grip = grip
        if grip != "closed":
            st.grab_armed = True
            st.closed_since = None
            return None
        if st.closed_since is None:
            st.closed_since = t
        if self._other_hand_busy(f.label, t):
            st.grab_armed = False  # relaxing along with a snap: has to leave the fist before it can grab
            return None
        if not st.grab_armed or t < st.cooldown_until or t - st.closed_since < c.grab_hold_s:
            return None
        st.grab_armed = False
        self._fire(st, t)
        return ("grab", f"-> fist, curl {curl:.0f} ({'/'.join(f'{f.bend[k]:.0f}' for k in FOUR)})")
