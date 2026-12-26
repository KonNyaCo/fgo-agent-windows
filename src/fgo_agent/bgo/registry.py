"""Small, deterministic screen registry over cropped BGO anchors.

The upstream FGA bridge reports ``screen=unknown`` for BGO menus it does not
model (for example the Grand Duel quest list).  We therefore keep a separate,
testable registry of the menus that this program actually drives.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG = BASE_DIR / "screens.json"


def imread_unicode(path: str | Path) -> np.ndarray:
    """cv2.imread cannot open this project's Chinese path on Windows."""
    data = np.fromfile(str(path), dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if image is None:
        raise FileNotFoundError(f"cannot decode image: {path}")
    return image


@dataclass(frozen=True)
class AnchorResult:
    name: str
    score: float
    center: tuple[int, int]
    passed: bool


@dataclass(frozen=True)
class ScreenMatch:
    """A classification result.

    ``anchors`` belongs to the chosen screen only.  If no unique screen matched,
    it is empty and the caller should treat the state as unknown.
    """

    screen_id: str | None
    ambiguous: bool
    anchors: dict[str, AnchorResult] = field(default_factory=dict)
    candidates: tuple[str, ...] = ()
    all_scores: dict[str, dict[str, float]] = field(default_factory=dict)

    def center(self, anchor: str) -> tuple[int, int] | None:
        hit = self.anchors.get(anchor)
        return hit.center if hit and hit.passed else None


class ScreenRegistry:
    def __init__(self, config_path: str | Path = DEFAULT_CONFIG) -> None:
        self.config_path = Path(config_path)
        config: dict[str, Any] = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.reference_resolution = tuple(config["reference_resolution"])
        self.screens: list[dict[str, Any]] = []
        for spec in config["screens"]:
            for name, anchor in list(spec["anchors"].items()):
                path = self.config_path.parent / anchor["template"]
                image = imread_unicode(path)
                gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
                anchor = dict(anchor)
                anchor["_gray"] = gray
                anchor["_shape"] = image.shape[:2]
                spec["anchors"][name] = anchor
            self.screens.append(spec)

    def classify(self, image: np.ndarray) -> ScreenMatch:
        expected_shape = (self.reference_resolution[1], self.reference_resolution[0])
        if image.shape[:2] != expected_shape:
            raise ValueError(
                f"expected screenshot shape {expected_shape} (height, width), got {image.shape[:2]}"
            )
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        all_scores: dict[str, dict[str, float]] = {}
        selected: tuple[dict[str, Any], dict[str, AnchorResult]] | None = None
        candidates: list[str] = []

        for screen in self.screens:
            results: dict[str, AnchorResult] = {}
            for name, anchor in screen["anchors"].items():
                template = anchor["_gray"]
                roi = anchor.get("roi")
                x0 = y0 = 0
                region = gray
                if roi:
                    x0, y0, x1, y1 = roi
                    region = gray[y0:y1, x0:x1]
                scores = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
                _, max_value, _, max_loc = cv2.minMaxLoc(scores)
                center = (
                    x0 + max_loc[0] + template.shape[1] // 2,
                    y0 + max_loc[1] + template.shape[0] // 2,
                )
                passed = float(max_value) >= float(anchor["threshold"])
                results[name] = AnchorResult(name, float(max_value), center, passed)
            all_scores[screen["id"]] = {
                name: round(i.score, 4) for name, i in results.items()
            }
            required = screen.get("required_anchors", list(results))
            if all(results[name].passed for name in required):
                candidates.append(screen["id"])
                selected = (screen, results)

        if len(candidates) == 1 and selected is not None:
            return ScreenMatch(
                screen_id=candidates[0], ambiguous=False,
                anchors=selected[1], candidates=tuple(candidates), all_scores=all_scores,
            )
        return ScreenMatch(
            screen_id=None, ambiguous=len(candidates) > 1,
            candidates=tuple(candidates), all_scores=all_scores,
        )


@lru_cache(maxsize=1)
def default_registry() -> ScreenRegistry:
    return ScreenRegistry()
