from __future__ import annotations

import os
from typing import Annotated

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field

from file_translation.api.dependencies import get_container
from file_translation.api.schemas import (
    BatchTranslationRequest,
    CacheClearedResponse,
    ClearCacheRequest,
    HealthResponse,
    TaskAcceptedResponse,
    TaskResponse,
    TranslationRequest,
)
from file_translation.bootstrap import Container
from file_translation.domain.models import FileType
from file_translation.infrastructure.url_files import fetch_file

router = APIRouter()
ContainerDependency = Annotated[Container, Depends(get_container)]


async def _submit(
    data: TranslationRequest,
    background_tasks: BackgroundTasks,
    container: Container,
    *,
    expected_type: FileType | None = None,
    force_retry: bool = False,
) -> TaskAcceptedResponse:
    command = data.to_command()
    source = await container.storage.resolve(command.file_id)
    file_type = FileType.from_key(source["filename"])
    if expected_type is not None and file_type is not expected_type:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Expected a {expected_type.value} file, got {source['filename']}",
        )
    task_id, content = await container.service.prepare(command, force_retry=force_retry)
    if content is not None:
        background_tasks.add_task(container.service.execute, task_id, content, command)
    return TaskAcceptedResponse(task_id=task_id)


@router.get("/health/live", response_model=HealthResponse, tags=["health"])
async def liveness() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get("/health/ready", response_model=HealthResponse, tags=["health"])
async def readiness(container: ContainerDependency) -> HealthResponse:
    checks: dict[str, bool] = {}
    dependencies = (
        ("task_repository", container.tasks),
        ("object_storage", container.storage),
    )
    for name, dependency in dependencies:
        try:
            checks[name] = await dependency.ping()
        except Exception:
            checks[name] = False
    if not all(checks.values()):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"checks": checks},
        )
    return HealthResponse(status="ready", checks=checks)


@router.post(
    "/process_file/translation",
    response_model=TaskAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["translation"],
)
async def translate_file(
    data: TranslationRequest,
    background_tasks: BackgroundTasks,
    container: ContainerDependency,
) -> TaskAcceptedResponse:
    return await _submit(data, background_tasks, container)


@router.post(
    "/process_file/translation/retry",
    response_model=TaskAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["translation"],
)
async def retry_translation(
    data: TranslationRequest,
    background_tasks: BackgroundTasks,
    container: ContainerDependency,
) -> TaskAcceptedResponse:
    return await _submit(data, background_tasks, container, force_retry=True)


@router.post(
    "/process_file/pdf/translation",
    response_model=TaskAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["translation"],
)
async def translate_pdf(
    data: TranslationRequest,
    background_tasks: BackgroundTasks,
    container: ContainerDependency,
) -> TaskAcceptedResponse:
    return await _submit(data, background_tasks, container, expected_type=FileType.PDF)


@router.post(
    "/process_file/docx/translation",
    response_model=TaskAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["translation"],
)
async def translate_docx(
    data: TranslationRequest,
    background_tasks: BackgroundTasks,
    container: ContainerDependency,
) -> TaskAcceptedResponse:
    return await _submit(data, background_tasks, container, expected_type=FileType.DOCX)


@router.post(
    "/process_file/xlsx/translation",
    response_model=TaskAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["translation"],
)
async def translate_xlsx(
    data: TranslationRequest,
    background_tasks: BackgroundTasks,
    container: ContainerDependency,
) -> TaskAcceptedResponse:
    return await _submit(data, background_tasks, container, expected_type=FileType.XLSX)


@router.get(
    "/process_file/translation/task_status",
    response_model=TaskResponse,
    tags=["translation"],
)
async def task_status(
    container: ContainerDependency,
    task_id: Annotated[str | None, Query()] = None,
    file_id: Annotated[str | None, Query()] = None,
) -> TaskResponse:
    if not task_id and not file_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="task_id or file_id is required",
        )
    task = await container.service.get_task(task_id=task_id, file_id=file_id)
    return TaskResponse.from_domain(task)


@router.post(
    "/process_file/batch_translation",
    response_model=TaskAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["translation"],
)
async def translate_batch(
    data: BatchTranslationRequest,
    background_tasks: BackgroundTasks,
    container: ContainerDependency,
) -> TaskAcceptedResponse:
    commands = data.commands()
    for command in commands:
        source = await container.storage.resolve(command.file_id)
        if FileType.from_key(source["filename"]) is not FileType.IMAGE:
            raise HTTPException(422, "Batch translation currently supports images only")
    parent_id, work = await container.service.prepare_batch(commands)
    for task_id, content, command in work:
        background_tasks.add_task(container.service.execute, task_id, content, command)
    return TaskAcceptedResponse(task_id=parent_id)


@router.delete(
    "/process_file/clear_cache",
    response_model=CacheClearedResponse,
    tags=["translation"],
)
async def clear_cache(
    data: ClearCacheRequest, container: ContainerDependency
) -> CacheClearedResponse:
    deleted = await container.service.clear_cache(
        str(data.file_id), recursive=data.recursive_delete
    )
    message = "Cache cleared successfully" if deleted else "Cache not found; no action taken"
    return CacheClearedResponse(message=message, cleared_keys=deleted)


class URLImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file_url: str = Field(min_length=1, max_length=16384)
    filename: str | None = None


@router.post("/api/files/import-url", status_code=201)
async def import_url(data: URLImportRequest, container: ContainerDependency):
    hosts = [
        host.strip()
        for host in os.getenv("FILE_TRANSLATION_URL_IMPORT_ALLOWED_HOSTS", "").split(",")
        if host.strip()
    ]
    remote = await fetch_file(
        data.file_url,
        data.filename,
        max_bytes=100 * 1024 * 1024,
        timeout_seconds=120,
        allowed_hosts=hosts,
    )
    try:
        async with httpx.AsyncClient() as client:
            return await container.storage.files.upload(
                client,
                remote.filename,
                remote.file,
                remote.content_type,
                {"source": "file-translation", "kind": "url-import"},
            )
    finally:
        remote.file.close()
