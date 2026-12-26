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


def scale_point(pt: tuple[int, int], width: int, height: int) -> tuple[int, int]:
    """Scale a 1920x1080 reference coordinate onto the active screenshot size."""
    if width <= 0 or height <= 0 or (width == REF_W and height == REF_H):
        return int(pt[0]), int(pt[1])
    return max(0, min(width - 1, round(pt[0] * width / REF_W))), max(0, min(height - 1, round(pt[1] * height / REF_H)))


def tab_center(cls: str, width: int = REF_W, height: int = REF_H) -> tuple[int, int]:
    return scale_point(CLASS_TAB_CENTERS.get(cls, CLASS_TAB_CENTERS["all"]), width, height)


def refresh_center(width: int = REF_W, height: int = REF_H) -> tuple[int, int]:
    return scale_point(LIST_REFRESH_CENTER, width, height)


def _norm(s) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(s))).casefold()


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
        if q and (q in _norm(s.get("name", "")) or q == str(s.get("collectionNo", ""))):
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
