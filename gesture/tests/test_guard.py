import dataclasses

import numpy as np

from famu_gesture.config import Config
from famu_gesture.guard import FingerGuard

from synth import make_hand

DT = 1 / 30


def feed(guard, poses, t0=0.0):
    out = []
    for i, pose in enumerate(poses):
        h = make_hand(pose)
        out.append(guard(t0 + i * DT, h.image, h.world))
    return out


def index_tip(world):
    return world[8]


def test_steady_hand_passes_unchanged():
    g = FingerGuard(Config())
    out = feed(g, ["open"] * 10)
    assert np.allclose(out[-1][1], make_hand("open").world)
    assert g.rejected == 0


def test_two_frame_flicker_is_held():
    g = FingerGuard(Config())
    open_tip = index_tip(make_hand("open").world)
    out = feed(g, ["open"] * 10 + ["fist"] * 2 + ["open"] * 3)
    for img, world in out[10:12]:  # during the flicker the fingers keep the open shape
        assert np.allclose(index_tip(world), open_tip)
    assert np.allclose(out[-1][1], make_hand("open").world)
    assert g.rejected > 0


def test_lasting_change_gets_through_after_the_hold():
    cfg = Config()
    g = FingerGuard(cfg)
    out = feed(g, ["open"] * 10 + ["fist"] * 12)
    fist_tip = index_tip(make_hand("fist").world)
    held_frames = int(cfg.guard_max_hold_s / DT)
    assert np.allclose(index_tip(out[-1][1]), fist_tip)
    assert not np.allclose(index_tip(out[10][1]), fist_tip)
    assert np.allclose(index_tip(out[10 + held_frames + 1][1]), fist_tip)


def test_held_finger_follows_the_wrist_in_the_image():
    g = FingerGuard(Config())
    for i in range(8):
        h = make_hand("open", cx=300)
        g(i * DT, h.image, h.world)
    moved = make_hand("fist", cx=340)  # glitch while the hand also moves right
    img, _ = g(8 * DT, moved.image, moved.world)
    expected = make_hand("open", cx=340).image
    assert np.allclose(img[8], expected[8], atol=1e-6)


def test_stretched_bones_are_rejected():
    g = FingerGuard(Config())
    feed(g, ["open"] * 10)
    h = make_hand("open")
    world = h.world.copy()
    world[6:9] = world[5] + (world[6:9] - world[5]) * 1.8  # index finger suddenly 80 % longer
    _, out = g(10 * DT, h.image, world)
    assert np.allclose(out[8], make_hand("open").world[8])


def test_guard_can_be_disabled_in_the_smoother():
    from famu_gesture.vision import HandSmoother
    cfg = dataclasses.replace(Config(), guard_enabled=False, filter_min_cutoff=1000.0)
    s = HandSmoother(cfg)
    for i, pose in enumerate(["open"] * 10 + ["fist"]):
        hands = s(i * DT, [make_hand(pose)])
    assert s.rejected() == 0
    assert np.allclose(hands[0].world[8], make_hand("fist").world[8], atol=1e-3)
