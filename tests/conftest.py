import pytest

from file_translation.infrastructure.tracking import tracking


@pytest.fixture(autouse=True)
def isolate_configured_task_service(monkeypatch):
    # PostgreSQL integration tests create their own tracker against a disposable database.
    monkeypatch.setattr(tracking, "enabled", False)
