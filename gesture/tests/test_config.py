import dataclasses
from pathlib import Path

import yaml

from famu_gesture.config import Config, load_config
from famu_gesture.output import VK

EXAMPLE = Path(__file__).resolve().parent.parent / "famugesture.example.yaml"


def test_example_config_keys_are_all_known():
    data = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    known = {f.name for f in dataclasses.fields(Config)}
    assert set(data) <= known


def test_example_config_loads_with_defaults():
    assert load_config(EXAMPLE) == Config()


def test_every_key_the_match_sends_is_sendable():
    keys = Config().keys
    assert {"confirm", "back"} <= set(keys)
    assert all(v.upper() in VK for v in keys.values())


def test_partial_key_override_keeps_others(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("keys:\n  confirm: ENTER\n", encoding="utf-8")
    cfg = load_config(p)
    assert cfg.keys["confirm"] == "ENTER" and cfg.keys["back"] == "TAB"


def test_mirrored_frame_reverses_mediapipe_handedness():
    from famu_gesture.vision import user_hand_label
    assert user_hand_label("Right") == "Left" and user_hand_label("Left") == "Right"
    assert user_hand_label("Right", swap=True) == "Right"
