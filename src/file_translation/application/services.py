from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from functools import partial
from hashlib import sha256
from pathlib import PurePosixPath
from time import time
from uuid import uuid4

from file_translation.application.ports import (
    DocumentConverter,
    DocumentTranslator,
    FileStorage,
    TaskRepository,
)
from file_translation.domain.models import (
    FileType,
    SourceFileNotFoundError,
    TaskAlreadyRunningError,
    TaskNotFoundError,
    TaskStatus,
    TranslationCommand,
    TranslationResult,
    TranslationTask,
    UnsupportedFileTypeError,
)
from file_translation.infrastructure.tracking import tracking

logger = logging.getLogger(__name__)

TranslationJob = Callable[[], Awaitable[None]]


class TranslationService:
    def __init__(
        self,
        tasks: TaskRepository,
        storage: FileStorage,
        translator: DocumentTranslator,
        converter: DocumentConverter,
    ) -> None:
        self._tasks = tasks
        self._storage = storage
        self._translator = translator
        self._converter = converter

    async def submit(
        self,
        command: TranslationCommand,
        schedule: Callable[[TranslationJob], None],
        *,
        expected_type: FileType | None = None,
        force_retry: bool = False,
    ) -> str:
        task_id, content = await self.prepare(
            command, expected_type=expected_type, force_retry=force_retry
        )
        if content is not None:
            schedule(partial(self.execute, task_id, content, command))
        return task_id

    async def prepare(
        self,
        command: TranslationCommand,
        *,
        use_cache: bool = True,
        force_retry: bool = False,
        parent_task_id: str | None = None,
        expected_type: FileType | None = None,
    ) -> tuple[str, bytes | None]:
        source = await self._storage.resolve(command.file_id)
        command.filename = source["filename"]
        file_type = FileType.from_key(command.filename)
        if expected_type is not None and file_type is not expected_type:
            raise UnsupportedFileTypeError(command.filename, expected=expected_type)
        fingerprint = self._fingerprint(command)
        async with self._tasks.submission_lock(command.file_id):
            if use_cache or force_retry:
                matching = [
                    task
                    for task in await self._tasks.list_by_file(command.file_id)
                    if task.request_fingerprint == fingerprint
                ]
                for task in matching:
                    if task.status is TaskStatus.RUNNING:
                        if force_retry:
                            raise TaskAlreadyRunningError(task.task_id)
                        return task.task_id, None
                if use_cache and not force_retry and matching:
                    latest = matching[0]
                    if latest.status is TaskStatus.COMPLETED:
                        await self.get_task(task_id=latest.task_id, file_id=None)
                        return latest.task_id, None

            content = await self._storage.download(command.file_id)
            if not content:
                raise SourceFileNotFoundError(command.file_id)

            task = TranslationTask(
                task_id=str(uuid4()),
                status=TaskStatus.RUNNING,
                file_id=command.file_id,
                file_type=file_type,
                language=command.options.language,
                parent_task_id=parent_task_id,
                request_fingerprint=fingerprint,
            )
            await self._tasks.save(task)
            await asyncio.to_thread(
                tracking.start,
                task.task_id,
                "文件翻译 · " + command.options.language,
                queued=True,
                parent_native_id=task.parent_task_id,
            )
            return task.task_id, content

    async def prepare_batch(
        self, commands: list[TranslationCommand]
    ) -> tuple[str, list[tuple[str, bytes, TranslationCommand]]]:
        parent = TranslationTask(
            task_id=str(uuid4()),
            status=TaskStatus.RUNNING,
            file_ids=[command.file_id for command in commands],
        )
        await self._tasks.save(parent)
        await asyncio.to_thread(tracking.start, parent.task_id, "批量文件翻译", queued=True)
        work: list[tuple[str, bytes, TranslationCommand]] = []
        for command in commands:
            try:
                task_id, content = await self.prepare(
                    command, use_cache=False, parent_task_id=parent.task_id
                )
            except SourceFileNotFoundError:
                parent.failed_files.append(command.file_id)
                continue
            if content is not None:
                parent.sub_task_ids.append(task_id)
                work.append((task_id, content, command))
        if not work:
            parent.status = TaskStatus.FAILED
            parent.error_message = "No files passed validation"
            parent.end_at = time()
        await self._tasks.save(parent)
        if not work:
            await asyncio.to_thread(tracking.fail, parent.task_id)
        return parent.task_id, work

    async def execute(self, task_id: str, content: bytes, command: TranslationCommand) -> None:
        await asyncio.to_thread(tracking.write, task_id, "running")
        with tracking.scope(task_id):
            await self._execute(task_id, content, command)
        task = await self._tasks.get(task_id)
        if task and task.status is TaskStatus.COMPLETED:
            await asyncio.to_thread(
                tracking.finish, task_id, asdict(task.result) if task.result else {}
            )
        elif task:
            await asyncio.to_thread(tracking.fail, task_id)
        if task and task.parent_task_id:
            parent = await self._tasks.get(task.parent_task_id)
            if parent and parent.status is TaskStatus.COMPLETED:
                artifacts = []
                for child_id in parent.sub_task_ids:
                    child = await self._tasks.get(child_id)
                    if child and child.result:
                        artifacts.extend(child.result.files)
                if parent.failed_files and not parent.completed_files:
                    await asyncio.to_thread(tracking.fail, parent.task_id)
                else:
                    await asyncio.to_thread(
                        tracking.finish,
                        parent.task_id,
                        {
                            "files": artifacts,
                            "answer": (
                                f"批量处理结束：{len(parent.completed_files)} 个成功，"
                                f"{len(parent.failed_files)} 个失败。"
                            ),
                        },
                    )
            elif parent and parent.status is TaskStatus.FAILED:
                await asyncio.to_thread(tracking.fail, parent.task_id)

    async def _execute(self, task_id: str, content: bytes, command: TranslationCommand) -> None:
        task = await self._tasks.get(task_id)
        if task is None:
            logger.error("Task disappeared before execution", extra={"task_id": task_id})
            return

        try:
            if task.file_type is FileType.IMAGE:
                task.result = await self._translator.translate_image(command)
            else:
                file_type = task.file_type
                if file_type is None:
                    raise RuntimeError("Task has no file type")
                translated, translations = await self._translator.translate(
                    file_type, content, command
                )
                if translated is None:
                    raise RuntimeError("Translator returned no output")
                artifact = await self._storage.upload(
                    "translated_" + PurePosixPath(command.filename).name, translated
                )
                source = await self._storage.resolve(command.file_id)
                result = TranslationResult(
                    source_url=source["file_url"],
                    translated_url=artifact["file_url"],
                    translations=translations,
                    source_files=[source],
                    files=[artifact],
                )
                task.result = result
                if command.options.convert_to_images:
                    result.source_pages = await self._converter.convert(file_type, command.file_id)
                    result.translated_pages = await self._converter.convert(
                        file_type, artifact["file_id"]
                    )
                    if file_type is FileType.PDF:
                        for page in translations:
                            for entry in page.get("page_vectorgraph_data", []):
                                index = entry.get("page_idx")
                                if (
                                    isinstance(index, int)
                                    and 0 <= index < len(result.translated_pages)
                                    and entry.get("translated_file")
                                ):
                                    result.translated_pages[index] = entry["translated_file"]
                    result.source_pages_url = [file["file_url"] for file in result.source_pages]
                    result.translated_pages_url = [
                        file["file_url"] for file in result.translated_pages
                    ]
                task.result = result
            task.status = TaskStatus.COMPLETED
        except Exception as exc:
            logger.exception(
                "Translation task failed",
                extra={"task_id": task_id, "file_id": command.file_id},
            )
            task.status = TaskStatus.FAILED
            task.error_message = str(exc)
        finally:
            task.end_at = time()
            await self._tasks.save(task)
            if task.parent_task_id:
                await self._tasks.record_child_completion(task)

    async def get_task(self, *, task_id: str | None, file_id: str | None) -> TranslationTask:
        if task_id:
            task = await self._tasks.get(task_id)
        elif file_id:
            tasks = await self._tasks.list_by_file(file_id)
            task = tasks[0] if tasks else None
        else:
            raise ValueError("task_id or file_id is required")
        if task is None:
            raise TaskNotFoundError(task_id or file_id or "unknown")
        if task.file_id:
            await self._storage.resolve(task.file_id)
        for source_id in task.file_ids:
            await self._storage.resolve(source_id)
        if task.result:
            task.result.translations = await self._refresh_nested(task.result.translations)
            for name in ("source_files", "files", "source_pages", "translated_pages"):
                refs = getattr(task.result, name)
                setattr(
                    task.result,
                    name,
                    [await self._storage.resolve(file["file_id"]) for file in refs],
                )
            if task.result.source_files:
                task.result.source_url = task.result.source_files[0]["file_url"]
            if task.result.files:
                task.result.translated_url = task.result.files[0]["file_url"]
            task.result.source_pages_url = [file["file_url"] for file in task.result.source_pages]
            task.result.translated_pages_url = [
                file["file_url"] for file in task.result.translated_pages
            ]
        return task

    async def _refresh_nested(self, value):
        if isinstance(value, list):
            return [await self._refresh_nested(item) for item in value]
        if not isinstance(value, dict):
            return value
        if value.get("file_id") and "file_url" in value:
            return await self._storage.resolve(value["file_id"])
        refreshed = {key: await self._refresh_nested(item) for key, item in value.items()}
        for ref_key, url_key in (
            ("source_file", "source_vectorgraph_page_url"),
            ("translated_file", "translated_vectorgraph_page_url"),
        ):
            if refreshed.get(ref_key):
                refreshed[url_key] = refreshed[ref_key]["file_url"]
        for ref_key, url_key in (("source_files", "source_url"), ("files", "translated_url")):
            if refreshed.get(ref_key):
                refreshed[url_key] = refreshed[ref_key][0]["file_url"]
        return refreshed

    async def clear_cache(self, file_id: str, *, recursive: bool) -> list[str]:
        return await self._tasks.delete_for_file(file_id, recursive=recursive)

    @staticmethod
    def _fingerprint(command: TranslationCommand) -> str:
        payload = json.dumps(
            {"file_id": command.file_id, "options": asdict(command.options)},
            sort_keys=True,
            ensure_ascii=False,
        )
        return sha256(payload.encode("utf-8")).hexdigest()
