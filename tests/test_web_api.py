from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4
from zipfile import ZipFile

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.responses import Response

from file_translation.application.services import TranslationService
from file_translation.bootstrap import Container
from file_translation.infrastructure.config import Settings
from file_translation.infrastructure.file_service_client import FileServiceError
from file_translation.infrastructure.repositories import InMemoryTaskRepository
from file_translation.main import create_app
from test_api import ApiStorage, ApiTranslator, NoopConverter


@pytest.fixture
def web_client():
    settings = Settings(task_backend="memory")
    tasks, storage = InMemoryTaskRepository(), ApiStorage()
    http = httpx.AsyncClient()

    async def upload(client, filename, content, mime, metadata):
        assert metadata == {"source": "translation-web", "kind": "document"}
        return await storage.upload(filename, content)

    async def content(file_id, download=False):
        data = await storage.download(file_id)
        return Response(
            data, media_type="application/pdf", headers={"Cache-Control": "private, no-store"}
        )

    storage.files = SimpleNamespace(upload=upload, content_response=content)
    service = TranslationService(tasks, storage, ApiTranslator(), NoopConverter())
    container = Container(settings, service, tasks, storage, http)
    with TestClient(create_app(settings, container=container)) as client:
        yield client, container


def test_document_upload_async_translation_and_file_content(web_client):
    client, container = web_client
    uploaded = client.post(
        "/api/web/documents/upload", files={"file": ("notes.pdf", b"%PDF-1.4 test")}
    )
    assert uploaded.status_code == 200, uploaded.text
    file_id = uploaded.json()["file_id"]
    assert "no-store" in uploaded.headers["cache-control"]
    accepted = client.post("/api/web/documents/translate", json={"file_id": file_id})
    assert accepted.status_code == 202, accepted.text
    task_id = accepted.json()["task_id"]
    state = client.get(f"/api/web/documents/tasks/{task_id}")
    assert state.status_code == 200
    task = state.json()
    assert task["task_status"] == "completed"
    assert task["file_id"] == file_id
    assert task["language"] == "any_zh"
    assert task["result"]["files"][0]["file_id"] != file_id
    assert "no-store" in state.headers["cache-control"]
    assert client.get(f"/api/web/documents/files/{file_id}/content").content == b"%PDF-1.4 test"
    container.storage.revoked.add(file_id)
    assert client.get(f"/api/web/documents/files/{file_id}/content").status_code == 404


def test_document_translation_accepts_selected_language(web_client):
    client, _ = web_client
    uploaded = client.post(
        "/api/web/documents/upload", files={"file": ("notes.pdf", b"%PDF-1.4 test")}
    )
    file_id = uploaded.json()["file_id"]
    accepted = client.post(
        "/api/web/documents/translate",
        json={"file_id": file_id, "language": "any_en"},
    )
    assert accepted.status_code == 202, accepted.text
    task = client.get(f"/api/web/documents/tasks/{accepted.json()['task_id']}").json()
    assert task["language"] == "any_en"


def test_docx_xlsx_uploads_keep_document_storage(web_client):
    client, _ = web_client
    for ext, member in (("docx", "word/document.xml"), ("xlsx", "xl/workbook.xml")):
        stream = BytesIO()
        with ZipFile(stream, "w") as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr(member, "<document/>")
        response = client.post(
            "/api/web/documents/upload", files={"file": (f"notes.{ext}", stream.getvalue())}
        )
        assert response.status_code == 200, response.text


def test_bad_documents_and_invalid_ids_are_rejected(web_client):
    client, _ = web_client
    for name, content, status in (
        ("a.txt", b"text", 400),
        ("a.pdf", b"fake", 400),
        ("a.docx", b"notzip", 400),
        ("a.xlsx", b"notzip", 400),
        ("a.pdf", b"", 413),
        ("a.pdf", b"x" * (20 * 1024 * 1024 + 1), 413),
    ):
        response = client.post("/api/web/documents/upload", files={"file": (name, content)})
        assert response.status_code == status, response.text
    assert (
        client.post("/api/web/documents/translate", json={"file_id": "legacy/key"}).status_code
        == 422
    )
    assert (
        client.post(
            "/api/web/documents/translate", json={"file_id": str(uuid4()), "bucket": "old"}
        ).status_code
        == 422
    )
    assert client.get("/api/web/documents/tasks/invalid").status_code == 422
    assert (
        client.get(
            f"/api/web/documents/files/{uuid4()}/content", headers={"Range": "bytes=0-1"}
        ).status_code
        == 400
    )


def test_upload_failure_preserves_file_id_without_retry(web_client):
    client, container = web_client
    file_id, calls = str(uuid4()), []

    async def fail(*args, **kwargs):
        calls.append(1)
        error = FileServiceError(502, "signing_unavailable")
        error.file_id = file_id
        raise error

    container.storage.files.upload = fail
    response = client.post("/api/web/documents/upload", files={"file": ("a.pdf", b"%PDF-1.4")})
    assert response.status_code == 502
    assert response.json()["file_id"] == file_id
    assert len(calls) == 1
