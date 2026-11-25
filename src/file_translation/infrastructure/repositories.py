from __future__ import annotations

import asyncio
import json
from contextlib import AbstractAsyncContextManager
from dataclasses import asdict
from hashlib import sha256
from typing import Any, cast

from file_translation.domain.models import (
    FileType,
    TaskStatus,
    TranslationResult,
    TranslationTask,
)


def _task_to_json(task: TranslationTask) -> str:
    return json.dumps(asdict(task), ensure_ascii=False)


def _task_from_mapping(data: dict[str, Any]) -> TranslationTask:
    result = data.get("result")
    return TranslationTask(
        task_id=data["task_id"],
        status=TaskStatus(data.get("status", data.get("task_status", "failed"))),
        file_id=data.get("file_id"),
        file_type=FileType(data["file_type"]) if data.get("file_type") else None,
        language=data.get("language", "any_zh"),
        error_message=data.get("error_message"),
        result=TranslationResult(**result) if result else None,
        start_at=float(data.get("start_at", 0)),
        end_at=data.get("end_at"),
        parent_task_id=data.get("parent_task_id"),
        request_fingerprint=data.get("request_fingerprint"),
        file_ids=data.get("file_ids", []),
        sub_task_ids=data.get("sub_task_ids", []),
        completed_files=data.get("completed_files", []),
        failed_files=data.get("failed_files", []),
    )


class InMemoryTaskRepository:
    def __init__(self) -> None:
        self._tasks: dict[str, TranslationTask] = {}
        self._file_tasks: dict[str, list[str]] = {}
        self._lock = asyncio.Lock()
        self._submission_locks: dict[str, asyncio.Lock] = {}

    def submission_lock(self, file_id: str) -> AbstractAsyncContextManager[None]:
        return self._submission_locks.setdefault(file_id, asyncio.Lock())

    async def save(self, task: TranslationTask) -> None:
        async with self._lock:
            self._tasks[task.task_id] = task
            if task.file_id:
                ids = self._file_tasks.setdefault(task.file_id, [])
                if task.task_id not in ids:
                    ids.insert(0, task.task_id)

    async def get(self, task_id: str) -> TranslationTask | None:
        return self._tasks.get(task_id)

    async def list_by_file(self, file_id: str) -> list[TranslationTask]:
        return [self._tasks[item] for item in self._file_tasks.get(file_id, [])]

    async def delete_for_file(self, file_id: str, *, recursive: bool) -> list[str]:
        async with self._lock:
            ids = self._file_tasks.pop(file_id, [])
            deleted = [file_id] if ids else []
            if recursive:
                for task_id in ids:
                    self._tasks.pop(task_id, None)
                deleted.extend(ids)
            return deleted

    async def record_child_completion(self, task: TranslationTask) -> None:
        if not task.parent_task_id or not task.file_id:
            return
        async with self._lock:
            parent = self._tasks.get(task.parent_task_id)
            if parent is None:
                return
            target = (
                parent.completed_files
                if task.status is TaskStatus.COMPLETED
                else parent.failed_files
            )
            if task.file_id not in target:
                target.append(task.file_id)
            if len(parent.completed_files) + len(parent.failed_files) >= len(parent.file_ids):
                parent.status = TaskStatus.COMPLETED
                parent.end_at = task.end_at

    async def ping(self) -> bool:
        return True

    async def close(self) -> None:
        return None


class RedisTaskRepository:
    def __init__(self, redis_url: str) -> None:
        try:
            from redis.asyncio import from_url
        except ImportError as exc:
            raise RuntimeError("Install the 'redis' dependency to use the Redis backend") from exc
        self._client = from_url(redis_url, decode_responses=True)  # type: ignore[no-untyped-call]

    def submission_lock(self, file_id: str) -> AbstractAsyncContextManager[None]:
        key_hash = sha256(file_id.encode("utf-8")).hexdigest()
        return cast(
            AbstractAsyncContextManager[None],
            self._client.lock(
                f"lock:file-service-translation:submit:{key_hash}", timeout=120, blocking_timeout=60
            ),
        )

    async def save(self, task: TranslationTask) -> None:
        await self._client.set("file-service-task:" + task.task_id, _task_to_json(task))
        if task.file_id:
            await self._client.zadd(
                "file-service-file:" + task.file_id, {task.task_id: task.start_at}
            )

    async def get(self, task_id: str) -> TranslationTask | None:
        raw = await self._client.get("file-service-task:" + task_id)
        return _task_from_mapping(json.loads(raw)) if raw else None

    async def list_by_file(self, file_id: str) -> list[TranslationTask]:
        ids = await self._client.zrevrange("file-service-file:" + file_id, 0, -1)
        tasks = [await self.get(task_id) for task_id in ids]
        return [task for task in tasks if task is not None]

    async def delete_for_file(self, file_id: str, *, recursive: bool) -> list[str]:
        ids = await self._client.zrevrange("file-service-file:" + file_id, 0, -1)
        if not ids:
            return []
        keys = (
            ["file-service-file:" + file_id, *["file-service-task:" + item for item in ids]]
            if recursive
            else ["file-service-file:" + file_id]
        )
        await self._client.delete(*keys)
        return keys

    async def record_child_completion(self, task: TranslationTask) -> None:
        if not task.parent_task_id or not task.file_id:
            return
        async with self._client.lock(
            f"lock:file-service-translation:{task.parent_task_id}", timeout=10
        ):
            parent = await self.get(task.parent_task_id)
            if parent is None:
                return
            target = (
                parent.completed_files
                if task.status is TaskStatus.COMPLETED
                else parent.failed_files
            )
            if task.file_id not in target:
                target.append(task.file_id)
            if len(parent.completed_files) + len(parent.failed_files) >= len(parent.file_ids):
                parent.status = TaskStatus.COMPLETED
                parent.end_at = task.end_at
            await self.save(parent)

    async def ping(self) -> bool:
        return bool(await self._client.ping())

    async def close(self) -> None:
        await self._client.aclose()
