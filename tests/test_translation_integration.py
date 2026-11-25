from io import BytesIO
from unittest.mock import Mock

import fitz
import httpx
import pytest
from docx import Document
from fastapi.testclient import TestClient
from openpyxl import Workbook
from PIL import Image

from file_storage import A_ID, REPORT_ID, MemoryFiles
from file_translation.api.main import create_app
from file_translation.domain.models import FileType
from file_translation.infrastructure.adapters import HttpDocumentConverter
from file_translation.infrastructure.config import Settings
from file_translation.infrastructure.documents import (
    docx_translation,
    pdf_translation,
    xlsx_translation,
)
from file_translation.infrastructure.service_identity import delegated_user_id, user_scope
from file_translation.infrastructure.tracking import tracking


def test_task_center_and_delegated_callers_use_separate_credentials(monkeypatch):
    monkeypatch.setattr(tracking, "enabled", True)
    monkeypatch.setattr(tracking, "token", "callback-token")
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", "translation-token")
    monkeypatch.setattr(tracking, "start_delivery", Mock())
    monkeypatch.setattr(tracking, "stop_delivery", Mock())
    monkeypatch.setattr(tracking, "get", lambda native_id: {"owner": delegated_user_id()})

    with TestClient(create_app(Settings(task_backend="memory"))) as client:
        callback = {"Authorization": "Bearer callback-token", "X-User-ID": "alice"}
        caller = {"Authorization": "Bearer translation-token", "X-User-ID": "alice"}
        path = "/internal/task-tracking/task-id"
        assert client.get(path, headers=callback).json() == {"owner": "alice"}
        assert client.get(path, headers=caller).status_code == 401
        assert client.get("/health/live", headers=caller).status_code == 200
        assert client.get("/health/live", headers=callback).status_code == 401


@pytest.mark.parametrize("file_type", [FileType.DOCX, FileType.XLSX])
def test_embedded_image_workers_use_the_callers_identity(monkeypatch, file_type):
    stream = BytesIO()
    module = docx_translation if file_type == FileType.DOCX else xlsx_translation
    owners = []

    def capture(*_args):
        owners.append(delegated_user_id())
        return {}

    monkeypatch.setattr(module, "add_translated_images", capture)
    with user_scope("alice"):
        if file_type == FileType.DOCX:
            Document().save(stream)
            module.translate_docx(stream.getvalue(), "test.docx", True)
        else:
            Workbook().save(stream)
            module.translate_xlsx(stream.getvalue(), "test.xlsx", True)
    assert owners == ["alice"]


def test_pdf_image_translation_keeps_owner_in_both_worker_pools(monkeypatch):
    monkeypatch.delenv("FILE_TRANSLATION_PDF_FONT_PATH", raising=False)
    with BytesIO() as image:
        Image.new("RGB", (240, 240), "white").save(image, "PNG")
        with fitz.open() as pdf:
            page = pdf.new_page()
            page.insert_image(fitz.Rect(10, 10, 250, 250), stream=image.getvalue())
            source = pdf.tobytes()

    owners = []

    def translate_image(content, *_args):
        owners.append(delegated_user_id())
        return None, None, content, []

    monkeypatch.setattr(pdf_translation, "if_page_needs_ocr", lambda _page: False)
    monkeypatch.setattr(pdf_translation, "translate_image_content", translate_image)
    with user_scope("alice"):
        result, pages = pdf_translation.translate_pdf(source, "photo.pdf", is_process_images=True)
    assert owners == ["alice"]
    assert result.startswith(b"%PDF-") and len(pages[0]["page_image_data"]) == 1


async def test_document_preview_keeps_owner_for_import_conversion_and_poll(monkeypatch):
    monkeypatch.setenv("FILE_TRANSLATION_CONVERTER_TOKEN", "converter-token")
    with fitz.open() as pdf:
        pdf.new_page()
        data = pdf.tobytes()
    files = MemoryFiles({A_ID: b"source", REPORT_ID: data})
    calls = []

    def converter(request):
        assert request.headers["x-user-id"] == "alice"
        assert request.headers["authorization"] == "Bearer converter-token"
        calls.append(request.url.path)
        return httpx.Response(
            200,
            json={
                "/api/files/import-url": {"id": "input", "targets": ["pdf"]},
                "/api/files/input/convert": {"id": "job", "status": "queued"},
                "/api/jobs/job": {"status": "completed", "files": [{"file_id": REPORT_ID}]},
            }[request.url.path],
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(converter)) as http:
        service = HttpDocumentConverter(
            http, Settings(converter_base_url="http://converter"), files
        )
        with user_scope("alice"):
            pages = await service.convert(FileType.DOCX, A_ID)
    assert len(pages) == 1 and pages[0]["filename"] == "page-1.png"
    assert calls == ["/api/files/import-url", "/api/files/input/convert", "/api/jobs/job"]
