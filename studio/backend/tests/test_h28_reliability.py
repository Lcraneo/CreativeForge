"""H28-H32 challenge-one reliability checks."""

import json
import tempfile
import time
from pathlib import Path
from unittest import mock

from studio.backend.asset_service.service import TaskStore
from studio.backend.local_ai.manager import BusyError, LocalAIManager
from studio.backend.local_ai.config import load_config


def test_task_store_marks_running_tasks_interrupted_after_restart(tmp_path):
    path = str(Path(tmp_path) / "tasks.json")
    first = TaskStore(path=path)
    task_id = first.create("新角色")
    restored = TaskStore(path=path)
    task = restored.get(task_id)
    assert task["status"] == "interrupted"
    assert "TASK_INTERRUPTED" in [event["type"] for event in task["events"]]


def test_task_store_recovers_last_good_json_when_primary_is_corrupt(tmp_path):
    path = str(Path(tmp_path) / "tasks.json")
    store = TaskStore(path=path)
    task_id = store.create("法师")
    store.create("弓箭手")
    Path(path).write_text("{broken", encoding="utf-8")
    restored = TaskStore(path=path)
    assert restored.get(task_id)["task_id"] == task_id


def test_local_task_slot_is_shared_and_non_blocking():
    manager = LocalAIManager(load_config({"CF_AI_MODE": "local"}))
    with manager.local_task():
        try:
            with manager.local_task():
                assert False
        except BusyError:
            pass


def test_local_image_result_write_is_atomic(tmp_path):
    from PIL import Image
    from studio.backend.local_ai.image_generation import LocalImageGenerator

    generator = LocalImageGenerator.__new__(LocalImageGenerator)
    generator.model_dir = Path(tmp_path)
    generator.device = "CPU"
    generator.model_name = "lcm-dreamshaper-v7"
    generator._pipeline = mock.Mock()
    generator._lock = __import__("threading").Lock()
    generator._pipeline.generate.return_value = Image.new("RGB", (8, 8), "red")
    output = Path(tmp_path) / "result.png"
    with mock.patch.object(generator, "_ensure_loaded", return_value=generator._pipeline):
        result = generator.generate("red mage", output, size=8)
    assert output.is_file()
    assert result["file"] == "result.png"
    assert not list(Path(tmp_path).glob("*.tmp"))
