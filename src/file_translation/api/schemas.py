from __future__ import annotations

from dataclasses import asdict
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from file_translation.domain.models import TranslationCommand, TranslationOptions, TranslationTask


class TranslationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file_id: UUID
    language: str = Field(default="any_zh", min_length=1)
    is_process_image: bool = False
    is_process_vectorgraph: bool = False
    is_convert_to_image: bool = True

    def to_command(self) -> TranslationCommand:
        return TranslationCommand(
            file_id=str(self.file_id),
            options=TranslationOptions(
                language=self.language,
                process_images=self.is_process_image,
                process_vector_graphs=self.is_process_vectorgraph,
                convert_to_images=self.is_convert_to_image,
            ),
        )


class BatchTranslationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file_ids: list[UUID] = Field(min_length=1, max_length=100)
    language: str = "any_zh"
    is_process_image: bool = False
    is_process_vectorgraph: bool = False
    is_convert_to_image: bool = True

    @field_validator("file_ids")
    @classmethod
    def unique(cls, values):
        if len(values) != len(set(values)):
            raise ValueError("file_ids must be unique")
        return values

    def commands(self):
        return [
            TranslationRequest(
                file_id=file_id,
                language=self.language,
                is_process_image=self.is_process_image,
                is_process_vectorgraph=self.is_process_vectorgraph,
                is_convert_to_image=self.is_convert_to_image,
            ).to_command()
            for file_id in self.file_ids
        ]


class ClearCacheRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file_id: UUID
    recursive_delete: bool = False


class TaskAcceptedResponse(BaseModel):
    task_id: str


class TaskResponse(BaseModel):
    task_id: str
    task_status: str
    file_id: str | None = None
    file_type: str | None = None
    language: str
    error_message: str | None = None
    result: dict[str, Any] | None = None
    start_at: float
    end_at: float | None = None
    parent_task_id: str | None = None
    file_ids: list[str]
    sub_task_ids: list[str]
    completed_files: list[str]
    failed_files: list[str]

    @classmethod
    def from_domain(cls, task: TranslationTask) -> TaskResponse:
        payload = asdict(task)
        payload["task_status"] = payload.pop("status")
        payload.pop("request_fingerprint", None)
        return cls.model_validate(payload)


class CacheClearedResponse(BaseModel):
    message: str
    cleared_keys: list[str]


class HealthResponse(BaseModel):
    status: str
    checks: dict[str, bool] | None = None
