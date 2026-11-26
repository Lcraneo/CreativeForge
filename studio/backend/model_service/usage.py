"""用量台账（额度仪表）：本地估算，非账单。

DashScope 不提供余额查询 API，这里在每次第三方模型调用成功后记录一条
（时间/类别/模型），按内置牌价估算金额。牌价随时可能调整、促销与免费
额度也无法感知——数字仅供趋势参考，精确用量以服务商控制台为准。

牌价可用 ``usage_prices.json`` 覆盖（格式与 PRICES 相同的
``"kind|model": 元/次`` 扁平键）。
"""

import os
import threading
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar

from studio.backend.persistence import atomic_write_json

_LEDGER_PATH = os.path.join(
    os.environ.get("CF_STATE_DIR", os.path.dirname(os.path.abspath(__file__))), "usage_ledger.json"
)
_PRICES_OVERRIDE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "usage_prices.json"
)
_MAX_ENTRIES = 5000

# 内置估算牌价（元/次成功调用；近似值，2026-10 整理）
# video 按 5 秒/条估算（i2v 默认时长）；chat 按单轮对话典型 token 估算
PRICES = {
    "image|wanx2.1-t2i-turbo": 0.14,
    "image|wanx2.1-t2i-plus": 0.20,
    "image|gpt-image-1": 0.30,
    "image|cogview-3-flash": 0.0,
    "image|Kwai-Kolors/Kolors": 0.14,
    "edit|qwen-image-edit": 0.30,
    "edit|wanx2.1-imageedit": 0.20,
    "video|wan2.2-i2v-plus": 3.50,
    "video|wan2.2-i2v-flash": 1.25,
    "video|wanx2.1-i2v-turbo": 1.00,
    "chat|*": 0.004,
}
_DEFAULT_PRICE = 0.15

_lock = threading.Lock()
_ledger: list | None = None
_task_context = ContextVar("cf_usage_task", default={})
_last_attempt = ContextVar("cf_usage_attempt", default=None)
PRICE_VERSION = "estimated-2026-10-local-config"


@contextmanager
def task_context(task_id=None, callback=None):
    token = _task_context.set({"task_id": task_id, "callback": callback})
    try:
        yield
    finally:
        _task_context.reset(token)


def begin_attempt(kind, model):
    attempt_id = uuid.uuid4().hex
    context = _task_context.get()
    entry = {
        "attempt_id": attempt_id,
        "task_id": context.get("task_id"),
        "at": time.time(),
        "kind": kind,
        "model": model,
        "outcome": "submitting",
        "billing_status": "unknown",
        "actual_cost": None,
        "estimated_cost": price_for(kind, model),
        "price_version": PRICE_VERSION,
        "provider_request_id": None,
        "usage_actual": None,
    }
    with _lock:
        ledger = _load()
        ledger.append(entry)
        _save()
    _last_attempt.set(attempt_id)
    return attempt_id


def finish_attempt(attempt_id, **values):
    with _lock:
        entry = next((e for e in _load() if e.get("attempt_id") == attempt_id), None)
        if entry is None:
            return
        entry.update(values)
        entry["elapsed_seconds"] = round(time.time() - entry["at"], 3)
        _save()
    callback = _task_context.get().get("callback")
    if callback:
        callback(
            {
                "attempt_id": attempt_id,
                "provider_request_id": entry.get("provider_request_id"),
                "provider_status": entry.get("outcome"),
                "billing_status": entry.get("billing_status"),
            }
        )


def provider_post(url, *, _transport=None, _kind=None, **kwargs):
    """Track every POST, including failures. Never persist credentials or prompts."""
    import httpx

    model = (kwargs.get("json") or {}).get("model") or "unknown"
    kind = _kind or (
        "video"
        if "video" in url
        else "chat" if "chat" in url else "edit" if "edit" in url else "image"
    )
    try:
        attempt_id = begin_attempt(kind, model)
    except Exception:
        attempt_id = None  # Metering must not prevent the actual request.
    def finish(**values):
        if attempt_id:
            try:
                finish_attempt(attempt_id, **values)
            except Exception:
                pass
    try:
        response = (_transport or httpx.post)(url, **kwargs)
        try:
            data = response.json()
        except (ValueError, TypeError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        output = data.get("output") or {}
        if not isinstance(output, dict):
            output = {}
        request_id = output.get("task_id") or data.get("request_id")
        finish(
            outcome="submitted" if response.status_code < 400 else "failed",
            http_status=response.status_code,
            provider_request_id=request_id,
        )
        return response
    except Exception as error:
        finish(outcome="submission_uncertain", failure_reason=type(error).__name__)
        raise


def _load():
    global _ledger
    if _ledger is not None:
        return _ledger
    try:
        import json

        with open(_LEDGER_PATH, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        _ledger = data if isinstance(data, list) else []
    except (ValueError, OSError):
        _ledger = []
    return _ledger


def _save():
    atomic_write_json(_LEDGER_PATH, _ledger or [])


def _prices():
    """内置牌价 + 用户覆盖（usage_prices.json）。"""
    prices = dict(PRICES)
    try:
        import json

        with open(_PRICES_OVERRIDE_PATH, "r", encoding="utf-8") as handle:
            override = json.load(handle)
        if isinstance(override, dict):
            prices.update({str(k): float(v) for k, v in override.items()})
    except (ValueError, TypeError, OSError):
        pass
    return prices


def price_for(kind, model):
    prices = _prices()
    key = "{}|{}".format(kind, model or "")
    if key in prices:
        return prices[key]
    return prices.get(kind + "|*", _DEFAULT_PRICE)


def record_usage(kind, model, meta=None):
    """记录一次成功调用（image/edit/video/chat）。永不抛错——统计不能
    影响业务链路。"""

    attempt_id = _last_attempt.get()
    if attempt_id:
        try:
            finish_attempt(attempt_id, outcome="succeeded", kind=kind, model=model)
        except Exception:
            pass
        _last_attempt.set(None)
        return
    try:
        with _lock:
            ledger = _load()
            ledger.append(
                {
                    "at": time.time(),
                    "kind": str(kind or "?"),
                    "model": str(model or "?"),
                    "meta": meta or {},
                    "attempt_id": uuid.uuid4().hex,
                    "outcome": "succeeded",
                    "actual_cost": None,
                    "billing_status": "unknown",
                    "estimated_cost": price_for(kind, model),
                    "price_version": PRICE_VERSION,
                }
            )
            if len(ledger) > _MAX_ENTRIES:
                del ledger[: len(ledger) - _MAX_ENTRIES]
            _save()
    except Exception:  # noqa: BLE001
        pass


def clear_usage():
    with _lock:
        global _ledger
        _ledger = []
        _save()


def _day_start(ts):
    t = time.localtime(ts)
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))


def usage_summary():
    ledger = _load()
    now = time.time()
    today0 = _day_start(now)
    week0 = today0 - 6 * 86400
    month0 = today0 - 29 * 86400
    prices = _prices()

    totals = {"today": 0.0, "week": 0.0, "month": 0.0}
    by_kind: dict[str, dict] = {}
    by_model: dict[str, dict] = {}
    days: dict[str, dict] = {}
    for entry in ledger:
        at = entry.get("at", 0)
        kind = entry.get("kind", "?")
        model = entry.get("model", "?")
        cost = entry.get("estimated_cost", price_for(kind, model))
        if at >= today0:
            totals["today"] += cost
        if at >= week0:
            totals["week"] += cost
        if at >= month0:
            totals["month"] += cost
            kind_bucket = by_kind.setdefault(kind, {"kind": kind, "calls": 0, "cost": 0.0})
            kind_bucket["calls"] += 1
            kind_bucket["cost"] += cost
            model_bucket = by_model.setdefault(
                "{}|{}".format(kind, model), {"kind": kind, "model": model, "calls": 0, "cost": 0.0}
            )
            model_bucket["calls"] += 1
            model_bucket["cost"] += cost
            date = time.strftime("%Y-%m-%d", time.localtime(at))
            day_bucket = days.setdefault(date, {"date": date, "calls": 0, "cost": 0.0})
            day_bucket["calls"] += 1
            day_bucket["cost"] += cost

    KIND_ORDER = {"video": 0, "image": 1, "edit": 2, "chat": 3}
    return {
        "attempts_total": len(ledger),
        "failed_or_uncertain_attempts": sum(
            e.get("outcome") in {"failed", "submission_uncertain"} for e in ledger
        ),
        "actual_cost_total": (
            sum(e["actual_cost"] for e in ledger)
            if ledger and all(e.get("actual_cost") is not None for e in ledger)
            else None
        ),
        "billing_unknown_attempts": sum(
            e.get("billing_status", "unknown") == "unknown" for e in ledger
        ),
        "totals": {k: round(v, 2) for k, v in totals.items()},
        "currency": "CNY",
        "by_kind": sorted(
            by_kind.values(), key=lambda b: (KIND_ORDER.get(b["kind"], 9), -b["calls"])
        ),
        "by_model": sorted(by_model.values(), key=lambda b: -b["cost"]),
        "days": [days[key] for key in sorted(days, reverse=True)[:14]],
        "recent": list(reversed(ledger[-10:])),
        "prices": prices,
        "note": "本地估算（内置牌价，可用 usage_prices.json 覆盖）；非账单，精确用量以服务商控制台为准",
    }
