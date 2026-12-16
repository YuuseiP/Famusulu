import logging
import math
import shutil
import time

from famu_gesture import app
from famu_gesture.app import main
from famu_gesture.record import Recorder, replay

from synth import H, W, make_hand, timeline


def _write_recording(path, segments):
    rec = Recorder(path)
    for t, hands in timeline(*segments):
        rec.write(t, hands, W, H)
    rec.close()


def test_record_roundtrip(tmp_path):
    p = tmp_path / "r.jsonl"
    _write_recording(p, [(0.2, lambda _: [make_hand("open")])])
    frames = list(replay(p))
    assert len(frames) == 6
    t, hands, w, h = frames[0]
    assert (w, h) == (W, H) and hands[0].label == "Right" and hands[0].image.shape == (21, 3)


def _wag(label="Right", cx=500.0, swings=4, amplitude=80.0, leg_s=0.25):
    return (swings * leg_s,
            lambda q: [make_hand("point", label, cx=cx + amplitude * math.sin(math.pi * swings * q))])


def _snap(label="Right", cx=500.0):
    # synthetic poses switch in one frame, which the finger glitch guard holds back for up to 0.2 s
    return [(0.5, lambda _: [make_hand("snap_ready", label, cx=cx)]),
            (0.5, lambda _: [make_hand("snap_after", label, cx=cx)])]


def _cmds(directory):
    return [line.split(" ", 1)[1]
            for line in (directory / "famugesture_cmd.txt").read_text(encoding="utf-8").splitlines()]


def test_self_test_loads_the_model_from_a_non_ascii_path(tmp_path, monkeypatch, caplog):
    models = tmp_path / "模型 目录" / "models"
    models.mkdir(parents=True)
    shutil.copy(app.resource_dir() / "models" / "hand_landmarker.task", models)
    monkeypatch.setattr(app, "resource_dir", lambda: models.parent)
    with caplog.at_level(logging.INFO, logger="famu_gesture"):
        assert main(["--self-test"]) == 0
    assert any("self-test ok" in r.getMessage() for r in caplog.records)


def test_replay_end_to_end(tmp_path, caplog):
    p = tmp_path / "session.jsonl"
    open_at = lambda x: (lambda _: [make_hand("open", cx=x)])
    move = lambda a, b: (lambda q: [make_hand("open", cx=a + (b - a) * q)])
    _write_recording(p, [
        (0.5, open_at(200)), (0.25, move(200, 500)), (0.8, open_at(500)),
        *_snap(), (0.6, open_at(500)),
        (0.8, lambda _: [make_hand("point", cx=500)]), _wag(), (0.5, lambda _: [make_hand("point", cx=500)]),
    ])
    with caplog.at_level(logging.INFO, logger="famu_gesture"):
        assert main(["--replay", str(p), "--fast", "--no-preview", "--dry-run"]) == 0
    fired = [r.getMessage().split(" by ")[0] for r in caplog.records if " by " in r.getMessage()]
    assert fired == ["snap", "wag"]  # the open-palm swipe at the start does nothing


def test_raising_a_hand_fires_nothing_end_to_end(tmp_path, caplog):
    p = tmp_path / "raise.jsonl"
    up = lambda q: [make_hand("open", "Left", cy=460 - 300 * q)]
    _write_recording(p, [(0.5, lambda _: [make_hand("open", "Left", cy=460)]), (0.3, up),
                         (1.0, lambda _: [make_hand("open", "Left", cy=160)])])
    with caplog.at_level(logging.INFO, logger="famu_gesture"):
        assert main(["--replay", str(p), "--fast", "--no-preview", "--dry-run"]) == 0
    assert not [r for r in caplog.records if " by " in r.getMessage()]


def _fake_mod_state(directory, mode, cards=0):
    (directory / "famugesture_state.txt").write_text(
        f"version=test\nheartbeat={int(time.time()) + 60}\nmode={mode}\nmatch=1\ncards={cards}\n", encoding="utf-8")


def test_replay_in_choice_screen_left_wag_and_right_snap(tmp_path, monkeypatch):
    """Two-hand screen: left-hand wag focuses 更改, right-hand snap focuses 就是它了 (keys need a game window)."""
    monkeypatch.setenv("TEMP", str(tmp_path))
    _fake_mod_state(tmp_path, "choice")
    p = tmp_path / "choice.jsonl"
    _write_recording(p, [
        (0.5, lambda _: [make_hand("point", "Left", cx=200)]), _wag("Left", cx=200),
        (0.8, lambda _: [make_hand("open", "Left", cx=200)]),
        *_snap("Right", cx=450), (0.5, lambda _: [make_hand("open", cx=450)]),
    ])
    assert main(["--replay", str(p), "--fast", "--no-preview"]) == 0
    assert _cmds(tmp_path) == ["focus left", "focus right"]


def test_replay_in_glass_screen_open_palm_aims_then_fist_grabs(tmp_path, monkeypatch):
    monkeypatch.setenv("TEMP", str(tmp_path))
    _fake_mod_state(tmp_path, "glass")
    p = tmp_path / "glass.jsonl"
    palm_at = lambda x: (lambda _: [make_hand("open", cx=x)])
    _write_recording(p, [
        (0.4, palm_at(W * 0.25)), (0.4, palm_at(W * 0.9)),
        (0.6, lambda _: [make_hand("fist", cx=W * 0.9)]), (0.4, palm_at(W * 0.9)),
    ])
    assert main(["--replay", str(p), "--fast", "--no-preview"]) == 0
    cmds = _cmds(tmp_path)
    # the smoothing filter may sweep through the centre glass on the way; the grab re-selects the aimed glass
    assert cmds[0] == "glass 0" and cmds[-2:] == ["glass 2", "glass 2"]


def test_replay_in_glass_screen_pointing_does_not_aim(tmp_path, monkeypatch):
    monkeypatch.setenv("TEMP", str(tmp_path))
    _fake_mod_state(tmp_path, "glass")
    p = tmp_path / "glass_point.jsonl"
    move = lambda q: [make_hand("point", cx=W * (0.25 + 0.55 * q))]
    _write_recording(p, [(0.4, lambda _: [make_hand("point", cx=W * 0.25)]), (1.0, move)])
    assert main(["--replay", str(p), "--fast", "--no-preview"]) == 0
    f = tmp_path / "famugesture_cmd.txt"
    assert not f.exists() or _cmds(tmp_path) == []


def test_replay_in_cards_screen_left_palm_aims_then_fist_uses(tmp_path, monkeypatch):
    monkeypatch.setenv("TEMP", str(tmp_path))
    _fake_mod_state(tmp_path, "cards", cards=3)
    p = tmp_path / "cards.jsonl"
    palm_at = lambda x: (lambda _: [make_hand("open", "Left", cx=x)])
    # a sweep across the left half of the frame lands on the last card
    _write_recording(p, [(0.4, palm_at(W * 0.05)), (0.4, palm_at(W * 0.55)),
                         (0.6, lambda _: [make_hand("fist", "Left", cx=W * 0.55)]), (0.4, palm_at(W * 0.55))])
    assert main(["--replay", str(p), "--fast", "--no-preview"]) == 0
    cmds = _cmds(tmp_path)
    assert cmds[0] == "card 0" and cmds[-1] == "press card 2" and "press right" not in cmds
