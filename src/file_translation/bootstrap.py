from __future__ import annotations

from dataclasses import dataclass

import httpx

from file_translation.application.ports import FileStorage, TaskRepository
from file_translation.application.services import TranslationService
from file_translation.infrastructure.adapters import (
    HttpDocumentConverter,
    LayoutDocumentTranslator,
)
from file_translation.infrastructure.config import Settings
from file_translation.infrastructure.repositories import (
    InMemoryTaskRepository,
    RedisTaskRepository,
)
from file_translation.infrastructure.storage import FileServiceStorage


@dataclass(slots=True)
class Container:
    settings: Settings
    service: TranslationService
    tasks: TaskRepository
    storage: FileStorage
    http_client: httpx.AsyncClient

    @classmethod
    def build(cls, settings: Settings) -> Container:
        tasks: TaskRepository
        if settings.task_backend == "memory":
            tasks = InMemoryTaskRepository()
        elif settings.task_backend == "redis":
            tasks = RedisTaskRepository(settings.redis_url)
        else:
            raise ValueError(f"Unsupported task backend: {settings.task_backend}")

        http_client = httpx.AsyncClient(timeout=settings.http_timeout_seconds)
        storage = FileServiceStorage(http_client)
        translator = LayoutDocumentTranslator(http_client, settings, storage)
        converter = HttpDocumentConverter(http_client, settings, storage)
        service = TranslationService(tasks, storage, translator, converter)
        return cls(settings, service, tasks, storage, http_client)

    async def close(self) -> None:
        await self.tasks.close()
        await self.storage.close()
        await self.http_client.aclose()
