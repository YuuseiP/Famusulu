from types import SimpleNamespace

import numpy as np

from famu_gesture.config import Config
from famu_gesture.gestures import Event
from famu_gesture.match import Command, MatchController

D = Config().mod_key_delay_s
CONFIRM_LEFT = [Command("mod", "focus left"), Command("key", "confirm", D)]
CONFIRM_RIGHT = [Command("mod", "focus right"), Command("key", "confirm", D)]

# mean finger bend of each test pose (degrees): what aiming and grabbing look at, whatever the palm direction
BENDS = {"open": 10.0, "point": None, "fist": 170.0, "grip": 110.0, "half": 85.0, "sideways": 55.0}


def ev(action, hand="Right"):
    return Event(action, hand, 0.0)


def hand_at(x, label="Right", pose="point"):
    four = ("index", "middle", "ring", "pinky")
    bend = ({"index": 10.0, "middle": 170.0, "ring": 170.0, "pinky": 170.0} if pose == "point"
            else {k: BENDS[pose] for k in four})
    return SimpleNamespace(label=label, pointer=np.array([x, 0.5]), pose="other" if pose == "sideways" else pose,
                           bend=bend)


def ctl(mode, in_match=True, cards=0):
    m = MatchController(Config())
    m.set_mode(mode, in_match, cards)
    return m


# -- two-hand choice: the game wags the left glove for 更改 and snaps the right glove for 就是它了 -------------

def test_choice_left_wag_changes_right_snap_accepts():
    m = ctl("choice")
    assert m.step([ev("wag", "Left")], []) == CONFIRM_LEFT
    assert m.labels == ["更改"]
    assert m.step([ev("snap", "Right")], []) == CONFIRM_RIGHT
    assert m.labels == ["就是它了"]


def test_choice_wrong_hand_only_shows_a_hint():
    m = ctl("choice")
    assert m.step([ev("snap", "Left")], []) == []
    assert m.labels == ["同意要用右手打响指"]
    assert m.step([ev("wag", "Right")], []) == []
    assert m.labels == ["更改要用左手摇食指"]


def test_choice_ignores_pointing():
    assert ctl("choice").step([], [hand_at(0.2, "Left"), hand_at(0.8)]) == []


# -- trick cards and discarding ---------------------------------------------------------------------------

def card_x(slot, n):
    lo, hi = Config().card_aim_range
    return lo + (hi - lo) * (slot + 0.5) / n


def test_cards_left_palm_picks_card_and_left_fist_uses_it():
    m = ctl("cards", cards=4)
    assert m.step([], [hand_at(card_x(2, 4), "Left", pose="open")]) == [Command("mod", "card 2")]
    assert m.labels == ["第 3 张卡"]
    assert m.step([], [hand_at(card_x(2, 4) + 0.01, "Left", pose="open")]) == []
    assert m.step([], [hand_at(card_x(0, 4), "Left", pose="open")]) == [Command("mod", "card 0")]
    assert m.step([ev("grab", "Left")], []) == [Command("mod", "press card 0")]
    assert m.labels == ["用第 1 张卡"]


def test_cards_left_snap_only_hints():
    m = ctl("cards", cards=4)
    assert m.step([ev("snap", "Left")], []) == []
    assert m.labels == ["用卡要左手张掌后握拳"]


def test_cards_right_snap_only_presses_start():
    # no confirm key: the mod presses the right-hand button only after checking it has the focus, so the card
    # the left hand picked can never be played by the right hand
    m = ctl("cards", cards=4)
    m.step([], [hand_at(card_x(1, 4), "Left", pose="open")])
    assert m.step([ev("snap", "Right")], []) == [Command("mod", "press right")]
    assert m.labels == ["开始"]


def test_cards_fist_without_aiming_uses_the_focused_card():
    assert ctl("cards", cards=3).step([ev("grab", "Left")], []) == [Command("mod", "press card")]


def test_cards_right_grab_does_not_play_a_card():
    m = ctl("cards", cards=4)
    assert m.step([ev("grab", "Right")], []) == []
    assert m.labels == ["右手只负责开始（打响指）"]


def test_cards_left_hand_aims_facing_any_way_but_not_while_closing():
    m = ctl("cards", cards=4)
    assert m.step([], [hand_at(card_x(1, 4), "Left", pose="sideways")]) == [Command("mod", "card 1")]
    assert m.step([], [hand_at(card_x(3, 4), "Left", pose="half")]) == [Command("mod", "card 3")]
    assert m.step([], [hand_at(card_x(0, 4), "Left", pose="grip")]) == []  # closing: the pick stays


def test_cards_ignore_pointing_right_palm_right_grab_and_wags():
    m = ctl("cards", cards=4)
    assert m.step([], [hand_at(card_x(1, 4), "Left")]) == []  # index finger no longer aims
    assert m.step([], [hand_at(card_x(1, 4), "Right", pose="open")]) == []
    assert m.step([ev("wag", "Left"), ev("wag", "Right")], []) == []


def test_card_count_change_aims_again():
    m = ctl("cards", cards=4)
    m.step([], [hand_at(card_x(3, 4), "Left", pose="open")])
    m.set_mode("cards", True, 3)  # a card was used
    assert m.card is None
    assert m.step([], [hand_at(card_x(3, 4), "Left", pose="open")]) == [Command("mod", "card 2")]


def test_discard_labels():
    m = ctl("discard", cards=5)
    m.step([], [hand_at(card_x(4, 5), "Left", pose="open")])
    m.step([ev("grab", "Left")], [])
    assert m.labels == ["勾选第 5 张卡"]
    m.step([ev("snap", "Right")], [])
    assert m.labels == ["弃牌"]


def test_aim_overlay_follows_the_screen():
    assert ctl("cards", cards=4).aim_overlay() == (Config().card_aim_range, 4, None)
    assert ctl("glass").aim_overlay() == (Config().glass_aim_range, 3, None)
    assert ctl("choice").aim_overlay() is None


# -- glass ---------------------------------------------------------------------------------------------------

def palm_at(x, label="Right"):
    return hand_at(x, label, pose="open")


def glass_x(slot):
    lo, hi = Config().glass_aim_range
    return lo + (hi - lo) * (slot + 0.5) / 3


def test_glass_slots_are_in_the_right_half_and_cards_in_the_left_half():
    assert Config().glass_aim_range[0] >= 0.5 and Config().card_aim_range[1] <= 0.5


def test_glass_aim_picks_thirds_and_only_sends_changes():
    m = ctl("glass")
    assert m.step([], [palm_at(glass_x(0))]) == [Command("mod", "glass 0")]
    assert m.step([], [palm_at(glass_x(0) + 0.01)]) == []
    assert m.step([], [palm_at(glass_x(1))]) == [Command("mod", "glass 1")]
    assert m.step([], [palm_at(glass_x(2))]) == [Command("mod", "glass 2")]
    assert m.labels == ["指向右杯"]


def test_glass_aim_needs_the_right_hand_not_closed():
    m = ctl("glass")
    assert m.step([], [hand_at(0.2)]) == []  # a pointing finger is mostly a closed hand
    assert m.step([], [hand_at(0.2, pose="fist")]) == []
    assert m.step([], [palm_at(0.2, "Left")]) == []
    assert m.zone is None


def test_glass_right_hand_aims_facing_any_way():
    # palm towards the player, fingers sideways: not the "open" pose, still aims
    m = ctl("glass")
    assert m.step([], [hand_at(glass_x(2), pose="sideways")]) == [Command("mod", "glass 2")]
    assert m.step([], [hand_at(glass_x(1), pose="half")]) == [Command("mod", "glass 1")]


def test_glass_border_has_hysteresis():
    m = ctl("glass")
    lo, hi = Config().glass_aim_range
    border = lo + (hi - lo) / 3
    m.step([], [palm_at(border - 0.02)])
    assert m.zone == 0
    assert m.step([], [palm_at(border + 0.02)]) == []
    assert m.step([], [palm_at(border + 0.06)]) == [Command("mod", "glass 1")]


def test_glass_right_grab_takes_the_aimed_glass():
    m = ctl("glass")
    m.step([], [palm_at(glass_x(2))])
    assert m.step([ev("grab", "Right")], []) == [Command("mod", "glass 2"), Command("key", "confirm", D)]
    assert m.labels == ["选定右杯"]


def test_glass_grab_without_aiming_takes_the_highlighted_glass():
    assert ctl("glass").step([ev("grab", "Right")], []) == [Command("key", "confirm")]


def test_glass_left_wag_goes_back_and_snaps_or_left_grab_do_nothing():
    m = ctl("glass")
    assert m.step([ev("wag", "Left")], []) == [Command("mod", "cancel")]
    assert m.step([ev("snap", "Left"), ev("snap", "Right"), ev("grab", "Left")], []) == []


def test_grab_does_nothing_outside_the_glass_screen():
    for mode in ("choice", "other"):
        assert ctl(mode, cards=3).step([ev("grab", "Right")], []) == []


def test_leaving_glass_screen_forgets_the_aim():
    m = ctl("glass")
    m.step([], [palm_at(glass_x(2))])
    m.set_mode("cards", True)
    m.set_mode("glass", True)
    assert m.zone is None


# -- other screens --------------------------------------------------------------------------------------------

def test_other_screens_in_match_use_plain_keys():
    m = ctl("other")
    assert m.step([ev("snap", "Left")], []) == [Command("key", "confirm")]
    assert m.step([ev("wag", "Left")], []) == [Command("key", "back")]


def test_nothing_is_sent_outside_a_match():
    m = ctl("other", in_match=False)
    assert m.step([ev("snap"), ev("wag", "Left")], []) == []
    m = ctl("menu", in_match=False)
    assert m.step([ev("snap")], []) == []


def test_mod_offline_sends_nothing():
    m = MatchController(Config())
    m.set_mode(None)
    assert m.step([ev("snap"), ev("wag", "Left")], [hand_at(0.2)]) == []
