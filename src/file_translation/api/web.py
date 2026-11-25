"""Endpoints for a static translation UI, sharing native tasks and File Service storage."""

from io import BytesIO
from pathlib import PurePosixPath
from typing import Annotated
from uuid import UUID
from zipfile import BadZipFile, ZipFile

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from file_translation.api.dependencies import ContainerDependency
from file_translation.api.translation import submit_translation
from file_translation.contracts.translation import TaskResponse, TranslationRequest

router = APIRouter(prefix="/api/web/documents", tags=["translation-workbench"])
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
DOCUMENT_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


class WebTranslationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file_id: UUID
    language: str = Field(default="any_zh", min_length=1, max_length=32)


@router.post("/upload")
async def upload_document(file: Annotated[UploadFile, File()], container: ContainerDependency):
    try:
        filename = PurePosixPath((file.filename or "document").replace("\\", "/")).name
        filename = "".join(c for c in filename if ord(c) >= 32 and ord(c) != 127)[:255]
        extension = filename.rsplit(".", 1)[-1].lower()
        if extension not in DOCUMENT_TYPES:
            raise HTTPException(400, "请选择 PDF、DOCX 或 XLSX 文档。")
        content = await file.read(MAX_UPLOAD_BYTES + 1)
        if not content or len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "文件必须介于 1 B 到 20 MB。")
        valid = content.startswith(b"%PDF-")
        if extension != "pdf":
            try:
                with ZipFile(BytesIO(content)) as archive:
                    names = set(archive.namelist())
                    expected = "word/document.xml" if extension == "docx" else "xl/workbook.xml"
                    valid = "[Content_Types].xml" in names and expected in names
            except BadZipFile:
                valid = False
        if not valid:
            raise HTTPException(400, "文档内容与文件格式不符。")
        # Reuse the container's configured storage adapter and central file namespace.
        artifact = await container.storage.files.upload(
            container.http_client,
            filename,
            content,
            DOCUMENT_TYPES[extension],
            {"source": "translation-web", "kind": "document"},
        )
        return JSONResponse(artifact, headers={"Cache-Control": "no-store"})
    finally:
        await file.close()


@router.post("/translate", status_code=202)
async def translate_document(
    body: WebTranslationRequest,
    background_tasks: BackgroundTasks,
    container: ContainerDependency,
):
    return await submit_translation(
        TranslationRequest(file_id=body.file_id, language=body.language, is_convert_to_image=True),
        background_tasks,
        container,
    )


@router.get("/tasks/{task_id}", response_model=TaskResponse)
async def document_task(task_id: UUID, container: ContainerDependency):
    task = await container.service.get_task(task_id=str(task_id), file_id=None)
    return JSONResponse(
        TaskResponse.from_domain(task).model_dump(), headers={"Cache-Control": "no-store"}
    )


@router.get("/files/{file_id}/content")
async def file_content(
    file_id: UUID,
    request: Request,
    container: ContainerDependency,
    download: bool = False,
):
    if request.headers.get("range"):
        raise HTTPException(400, "range_not_supported")
    return await container.storage.files.content_response(str(file_id), download)
