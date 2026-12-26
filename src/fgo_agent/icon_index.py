"""Prebuilt Atlas icon index for owned servants/CEs (collectionNo -> cached image).

Downloads once into data/index/assets; offline afterwards.  These are source assets, not the
native screenshot templates used by select_servant/select_ce (those are learned from actual
picker screenshots via template_index).
"""
from __future__ import annotations
from .runtime_profile import DATA as PROFILE_DATA

import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import atlas, memory

PROJECT = Path(__file__).resolve().parents[2]
INDEX_DIR = PROFILE_DATA / "index"
ASSETS_DIR = INDEX_DIR / "assets"
MANIFEST = INDEX_DIR / "icons.json"
_UA = {"User-Agent": "Mozilla/5.0 (fgo-agent icon cache)"}


def _get_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _download(url: str, path: Path) -> bool:
    if path.is_file() and path.stat().st_size > 100:
        return True
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        req = urllib.request.Request(url, headers=_UA)
        with urllib.request.urlopen(req, timeout=10) as r:
            data = r.read()
        if len(data) < 100:
            return False
        path.write_bytes(data)
        return True
    except Exception:
        return False


def refresh_icons(force: bool = False, limit: int | None = None) -> dict:
    """Cache faces for all currently owned servants and CEs. Returns counts."""
    try:
        roster = json.loads(memory.ROSTER.read_text(encoding="utf-8"))
        ces = json.loads(memory.CES.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        roster, ces = {}, {}
    servants = {s["collectionNo"]: s for s in atlas.servants() if s.get("collectionNo")}
    craft = {c["collectionNo"]: c for c in atlas.craft_essences() if c.get("collectionNo")}
    manifest = _get_json(MANIFEST)
    manifest.setdefault("servants", {})
    manifest.setdefault("ces", {})
    todo = []
    for no in roster:
        s = servants.get(int(no))
        if s:
            faces = s.get("extraAssets", {}).get("faces", {}).get("ascension", {})
            if faces:
                url = faces.get(str(max(1, min(4, int(roster[no].get("ascension", 4)) + 1)))) or faces.get("1") or next(iter(faces.values()))
                todo.append(("servants", str(no), url, s.get("name")))
    for no in ces:
        c = craft.get(int(no))
        if c:
            faces = c.get("extraAssets", {}).get("faces", {}).get("equip", {})
            if faces:
                todo.append(("ces", str(no), list(faces.values())[0], c.get("name")))
    if limit:
        todo = todo[:limit]
    ok = 0
    def job(item):
        kind, no, url, name = item
        folder = ASSETS_DIR / kind
        p = folder / f"{no}.png"
        if force and p.exists():
            p.unlink()
        if _download(url, p):
            return kind, no, url, name
        return None
    with ThreadPoolExecutor(max_workers=8) as pool:
        for hit in pool.map(job, todo):
            if hit:
                kind, no, url, name = hit
                ok += 1
                manifest[kind][no] = {"name": name, "url": url, "path": f"assets/{kind}/{no}.png"}
    manifest["updated"] = time.time()
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"planned": len(todo), "downloaded": ok, "manifest": str(MANIFEST)}


if __name__ == "__main__":
    print(refresh_icons())
