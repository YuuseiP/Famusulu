"""Entry point: camera -> hand tracking -> gestures -> game."""
from __future__ import annotations

import argparse
import ctypes
import logging
import os
import sys
import time
from pathlib import Path

import cv2
import numpy as np

from . import __version__
from .config import load_config
from .gestures import GestureEngine
from .hand import compute_features
from .match import MatchController
from .output import KeySender, ModBridge, find_game_window
from .record import Recorder, replay

log = logging.getLogger("famu_gesture")


def resource_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def app_dir() -> Path:
    return Path(sys.executable).parent if getattr(sys, "frozen", False) else resource_dir()


def data_dir() -> Path:
    d = Path(os.environ.get("LOCALAPPDATA", ".")) / "FamuGesture"
    d.mkdir(parents=True, exist_ok=True)
    return d


def setup_logging(level: str) -> None:
    handlers: list[logging.Handler] = [logging.FileHandler(data_dir() / "tracker.log", mode="w", encoding="utf-8")]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s", handlers=handlers)


def single_instance() -> bool:
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\FamuGestureTracker")
    return ctypes.windll.kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS


def parse_args(argv):
    p = argparse.ArgumentParser(prog="FamuGestureTracker", description="Webcam hand gestures for PUKEY GODDESS SHOT TRICK")
    p.add_argument("--camera", type=int, help="camera index (default from config, 0)")
    p.add_argument("--config", type=Path, help="config YAML (default: famugesture.yaml next to the program)")
    p.add_argument("--no-preview", action="store_true", help="run without the in-game HUD / preview window")
    p.add_argument("--camera-preview", action="store_true",
                   help="debug: show a normal window with the camera image instead of the transparent in-game HUD")
    p.add_argument("--dry-run", action="store_true", help="recognise but do not send anything to the game")
    p.add_argument("--record", type=Path, help="record raw hand data to this .jsonl file")
    p.add_argument("--replay", type=Path, help="replay a recording instead of using the camera")
    p.add_argument("--fast", action="store_true", help="with --replay: do not pace to real time")
    p.add_argument("--exit-with-game", action="store_true", help="quit when the game closes (used by the mod)")
    p.add_argument("--self-test", nargs="?", const=Path(), type=Path, metavar="IMAGE",
                   help="load the hand model, run it once (on IMAGE or an empty frame) and exit; needs no camera")
    p.add_argument("--log-level", default="INFO")
    return p.parse_args(argv)


def self_test(image: Path, cfg) -> int:
    from .vision import HandTracker
    frame = np.zeros((720, 1280, 3), np.uint8)
    if image.name:
        frame = cv2.imdecode(np.fromfile(image, np.uint8), cv2.IMREAD_COLOR)  # cv2.imread fails on non-ASCII paths
    tracker = HandTracker(resource_dir() / "models" / "hand_landmarker.task", cfg)
    hands = tracker.detect(cv2.flip(frame, 1), 0.0)
    tracker.close()
    log.info("self-test ok: model loaded, hands found: %s", [h.label for h in hands])
    return 0


def main(argv=None) -> int:
    args = parse_args(argv)
    from .hud import make_dpi_aware
    make_dpi_aware()  # before any window or rectangle is touched
    setup_logging(args.log_level)
    log.info("FamuGestureTracker %s", __version__)
    if not args.replay and args.self_test is None and not single_instance():
        log.info("another instance is already running; exiting")
        return 0

    cfg = load_config(args.config or app_dir() / "famugesture.yaml")
    if args.camera is not None:
        cfg.camera_index = args.camera
    if args.self_test is not None:
        return self_test(args.self_test, cfg)
    engine = GestureEngine(cfg)
    match = MatchController(cfg)
    keys = KeySender(cfg.keys, cfg.key_hold_s)
    bridge = ModBridge()
    paused = args.dry_run
    recorder = Recorder(args.record) if args.record else None

    overlay = None
    if not args.no_preview and not args.camera_preview:
        try:
            from .hud import GameHud
            overlay = GameHud(find_game_window)
        except OSError as e:
            log.warning("in-game HUD unavailable (%s); using the preview window", e)
    if not args.no_preview and overlay is None:
        from .overlay import Overlay
        overlay = Overlay()

    from .vision import Camera, HandSmoother, HandTracker

    smoother = HandSmoother(cfg)
    camera = tracker = None
    if args.replay:
        source = replay(args.replay)
    else:
        camera = Camera(cfg.camera_index, cfg.width, cfg.height, cfg.fps)
        tracker = HandTracker(resource_dir() / "models" / "hand_landmarker.task", cfg)

    t0 = time.monotonic()
    seq = 0
    game_seen = False
    next_game_check = 0.0
    replay_start = None
    try:
        while True:
            frame = None
            if args.replay:
                try:
                    t, raw, w, h = next(source)
                except StopIteration:
                    break
                hands = smoother(t, raw)
                if not args.fast:
                    if replay_start is None:
                        replay_start = time.monotonic() - t
                    delay = replay_start + t - time.monotonic()
                    if delay > 0:
                        time.sleep(delay)
            else:
                seq, frame = camera.read(seq)
                if frame is None:
                    continue
                frame = cv2.flip(frame, 1)
                h, w = frame.shape[:2]
                t = time.monotonic() - t0
                raw = tracker.detect(frame, t)
                if recorder:
                    recorder.write(t, raw, w, h)
                hands = smoother(t, raw)

            feats = [compute_features(hd, w, h, cfg.finger_extended_max_bend, cfg.finger_curled_min_bend) for hd in hands]
            bridge.poll()
            if (bridge.mode or "generic") != match.mode or bridge.in_match != match.in_match:
                log.info("screen: %s, %s", bridge.mode or "generic (mod offline)", "in match" if bridge.in_match else "not in a match")
            match.set_mode(bridge.mode, bridge.in_match, bridge.cards)
            engine.set_scene(match.mode)  # before recognising: each screen watches only its own gestures
            events = engine.update(t, feats)
            commands = match.step(events, feats)

            for e in events:
                log.info("%s by %s (%s)%s", e.action, e.hand, e.detail, " [paused]" if paused else "")
            for c in commands:
                log.debug("-> %s %s%s", c.kind, c.value, f" after {c.delay:.2f}s" if c.delay else "")
                if paused:
                    continue
                if c.kind == "mod":
                    bridge.send(c.value)
                else:
                    keys.send(c.value, c.delay)

            now = time.monotonic()
            if now >= next_game_check:
                next_game_check = now + 2.0
                game_window = keys.window()
                game_seen = game_seen or bool(game_window)
                if args.exit_with_game and not game_window and (game_seen or now - t0 > 120):
                    log.info("game is gone; exiting")
                    break

            if overlay:
                overlay.add_events(events, match.labels if match.mode != "generic" else None)
                status = {"game": bool(keys.window()), "mod": bridge.connected, "recording": bool(recorder),
                          "mode": match.mode, "in_match": match.in_match, "aim": match.aim_overlay()}
                overlay.draw(frame, (w, h), feats, engine, status, paused)
                key = overlay.poll_key()
                if key in (ord("q"), ord("Q")) or overlay.closed():
                    break
                if key in (ord("p"), ord("P")):
                    paused = not paused
                    log.info("output %s", "paused" if paused else "resumed")
                if key in (ord("r"), ord("R")) and not args.replay:
                    if recorder:
                        recorder.close()
                        log.info("recording saved: %s", recorder.path)
                        recorder = None
                    else:
                        path = data_dir() / "recordings" / time.strftime("rec-%Y%m%d-%H%M%S.jsonl")
                        recorder = Recorder(path)
                        log.info("recording to %s", path)
    except KeyboardInterrupt:
        pass
    finally:
        if recorder:
            recorder.close()
        if tracker:
            tracker.close()
        if camera:
            camera.close()
        if overlay:
            overlay.close()
    log.info("bye")
    return 0
