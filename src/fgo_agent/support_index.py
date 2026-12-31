"""Criteria-based support index (助战不锁定好友名).

A support template is a cropped row from the support list plus its verified stats:
servant / CE / level / skill levels / NP level. friend is stored for the log only and never
used as a filter. select_support() scans and clicks matching rows instead of asking the model
to swipe and read every row.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import unicodedata
from pathlib import Path

import cv2
import numpy as np

from . import index_store

INDEX_DIR = index_store.INDEX_DIR
FILE = INDEX_DIR / "supports.json"
IMG_DIR = INDEX_DIR / "templates" / "supports"
_lock = threading.Lock()

# Reference 1920x1080 support-list top bar (scaled dynamically when resolution differs).
# Order: recommend, saber, archer, lancer, rider, caster, assassin, berserker, extra, all
REF_W, REF_H = 1920, 1080
CLASS_TAB_CENTERS = {
    "recommend": (145, 180), "saber": (250, 180), "archer": (355, 180),
    "lancer": (465, 180), "rider": (575, 180), "caster": (680, 180),
    "assassin": (790, 180), "berserker": (900, 180), "extra": (995, 180),
    "all": (1070, 180),
}
LIST_REFRESH_CENTER = (1390, 180)
REFRESH_BUTTON_TEMPLATE = "support_refresh_button"
REFRESH_CONFIRM_BUTTON_TEMPLATE = "support_refresh_confirm_yes"

# Atlas data keeps servant names in English and Japanese.  Saved plans may use
# simplified Chinese names, so normalize the small set of traditional forms
# that commonly appears in those names before comparing labels.
_TRADITIONAL_TO_SIMPLIFIED = str.maketrans({
    "蘆": "芦", "満": "满", "亞": "亚", "爾": "尔", "術": "术",
    "騎": "骑", "劍": "剑", "槍": "枪", "殺": "杀", "靈": "灵",
    "氣": "气", "聖": "圣", "寶": "宝", "貝": "贝", "與": "与",
    "後": "后", "來": "来", "這": "这", "個": "个", "們": "们",
    "對": "对", "為": "为", "將": "将", "無": "无", "從": "从",
    "實": "实", "內": "内", "號": "号", "開": "开", "閉": "闭",
    "長": "长", "國": "国", "馬": "马", "鳥": "鸟", "魚": "鱼",
    "貓": "猫", "櫻": "樱", "華": "华", "麗": "丽", "萬": "万",
    "澤": "泽", "葉": "叶", "豐": "丰", "遠": "远", "門": "门",
    "間": "间", "陽": "阳", "陰": "阴", "島": "岛", "關": "关",
    "學": "学", "體": "体", "發": "发",
})


def scale_point(pt: tuple[int, int], width: int, height: int) -> tuple[int, int]:
    """Scale a 1920x1080 reference coordinate onto the active screenshot size."""
    if width <= 0 or height <= 0 or (width == REF_W and height == REF_H):
        return int(pt[0]), int(pt[1])
    return max(0, min(width - 1, round(pt[0] * width / REF_W))), max(0, min(height - 1, round(pt[1] * height / REF_H)))


def tab_center(cls: str, width: int = REF_W, height: int = REF_H) -> tuple[int, int]:
    return scale_point(CLASS_TAB_CENTERS.get(cls, CLASS_TAB_CENTERS["all"]), width, height)


# The support top bar marks the active class with a glowing border around its
# tab.  A tap sent while the page is still loading can be swallowed, so after
# tapping we compare this small region to see whether the selection really
# moved.  These helpers only read pixels: they never click and never accept a
# support row (the strict route match remains the only authority for that).
TAB_STRIP_BOUNDS = (0.0, 0.102, 0.583, 0.231)
TAB_TILE_HALF = (60, 60)


def tab_strip(image: np.ndarray) -> np.ndarray:
    """Return the class-tab row of a support screenshot."""
    h, w = image.shape[:2]
    x0, y0, x1, y1 = TAB_STRIP_BOUNDS
    return image[int(h * y0):int(h * y1), int(w * x0):int(w * x1)]


def tab_tile(image: np.ndarray, cls: str) -> np.ndarray:
    """Return the crop around one class tab (scaled to the active resolution)."""
    h, w = image.shape[:2]
    cx, cy = tab_center(cls, w, h)
    hw = max(8, round(TAB_TILE_HALF[0] * w / REF_W))
    hh = max(8, round(TAB_TILE_HALF[1] * h / REF_H))
    return image[max(0, cy - hh):min(h, cy + hh), max(0, cx - hw):min(w, cx + hw)]


def tab_tile_selected_score(image: np.ndarray, cls: str) -> float:
    """Score the blue selection border around one class tab.

    The game animates the border brightness. A color-margin score over the
    diamond ring is stable across that animation and separates the selected
    tab from the grey inactive tabs.
    """
    tile = tab_tile(image, cls)
    if tile.size == 0:
        return 0.0
    height, width = tile.shape[:2]
    yy, xx = np.ogrid[:height, :width]
    distance = np.abs(xx - width / 2.0) + np.abs(yy - height / 2.0)
    radius = min(height, width)
    ring = ((distance >= radius * 0.29) & (distance < radius * 0.48)
            & (xx < width * 0.80))
    bgr = tile.astype(np.int16)
    blue_margin = bgr[:, :, 0] - bgr[:, :, 2]
    if not ring.any():
        return 0.0
    return float((blue_margin[ring] > 100).mean())


def tab_tile_selected(image: np.ndarray, cls: str) -> bool:
    """Return whether the selected blue border is visible on ``cls``."""
    return tab_tile_selected_score(image, cls) >= 0.08


def selected_tab(image: np.ndarray) -> str | None:
    """Return the strongest visibly selected class tab, if one is reliable."""
    scores = {cls: tab_tile_selected_score(image, cls) for cls in CLASS_TAB_CENTERS}
    cls, score = max(scores.items(), key=lambda item: item[1])
    return cls if score >= 0.08 else None


def _frames_similar(a: np.ndarray, b: np.ndarray, corr: float, l1: float) -> bool:
    if a is None or b is None or a.shape != b.shape or a.size == 0:
        return False
    if float(a.std()) < 10 or float(b.std()) < 10:
        return False
    af, bf = a.astype(np.float32), b.astype(np.float32)
    if float(np.abs(af - bf).mean()) >= l1:
        return False
    score = cv2.matchTemplate(af, bf, cv2.TM_CCOEFF_NORMED)[0, 0]
    return bool(float(score) >= corr)


def tab_strip_stable(before: np.ndarray, after: np.ndarray) -> bool:
    """True when two screenshots show the same, non-blank class-tab row."""
    return _frames_similar(tab_strip(before), tab_strip(after), 0.975, 10.0)


def tab_tile_changed(before: np.ndarray, after: np.ndarray, cls: str) -> bool:
    """True when the selection border visibly moved to the ``cls`` tab."""
    return selected_tab(before) != selected_tab(after) and tab_tile_selected(after, cls)


def tab_tile_stable(expected_tile: np.ndarray, image: np.ndarray, cls: str) -> bool:
    """True when ``image`` still shows the same selected-class tab as expected."""
    return tab_tile_selected(image, cls)


# The scrollable support list below the class tabs.  After a refresh the top
# bar can settle before the list has finished redrawing, so the caller waits
# for this region to stop changing too.
LIST_REGION_BOUNDS = (0.0, 0.23, 1.0, 0.97)


def list_region(image: np.ndarray) -> np.ndarray:
    h, w = image.shape[:2]
    x0, y0, x1, y1 = LIST_REGION_BOUNDS
    return image[int(h * y0):int(h * y1), int(w * x0):int(w * x1)]


def page_stable(before: np.ndarray, after: np.ndarray) -> bool:
    """True when the support-list area is unchanged between two screenshots."""
    return _frames_similar(list_region(before), list_region(after), 0.99, 5.0)


def refresh_center(width: int = REF_W, height: int = REF_H) -> tuple[int, int]:
    return scale_point(LIST_REFRESH_CENTER, width, height)


def refresh_button_match(image: np.ndarray) -> dict:
    """Match the learned support-list refresh button on a native-resolution screenshot.

    The first run records this button as a ``screen`` template.  A static reference
    coordinate is returned as a hint only and is never treated as a successful match.
    """
    from . import template_index
    match = template_index.find("screen", REFRESH_BUTTON_TEMPLATE, image)
    if not match.get("found"):
        H, W = image.shape[:2]
        match = dict(match)
        match["learning_required"] = True
        match["reference_center"] = list(refresh_center(W, H))
        match["template_name"] = REFRESH_BUTTON_TEMPLATE
    return match


def refresh_confirm_match(image: np.ndarray) -> dict:
    """Match the learned confirmation button shown after a list refresh tap."""
    from . import template_index
    match = template_index.find("screen", REFRESH_CONFIRM_BUTTON_TEMPLATE, image)
    if not match.get("found"):
        H, W = image.shape[:2]
        match = dict(match)
        match["learning_required"] = True
        # The center is a hint only. The caller must record the actual button crop first.
        match["reference_center"] = [round(W * 0.66), round(H * 0.78)]
        match["template_name"] = REFRESH_CONFIRM_BUTTON_TEMPLATE
    return match


def _norm(s) -> str:
    value = unicodedata.normalize("NFKC", str(s)).translate(_TRADITIONAL_TO_SIMPLIFIED)
    return re.sub(r"\s+", "", value).casefold()


def _load():
    try:
        d = json.loads(FILE.read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("supports"), list):
            return d
    except (OSError, json.JSONDecodeError):
        pass
    return {"version": 1, "supports": []}


def _save(doc):
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, FILE)


def record(image: np.ndarray, x: int, y: int, w: int, h: int, servant: str, level: int,
           skills: list[int], np_level: int = 0, ce: str = "", friend: str = "",
           threshold: float = 0.82) -> dict:
    H, W = image.shape[:2]
    x, y, w, h = int(x), int(y), int(w), int(h)
    if x < 0 or y < 0 or w <= 8 or h <= 8 or x + w > W or y + h > H:
        raise ValueError(f"crop out of bounds for screenshot {W}x{H}: {x},{y},{w},{h}")
    skills = [int(v) for v in (skills or [])]
    key = "|".join([_norm(servant), _norm(ce), str(int(level)), ",".join(map(str, skills)),
                    str(int(np_level)), _norm(friend)])
    eid = "support-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    crop = image[y:y + h, x:x + w]
    ok, enc = cv2.imencode(".png", crop)
    if not ok:
        raise ValueError("could not encode support template")
    rel = f"templates/supports/{eid}.png"
    (INDEX_DIR / rel).write_bytes(enc.tobytes())
    with _lock:
        doc = _load()
        old = next((s for s in doc["supports"] if s.get("id") == eid), None)
        if old is None:
            old = {"id": eid, "created": time.time(), "hits": 0}
            doc["supports"].append(old)
        old.update({"servant": servant, "ce": ce, "level": int(level), "skills": skills,
                    "np_level": int(np_level), "friend": friend, "template": rel,
                    "resolution": [W, H], "box": [x, y, w, h], "threshold": float(threshold),
                    "updated": time.time()})
        _save(doc)
        return dict(old)


def list_entries():
    with _lock:
        return list(_load()["supports"])


def resolve_class(servant: str) -> str | None:
    """Resolve a servant name/number to the top-bar class tab key using Atlas data."""
    from . import atlas
    q = _norm(servant)
    for s in atlas.servants():
        labels = (s.get("name", ""), s.get("originalName", ""),
                  s.get("battleName", ""), s.get("originalBattleName", ""),
                  s.get("ruby", ""))
        if q and (any(q in _norm(label) for label in labels) or
                  q == str(s.get("collectionNo", ""))):
            cls = _norm(s.get("className", ""))
            if cls in CLASS_TAB_CENTERS:
                return cls
            if cls in ("extra", "beast", "mooncancer", "alterego", "avenger", "foreigner",
                       "pretender", "grandcaster", "unbeast", "shielder"):
                return "extra"
            return "all"
    return None


def matches(entry: dict, servant: str | None, ce: str | None, level: int | None,
            skills: list[int] | None, min_np_level: int) -> bool:
    q = _norm(servant or "")
    name = _norm(entry.get("servant", ""))
    if q and q not in name and name not in q:
        return False
    if ce:
        if _norm(ce) not in _norm(entry.get("ce", "")):
            return False
    if level is not None and int(entry.get("level") or 0) < int(level):
        return False
    if skills:
        req = [int(x) for x in skills]
        have = [int(x) for x in entry.get("skills") or []]
        if len(have) < len(req) or any(h < r for h, r in zip(have, req)):
            return False
    if min_np_level and int(entry.get("np_level") or 0) < int(min_np_level):
        return False
    return True


def candidates(servant: str | None = None, ce: str | None = None, level: int | None = None,
               skills: list[int] | None = None, min_np_level: int = 0) -> list[dict]:
    return [e for e in list_entries()
            if matches(e, servant, ce, level, skills, min_np_level)]


def match(entry: dict, image: np.ndarray) -> dict:
    res = entry.get("resolution")
    H, W = image.shape[:2]
    if res and list(res) != [W, H]:
        return {"found": False, "reason": f"分辨率变化 {res}->{[W,H]}"}
    tp = INDEX_DIR / str(entry.get("template"))
    if not tp.is_file():
        return {"found": False}
    tpl = cv2.imdecode(np.fromfile(str(tp), dtype=np.uint8), cv2.IMREAD_COLOR)
    if tpl is None or tpl.shape[0] > H or tpl.shape[1] > W:
        return {"found": False}
    s = cv2.matchTemplate(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY),
                          cv2.cvtColor(tpl, cv2.COLOR_BGR2GRAY), cv2.TM_CCOEFF_NORMED)
    _, mx, _, loc = cv2.minMaxLoc(s)
    th = float(entry.get("threshold") or 0.82)
    return {"found": bool(mx >= th), "score": round(float(mx), 4), "threshold": th,
            "center": [loc[0] + tpl.shape[1] // 2, loc[1] + tpl.shape[0] // 2],
            "box": [loc[0], loc[1], tpl.shape[1], tpl.shape[0]]}


def note_hit(eid: str):
    with _lock:
        doc = _load()
        for e in doc["supports"]:
            if e.get("id") == eid:
                e["hits"] = int(e.get("hits") or 0) + 1
                e["last_hit"] = time.time()
        _save(doc)
