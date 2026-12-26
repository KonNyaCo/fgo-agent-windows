"""Native-resolution screenshot template index for servants / CEs / screen states.

Index once on the device's real resolution; later match the same-resolution screenshot
directly (no per-call resampling). A name may have several views (variant), e.g. a CE's
picker card and its formation thumbnail. Tags (e.g. 羁绊礼装) can also be used as a query.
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
FILE = INDEX_DIR / "templates.json"
TEMPLATE_DIR = INDEX_DIR / "templates"
_lock = threading.Lock()


def _load() -> dict:
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("templates"), list):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {"version": 1, "templates": []}


def _save(data: dict) -> None:
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, FILE)


def _norm_text(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text))).casefold()


def _key(kind: str, name: str) -> str:
    return f"{kind}-{hashlib.sha1((kind + ':' + _norm_text(name)).encode('utf-8')).hexdigest()[:12]}"


def _id_for(kind: str, name: str, variant: str | None = None) -> str:
    key = _key(kind, name)
    if variant:
        slug = re.sub(r"[^\w-]+", "-", str(variant).strip().lower()).strip("-") or "variant"
        key += "-" + slug
    return key


def _write_entry(kind: str, name: str, crop: np.ndarray, resolution: list[int],
                 variant: str | None = None, tags: list[str] | None = None,
                 threshold: float = 0.82, box: list[int] | None = None) -> dict:
    if crop is None or crop.size == 0:
        raise ValueError("empty template image")
    tid = _id_for(kind, name, variant)
    TEMPLATE_DIR.mkdir(parents=True, exist_ok=True)
    rel = f"templates/{tid}.png"
    ok, enc = cv2.imencode(".png", crop)
    if not ok:
        raise ValueError("could not encode template")
    (INDEX_DIR / rel).write_bytes(enc.tobytes())
    with _lock:
        doc = _load()
        old = next((t for t in doc["templates"] if t.get("id") == tid), None)
        if old is None:
            old = {"id": tid, "kind": kind, "name": name, "created": time.time(), "hits": 0}
            doc["templates"].append(old)
        if tags is None:
            tags = old.get("tags") or []
        old.update({"name": name, "template": rel, "resolution": list(resolution),
                    "threshold": float(threshold), "variant": variant,
                    "tags": list(tags), "updated": time.time()})
        if box is not None:
            old["box"] = list(box)
        _save(doc)
        return dict(old)


def record(kind: str, name: str, image: np.ndarray, x: int, y: int, w: int, h: int,
           threshold: float = 0.82, variant: str | None = None,
           tags: list[str] | None = None) -> dict:
    """Record a cropped template from the current screenshot (BGR ndarray)."""
    kind = str(kind).strip().lower()
    if kind not in ("servant", "ce", "screen"):
        raise ValueError("kind must be servant, ce or screen")
    name = str(name).strip()
    if not name:
        raise ValueError("name is required")
    H, W = image.shape[:2]
    x, y, w, h = int(x), int(y), int(w), int(h)
    if x < 0 or y < 0 or w <= 8 or h <= 8 or x + w > W or y + h > H:
        raise ValueError(f"crop out of bounds for screenshot {W}x{H}: {x},{y},{w},{h}")
    crop = image[y:y + h, x:x + w]
    return _write_entry(kind, name, crop, [W, H], variant=variant, tags=tags,
                        threshold=threshold, box=[x, y, w, h])


def record_image(kind: str, name: str, crop: np.ndarray, resolution: list[int] | tuple[int, int],
                 variant: str | None = None, tags: list[str] | None = None,
                 threshold: float = 0.82, box: list[int] | None = None) -> dict:
    """Record an already-cropped image (e.g. supplied screenshots) for a full-screen resolution."""
    kind = str(kind).strip().lower()
    if kind not in ("servant", "ce", "screen"):
        raise ValueError("kind must be servant, ce or screen")
    name = str(name).strip()
    if not name:
        raise ValueError("name is required")
    return _write_entry(kind, name, crop, list(resolution), variant=variant, tags=tags,
                        threshold=threshold, box=box)


def list_templates(kind: str | None = None, tag: str | None = None) -> list[dict]:
    with _lock:
        ts = list(_load()["templates"])
    if kind:
        ts = [t for t in ts if t.get("kind") == kind]
    if tag:
        q = _norm_text(tag)
        ts = [t for t in ts if any(_norm_text(x) == q for x in (t.get("tags") or []))]
    return ts


def _candidates(kind: str, query: str) -> list[dict]:
    q = _norm_text(query)
    return [t for t in list_templates(kind)
            if _norm_text(t.get("name", "")) == q
            or any(_norm_text(x) == q for x in (t.get("tags") or []))]


def find(kind: str, name: str, image: np.ndarray) -> dict:
    """Match saved template(s) for a name OR tag. Returns the best found/score/center/reason."""
    entries = _candidates(kind, name)
    if not entries:
        return {"found": False, "reason": f"模板未建：{kind} {name!r}。请先对当前截图调用 record_template。"}
    H, W = image.shape[:2]
    mismatch = None
    best = None
    for entry in entries:
        res = entry.get("resolution")
        if res and list(res) != [W, H]:
            mismatch = mismatch or f"分辨率变化 {res} -> [{W}, {H}]；模板需重建（不自动缩放）。"
            continue
        tp = INDEX_DIR / str(entry.get("template"))
        if not tp.is_file():
            continue
        tpl = cv2.imdecode(np.fromfile(str(tp), dtype=np.uint8), cv2.IMREAD_COLOR)
        if tpl is None or tpl.shape[0] > H or tpl.shape[1] > W:
            continue
        scores = cv2.matchTemplate(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY),
                                   cv2.cvtColor(tpl, cv2.COLOR_BGR2GRAY), cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(scores)
        threshold = float(entry.get("threshold") or 0.82)
        cx, cy = loc[0] + tpl.shape[1] // 2, loc[1] + tpl.shape[0] // 2
        cand = {"found": bool(mx >= threshold), "score": round(float(mx), 4),
                "threshold": threshold, "center": [int(cx), int(cy)],
                "box": [int(loc[0]), int(loc[1]), int(tpl.shape[1]), int(tpl.shape[0])],
                "id": entry.get("id"), "name": entry.get("name"), "kind": kind,
                "variant": entry.get("variant"), "tags": entry.get("tags") or [],
                "resolution": res, "screenshot_size": [W, H]}
        if best is None or cand["score"] > best["score"]:
            best = cand
    if best is None:
        if mismatch:
            return {"found": False, "reason": mismatch}
        return {"found": False, "reason": "模板文件不存在或无法解码"}
    return best


def note_hit(kind: str, name: str, template_id: str | None = None) -> None:
    with _lock:
        doc = _load()
        q = _norm_text(name)
        for t in doc["templates"]:
            match = t.get("id") == template_id if template_id else (
                t.get("kind") == kind and (
                    _norm_text(t.get("name", "")) == q
                    or any(_norm_text(x) == q for x in (t.get("tags") or []))))
            if match:
                t["hits"] = int(t.get("hits") or 0) + 1
                t["last_hit"] = time.time()
        _save(doc)


def delete_template(
    template_id: str | None = None,
    *,
    kind: str | None = None,
    name: str | None = None,
) -> dict:
    """Remove mislabeled or stale template(s) by exact id or by (kind, name)."""
    tid = str(template_id or "").strip()
    k = str(kind or "").strip().lower()
    q = _norm_text(name) if name else ""
    if not tid and not (k and q):
        raise ValueError("provide template_id or both kind and name")
    removed: list[dict] = []
    with _lock:
        doc = _load()
        kept: list[dict] = []
        for t in doc["templates"]:
            hit = (tid and t.get("id") == tid) or (
                not tid and t.get("kind") == k and _norm_text(t.get("name", "")) == q
            )
            if hit:
                removed.append(dict(t))
                rel = t.get("template")
                if rel:
                    try:
                        p = INDEX_DIR / str(rel)
                        if p.is_file():
                            p.unlink()
                    except OSError:
                        pass
            else:
                kept.append(t)
        doc["templates"] = kept
        if removed:
            _save(doc)
    return {
        "ok": True,
        "deleted_count": len(removed),
        "deleted_ids": [r.get("id") for r in removed],
        "deleted": removed,
    }


def relabel_template(template_id: str, new_name: str) -> dict:
    """Rename a mislabeled template entry (e.g. '汇呆' -> '尼禄·新娘') and move its PNG file."""
    tid = str(template_id or "").strip()
    nname = str(new_name or "").strip()
    if not tid or not nname:
        raise ValueError("template_id and new_name are required")
    with _lock:
        doc = _load()
        target = next((t for t in doc["templates"] if t.get("id") == tid), None)
        if target is None:
            return {"ok": False, "reason": f"template not found: {tid}"}
        kind = str(target.get("kind") or "servant")
        variant = target.get("variant")
        new_id = _id_for(kind, nname, variant)
        old_rel = str(target.get("template") or "")
        new_rel = f"templates/{new_id}.png"
        if old_rel and old_rel != new_rel:
            old_path = INDEX_DIR / old_rel
            new_path = INDEX_DIR / new_rel
            if old_path.is_file():
                TEMPLATE_DIR.mkdir(parents=True, exist_ok=True)
                os.replace(old_path, new_path)
        # Drop any pre-existing entry with the same new_id so we don't duplicate
        doc["templates"] = [t for t in doc["templates"] if t.get("id") != new_id or t is target]
        target["id"] = new_id
        target["name"] = nname
        target["template"] = new_rel
        target["updated"] = time.time()
        _save(doc)
        return {"ok": True, "old_id": tid, "template": dict(target)}


def scan_screens(image: np.ndarray) -> list[dict]:
    """Return all recorded screen templates that match this screenshot (native resolution)."""
    out = []
    seen = set()
    for t in list_templates("screen"):
        name = t.get("name", "")
        if name in seen:
            continue
        seen.add(name)
        m = find("screen", name, image)
        if m.get("found"):
            out.append({"name": name, "score": m.get("score"),
                        "center": m.get("center"), "box": m.get("box")})
    return out
