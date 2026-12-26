"""Run one verified state-machine action.

dry-run by default. With --execute it performs exactly one tap after checking
the live screen identification. Stop if the result is unknown; register the new
screen before doing anything else.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fgo_agent.bgo.driver import BgoDriver, PreconditionError  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("action_id")
    ap.add_argument("--execute", action="store_true", help="really tap; default is dry-run")
    ap.add_argument("--timeout", type=float, default=4.0)
    ap.add_argument("--settle", type=float, default=1.2)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    driver = BgoDriver()
    try:
        image, match, candidate = driver.plan(args.action_id)
    except PreconditionError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        raise SystemExit(2)
    state = {
        "screen_id": match.screen_id,
        "scores": {k: round(v.score, 4) for k, v in match.anchors.items()},
        "action_id": candidate.action_id,
        "kind": candidate.kind,
        "center": list(candidate.center) if candidate.center else None,
        "start": list(candidate.start) if candidate.start else None,
        "end": list(candidate.end) if candidate.end else None,
        "execute": args.execute,
    }
    print(json.dumps(state, ensure_ascii=False))
    if not args.execute:
        return
    out = args.out or (Path(__file__).resolve().parents[1] / "evidence" / "live_steps"
                       / (time.strftime("%Y%m%d_%H%M%S") + "_" + args.action_id))
    record = driver.perform(args.action_id, out, timeout=args.timeout, settle_after_change=args.settle)
    print(json.dumps(record, ensure_ascii=False))
    print("evidence_dir", out)


if __name__ == "__main__":
    main()
