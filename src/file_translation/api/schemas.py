from uuid import UUID

from pydantic import BaseModel, ConfigDict

from file_translation.contracts.translation import (
    BatchTranslationRequest,
    TaskAcceptedResponse,
    TaskResponse,
    TranslationRequest,
)

__all__ = [
    "BatchTranslationRequest",
    "CacheClearedResponse",
    "ClearCacheRequest",
    "HealthResponse",
    "TaskAcceptedResponse",
    "TaskResponse",
    "TranslationRequest",
]


class ClearCacheRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file_id: UUID
    recursive_delete: bool = False


class CacheClearedResponse(BaseModel):
    message: str
    cleared_keys: list[str]


class HealthResponse(BaseModel):
    status: str
    checks: dict[str, bool] | None = None
