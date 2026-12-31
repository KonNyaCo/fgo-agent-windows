"""HTTP API behind the board: account to-do data, the task queue, and account sync.

The web board (/board) and the desktop app both use these routes, so they always agree.
Long jobs (the queue runner, a sync) run as user services so they outlive the request, the
page, and the server itself.
"""

import asyncio
import json
import os
import subprocess
from pathlib import Path

from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route
from urllib.parse import urlparse

from . import account, board, tasks

PROJECT = Path(__file__).resolve().parents[2]
PAGE = Path(__file__).with_name("board.html")

_cache: tuple[tuple, dict] | None = None


def _guard_mutation(request: Request, *, require_json: bool = False) -> JSONResponse | None:
    """Reject cross-site browser requests (CSRF / API-key exfiltration guard).

    If Origin or Referer is present, its host[:port] must match the request Host header.
    When require_json is True, also require application/json so plain-text cross-site
    requests cannot bypass browser CORS preflight.
    """
    host = (request.headers.get("host") or "").strip().lower()
    origin = (request.headers.get("origin") or "").strip()
    if origin:
        parsed = urlparse(origin)
        if parsed.scheme not in ("http", "https") or (host and parsed.netloc.lower() != host):
            return JSONResponse({"error": "跨站请求被拒绝（Origin 不匹配）"}, status_code=403)
    else:
        referer = (request.headers.get("referer") or "").strip()
        if referer:
            parsed = urlparse(referer)
            if parsed.scheme not in ("http", "https") or (host and parsed.netloc.lower() != host):
                return JSONResponse({"error": "跨站请求被拒绝（Referer 不匹配）"}, status_code=403)
    if require_json:
        ctype = (request.headers.get("content-type") or "").lower()
        if "application/json" not in ctype:
            return JSONResponse({"error": "写操作必须使用 application/json"}, status_code=415)
    return None


def _windows_not_available(feature: str) -> JSONResponse:
    """Linux-only management actions are explicitly refused in the Windows trial."""
    return JSONResponse(
        {"error": f"{feature} is Linux-only and is disabled in the Windows desktop trial. "
                  "The original Linux entry remains available."},
        status_code=501,
    )


def _stamp() -> tuple:
    """Changes whenever anything the board reads changes."""
    from . import upgrade_plan
    paths = [account.latest_capture(), board.CHALDEA, board.FARMS, upgrade_plan.PLAN_FILE]
    return tuple(p.stat().st_mtime if p.exists() else 0 for p in paths)


async def board_data(request: Request) -> JSONResponse:
    global _cache
    try:
        stamp = _stamp()
    except FileNotFoundError:
        # Friendly UI text: never expose script names/paths in the board header.
        if os.name == "nt":
            try:
                from . import windows_data
                return JSONResponse(windows_data.board_snapshot())
            except Exception:
                pass
        return JSONResponse({"error": "尚未同步数据抓包"}, status_code=404)
    if _cache is None or _cache[0] != stamp:
        _cache = (stamp, await asyncio.to_thread(board.board))
    return JSONResponse(_cache[1])


async def page(request: Request) -> HTMLResponse:
    from .version import APP_VERSION
    return HTMLResponse(PAGE.read_text(encoding="utf-8").replace("__APP_VERSION__", APP_VERSION))


async def version_api(request: Request) -> JSONResponse:
    from .version import APP_VERSION
    from . import runtime_profile
    return JSONResponse({"version": APP_VERSION, "server": runtime_profile.SERVER})


async def accounts_api(request: Request) -> JSONResponse:
    from . import accounts
    return JSONResponse(accounts.list_accounts())


async def accounts_create(request: Request) -> JSONResponse:
    if denied := _guard_mutation(request, require_json=True):
        return denied
    from . import accounts
    try:
        body = await request.json()
        account = accounts.create(body.get("name"), body.get("server", "cn"))
    except (ValueError, TypeError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse({"account": account, **accounts.list_accounts()})


async def accounts_switch(request: Request) -> JSONResponse:
    if denied := _guard_mutation(request, require_json=True):
        return denied
    from . import accounts
    try:
        body = await request.json()
        account_id = str(body.get("id") or "")
        account = accounts.switch(account_id)
    except (ValueError, TypeError, KeyError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    if os.name == "nt":
        from . import windows_desktop
        windows_desktop.request_restart()
    return JSONResponse({"ok": True, "switching": True, "account": account.get("id")})


def _json_from_model(text: str) -> dict:
    import re
    raw = str(text or "").strip()
    fence = chr(96) * 3
    raw = re.sub(r"^" + fence + r"(?:json)?\s*|\s*" + fence + r"$", "", raw, flags=re.I)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw, flags=re.S)
        if not match:
            raise ValueError("模型没有返回 JSON")
        data = json.loads(match.group(0))
    if not isinstance(data, dict):
        raise ValueError("模型返回格式不是对象")
    return data


def _fixed_index_assist(body: dict) -> dict:
    """Ask a vision model for a coordinate suggestion only. It cannot tap or save a route."""
    from . import attempts, fixed_routes, llm_settings, windows_runner
    import base64
    import cv2
    import uuid

    kind = str(body.get("kind") or "").strip()
    if kind not in fixed_routes.KINDS:
        raise ValueError("无效的索引步骤")
    frame = fixed_routes.get_snapshot(str(body.get("key") or ""))
    ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not ok:
        raise ValueError("截图编码失败")
    h, w = frame.shape[:2]
    names = {"quest": "关卡列表中的目标关卡行", "confirm": "关卡确认页的开始按钮",
             "support": "助战列表中符合方案的助战整行", "switch": "编成页中要选择的预设队伍入口",
             "party": "已核对编成页中的出击按钮"}
    prompt = f"""你是 FGO 本地索引助手。只做截图标注，不操作设备。
当前截图分辨率为 {w}x{h}。要标注的目标是：{names[kind]}。
请找出一个人可以点击的中心坐标。助战必须标注整行中部，不能只标头像。
不要猜测屏幕外内容。若看不清或有多个同样目标，confidence 必须低于 0.70。
只返回 JSON，不要 Markdown：
{{"x":整数,"y":整数,"confidence":0到1,"label":"看到的文字","quest_id":"明确看见的ID或空字符串","phase":整数或null,"waves":整数或null,"reason":"一句中文说明"}}"""
    settings = llm_settings.load_settings()
    if settings.get("planner_model"):
        settings = dict(settings, model=settings["planner_model"])
    session = "index-" + uuid.uuid4().hex[:12]
    with attempts.Attempt("index", session, False) as meter:
        reply = windows_runner._chat(settings, [
            {"role": "system", "content": "你只能返回符合要求的 JSON。"},
            {"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {
                    "url": "data:image/jpeg;base64," + base64.b64encode(encoded.tobytes()).decode("ascii")}},
            ]},
        ], tools=[])
    choices = reply.get("choices") or []
    if not choices:
        raise ValueError("模型没有返回 choices")
    result = _json_from_model(windows_runner._assistant_text(choices[0].get("message") or {}))
    try:
        x, y = int(result["x"]), int(result["y"])
        confidence = float(result.get("confidence", 0))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("模型坐标格式不正确") from exc
    if not (0 <= x < w and 0 <= y < h):
        raise ValueError("模型坐标超出截图")
    usage = reply.get("usage") if isinstance(reply.get("usage"), dict) else {}
    result.update(x=x, y=y, confidence=round(max(0.0, min(1.0, confidence)), 3),
                  kind=kind, width=w, height=h, usable=confidence >= 0.70,
                  usage_tokens=usage.get("total_tokens"), model_requests=meter.calls)
    return result


async def fixed_routes_api(request: Request) -> JSONResponse:
    """Only read from the device while registering a route. No arbitrary client file paths."""
    from . import fixed_routes
    if request.method == "POST":
        if denied := _guard_mutation(request, require_json=True):
            return denied
        if busy := _busy():
            return JSONResponse({"error": busy}, status_code=409)
    try:
        if request.method == "GET":
            plans = await asyncio.to_thread(fixed_routes.plans)
            routes = [dict(id=r["id"], label=r["label"], quest_id=r["quest_id"], phase=r["phase"],
                           validated=fixed_routes.validated(r)) for r in fixed_routes.routes()]
            return JSONResponse({"plans": plans, "routes": routes})
        body = await request.json()
        if body.get("action") == "assist":
            result = await asyncio.to_thread(_fixed_index_assist, body)
            return JSONResponse(result)
        if body.get("action") == "snapshot":
            import base64
            from .device import encode_jpeg
            frame = await asyncio.to_thread(lambda: _input_device().screenshot())
            key = fixed_routes.snapshot(frame)
            return JSONResponse({"key": key, "width": frame.shape[1], "height": frame.shape[0],
                                 "image": base64.b64encode(encode_jpeg(frame, 90)).decode("ascii")},
                                headers={"Cache-Control": "no-store"})
        if body.get("action") == "save":
            result = await asyncio.to_thread(fixed_routes.register, body)
            return JSONResponse({"id": result["id"]})
        raise ValueError("未知路线操作")
    except (KeyError, ValueError, TypeError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def queue(request: Request) -> JSONResponse:
    if request.method == "POST":
        if denied := _guard_mutation(request, require_json=True):
            return denied
        body = await request.json()
        if body.get("kind") == "fixed" and os.name != "nt":
            return JSONResponse({"error": "纯脚本队列需使用 Windows 运行器"}, status_code=400)
        try:
            task = tasks.add(
                body["kind"],
                body["title"],
                body.get("payload", {}),
                body.get("apples"),
                max_continues=body.get("max_continues"),
            )
        except (KeyError, ValueError) as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        return JSONResponse(task)
    return JSONResponse(tasks.state())


async def queue_item(request: Request) -> JSONResponse:
    if denied := _guard_mutation(request):
        return denied
    tasks.remove(request.path_params["id"])
    return JSONResponse(tasks.state())


async def queue_retry(request: Request) -> JSONResponse:
    """Put a stopped or failed order back in line and start the runner unless something is playing."""
    if denied := _guard_mutation(request):
        return denied
    task_id = request.path_params["id"]
    tasks.retry(task_id)
    if _busy() or not any(t["id"] == task_id and t["kind"] == "fixed" for t in tasks.load()):
        return JSONResponse(tasks.state())
    return await run_queue(request)


async def _service(unit: str, *command: str) -> str | None:
    proc = await asyncio.create_subprocess_exec(
        "systemd-run", "--user", f"--unit={unit}", "--collect", f"--working-directory={PROJECT}",
        f"--setenv=PATH={os.environ.get('PATH', '')}", f"--setenv=HOME={Path.home()}", *command,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    return None if proc.returncode == 0 else err.decode().strip()


def _busy() -> str | None:
    if os.name == "nt":
        try:
            from .windows_runner import is_running
            return "the queue is running" if is_running() else None
        except Exception:
            return None
    for unit, what in ((tasks.RUNNER_UNIT, "the queue is running"), (tasks.AGENT_UNIT, "an agent run is playing"),
                       (tasks.SYNC_UNIT, "a sync is running")):
        if tasks.unit_active(unit):
            return what
    return None


async def run_queue(request: Request) -> JSONResponse:
    if denied := _guard_mutation(request):
        return denied
    if os.name == "nt":
        if busy := _busy():
            return JSONResponse({"error": busy}, status_code=409)
        try:
            from .windows_runner import start
            legacy = request.query_params.get("mode") == "legacy"
            if not any(t["status"] == "queued" and (t["kind"] != "fixed") == legacy for t in tasks.load()):
                return JSONResponse({"error": "该模式下没有排队任务"}, status_code=400)
            start(legacy=legacy)
        except Exception as exc:
            return JSONResponse({"error": f"{type(exc).__name__}: {exc}"}, status_code=500)
        return JSONResponse(tasks.state())
    if busy := _busy():
        return JSONResponse({"error": busy}, status_code=409)
    if error := await _service(tasks.RUNNER_UNIT, "uv", "run", "fgo-agent", "runner"):
        return JSONResponse({"error": error}, status_code=500)
    return JSONResponse(tasks.state())


async def stop_queue(request: Request) -> JSONResponse:
    if denied := _guard_mutation(request):
        return denied
    if os.name == "nt":
        from .windows_runner import stop
        stop()
        # Atomically mark running tasks stopped right after process termination so
        # concurrent GET /api/queue polling never races with recover_interrupted().
        tasks.stop_running_tasks()
        await asyncio.sleep(0.25)
        tasks.stop_running_tasks()
        return JSONResponse(tasks.state())
    await asyncio.create_subprocess_exec("systemctl", "--user", "stop", tasks.RUNNER_UNIT)
    await asyncio.sleep(1)
    tasks.stop_running_tasks()
    return JSONResponse(tasks.state())


async def sync(request: Request) -> JSONResponse:
    global _cache
    if denied := _guard_mutation(request):
        return denied
    if os.name == "nt":
        try:
            from . import windows_sync
            result = await asyncio.to_thread(windows_sync.run_sync)
            _cache = None  # board re-reads the newly imported capture on next /api/board
            return JSONResponse({"ok": True, "sync": result, "tasks": tasks.load()})
        except Exception as exc:
            return JSONResponse({"error": f"抓包同步失败: {type(exc).__name__}: {exc}"}, status_code=500)
    if busy := _busy():
        return JSONResponse({"error": f"{busy}; it syncs by itself when it finishes"}, status_code=409)
    script = "scripts/emu.sh up && scripts/capture-account.sh; pgrep -x scrcpy > /dev/null || scripts/emu.sh down"
    if error := await _service(tasks.SYNC_UNIT, "bash", "-c", script):
        return JSONResponse({"error": error}, status_code=500)
    return JSONResponse(tasks.state())


LIVE_PAGE = Path(__file__).with_name("live.html")
SCREEN_W, SCREEN_H = 1280, 720
_device = None


def _input_device():
    global _device
    if _device is None:
        from .device import Device

        _device = Device()
    return _device


def _emulator_running() -> bool:
    if os.name == "nt":
        try:
            from .device import Device
            return Device().fgo_running()
        except Exception:
            return False
    out = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", "fgo-redroid"], capture_output=True, text=True)
    return out.stdout.strip() == "true"


async def live_page(request: Request) -> HTMLResponse:
    return HTMLResponse(LIVE_PAGE.read_text(encoding="utf-8"))


async def game(request: Request) -> JSONResponse:
    """GET: is the emulator up, and is an agent playing (then the page is view-only).
    POST {"action": "up" | "down"}: start the emulator with FGO, or close both."""
    if request.method == "POST":
        if denied := _guard_mutation(request, require_json=True):
            return denied
        if os.name == "nt":
            action = (await request.json()).get("action")
            if action not in ("up", "down"):
                return JSONResponse({"error": "action is up or down"}, status_code=400)
            if action == "down" and (busy := _busy()):
                return JSONResponse({"error": f"{busy}: it stops the game itself when it is done"}, status_code=409)
            try:
                from . import windows_controls
                ok = await asyncio.to_thread(windows_controls.game_action, action)
                return JSONResponse({"running": ok, "busy": _busy()})
            except Exception as exc:
                return JSONResponse({"error": f"{type(exc).__name__}: {exc}"}, status_code=500)
        action = (await request.json()).get("action")
        if action not in ("up", "down"):
            return JSONResponse({"error": "action is up or down"}, status_code=400)
        if action == "down" and (busy := _busy()):
            return JSONResponse({"error": f"{busy}: it stops the emulator itself when it is done"}, status_code=409)
        proc = await asyncio.create_subprocess_exec("scripts/emu.sh", action, cwd=PROJECT,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        _, err = await proc.communicate()
        if proc.returncode:
            return JSONResponse({"error": err.decode().strip().splitlines()[-1] if err else "emu.sh failed"}, status_code=500)
    running = await asyncio.to_thread(_emulator_running)
    return JSONResponse({"running": running, "busy": _busy()})


async def control(request: Request) -> JSONResponse:
    """Play by hand: {"type": "tap", "x", "y"} or {"type": "swipe", "x1", "y1", "x2", "y2", "ms"} with
    coordinates as fractions of the screen (0-1), or {"type": "back"}. Refused while an agent plays."""
    if denied := _guard_mutation(request, require_json=True):
        return denied
    if busy := _busy():
        return JSONResponse({"error": f"{busy}: the game is view-only until it is done"}, status_code=409)
    body = await request.json()
    dev = _input_device()
    kind = body.get("type")
    width, height = SCREEN_W, SCREEN_H
    if os.name == "nt":
        if kind == "back":
            await asyncio.to_thread(dev.back)
            return JSONResponse({"ok": True})
        # The Windows device capture is 1920x1080, not the old 1280x720 redroid stream.
        shot = await asyncio.to_thread(dev.screenshot)
        height, width = shot.shape[:2]
    px = lambda v, size: max(0, min(size - 1, round(float(v) * size)))  # noqa: E731
    if kind == "tap":
        await asyncio.to_thread(dev.tap, px(body["x"], width), px(body["y"], height))
    elif kind == "swipe":
        await asyncio.to_thread(dev.swipe, px(body["x1"], width), px(body["y1"], height),
                                px(body["x2"], width), px(body["y2"], height), int(body.get("ms", 300)))
    elif kind == "back":
        await asyncio.to_thread(dev.back)
    else:
        return JSONResponse({"error": "type is tap, swipe or back"}, status_code=400)
    return JSONResponse({"ok": True})


async def game_window(request: Request) -> JSONResponse:
    """Open the scrcpy game window (app/fgo.sh): no stream lag, for real-time play."""
    if denied := _guard_mutation(request):
        return denied
    if os.name == "nt":
        if busy := _busy():
            return JSONResponse({"error": f"{busy}: the window would be view-only; open it from the launcher to watch"}, status_code=409)
        try:
            from . import windows_controls
            title = await asyncio.to_thread(windows_controls.activate_window)
            return JSONResponse({"ok": True, "window": title})
        except Exception as exc:
            return JSONResponse({"error": f"{type(exc).__name__}: {exc}"}, status_code=500)
    if busy := _busy():
        return JSONResponse({"error": f"{busy}: the window would be view-only; open it from the launcher to watch"}, status_code=409)
    subprocess.Popen([str(PROJECT / "app" / "fgo.sh")], cwd=PROJECT, start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return JSONResponse({"ok": True})


async def llm_settings_api(request: Request) -> JSONResponse:
    """GET masked model-API settings; POST update base_url/model/key/reasoning effort."""
    from . import llm_settings
    if request.method == "POST":
        if denied := _guard_mutation(request, require_json=True):
            return denied
        try:
            return JSONResponse(llm_settings.save_settings(await request.json()))
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse(llm_settings.public_settings())


async def llm_catalog_api(request: Request) -> JSONResponse:
    from . import llm_settings
    return JSONResponse(llm_settings.catalog())


async def llm_models_api(request: Request) -> JSONResponse:
    """Read the real model ids from {base_url}/models using the current (or submitted) key."""
    if denied := _guard_mutation(request, require_json=True):
        return denied
    from . import llm_settings
    try:
        body = await request.json()
    except Exception:
        body = {}
    try:
        result = llm_settings.fetch_models(body.get("base_url"), body.get("api_key"))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse(result)


async def adb_diagnose_api(request: Request) -> JSONResponse:
    """Show adb devices/serial; POST re-runs generic emulator port discovery."""
    from . import emulator_adb, windows_desktop as wd
    if request.method == "POST":
        if denied := _guard_mutation(request):
            return denied
        try:
            await asyncio.to_thread(wd._configure_paths)
        except Exception as exc:
            return JSONResponse({"error": f"{type(exc).__name__}: {exc}"}, status_code=500)
    adb_dir = wd._find_adb_dir()
    try:
        summary = emulator_adb.list_summary(adb_dir) if adb_dir else "adb not found"
    except Exception as exc:
        summary = f"diagnose error: {type(exc).__name__}: {exc}"
    return JSONResponse({"adb_dir": str(adb_dir) if adb_dir else None,
                         "fgo_serial": os.environ.get("FGO_SERIAL"), "summary": summary})


async def upgrade_plan_api(request: Request) -> JSONResponse:
    """GET targets + owned roster; POST replaces the built-in upgrade plan."""
    from . import memory, upgrade_plan
    global _cache
    if request.method == "POST":
        if denied := _guard_mutation(request, require_json=True):
            return denied
        try:
            body = await request.json()
            targets = upgrade_plan.save_targets(body.get("targets") or {})
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        _cache = None
        return JSONResponse({"ok": True, "count": len(targets)})
    try:
        roster = json.loads(memory.ROSTER.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        roster = {}
    return JSONResponse({"targets": upgrade_plan.load_targets(), "roster": roster})


async def upgrade_farm_plan_api(request: Request) -> JSONResponse:
    """Map current servant upgrade targets to missing materials, Free Quests, and scripts."""
    from . import upgrade_planner
    try:
        plan = await asyncio.to_thread(upgrade_planner.plan_upgrade_farming)
        return JSONResponse(plan, status_code=200 if plan.get("ok") else 400)
    except Exception as exc:
        return JSONResponse({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, status_code=500)


async def script_recommend_api(request: Request) -> JSONResponse:
    """Unified script-first lookup by quest_id / quest_name / shape."""
    from . import script_selector
    q = request.query_params
    hp_raw = q.get("hp_per_wave") or ""
    hp = [int(x) for x in hp_raw.split(",") if x.strip().isdigit()] if hp_raw else None
    result = await asyncio.to_thread(
        script_selector.select_quest_script,
        quest_id=q.get("quest_id") or None,
        quest_name=q.get("quest_name") or None,
        shape=q.get("shape") or None,
        hp_per_wave=hp,
        support_available=q.get("support_available") or None,
        include_candidates=(q.get("include_candidates", "").lower() == "true"),
    )
    return JSONResponse(result)


def _event_public(ev: dict) -> dict:
    out = {k: ev.get(k) for k in ("id", "title", "main_count", "free_count", "first_seen",
                                  "last_seen", "seen_count", "notes", "last_verified_at",
                                  "valid_until", "stale", "invalidated_reason", "archived",
                                  "archive_reason")}
    out["quests"] = ev.get("quests") or []
    out["has_image"] = bool(ev.get("latest_image") or ev.get("cover_image"))
    return out


async def event_index_api(request: Request) -> JSONResponse:
    from . import index_store
    return JSONResponse({"events": [_event_public(e) for e in index_store.list_events()]})


async def event_index_item_api(request: Request) -> JSONResponse:
    from . import index_store
    eid = request.path_params["id"]
    if request.method == "DELETE":
        if denied := _guard_mutation(request):
            return denied
        deleted = index_store.delete_event(eid)
        return JSONResponse({"ok": deleted, "events": [_event_public(e) for e in index_store.list_events()]},
                            status_code=200 if deleted else 404)
    ev = index_store.get_event(eid)
    if not ev:
        return JSONResponse({"error": "not found"}, status_code=404)
    return JSONResponse(_event_public(ev))


async def event_index_image_api(request: Request) -> Response:
    from . import index_store
    got = index_store.event_image_bytes(request.path_params["id"])
    if not got:
        return JSONResponse({"error": "no image"}, status_code=404)
    data, mime = got
    return Response(content=data, media_type=mime, headers={"Cache-Control": "no-store"})


routes = [
    Route("/board", page),
    Route("/live", live_page),
    Route("/api/game", game, methods=["GET", "POST"]),
    Route("/api/game/window", game_window, methods=["POST"]),
    Route("/api/control", control, methods=["POST"]),
    Route("/api/board", board_data),
    Route("/api/fixed", fixed_routes_api, methods=["GET", "POST"]),
    Route("/api/queue", queue, methods=["GET", "POST"]),
    Route("/api/queue/run", run_queue, methods=["POST"]),
    Route("/api/queue/stop", stop_queue, methods=["POST"]),
    Route("/api/queue/{id}", queue_item, methods=["DELETE"]),
    Route("/api/queue/{id}/retry", queue_retry, methods=["POST"]),
    Route("/api/sync", sync, methods=["POST"]),
    Route("/api/llm/settings", llm_settings_api, methods=["GET", "POST"]),
    Route("/api/llm/catalog", llm_catalog_api),
    Route("/api/llm/models", llm_models_api, methods=["POST"]),
    Route("/api/adb", adb_diagnose_api, methods=["GET", "POST"]),
    Route("/api/upgrade_plan", upgrade_plan_api, methods=["GET", "POST"]),
    Route("/api/upgrade_farm_plan", upgrade_farm_plan_api),
    Route("/api/scripts/recommend", script_recommend_api),
    Route("/api/version", version_api),
    Route("/api/accounts", accounts_api),
    Route("/api/accounts/create", accounts_create, methods=["POST"]),
    Route("/api/accounts/switch", accounts_switch, methods=["POST"]),
    Route("/api/index/events", event_index_api),
    Route("/api/index/events/{id}", event_index_item_api, methods=["GET", "DELETE"]),
    Route("/api/index/events/{id}/image", event_index_image_api),
]
