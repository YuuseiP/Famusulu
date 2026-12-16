"""What each gesture means during a match.

The in-game mod reports which screen the match is on (its "mode"); this turns gesture events into mod commands
(move the menu focus, pick a card or a glass) and key presses (the game's own confirm / back keys). The focus is
always moved first and the key follows after a short delay, so the gesture picks its option wherever the cursor was.

Every commit copies the player's glove in the game (see gestures.py). On the two-hand screen the game plays the
"no" animation (摇食指) on the left hand and the "yes" animation (打响指) on the right hand, and the single-hand
buttons (对决, 弃牌) play "yes" on the right hand. Picking a card or a glass has no glove animation: the open palm
aims (its position across the camera frame picks the slot; left hand: card, right hand: glass) and closing that
hand into a fist takes it.

  choice   left hand wags  -> 更改 (left option)      right hand snaps -> 就是它了 / 接受 (right option)
  cards    open left palm picks the card (its part of the frame split into one slot per card)
           left hand closes into a fist -> use that card      right hand snaps -> 对决
  discard  the same, the left fist marks / unmarks the card, right snap -> 弃牌
  glass    open right hand picks the glass (left / centre / right third of the frame)
           right hand closes into a fist -> take that glass   left hand wags -> back (cancel a trick's target)
  menu / other   snap -> confirm key, left-hand wag -> back key; only while the mod says a match is running.
                 Outside a match nothing is sent.
  generic        mod offline: nothing is sent
"""
from __future__ import annotations

from dataclasses import dataclass

from .config import Config
from .gestures import Event
from .hand import HandFeatures, hand_curl

GENERIC = "generic"
MATCH_MODES = ("choice", "cards", "discard", "glass")
GLASS_NAMES = ("左杯", "中杯", "右杯")
NO_HAND = "Left"  # the hand the game wags its finger with
YES_HAND = "Right"  # the hand the game snaps with


@dataclass(frozen=True)
class Command:
    kind: str  # "mod": a line for the mod's command file; "key": an action name for KeySender
    value: str
    delay: float = 0.0  # keys only: wait this long first, so the mod has moved the focus


def _mod(line: str) -> Command:
    return Command("mod", line)


def _key(action: str, delay: float = 0.0) -> Command:
    return Command("key", action, delay)


def zone_of(x: float, n: int, current: int | None, rng: list[float], hysteresis: float) -> int:
    """Slot (0..n-1) under a hand at normalised x, with hysteresis around the borders of the current slot."""
    lo, hi = rng
    span = max(hi - lo, 1e-6)
    u = (x - lo) / span
    plain = min(max(int(u * n), 0), n - 1)
    if current is None or not 0 <= current < n:
        return plain
    h = hysteresis / span
    stay_lo = current / n - h if current > 0 else float("-inf")
    stay_hi = (current + 1) / n + h if current < n - 1 else float("inf")
    return current if stay_lo <= u < stay_hi else plain


class MatchController:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.mode = GENERIC
        self.in_match = False
        self.cards = 0  # hand cards on the card / discard screen, as the mod reports them
        self.zone: int | None = None  # glass the pointing hand is on: 0 left, 1 centre, 2 right
        self.card: int | None = None  # card slot the pointing hand is on (0 = leftmost)
        self.labels: list[str] = []  # what the last step did, for the preview window

    def set_mode(self, mode: str | None, in_match: bool = False, cards: int = 0) -> None:
        self.in_match = bool(mode) and in_match
        mode = mode or GENERIC
        if mode != self.mode:
            self.mode = mode
            self.zone = self.card = None
        if cards != self.cards:
            self.cards = cards
            self.card = None  # a card was used or discarded: aim again from where the hand is

    def aim_overlay(self) -> tuple[list[float], int, int | None] | None:
        """(frame range, slot count, current slot) for the preview window, None when nothing is aimed."""
        if self.mode == "glass":
            return self.cfg.glass_aim_range, 3, self.zone
        if self.mode in ("cards", "discard") and self.cards > 0:
            return self.cfg.card_aim_range, self.cards, self.card
        return None

    def step(self, events: list[Event], feats: list[HandFeatures]) -> list[Command]:
        self.labels = []
        out: list[Command] = []
        if self.mode == "glass":
            out += self._aim_glass(feats)
        elif self.mode in ("cards", "discard"):
            out += self._aim_card(feats)
        for e in events:
            out += self._map(e)
        return out

    # -- aiming with the index finger -------------------------------------------------------------------
    def _aiming(self, feats: list[HandFeatures], hand: str) -> HandFeatures | None:
        # any pose and palm direction moves the pick, until the hand starts closing (then the pick stays put)
        return next((f for f in feats if f.label == hand and hand_curl(f) < self.cfg.aim_max_curl), None)

    def _aim_glass(self, feats: list[HandFeatures]) -> list[Command]:
        f = self._aiming(feats, self.cfg.glass_aim_hand)
        if f is None:
            return []
        z = zone_of(float(f.pointer[0]), 3, self.zone, self.cfg.glass_aim_range, self.cfg.aim_hysteresis)
        if z == self.zone:
            return []
        self.zone = z
        self.labels.append("指向" + GLASS_NAMES[z])
        return [_mod(f"glass {z}")]

    def _aim_card(self, feats: list[HandFeatures]) -> list[Command]:
        f = self._aiming(feats, self.cfg.card_aim_hand)
        if f is None or self.cards <= 0:
            return []
        z = zone_of(float(f.pointer[0]), self.cards, self.card, self.cfg.card_aim_range, self.cfg.aim_hysteresis)
        if z == self.card:
            return []
        self.card = z
        self.labels.append(f"第 {z + 1} 张卡")
        return [_mod(f"card {z}")]

    # -- per-mode meaning of discrete gestures ------------------------------------------------------
    def _map(self, e: Event) -> list[Command]:
        a, hand, d = e.action, e.hand, self.cfg.mod_key_delay_s
        mode = self.mode

        if mode == "choice":
            if a == "wag" and hand == NO_HAND:
                self.labels.append("更改")
                return [_mod("focus left"), _key("confirm", d)]
            if a == "snap" and hand == YES_HAND:
                self.labels.append("就是它了")
                return [_mod("focus right"), _key("confirm", d)]
            if a == "wag":
                self.labels.append("更改要用左手摇食指")
            elif a == "snap":
                self.labels.append("同意要用右手打响指")
            return []

        if mode in ("cards", "discard"):
            # The mod focuses the target, checks the focus really landed there and only then selects it, so the
            # right hand can never play the card in focus and the left hand can never press 对决 / 弃牌.
            if a == "grab" and hand == self.cfg.card_aim_hand:
                which = f"第 {self.card + 1} 张" if self.card is not None else "这张"
                self.labels.append(f"勾选{which}卡" if mode == "discard" else f"用{which}卡")
                return [_mod(f"press card {self.card}" if self.card is not None else "press card")]
            if a == "snap" and hand == YES_HAND:
                self.labels.append("弃牌" if mode == "discard" else "开始")
                return [_mod("press right")]
            if a == "snap":
                self.labels.append("用卡要左手张掌后握拳")
            elif a == "grab":
                self.labels.append("右手只负责开始（打响指）")
            return []

        if mode == "glass":
            if a == "grab" and hand == self.cfg.glass_aim_hand:
                if self.zone is None:
                    self.labels.append("选定")
                    return [_key("confirm")]
                self.labels.append("选定" + GLASS_NAMES[self.zone])
                return [_mod(f"glass {self.zone}"), _key("confirm", d)]
            if a == "wag" and hand == NO_HAND:
                # the 返回 here is the trick's cancel button, which the menu's return key does not reach
                self.labels.append("返回")
                return [_mod("cancel")]
            return []

        # menu / other: plain keys, only inside a match; mod offline (generic): nothing
        if mode == GENERIC or not self.in_match:
            return []
        if a == "snap":
            self.labels.append("确认")
            return [_key("confirm")]
        if a == "wag" and hand == NO_HAND:
            self.labels.append("返回")
            return [_key("back")]
        return []
