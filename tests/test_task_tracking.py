import pytest

from file_storage import REPORT_ID
from test_translation_service import dependencies as dependencies


@pytest.mark.asyncio
async def test_saved_translation_result_is_registered_with_stable_files(
    dependencies, tracking_database, monkeypatch
):
    from file_translation.application import services
    from file_translation.domain.models import TranslationCommand
    from file_translation.infrastructure.task_tracking import Tracker

    monkeypatch.setenv("TASK_SERVICE_BASE_URL", "http://manager.invalid")
    monkeypatch.setenv("TASK_SERVICE_TOKEN", "producer")
    tracker = Tracker("file-translation")
    monkeypatch.setattr(services, "tracking", tracker)
    service, repository, _ = dependencies
    command = TranslationCommand(REPORT_ID)
    identifier, content = await service.prepare(command)
    assert tracker.get(identifier)["status"] == "queued"
    await service.execute(identifier, content, command)
    task = await repository.get(identifier)
    snapshot = tracker.get(identifier)
    assert snapshot["status"] == "succeeded"
    assert snapshot["result"]["files"][0]["file_id"] == task.result.files[0]["file_id"]
    assert "file_url" not in snapshot["result"]["files"][0]


@pytest.mark.asyncio
async def test_batch_with_no_valid_inputs_is_not_left_queued(
    dependencies, tracking_database, monkeypatch
):
    from file_storage import MISSING_ID
    from file_translation.application import services
    from file_translation.domain.models import TranslationCommand
    from file_translation.infrastructure.task_tracking import Tracker

    monkeypatch.setenv("TASK_SERVICE_BASE_URL", "http://manager.invalid")
    monkeypatch.setenv("TASK_SERVICE_TOKEN", "producer")
    tracker = Tracker("file-translation")
    monkeypatch.setattr(services, "tracking", tracker)
    service, _, _ = dependencies
    identifier, work = await service.prepare_batch([TranslationCommand(MISSING_ID)])
    assert work == [] and tracker.get(identifier)["status"] == "failed"


import os

import pytest
import sqlalchemy as sa


@pytest.fixture
def tracking_database(monkeypatch):
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to migrated disposable PostgreSQL")
    monkeypatch.setenv("TASK_SERVICE_DATABASE_URL", url)
    monkeypatch.setenv("TASK_SERVICE_ENV_FILE", "/nonexistent/task-service-test.env")
    # The test runner migrates task_mgmt before running consumer suites.
    engine = sa.create_engine(url)
    with engine.begin() as connection:
        connection.execute(
            sa.text(
                "TRUNCATE task_mgmt.events, task_mgmt.tasks, task_mgmt.event_cursors, "
                "task_mgmt.producer_outbox, task_mgmt.producer_snapshots, task_mgmt.producer_instances"
            )
        )
    engine.dispose()
    return url
