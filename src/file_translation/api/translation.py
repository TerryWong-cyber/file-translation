from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, status

from file_translation.api.dependencies import ContainerDependency
from file_translation.api.schemas import CacheClearedResponse, ClearCacheRequest
from file_translation.bootstrap import Container
from file_translation.contracts.translation import (
    BatchTranslationRequest,
    TaskAcceptedResponse,
    TaskResponse,
    TranslationRequest,
)
from file_translation.domain.models import FileType

router = APIRouter()


async def submit_translation(
    data: TranslationRequest,
    background_tasks: BackgroundTasks,
    container: Container,
    *,
    expected_type: FileType | None = None,
    force_retry: bool = False,
) -> TaskAcceptedResponse:
    task_id = await container.service.submit(
        data.to_command(),
        background_tasks.add_task,
        expected_type=expected_type,
        force_retry=force_retry,
    )
    return TaskAcceptedResponse(task_id=task_id)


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
    return await submit_translation(data, background_tasks, container)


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
    return await submit_translation(data, background_tasks, container, force_retry=True)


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
    return await submit_translation(data, background_tasks, container, expected_type=FileType.PDF)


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
    return await submit_translation(data, background_tasks, container, expected_type=FileType.DOCX)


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
    return await submit_translation(data, background_tasks, container, expected_type=FileType.XLSX)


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
