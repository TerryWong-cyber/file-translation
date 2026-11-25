from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from file_translation.api.dependencies import ContainerDependency
from file_translation.infrastructure.url_files import fetch_file

router = APIRouter()


class URLImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file_url: str = Field(min_length=1, max_length=16384)
    filename: str | None = None


@router.post("/api/files/import-url", status_code=201)
async def import_url(data: URLImportRequest, container: ContainerDependency):
    remote = await fetch_file(
        data.file_url,
        data.filename,
        max_bytes=100 * 1024 * 1024,
        timeout_seconds=120,
        allowed_hosts=container.settings.url_import_allowed_hosts,
    )
    try:
        return await container.storage.files.upload(
            container.http_client,
            remote.filename,
            remote.file,
            remote.content_type,
            {"source": "file-translation", "kind": "url-import"},
        )
    finally:
        remote.file.close()
