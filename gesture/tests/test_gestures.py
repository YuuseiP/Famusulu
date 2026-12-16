import math

import pytest

from famu_gesture.config import Config
from famu_gesture.gestures import GestureEngine, zigzag
from famu_gesture.hand import compute_features

from synth import H, W, make_hand, timeline


def run(segments, cfg: Config | None = None):
    cfg = cfg or Config()
    engine = GestureEngine(cfg)
    events = []
    for t, hands in timeline(*segments):
        feats = [compute_features(h, W, H, cfg.finger_extended_max_bend, cfg.finger_curled_min_bend) for h in hands]
        events += engine.update(t, feats)
    return [(e.action, e.hand) for e in events]


def static(pose, label="Right", **kw):
    return lambda p: [make_hand(pose, label, **kw)]


def moving(pose, x0, x1, y0=300, y1=300, label="Right"):
    return lambda p: [make_hand(pose, label, cx=x0 + (x1 - x0) * p, cy=y0 + (y1 - y0) * p)]


def wagging(label="Left", swings=4, amplitude=60.0, leg_s=0.25, cx=320.0):
    """Pointing hand moved left-right: `swings` legs of 2 * amplitude pixels, each leg_s long."""
    duration = swings * leg_s
    return duration, lambda p: [make_hand("point", label, cx=cx + amplitude * math.sin(math.pi * swings * p))]


@pytest.mark.parametrize("pose", ["open", "fist", "point", "victory"])
def test_pose_classification(pose):
    f = compute_features(make_hand(pose), W, H)
    assert f.pose == pose


# -- nothing fires by accident ----------------------------------------------------------------------

@pytest.mark.parametrize("pose", ["open", "fist", "point", "pinch", "snap_ready"])
def test_held_poses_fire_nothing(pose):
    assert run([(2.0, static(pose)), (2.0, static(pose, "Left"))]) == []


def test_raising_and_lowering_a_hand_fires_nothing():
    seq = [(0.4, static("open", "Left", cy=460)), (0.3, moving("open", 320, 320, 460, 160, "Left")),
           (0.5, static("open", "Left", cy=160)), (0.3, moving("open", 320, 320, 160, 460, "Left"))]
    assert run(seq) == []


def test_relaxed_hand_closing_and_opening_fires_nothing():
    seq = [(0.4, static("open")), (0.4, static("pinch")), (0.4, static("open"))]
    assert run(seq) == []


def test_fist_opening_to_point_is_not_a_snap():
    # a fist presses the thumb on the fingers too, but the middle finger is not reaching forward
    assert run([(0.6, lambda p: [make_hand("fist", thumb_near_index=True)]), (0.6, static("point"))]) == []


# -- snap (打响指) -----------------------------------------------------------------------------------

def test_snap_fires_once():
    seq = [(0.4, static("open")), (0.4, static("snap_ready")), (0.5, static("snap_after")), (0.4, static("open"))]
    assert run(seq) == [("snap", "Right")]


def test_left_hand_snaps_too():
    seq = [(0.4, static("snap_ready", "Left")), (0.5, static("snap_after", "Left"))]
    assert run(seq) == [("snap", "Left")]


def test_two_snaps_fire_twice():
    one = [(0.4, static("snap_ready")), (0.4, static("snap_after"))]
    assert run([*one, (0.4, static("open")), *one]) == [("snap", "Right"), ("snap", "Right")]


def test_loaded_snap_that_opens_instead_fires_nothing():
    assert run([(0.4, static("snap_ready")), (0.3, static("open")), (0.5, static("snap_after"))]) == []


def test_slow_release_is_not_a_snap():
    # the flick has to follow the loaded pose quickly; letting go and curling the finger later does not count
    seq = [(0.4, static("snap_ready")), (0.6, static("victory")), (0.5, static("snap_after"))]
    assert run(seq) == []


def test_snap_needs_the_loaded_pose_held_a_moment():
    seq = [(0.4, static("open")), (1 / 30, static("snap_ready")), (0.5, static("snap_after"))]
    assert run(seq) == []


# -- wag (摇食指) ------------------------------------------------------------------------------------

def test_wag_fires_once():
    seq = [(0.4, static("point", "Left")), wagging("Left", swings=4), (0.5, static("point", "Left"))]
    assert run(seq) == [("wag", "Left")]


def test_wag_with_right_hand_is_reported_as_right():
    assert run([(0.4, static("point")), wagging("Right", swings=4)]) == [("wag", "Right")]


def test_single_move_while_pointing_is_not_a_wag():
    # moving a pointing hand to a new place (e.g. another glass) is one leg, not a wag
    seq = [(0.4, static("point", cx=150)), (0.4, moving("point", 150, 500)), (0.8, static("point", cx=500))]
    assert run(seq) == []


def test_there_and_back_once_is_not_enough():
    # one change of direction; a wag needs two (right-left-right, like the glove)
    seq = [(0.4, static("point", "Left")), wagging("Left", swings=1, amplitude=120), (0.6, static("point", "Left"))]
    assert run(seq) == []


def test_one_full_wag_like_the_glove_fires():
    # centre -> right -> left -> centre: the glove's own animation is one such swing
    # the pose is held still first (as the glove does), then one swing
    seq = [(0.6, static("point", "Left")), wagging("Left", swings=2, amplitude=80), (0.6, static("point", "Left"))]
    assert run(seq) == [("wag", "Left")]


def test_tiny_tremor_is_not_a_wag():
    assert run([(0.3, static("point", "Left")), wagging("Left", swings=6, amplitude=15)]) == []


def test_slow_back_and_forth_is_not_a_wag():
    assert run([(0.3, static("point", "Left")), wagging("Left", swings=4, leg_s=0.9)]) == []


def test_open_hand_waving_is_not_a_wag():
    seq = [(0.3, static("open", "Left")),
           (1.0, lambda p: [make_hand("open", "Left", cx=320 + 60 * math.sin(math.pi * 4 * p))])]
    assert ("wag", "Left") not in run(seq)


def test_zigzag_turning_points():
    xs = [0, 0.1, 0.5, 1.0, 0.9, 0.4, 0.0, 0.05, 0.6, 1.0]
    assert zigzag(xs, 0.35) == [0, 3, 6, 9]
    assert zigzag([0, 0.1, 0.2, 0.1], 0.35) == []


# -- open hand ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("x0,x1", [(200, 500), (500, 200)])
def test_open_hand_sideways_swipe_fires_nothing(x0, x1):
    # the open palm is the glove's idle pose: even a quick swipe does nothing
    seq = [(0.4, static("open", cx=x0)), (0.25, moving("open", x0, x1)), (0.5, static("open", cx=x1))]
    assert run(seq) == []


# -- grab (glass screen) ---------------------------------------------------------------------------------

def test_open_palm_closed_into_fist_is_a_grab():
    seq = [(0.5, static("open")), (0.6, static("fist")), (0.5, static("open"))]
    assert run(seq) == [("grab", "Right")]


def test_any_state_closed_into_a_fist_is_a_grab():
    # no need to open the hand first: half-closed, pointing or sideways, closing it into a fist counts
    assert run([(0.5, static("open")), (1.6, static("half")), (0.6, static("fist"))]) == [("grab", "Right")]
    assert run([(0.5, static("point")), (0.6, static("fist"))]) == [("grab", "Right")]


def test_a_hand_that_appears_as_a_fist_does_not_grab():
    assert run([(1.0, static("fist"))]) == []


def test_holding_the_fist_grabs_once_and_reopening_grabs_again():
    seq = [(0.4, static("half")), (1.2, static("fist")), (0.3, static("half")), (0.6, static("fist"))]
    assert run(seq) == [("grab", "Right"), ("grab", "Right")]


def test_long_hover_then_loose_grip_is_a_grab():
    # the glass is chosen by hovering the open hand for a while, then closing it like taking the glass
    seq = [(3.0, static("open")), (0.6, static("grip")), (0.5, static("open"))]
    assert run(seq) == [("grab", "Right")]


def test_half_closed_hand_never_grabs():
    assert run([(3.0, static("open")), (1.0, static("half")), (0.5, static("open"))]) == []


def run_scene(scene, segments, cfg=None):
    cfg = cfg or Config()
    engine = GestureEngine(cfg)
    engine.set_scene(scene)
    events = []
    for t, hands in timeline(*segments):
        feats = [compute_features(h, W, H, cfg.finger_extended_max_bend, cfg.finger_curled_min_bend) for h in hands]
        events += engine.update(t, feats)
    return [(e.action, e.hand) for e in events]


def test_glass_screen_takes_a_loose_grip():
    assert run_scene("glass", [(2.0, static("open")), (0.5, static("grip")), (0.4, static("open"))]) == [("grab", "Right")]


def test_card_screen_needs_a_real_fist():
    loose = [(2.0, static("open", "Left")), (0.5, static("grip", "Left")), (0.4, static("open", "Left"))]
    fist = [(2.0, static("open", "Left")), (0.5, static("fist", "Left")), (0.4, static("open", "Left"))]
    assert run_scene("cards", loose) == []
    assert run_scene("cards", fist) == [("grab", "Left")]


def test_no_grab_while_the_other_hand_is_snapping():
    # concentrating on the right hand's snap, the left hand relaxes into a fist: that is not playing a card
    both = lambda left, right: (lambda p: [make_hand(left, "Left", cx=150), make_hand(right, "Right", cx=500)])
    seq = [(1.0, both("open", "open")), (0.3, both("open", "snap_ready")), (0.4, both("fist", "snap_ready")),
           (0.4, both("fist", "open"))]
    assert ("grab", "Left") not in run_scene("cards", seq)


def test_each_screen_watches_only_its_gestures():
    grab = [(1.0, static("open")), (0.5, static("fist")), (0.4, static("open"))]
    assert run_scene("choice", grab) == []
    assert run_scene("glass", grab) == [("grab", "Right")]
    wag = [(0.4, static("point", "Left")), wagging("Left", swings=4, amplitude=80)]
    assert run_scene("cards", wag) == []
    assert run_scene("choice", wag) == [("wag", "Left")]


def test_raising_the_hand_into_the_pointing_pose_is_not_a_wag():
    # the hand comes up from below and a little sideways, then holds still with a small tremor
    rise = lambda p: [make_hand("point", "Left", cx=250 + 90 * p, cy=460 - 160 * p)]
    hold = lambda p: [make_hand("point", "Left", cx=340 + 6 * math.sin(math.pi * 10 * p), cy=300)]
    assert run([(0.3, rise), (1.5, hold)]) == []


def test_wag_right_after_raising_counts_only_once_the_pose_settled():
    # wagging straight away, before the pose has been held for wag_settle_s, needs more sweeps afterwards
    assert run([wagging("Left", swings=3, amplitude=80)]) == []
    assert run([(0.4, static("point", "Left")), wagging("Left", swings=3, amplitude=80)]) == [("wag", "Left")]
