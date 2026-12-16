"""Record raw tracker output to JSON Lines and replay it, so recognition can be tuned without a camera."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Iterator

from .hand import Hand


class Recorder:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._f = path.open("w", encoding="utf-8")

    def write(self, t: float, hands: list[Hand], width: int, height: int) -> None:
        self._f.write(json.dumps({"t": round(t, 4), "w": width, "h": height, "hands": [h.to_json() for h in hands]}) + "\n")

    def close(self) -> None:
        self._f.close()


def replay(path: Path) -> Iterator[tuple[float, list[Hand], int, int]]:
    with path.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                d = json.loads(line)
                yield d["t"], [Hand.from_json(h) for h in d["hands"]], d["w"], d["h"]
