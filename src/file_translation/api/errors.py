from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from file_translation.domain.models import (
    SourceFileNotFoundError,
    StorageUnavailableError,
    TaskAlreadyRunningError,
    TaskNotFoundError,
    TranslationError,
    UnsupportedFileTypeError,
)
from file_translation.infrastructure.file_service_client import FileServiceError


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(FileServiceError)
    async def file_error(request, exc):
        return JSONResponse(
            status_code=exc.status,
            content={
                "detail": exc.code,
                **({"file_id": exc.file_id} if hasattr(exc, "file_id") else {}),
            },
        )

    @app.exception_handler(TaskAlreadyRunningError)
    async def task_already_running(_: Request, exc: TaskAlreadyRunningError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"detail": str(exc), "task_id": exc.task_id},
        )

    @app.exception_handler(StorageUnavailableError)
    async def storage_unavailable(_: Request, exc: StorageUnavailableError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, content={"detail": str(exc)}
        )

    @app.exception_handler(SourceFileNotFoundError)
    async def source_not_found(_: Request, exc: SourceFileNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": str(exc)})

    @app.exception_handler(TaskNotFoundError)
    async def task_not_found(_: Request, exc: TaskNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": str(exc)})

    @app.exception_handler(UnsupportedFileTypeError)
    async def unsupported_type(_: Request, exc: UnsupportedFileTypeError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={"detail": str(exc)},
        )

    @app.exception_handler(TranslationError)
    async def translation_error(_: Request, exc: TranslationError) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content={"detail": str(exc)})
