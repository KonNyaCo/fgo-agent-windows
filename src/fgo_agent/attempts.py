"""One attempt per Windows queue task. Keep request metadata, never prompts or keys."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import time
from urllib.parse import urlsplit

from . import tasks

_current = ContextVar("fgo_attempt", default=None)


def require_model():
    attempt = _current.get()
    if attempt is not None and attempt.local:
        raise RuntimeError("纯脚本任务禁止调用模型或规划器")


class Attempt:
    def __init__(self, task_id, session, local):
        self.task_id, self.session, self.local = task_id, session, local
        self.path = tasks.QUEUE.parent / "attempts" / (session + ".jsonl")
        self.calls = self.tokens = self.unknown = self.steps = 0

    def event(self, event, **fields):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf8") as f:
            f.write(json.dumps(dict(time=time.time(), task=self.task_id, session=self.session,
                                    event=event, **fields), ensure_ascii=False) + "\n")

    def __enter__(self):
        self.event("start", local=self.local)
        self.token = _current.set(self)
        return self

    def __exit__(self, *exc):
        _current.reset(self.token)

    def totals(self):
        return dict(model_requests=self.calls, usage_tokens=self.tokens,
                    usage_unknown=self.unknown, turns=self.steps)

    def checkpoint(self, **fields):
        tasks.update_attempt(self.task_id, self.session, **self.totals(), **fields)


@contextmanager
def request(settings, stage, retry=0, size=0):
    require_model()
    a = _current.get()
    reply = {}
    if a is None:
        yield reply
        return
    a.calls += 1
    if stage == "agent" and not retry:
        a.steps += 1
    n = a.calls
    a.unknown += 1
    a.event("request", number=n, stage=stage, retry=retry, model=settings.get("model"),
            provider=urlsplit(settings.get("base_url") or "").hostname, bytes=size)
    a.checkpoint()
    started = time.monotonic()
    try:
        yield reply
    finally:
        usage = reply.get("usage") or {}
        if not isinstance(usage, dict):
            usage = {}
        total = usage.get("total_tokens")
        if type(total) is int and total >= 0:
            a.unknown -= 1
            a.tokens += total
        def detail(key, field):
            value = usage.get(key)
            return value.get(field) if isinstance(value, dict) else None
        a.event("response", number=n, ok=reply.get("ok", False),
                ms=round((time.monotonic() - started) * 1000), total=total,
                prompt=usage.get("prompt_tokens"), completion=usage.get("completion_tokens"),
                hit=usage.get("prompt_cache_hit_tokens", detail("prompt_tokens_details", "cached_tokens")),
                miss=usage.get("prompt_cache_miss_tokens"),
                reasoning=detail("completion_tokens_details", "reasoning_tokens"))
        a.checkpoint()
