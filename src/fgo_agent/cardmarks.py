"""Which command cards carry the support's "+SUPPORT" label, read straight from the screenshot.

FGA's parser looks for the label's left end ("+SU", support.png), which the row of buff icons
above a card often covers; its owner field is then wrong for the support's cards. Checking the
right end ("PPORT", cut from a real card screen) as well catches most of those. Regions are
FGA's AttackScreenLocations.supportCheckRegion, scaled to the 1280x720 screenshot.
"""

from functools import cache
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
CARD_X = (-985, -470, 41, 554, 1068)  # FGA's affinityRegion x per card, from the screen centre at 2560 wide
THRESHOLD = 0.8


@cache
def _templates() -> list[np.ndarray]:
    paths = [
        ROOT / "vendor/FGA/app/src/main/assets/Jp/support.png",
        Path(__file__).with_name("assets") / "support_port.png",
        # BGO shows "+助战" instead of the JP/EN label; crop from a real CN card screen.
        Path(__file__).with_name("assets") / "support_cn.png",
    ]
    out: list[np.ndarray] = []
    for path in paths:
        if not path.is_file():
            continue
        tpl = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        if tpl is not None and tpl.size > 0:
            out.append(tpl)
    return out


def support_cards(screen: np.ndarray) -> list[bool]:
    """For cards 1-5 on the card screen: does it carry the support label?"""
    templates = _templates()
    if not templates:
        return [False] * len(CARD_X)
    if screen.shape[:2] != (720, 1280):
        screen = cv2.resize(screen, (1280, 720), interpolation=cv2.INTER_AREA)
    if screen.ndim == 3:
        screen = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    marks = []
    for x in CARD_X:
        left = (1280 + x - 50) // 2
        region = screen[345:475, left:left + 125]
        marks.append(any(
            t.shape[0] <= region.shape[0] and t.shape[1] <= region.shape[1]
            and float(cv2.matchTemplate(region, t, cv2.TM_CCOEFF_NORMED).max()) >= THRESHOLD
            for t in templates
        ))
    return marks
