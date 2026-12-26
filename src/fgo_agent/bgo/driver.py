"""Guarded, program-owned actions for the deterministic BGO state machine."""

from __future__ import annotations

import json
from pathlib import Path
import time
from typing import Any

import cv2
import numpy as np

from .registry import ScreenMatch, ScreenRegistry, default_registry
from .state_machine import ActionCandidate, BgoStateMachine


class PreconditionError(RuntimeError):
    pass


def write_png(path: Path, image: np.ndarray) -> None:
    # cv2.imwrite silently fails on this project's Chinese path (Windows).
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, data = cv2.imencode(".png", image)
    if not ok:
        raise RuntimeError("png encode failed")
    path.write_bytes(data.tobytes())


def _state_json(match: ScreenMatch) -> dict[str, Any]:
    return {
        "screen_id": match.screen_id,
        "ambiguous": match.ambiguous,
        "scores": {name: round(a.score, 4) for name, a in match.anchors.items()},
        "centers": {name: list(a.center) for name, a in match.anchors.items() if a.passed},
    }


class BgoDriver:
    """One-step observer/executor.

    Deliberately no automatic retries or coordinate guesses: if the precondition
    does not hold or the post-state is unknown, stop and return/log that fact.
    """

    def __init__(self, registry: ScreenRegistry | None = None, device=None,
                 clock=time.time, sleep=time.sleep) -> None:
        self.registry = registry or default_registry()
        self.sm = BgoStateMachine(self.registry)
        if device is None:
            from ..device import Device
            device = Device()
        self.device = device
        self.clock = clock
        self.sleep = sleep

    def observe(self) -> tuple[np.ndarray, ScreenMatch]:
        image = self.device.screenshot()
        return image, self.registry.classify(image)

    def plan(self, action_id: str) -> tuple[np.ndarray, ScreenMatch, ActionCandidate]:
        image, match = self.observe()
        candidates = self.sm.candidate_actions(match)
        chosen = [c for c in candidates if c.action_id == action_id]
        if len(chosen) != 1:
            raise PreconditionError(
                f"action {action_id!r} not allowed on screen {match.screen_id!r}; "
                f"allowed={[c.action_id for c in candidates]}"
            )
        return image, match, chosen[0]

    def perform(self, action_id: str, out_dir: Path, timeout: float = 4.0,
                poll: float = 0.4, settle_after_change: float = 1.2) -> dict[str, Any]:
        out_dir = Path(out_dir)
        before_image, before, candidate = self.plan(action_id)
        write_png(out_dir / "before.png", before_image)
        h, w = before_image.shape[:2]
        started = self.clock()
        if candidate.kind == "tap":
            x, y = candidate.center
            if not (0 <= x < w and 0 <= y < h):
                raise PreconditionError(f"candidate center {candidate.center} outside {w}x{h}")
            self.device.tap(x, y)  # exactly one tap
        elif candidate.kind == "swipe":
            x1, y1 = candidate.start
            x2, y2 = candidate.end
            if not (0 <= x1 < w and 0 <= y1 < h and 0 <= x2 < w and 0 <= y2 < h):
                raise PreconditionError(f"swipe {candidate.start}->{candidate.end} outside {w}x{h}")
            self.device.swipe(x1, y1, x2, y2, candidate.duration_ms)  # exactly one swipe
        elif candidate.kind == "back":
            self.device.back()  # exactly one system Back
        else:
            raise PreconditionError(f"unknown candidate kind: {candidate.kind}")
        after_image = before_image
        after = before
        elapsed = 0.0
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.sleep(poll)
            after_image, after = self.observe()
            elapsed = round(self.clock() - started, 3)
            if after.screen_id != before.screen_id:
                break
        if after.screen_id != before.screen_id and settle_after_change:
            # Let a loading/transition frame settle before taking the evidence shot.
            self.sleep(settle_after_change)
            after_image, after = self.observe()
            elapsed = round(self.clock() - started, 3)
        write_png(out_dir / "after.png", after_image)
        record = {
            "action_id": action_id,
            "kind": candidate.kind,
            "center": list(candidate.center) if candidate.center else None,
            "anchor": candidate.anchor,
            "start": list(candidate.start) if candidate.start else None,
            "end": list(candidate.end) if candidate.end else None,
            "duration_ms": candidate.duration_ms if candidate.kind == "swipe" else None,
            "pre": _state_json(before),
            "post": _state_json(after),
            "elapsed_s": elapsed,
            "changed": after.screen_id != before.screen_id,
        }
        (out_dir / "record.json").write_text(json.dumps(record, ensure_ascii=False, indent=2),
                                             encoding="utf-8")
        return record
