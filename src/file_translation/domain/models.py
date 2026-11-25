from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from time import time
from typing import Any


class FileType(StrEnum):
    IMAGE = "image"
    PDF = "pdf"
    DOCX = "docx"
    XLSX = "xlsx"

    @classmethod
    def from_key(cls, key: str) -> FileType:
        extension = key.rsplit(".", 1)[-1].lower() if "." in key else ""
        if extension in {"jpg", "jpeg", "png"}:
            return cls.IMAGE
        try:
            return cls(extension)
        except ValueError as exc:
            raise UnsupportedFileTypeError(key) from exc


class TaskStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass(slots=True)
class TranslationOptions:
    language: str = "any_zh"
    process_images: bool = False
    process_vector_graphs: bool = False
    convert_to_images: bool = True


@dataclass(slots=True)
class TranslationCommand:
    file_id: str
    filename: str = ""
    options: TranslationOptions = field(default_factory=TranslationOptions)


@dataclass(slots=True)
class TranslationResult:
    source_url: str
    translated_url: str
    translations: list[dict[str, Any]] = field(default_factory=list)
    source_pages_url: list[str] = field(default_factory=list)
    translated_pages_url: list[str] = field(default_factory=list)
    source_files: list[dict[str, Any]] = field(default_factory=list)
    files: list[dict[str, Any]] = field(default_factory=list)
    source_pages: list[dict[str, Any]] = field(default_factory=list)
    translated_pages: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class TranslationTask:
    task_id: str
    status: TaskStatus
    file_id: str | None = None
    file_type: FileType | None = None
    language: str = "any_zh"
    error_message: str | None = None
    result: TranslationResult | None = None
    start_at: float = field(default_factory=time)
    end_at: float | None = None
    parent_task_id: str | None = None
    request_fingerprint: str | None = None
    file_ids: list[str] = field(default_factory=list)
    sub_task_ids: list[str] = field(default_factory=list)
    completed_files: list[str] = field(default_factory=list)
    failed_files: list[str] = field(default_factory=list)


class TranslationError(Exception):
    """Base error for expected translation failures."""


class StorageUnavailableError(TranslationError):
    """Object storage configuration or connectivity is unavailable."""


class UnsupportedFileTypeError(TranslationError):
    def __init__(self, key: str, *, expected: FileType | None = None) -> None:
        message = (
            f"Expected a {expected.value} file, got {key}"
            if expected
            else f"Unsupported file type: {key}"
        )
        super().__init__(message)


class SourceFileNotFoundError(TranslationError):
    def __init__(self, file_id: str) -> None:
        super().__init__(f"Source file is missing or empty: {file_id}")


class TaskNotFoundError(TranslationError):
    def __init__(self, identifier: str) -> None:
        super().__init__(f"Translation task not found: {identifier}")


class TaskAlreadyRunningError(TranslationError):
    def __init__(self, task_id: str) -> None:
        self.task_id = task_id
        super().__init__(f"An identical translation task is still running: {task_id}")
