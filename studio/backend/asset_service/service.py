"""In-memory task + asset stores (the Studio's data center)."""

import threading
import time
from studio.backend.asset_contract import adapt_asset

from studio.backend.persistence import atomic_write_json, read_json_recover


TASKS_PATH = __import__("os").path.join(
    __import__("os").path.dirname(__file__), "..", "data", "tasks.json"
)


class TaskStore:
    """task_id -> {goal, status, plan, steps, events, asset summary}."""

    def __init__(self, path=TASKS_PATH):
        self._lock = threading.Lock()
        self._tasks = {}
        self._counter = 0
        self._path = path
        self._restore()

    def _restore(self):
        saved = read_json_recover(self._path)
        if not isinstance(saved, dict):
            return
        for task_id, task in (saved.get("tasks") or {}).items():
            if not isinstance(task, dict) or task.get("task_id") != task_id:
                continue
            if task.get("status") == "running":
                task["status"] = "interrupted"
                task["error"] = "后端已重启，任务中断——请重新发起"
                task.setdefault("events", []).append(
                    {
                        "type": "TASK_INTERRUPTED",
                        "detail": task["error"],
                        "at": time.time(),
                    }
                )
            self._tasks[task_id] = task
            try:
                self._counter = max(self._counter, int(task_id.removeprefix("T")))
            except (AttributeError, ValueError):
                pass

    def _persist_locked(self):
        try:
            atomic_write_json(self._path, {"saved_at": time.time(), "tasks": self._tasks})
        except OSError:
            # The in-memory store remains authoritative when persistence is unavailable.
            pass

    def create(self, goal):
        with self._lock:
            self._counter += 1
            task_id = "T{:04d}".format(self._counter)
            self._tasks[task_id] = {
                "task_id": task_id,
                "goal": goal,
                "status": "running",
                "created_at": time.time(),
                "plan": None,
                "events": [],
                "asset_id": None,
                "error": None,
            }
            self._persist_locked()
            return task_id

    def append_event(self, task_id, event):
        event = dict(event, at=time.time())
        with self._lock:
            task = self._tasks.get(task_id)
            if task is not None:
                task["events"].append(event)
                if event["type"] == "PLAN_CREATED":
                    task["plan"] = event.get("plan")
                self._persist_locked()
        return event

    def finish(self, task_id, result):
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                return
            task["status"] = "succeeded" if result.get("asset") else "failed"
            task["quality_status"] = result["supervisor"]["status"]
            asset = result.get("asset")
            task["asset_id"] = asset.get("id") if asset else None
            task["result"] = result
            self._persist_locked()

    def fail(self, task_id, error):
        with self._lock:
            task = self._tasks.get(task_id)
            if task is not None:
                task["status"] = "failed"
                task["error"] = str(error)
                self._persist_locked()

    def get(self, task_id):
        with self._lock:
            task = self._tasks.get(task_id)
            return dict(task) if task else None

    def list(self, limit=20):
        with self._lock:
            tasks = sorted(self._tasks.values(), key=lambda item: item["created_at"], reverse=True)
            return [self._summary(task) for task in tasks[:limit]]

    @staticmethod
    def _summary(task):
        return {
            "task_id": task["task_id"],
            "goal": task["goal"],
            "status": task["status"],
            "created_at": task["created_at"],
            "asset_id": task["asset_id"],
            "event_count": len(task["events"]),
        }


class AssetStore:
    """CreativeAssets produced by the runtime, indexed by asset id."""

    def __init__(self):
        self._lock = threading.Lock()
        self._assets = {}
        self._order = []

    def save(self, asset):
        asset = adapt_asset(asset)
        with self._lock:
            asset_id = asset.get("id")
            if asset_id in self._assets:
                # regenerated asset becomes the latest again
                self._order.remove(asset_id)
                self._order.append(asset_id)
            else:
                self._order.append(asset_id)
            self._assets[asset_id] = asset
            return asset_id

    def get(self, asset_id):
        with self._lock:
            value = self._assets.get(asset_id)
            return adapt_asset(value) if value else None

    def latest(self):
        with self._lock:
            if not self._order:
                return None
            return adapt_asset(self._assets[self._order[-1]])

    def list(self):
        with self._lock:
            return [
                {
                    "id": asset_id,
                    "name": self._assets[asset_id].get("name"),
                    "type": self._assets[asset_id].get("type"),
                }
                for asset_id in reversed(self._order)
            ]
