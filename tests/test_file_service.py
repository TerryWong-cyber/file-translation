from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from file_storage import REPORT_ID, MemoryFiles
from file_translation.api import files
from file_translation.application.services import TranslationService
from file_translation.domain.models import SourceFileNotFoundError, TranslationCommand
from file_translation.infrastructure.config import Settings
from file_translation.infrastructure.repositories import InMemoryTaskRepository
from file_translation.infrastructure.storage import FileServiceStorage
from file_translation.infrastructure.url_files import RemoteFile
from test_translation_service import FakeConverter, FakeTranslator


@pytest.mark.asyncio
async def test_ordinary_old_url_is_acquired_then_uploaded_as_a_new_copy(monkeypatch):
    streams = []

    async def fetch(url, filename, **kwargs):
        assert url == "https://oss.toolup.cn/file/old/report.pdf?signature=original"
        stream = BytesIO(b"source")
        streams.append(stream)
        return RemoteFile(stream, "report.pdf", "application/pdf", 6)

    async def upload(client, filename, content, mime, metadata):
        assert filename == "report.pdf" and content.read() == b"source"
        return {"file_id": str(uuid4())}

    monkeypatch.setattr(files, "fetch_file", fetch)
    request = files.URLImportRequest(
        file_url="https://oss.toolup.cn/file/old/report.pdf?signature=original"
    )
    async with httpx.AsyncClient() as client:
        container = SimpleNamespace(
            storage=SimpleNamespace(files=SimpleNamespace(upload=upload)),
            settings=Settings(),
            http_client=client,
        )
        first = await files.import_url(request, container)
        second = await files.import_url(request, container)
    assert first["file_id"] != second["file_id"]
    assert all(stream.closed for stream in streams)


@pytest.mark.asyncio
async def test_document_storage_uses_only_file_service_contract(monkeypatch):
    monkeypatch.setenv("FILE_SERVICE_BASE_URL", "https://files.test")
    monkeypatch.setenv("FILE_SERVICE_TOKEN", "backend-secret")
    actual = httpx.AsyncClient
    calls = []

    def handle(request):
        calls.append(request)
        assert request.url.host == "files.test"
        assert request.headers["Authorization"] == "Bearer backend-secret"
        if request.url.path.endswith("/download-url"):
            return httpx.Response(
                200,
                json={
                    "url": "https://files.test/content?token=fresh",
                    "expires_at": "2099-01-01T00:00:00Z",
                },
            )
        if request.url.path.endswith("/content"):
            return httpx.Response(200, content=b"result")
        if request.method == "POST":
            assert b'name="bucket_name"' not in request.content
            assert b'name="storage_namespace"' in request.content
        return httpx.Response(
            200,
            json={
                "id": REPORT_ID,
                "file_name": "result.pdf",
                "mime_type": "application/pdf",
                "size_bytes": 6,
            },
        )

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: actual(transport=httpx.MockTransport(handle), **kwargs),
    )
    storage = FileServiceStorage()
    artifact = await storage.upload("result.pdf", b"result")
    assert artifact["file_id"] == REPORT_ID
    assert await storage.download(REPORT_ID) == b"result"
    assert len(calls) == 4


@pytest.mark.asyncio
async def test_revoked_output_cannot_be_returned_from_task_cache():
    storage = MemoryFiles({REPORT_ID: b"source"})
    service = TranslationService(
        InMemoryTaskRepository(), storage, FakeTranslator(), FakeConverter()
    )
    command = TranslationCommand(REPORT_ID)
    task_id, content = await service.prepare(command)
    await service.execute(task_id, content, command)
    task = await service.get_task(task_id=task_id, file_id=None)
    storage.revoked.add(task.result.files[0]["file_id"])
    with pytest.raises(SourceFileNotFoundError):
        await service.get_task(task_id=task_id, file_id=None)

    with pytest.raises(SourceFileNotFoundError):
        await service.prepare(command)


@pytest.mark.asyncio
async def test_nested_page_artifacts_are_refreshed_and_checked():
    storage = MemoryFiles({REPORT_ID: b"source"})
    service = TranslationService(
        InMemoryTaskRepository(), storage, FakeTranslator(), FakeConverter()
    )
    source = await storage.resolve(REPORT_ID)
    value = [
        {
            "source_file": {**source, "file_url": "https://expired.test"},
            "source_vectorgraph_page_url": "https://expired.test",
        }
    ]
    fresh = await service._refresh_nested(value)
    assert fresh[0]["source_vectorgraph_page_url"] == source["file_url"]
    storage.revoked.add(REPORT_ID)
    with pytest.raises(SourceFileNotFoundError):
        await service._refresh_nested(value)
