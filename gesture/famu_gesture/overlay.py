"""Preview window: camera image, hand skeletons, recognised poses, fired actions and link status."""
from __future__ import annotations

import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .gestures import Event, GestureEngine
from .hand import CONNECTIONS, HandFeatures

WINDOW = "FamuGesture"

ACTION_LABELS = {"snap": "响指", "wag": "摇食指", "grab": "抓取"}
POSE_LABELS = {"open": "张开", "fist": "握拳", "point": "指向", "victory": "V 字", "other": "—", "none": "…"}
HAND_LABELS = {"Left": "左手", "Right": "右手"}
SCREEN_LABELS = {"choice": "左右手二选一", "cards": "选诡计卡", "discard": "弃牌", "glass": "选杯", "menu": "菜单",
                 "other": "对局其他", "generic": "普通按键"}
HAND_COLORS = {"Left": (255, 170, 60), "Right": (60, 170, 255)}  # BGR

_FONT_CANDIDATES = ["msyh.ttc", "msyhbd.ttc", "YuGothM.ttc", "simhei.ttf", "meiryo.ttc", "segoeui.ttf"]


def _load_font(size: int):
    fonts = Path("C:/Windows/Fonts")
    for name in _FONT_CANDIDATES:
        p = fonts / name
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size)
            except OSError:
                continue
    return ImageFont.load_default()


class Overlay:
    def __init__(self, topmost: bool = True, size: tuple[int, int] = (560, 420)):
        cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
        cv2.resizeWindow(WINDOW, *size)
        if topmost:
            cv2.setWindowProperty(WINDOW, cv2.WND_PROP_TOPMOST, 1)
        self.font = _load_font(18)
        self.font_big = _load_font(40)
        self._events: list[tuple[float, str]] = []
        self._fps = 0.0
        self._last = time.monotonic()

    def add_events(self, events: list[Event], labels: list[str] | None = None) -> None:
        """Show what happened: in a match the controller's labels (e.g. 选左手), otherwise the raw actions."""
        now = time.monotonic()
        texts = labels if labels is not None else [ACTION_LABELS.get(e.action, e.action) for e in events]
        self._events += [(now, t) for t in texts]
        self._events = [(t, e) for t, e in self._events if now - t < 2.5][-4:]

    def draw(self, frame: np.ndarray | None, size: tuple[int, int], feats: list[HandFeatures], engine: GestureEngine,
             status: dict[str, str], paused: bool) -> None:
        now = time.monotonic()
        self._fps = 0.9 * self._fps + 0.1 / max(now - self._last, 1e-3)
        self._last = now
        w, h = size
        img = (frame * 0.55).astype(np.uint8) if frame is not None else np.zeros((h, w, 3), np.uint8)

        aim = status.get("aim")
        if aim:
            (lo, hi), n, zone = aim
            xs = [int((lo + (hi - lo) * k / n) * w) for k in range(n + 1)]
            if zone is not None:
                overlay = img.copy()
                cv2.rectangle(overlay, (xs[zone], 26), (xs[zone + 1], h - 24), (60, 60, 200), -1)
                img = cv2.addWeighted(overlay, 0.35, img, 0.65, 0)
            for x in xs:
                cv2.line(img, (x, 26), (x, h - 24), (120, 120, 220), 1, cv2.LINE_AA)

        for f in feats:
            color = HAND_COLORS.get(f.label, (200, 200, 200))
            pts = (f.image[:, :2] * [w, h]).astype(int)
            for a, b in CONNECTIONS:
                cv2.line(img, tuple(pts[a]), tuple(pts[b]), color, 2, cv2.LINE_AA)
            for p in pts:
                cv2.circle(img, tuple(p), 3, (255, 255, 255), -1, cv2.LINE_AA)

        pil = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        d = ImageDraw.Draw(pil)
        for f in feats:
            st = engine.hands.get(f.label)
            pose = POSE_LABELS.get(st.pose if st else f.pose, f.pose)
            extra = " · 响指就绪" if st and st.snap_loaded else ""
            x, y = (f.image[0, :2] * [w, h]).astype(int)
            col = HAND_COLORS.get(f.label, (200, 200, 200))
            d.text((x - 30, min(y + 10, h - 24)), f"{HAND_LABELS.get(f.label, f.label)} {pose}{extra}",
                   font=self.font, fill=(col[2], col[1], col[0]))

        game = "已连接" if status.get("game") else "未找到"
        mod = "在线" if status.get("mod") else "未装/未启动"
        out = "暂停" if paused else "开"
        d.rectangle((0, 0, w, 26), fill=(0, 0, 0))
        mode = status.get("mode") or "generic"
        screen = SCREEN_LABELS.get(mode, mode)
        if mode not in ("choice", "cards", "discard", "glass") and not status.get("in_match"):
            screen = "对局外（不发按键）"
        d.text((8, 3), f"游戏 {game}   mod {mod}   画面 {screen}   输出 {out}   {self._fps:4.1f} fps", font=self.font,
               fill=(230, 230, 230))
        d.rectangle((0, h - 24, w, h), fill=(0, 0, 0))
        d.text((8, h - 22), "P 暂停/恢复输出   R 录制   Q 退出", font=self.font, fill=(160, 160, 160))

        y = 40
        for t, text in reversed(self._events):
            alpha = max(0.0, 1.0 - (now - t) / 2.5)
            shade = int(255 * alpha)
            d.text((w - 230, y), text, font=self.font_big, fill=(shade, shade // 2 + 80, 90))
            y += 48
        if status.get("recording"):
            d.ellipse((w - 26, 34, w - 12, 48), fill=(230, 40, 40))

        cv2.imshow(WINDOW, cv2.cvtColor(np.asarray(pil), cv2.COLOR_RGB2BGR))

    def poll_key(self) -> int:
        return cv2.waitKey(1) & 0xFF

    def closed(self) -> bool:
        try:
            return cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1
        except cv2.error:
            return True

    def close(self) -> None:
        cv2.destroyAllWindows()
