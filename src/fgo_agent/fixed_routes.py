"""Local, account-bound visual routes for fixed quests. No device or model imports."""
from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
import re
import time
import uuid

import cv2
import numpy as np

from . import board, knowledge_index, memory, plan_check, runtime_profile, script_selector, team_templates

ROOT = runtime_profile.DATA / "index" / "fixed_routes"
KINDS = ("quest", "confirm", "support", "switch", "party")
_snapshots = OrderedDict()


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _sources():
    for item in knowledge_index.list_flows(check_atlas=False):
        plan = item.get("active")
        if plan:
            yield "flow", str(item["quest_id"]), plan
    for plan in board.farms():
        if plan.get("quest_id") is not None:
            yield "farm", str(plan["quest_id"]), plan
    for tpl in team_templates.load_library().get("templates", []):
        if tpl.get("status") != "fixed" or str(tpl.get("game", "")).lower() != runtime_profile.SERVER:
            continue
        team = tpl["team"]
        yield "bbc", tpl["id"], dict(tpl, party=team["front"] + team["back"],
                                    support=team["assist_servant"], assist_slot=team["assist_slot"],
                                    skill_command=tpl.get("farm_command"))


def plans():
    entries = list(_sources())
    commands = [p.get("skill_command") for _, _, p in entries]
    checked = plan_check.check_commands(commands) if entries else {}
    box = memory._load()
    items = []
    for kind, key, p in entries:
        party = p.get("party") or []
        owned = script_selector._party_owned_stats(party, p.get("assist_slot"))
        command = p.get("skill_command")
        turns = checked.get(command) if isinstance(command, str) else ()
        errors = []
        if not turns:
            errors.append("FGA 命令无效或含令咒")
        if not owned["ready"]:
            errors.append("Box 未核实 " + "、".join(owned["missing"]))
        if len(owned["support_slots"]) != 1 or not p.get("support"):
            errors.append("需要一个明确的助战位")
        if p.get("used_spells") or p.get("archived") or p.get("stale"):
            errors.append("流程已失效或曾用令咒")
        if (kind == "flow" and not p.get("verified_count")) or (kind == "farm" and p.get("verified") is not True):
            errors.append("缺少通关验证")
        item = dict(id=kind + ":" + key, name=p.get("name") or p.get("quest_name") or key,
                    quest_id=key if kind != "bbc" else "", command=command, party=party,
                    support=p.get("support"), assist_slot=p.get("assist_slot"), ces=p.get("ces"),
                    mystic_code=p.get("mystic_code"), turns=turns, errors=errors, assist=p.get("assist"))
        # Bond, last sync time and other unrelated changes do not invalidate a saved route.
        stats = {k: {f: box[k].get(f) for f in ("level", "skills", "np", "appends", "grand")}
                 for k in owned["owned_ids"]}
        item["signature"] = _digest([item, stats, p.get("assist"), p.get("atlas_digest")])
        items.append(item)
    return items


def _unique(items, key):
    matches = [i for i in items if i["id"] == key]
    if len(matches) != 1:
        raise ValueError("找不到唯一的本地方案")
    return matches[0]


def support_target(route):
    """Return the support label saved with a route's source plan.

    The route image remains the authority for the final row match. This label
    only provides a safe way to restore a stale class tab before that match.
    """
    try:
        return _unique(plans(), route.get("plan")).get("support")
    except (TypeError, ValueError):
        return None


def by_quest(quest_id, phase):
    """Optional structured task shortcut. Never match on quest name or guess a phase."""
    matching = [r for r in routes() if r["quest_id"] == str(quest_id) and r["phase"] == str(phase)]
    if len(matching) != 1:
        raise ValueError("关卡或阶段没有唯一绑定，请直接选择路线")
    return matching[0]["id"]


def _check_frame(image):
    h, w = image.shape[:2]
    if w < 960 or w > 3840 or abs(w / h - 16 / 9) > 0.015:
        raise ValueError("需要横屏 16:9 游戏画面")


def get_snapshot(key: str):
    """Return a recent registration frame without touching the device."""
    when, frame = _snapshots.get(str(key), (0, None))
    if frame is None or time.monotonic() - when > 1200:
        raise ValueError("截图已过期，请重新读取")
    return frame.copy()


def snapshot(image):
    _check_frame(image)
    key = uuid.uuid4().hex
    _snapshots[key] = (time.monotonic(), image)
    while len(_snapshots) > 10:
        _snapshots.popitem(last=False)
    return key


def _order(steps):
    names = [s["kind"] for s in steps]
    if names != [k for k in KINDS if k in names] or not {"quest", "support", "party"} <= set(names):
        raise ValueError("需要依次标记选关、可选确认、助战、可选切队和出击")


def register(body):
    """Bind a checked command to explicitly marked local reference images. Never click."""
    plan = _unique(plans(), body["plan"])
    if plan["errors"]:
        raise ValueError("，".join(plan["errors"]))
    quest = str(body["quest_id"]).strip()
    phase = str(body["phase"]).strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", quest) or not re.fullmatch(r"[1-9]\d{0,2}", phase):
        raise ValueError("需要关卡 ID 和阶段编号")
    if plan["quest_id"] and plan["quest_id"] != quest:
        raise ValueError("关卡 ID 与原方案冲突")
    if body["waves"] != len(plan["turns"]):
        raise ValueError("实际波数与脚本不一致")
    label = str(body["label"]).strip()
    if not label or len(label) > 80 or body.get("confirmed") is not True:
        raise ValueError("请核对队伍、助战、御主礼装和关卡后保存")
    _order(body["steps"])
    route = dict(id=uuid.uuid4().hex, label=label, quest_id=quest, phase=phase, plan=plan["id"],
                 server=runtime_profile.SERVER, account=runtime_profile.ACCOUNT_ID,
                 signature=plan["signature"], waves=body["waves"], steps=[])
    images = {}
    for raw in body["steps"]:
        when, frame = _snapshots.get(raw["key"], (0, None))
        if frame is None or time.monotonic() - when > 1200:
            raise ValueError("截图已过期，请重新读取")
        h, w = frame.shape[:2]
        if (w, h) != tuple(route.setdefault("resolution", [w, h])):
            raise ValueError("同一路线的分辨率必须一致")
        x, y = raw["x"], raw["y"]
        if not (type(x) is int and type(y) is int and 0 <= x < w and 0 <= y < h):
            raise ValueError("标记点超出画面")
        step = dict(kind=raw["kind"], x=x, y=y)
        if step["kind"] == "support" and not 0.22 * h < y < 0.92 * h:
            raise ValueError("请标记助战行中部")
        if locate(frame, frame, step) is None:
            raise ValueError("目标缺少清晰特征或有多个相同助战，请重新标记")
        data = cv2.imencode(".png", frame)[1].tobytes()
        step["digest"] = hashlib.sha256(data).hexdigest()
        if step["digest"] in (s["digest"] for s in route["steps"]):
            raise ValueError("步骤截图重复")
        images[step["kind"]] = data
        route["steps"].append(step)
    folder = ROOT / route["id"]
    folder.mkdir(parents=True)
    for kind, data in images.items():
        (folder / (kind + ".png")).write_bytes(data)
    (folder / "route.json").write_text(json.dumps(route, ensure_ascii=False, indent=2), encoding="utf8")
    return route


def routes():
    for path in sorted(ROOT.glob("*/route.json")):
        try:
            obj = json.loads(path.read_text(encoding="utf8"))
            if obj["id"] == path.parent.name and obj["server"] == runtime_profile.SERVER and obj["account"] == runtime_profile.ACCOUNT_ID:
                yield obj
        except (OSError, ValueError, TypeError, KeyError):
            continue


def invalidate(route):
    (ROOT / route["id"] / "clear.json").unlink(missing_ok=True)


def validated(route):
    try:
        result = json.loads((ROOT / route["id"] / "clear.json").read_text(encoding="utf8"))
        return result.get("route_digest") == _digest(route) and bool(result.get("battle_id"))
    except (ValueError, OSError):
        return False


def mark_validated(route, clears):
    if clears:
        result = dict(route_digest=_digest(route), battle_id=clears[-1], time=time.time())
        (ROOT / route["id"] / "clear.json").write_text(json.dumps(result), encoding="utf8")


def resolve(key):
    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{32}", key):
        raise ValueError("路线编号无效")
    route = _unique(routes(), key)
    plan = _unique(plans(), route["plan"])
    if plan["errors"] or plan["signature"] != route["signature"]:
        raise ValueError("脚本或 Box 已变动，需重新核对路线")
    if plan["quest_id"] and plan["quest_id"] != route["quest_id"]:
        raise ValueError("路线关卡冲突")
    _order(route["steps"])
    frames = {}
    for step in route["steps"]:
        data = (ROOT / key / (step["kind"] + ".png")).read_bytes()
        if hashlib.sha256(data).hexdigest() != step["digest"]:
            raise ValueError("路线截图变动")
        ref = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if ref is None or list(ref.shape[1::-1]) != route["resolution"] or locate(ref, ref, step) is None:
            raise ValueError("路线标记无效")
        frames[step["kind"]] = ref
    turns = plan_check.validate(plan["command"], waves=route["waves"])
    return route, frames, plan["command"], turns


def _similar(a, b):
    if not a.size or float(a.std()) < 10:
        return False
    # Cues with the same silhouette but a different colour/disabled state must fail.
    return (cv2.norm(a, b, cv2.NORM_L1) / a.size < 10
            and cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0, 0] >= 0.96)


def _stable_regions(kind, width, height):
    """Return normalized regions whose pixels identify a route step.

    FGO adds dynamic labels and counters to several otherwise stable pages.  The
    target rectangle is still checked separately, while these regions identify
    the page and the selected quest or party.  Coordinates are normalized so
    recorded routes remain valid at their stored resolution.
    """
    if kind == "quest":
        # The quest card title and static card body.  Ignore the "last run"
        # badge and the event banner below the card.
        return [(0.5625, 0.134, 0.875, 0.315)]
    if kind == "confirm":
        # Quest title and the static confirmation text.  AP and item counts are
        # intentionally excluded because they change during normal play.
        return [(0.135, 0.095, 0.865, 0.345)]
    if kind in {"switch", "party"}:
        # Servant/CE cards identify the selected party.  The lower stat rows,
        # resource counters, and "last used" badge are dynamic.
        return [(0.015, 0.17, 0.985, 0.70)]
    return [(0.0, 0.0, 1.0, 1.0)]


def _crop_with_offset(image, bounds, dx=0, dy=0):
    """Return a same-sized crop translated by ``(dx, dy)`` or ``None``.

    The offset describes where the corresponding reference pixels are found in
    the current screenshot.  Keeping this helper bounds-checked avoids the
    wraparound artefacts that a roll-based comparison would introduce.
    """
    left, top, right, bottom = bounds
    left += dx
    right += dx
    top += dy
    bottom += dy
    if left < 0 or top < 0 or right > image.shape[1] or bottom > image.shape[0]:
        return None
    return image[top:bottom, left:right]


def _alignment_candidates(ref, image, bounds, max_shift=16):
    """Find likely small translations of a marked page target.

    A page can move a few pixels when a status badge or an event banner is
    present.  Search only around the marked target, then let the strict target
    and stable-region checks below decide whether a candidate is valid.
    """
    left, top, right, bottom = bounds
    template = ref[top:bottom, left:right]
    if template.size == 0 or float(template.std()) < 10:
        return [(0, 0, 1.0)]
    sx0, sy0 = max(0, left - max_shift), max(0, top - max_shift)
    sx1, sy1 = min(image.shape[1], right + max_shift), min(image.shape[0], bottom + max_shift)
    search = image[sy0:sy1, sx0:sx1]
    if search.shape[0] < template.shape[0] or search.shape[1] < template.shape[1]:
        return [(0, 0, 1.0)]
    scores = cv2.matchTemplate(search, template, cv2.TM_CCOEFF_NORMED)
    # Keep several candidates so a decorative overlay cannot hide the true
    # alignment.  The exact offset is always included for unchanged pages.
    flat = np.argsort(scores.ravel())[::-1][:64]
    candidates = {(0, 0): 1.0}
    for index in flat:
        row, col = np.unravel_index(int(index), scores.shape)
        dx, dy = sx0 + int(col) - left, sy0 + int(row) - top
        if abs(dx) <= max_shift and abs(dy) <= max_shift:
            candidates[(dx, dy)] = max(candidates.get((dx, dy), -1.0), float(scores[row, col]))
    return [(dx, dy, score) for (dx, dy), score in candidates.items()]


def _stable_match(ref, image, kind, offset=(0, 0)):
    h, w = ref.shape[:2]
    dx, dy = offset
    for x0, y0, x1, y1 in _stable_regions(kind, w, h):
        left, top = max(0, int(w * x0)), max(0, int(h * y0))
        right, bottom = min(w, int(w * x1)), min(h, int(h * y1))
        if right <= left or bottom <= top:
            return False
        current = _crop_with_offset(image, (left, top, right, bottom), dx, dy)
        if current is None or not _similar(ref[top:bottom, left:right], current):
            return False
    return True


def locate(image, ref, step):
    """Require a unique support row or a matching page and precise tap area at native scale."""
    if image.shape != ref.shape:
        return None
    h, w = image.shape[:2]
    x, y = step["x"], step["y"]
    if not (0 <= x < w and 0 <= y < h):
        return None
    if step["kind"] == "support":
        # Rows move vertically. Match the servant/CE and the visible stats together.
        dy = int(h * 0.065)
        left, right = int(w * .04), int(w * .78)
        top = int(h * .16)
        patch = ref[y-dy:y+dy, left:right]
        if patch.shape[0] != dy*2 or not left <= x < right:
            return None
        scores = cv2.matchTemplate(image[top:, left:right], patch, cv2.TM_CCOEFF_NORMED)[:, 0]
        best = int(scores.argmax())
        if scores[best] < .96:
            return None
        scores[max(0, best-dy):best+dy+1] = 0
        if scores.max() >= .94:
            return None
        row = image[top+best:top+best+2*dy, left:right]
        if not _similar(patch, row) or not _similar(patch[:, :w//7], row[:, :w//7]):
            return None
        return x, top + best + dy
    bounds = (max(0, x-w//9), max(0, y-h//16),
              min(w, x+w//9), min(h, y+h//16))
    target = ref[bounds[1]:bounds[3], bounds[0]:bounds[2]]
    matches = []
    for dx, dy, score in _alignment_candidates(ref, image, bounds):
        current = _crop_with_offset(image, bounds, dx, dy)
        if current is None or not _similar(target, current):
            continue
        if step["kind"] == "party":
            # Include the deck, servant portraits and CEs. Keep the dynamic stat
            # rows out of the comparison, while one mismatched slot still vetoes.
            top, bottom = int(h * .17), int(h * .70)
            deck = _crop_with_offset(image, (0, top, w, bottom), dx, dy)
            if deck is None:
                continue
            valid = True
            for a, b in zip(np.array_split(ref[top:bottom], 7, axis=1),
                            np.array_split(deck, 7, axis=1)):
                if not _similar(a, b):
                    valid = False
                    break
            if not valid:
                continue
        elif not _stable_match(ref, image, step["kind"], (dx, dy)):
            continue
        matches.append((score, dx, dy))
    if not matches:
        return None
    # The route coordinate remains the tap coordinate.  Translation is used
    # only to tolerate layout movement while identifying the same page.
    return x, y
