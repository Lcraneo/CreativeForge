"""Mock model calls must never write to the user's real usage ledger."""
import pytest


@pytest.fixture(autouse=True)
def isolate_model_usage_ledger(tmp_path, monkeypatch):
    from studio.backend.model_service import usage
    monkeypatch.setattr(usage, "_LEDGER_PATH", str(tmp_path / "test-usage.json"))
    monkeypatch.setattr(usage, "_ledger", None)
    token = usage._last_attempt.set(None)
    try:
        yield
    finally:
        usage._last_attempt.reset(token)
