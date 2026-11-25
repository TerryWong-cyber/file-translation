from __future__ import annotations

import asyncio
from typing import Any

import pytest

from file_storage import A_ID, B_ID, MISSING_ID, REPORT_ID, MemoryFiles
from file_translation.application.services import TranslationService
from file_translation.domain.models import (
    FileType,
    SourceFileNotFoundError,
    TaskAlreadyRunningError,
    TaskStatus,
    TranslationCommand,
    TranslationOptions,
    TranslationResult,
)
from file_translation.infrastructure.repositories import InMemoryTaskRepository


class FakeStorage(MemoryFiles):
    pass


class FakeTranslator:
    async def translate(
        self, file_type: FileType, content: bytes, command: TranslationCommand
    ) -> tuple[bytes, list[dict[str, Any]]]:
        assert file_type is FileType.PDF
        assert content == b"source"
        return b"translated", [{"text": "translated"}]

    async def translate_image(self, command):
        return TranslationResult(
            source_url=f"https://files.test/{command.file_id}",
            translated_url=f"https://files.test/{command.file_id}/translated",
        )


class FakeConverter:
    async def convert(self, file_type, file_id):
        return [{"file_id": file_id, "file_url": f"https://files.test/{file_id}/page-1.png"}]

    async def close(self):
        return None


@pytest.fixture
def dependencies() -> tuple[TranslationService, InMemoryTaskRepository, FakeStorage]:
    repository = InMemoryTaskRepository()
    storage = FakeStorage({REPORT_ID: b"source"})
    service = TranslationService(repository, storage, FakeTranslator(), FakeConverter())
    return service, repository, storage


@pytest.mark.asyncio
async def test_prepare_and_execute_document_translation(
    dependencies: tuple[TranslationService, InMemoryTaskRepository, FakeStorage],
) -> None:
    service, repository, storage = dependencies
    command = TranslationCommand(REPORT_ID)

    task_id, content = await service.prepare(command)
    assert content == b"source"
    await service.execute(task_id, content, command)

    task = await repository.get(task_id)
    assert task is not None
    assert task.status is TaskStatus.COMPLETED
    assert task.result is not None
    assert task.result.files[0]["file_id"] != REPORT_ID
    assert task.result.translated_url.startswith("https://files.test/")
    assert task.result.source_pages[0]["file_id"] == REPORT_ID
    assert storage.objects[task.result.files[0]["file_id"]] == b"translated"


@pytest.mark.asyncio
async def test_prepare_reuses_running_or_completed_task(
    dependencies: tuple[TranslationService, InMemoryTaskRepository, FakeStorage],
) -> None:
    service, _, _ = dependencies
    command = TranslationCommand(REPORT_ID)

    first_id, first_content = await service.prepare(command)
    second_id, second_content = await service.prepare(command)

    assert first_content == b"source"
    assert second_id == first_id
    assert second_content is None


@pytest.mark.asyncio
async def test_cache_is_scoped_to_file_id_and_options(
    dependencies: tuple[TranslationService, InMemoryTaskRepository, FakeStorage],
) -> None:
    service, _, _ = dependencies
    first = TranslationCommand(REPORT_ID, options=TranslationOptions(language="any_en"))
    second = TranslationCommand(REPORT_ID, options=TranslationOptions(language="any_zh"))

    first_id, _ = await service.prepare(first)
    second_id, second_content = await service.prepare(second)

    assert second_id != first_id
    assert second_content == b"source"


@pytest.mark.asyncio
async def test_retry_preserves_history_and_rejects_running_duplicate(
    dependencies: tuple[TranslationService, InMemoryTaskRepository, FakeStorage],
) -> None:
    service, repository, _ = dependencies
    command = TranslationCommand(REPORT_ID)
    old_id, content = await service.prepare(command)
    assert content is not None
    with pytest.raises(TaskAlreadyRunningError) as exc_info:
        await service.prepare(command, force_retry=True)
    assert exc_info.value.task_id == old_id

    await service.execute(old_id, content, command)
    new_id, new_content = await service.prepare(command, force_retry=True)
    assert new_id != old_id
    assert new_content == b"source"
    assert (await repository.get(old_id)).status is TaskStatus.COMPLETED
    assert (await repository.get(new_id)).status is TaskStatus.RUNNING


@pytest.mark.asyncio
async def test_concurrent_retries_create_only_one_new_task(
    dependencies: tuple[TranslationService, InMemoryTaskRepository, FakeStorage],
) -> None:
    service, repository, _ = dependencies
    command = TranslationCommand(REPORT_ID)
    old_id, content = await service.prepare(command)
    assert content is not None
    await service.execute(old_id, content, command)

    results = await asyncio.gather(
        service.prepare(command, force_retry=True),
        service.prepare(command, force_retry=True),
        return_exceptions=True,
    )

    assert sum(isinstance(result, TaskAlreadyRunningError) for result in results) == 1
    assert len(await repository.list_by_file(command.file_id)) == 2


@pytest.mark.asyncio
async def test_latest_failed_task_does_not_reuse_older_success(
    dependencies: tuple[TranslationService, InMemoryTaskRepository, FakeStorage],
) -> None:
    service, repository, _ = dependencies
    command = TranslationCommand(REPORT_ID)
    old_id, content = await service.prepare(command)
    assert content is not None
    await service.execute(old_id, content, command)
    retry_id, _ = await service.prepare(command, force_retry=True)
    retry_task = await repository.get(retry_id)
    assert retry_task is not None
    retry_task.status = TaskStatus.FAILED
    await repository.save(retry_task)

    next_id, next_content = await service.prepare(command)

    assert next_id not in {old_id, retry_id}
    assert next_content == b"source"


@pytest.mark.asyncio
async def test_missing_source_is_an_explicit_domain_error() -> None:
    service = TranslationService(
        InMemoryTaskRepository(), FakeStorage(), FakeTranslator(), FakeConverter()
    )
    command = TranslationCommand(MISSING_ID)

    with pytest.raises(SourceFileNotFoundError):
        await service.prepare(command)


@pytest.mark.asyncio
async def test_batch_parent_finishes_after_children() -> None:
    repository = InMemoryTaskRepository()
    storage = FakeStorage(
        {
            A_ID: b"a",
            B_ID: b"b",
        }
    )
    service = TranslationService(repository, storage, FakeTranslator(), FakeConverter())
    commands = [
        TranslationCommand(A_ID),
        TranslationCommand(B_ID),
    ]

    parent_id, work = await service.prepare_batch(commands)
    for task_id, content, command in work:
        await service.execute(task_id, content, command)

    parent = await repository.get(parent_id)
    assert parent is not None
    assert parent.status is TaskStatus.COMPLETED
    assert parent.completed_files == [A_ID, B_ID]
