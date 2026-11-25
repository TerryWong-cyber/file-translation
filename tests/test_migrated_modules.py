from io import BytesIO

import fitz
import httpx
import openpyxl
import pytest
import requests
from docx import Document

from file_storage import A_ID, REPORT_ID, MemoryFiles
from file_translation.domain.models import (
    FileType,
    TranslationCommand,
    TranslationOptions,
)
from file_translation.infrastructure.adapters import LayoutDocumentTranslator
from file_translation.infrastructure.config import Settings
from file_translation.infrastructure.documents import call_translation_api, pdf_translation
from file_translation.infrastructure.documents.docx_editor import (
    extract_docx_elements,
    modify_docx_elements,
)
from file_translation.infrastructure.documents.xlsx_editor import (
    extract_xlsx_texts,
    modify_xlsx_elements,
)
from file_translation.infrastructure.service_identity import user_scope


def test_docx_editor_roundtrip() -> None:
    doc = Document()
    doc.add_paragraph("Hello")
    table = doc.add_table(rows=1, cols=1)
    table.cell(0, 0).text = "Hello"
    texts, images = extract_docx_elements(doc, "a.docx")
    assert texts == ["Hello", "Hello"]
    assert not images
    output = modify_docx_elements(doc, "a.docx", {"Hello": "你好"})
    restored = Document(BytesIO(output))
    assert restored.paragraphs[0].text == "你好"
    assert restored.tables[0].cell(0, 0).text == "你好"


def test_xlsx_preserves_formulas() -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = "Hello"
    ws["A2"] = "=SUM(1,2)"
    stream = BytesIO()
    wb.save(stream)
    raw = stream.getvalue()
    _, texts = extract_xlsx_texts(raw)
    assert texts[ws.title] == ["Hello"]
    output = modify_xlsx_elements(raw, "a.xlsx", {"Hello": "你好"})
    restored = openpyxl.load_workbook(BytesIO(output))
    assert restored.active["A1"].value == "你好"
    assert restored.active["A2"].value == "=SUM(1,2)"


def test_text_upstream_failure_is_not_treated_as_original_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise requests.ConnectionError("connection refused")

    monkeypatch.setattr(call_translation_api.requests, "post", fail)
    with pytest.raises(RuntimeError, match="Text translation service unavailable"):
        call_translation_api.batch_translate_texts(["Hello world"])


def test_pdf_span_failure_is_not_silently_copied(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(**kwargs: object) -> None:
        raise RuntimeError("connection refused")

    monkeypatch.setattr(pdf_translation, "call_inference_api_v2", fail)
    with pytest.raises(RuntimeError, match="PDF text translation batch 0 failed"):
        pdf_translation.add_translated_texts([[{"text": "Hello world"}]])


@pytest.mark.parametrize("owner", [None, "alice"])
def test_image_translation_accepts_current_rest_contract(monkeypatch, owner):
    from unittest.mock import AsyncMock

    from file_translation.infrastructure.file_service_client import FileServiceClient

    source = {"file_id": A_ID, "file_url": "https://files.test/source"}
    output = {"file_id": REPORT_ID, "file_url": "https://files.test/result"}
    monkeypatch.setattr(FileServiceClient, "upload", AsyncMock(return_value=source))
    monkeypatch.setattr(FileServiceClient, "download_bytes", AsyncMock(return_value=b"translated"))
    client_class = httpx.AsyncClient
    monkeypatch.setenv("FILE_TRANSLATION_IMAGE_SERVICE_TOKEN", "image-token")

    def handle(request):
        import json

        payload = json.loads(request.content)
        assert request.headers.get("X-User-ID") == owner
        assert request.headers.get("Authorization") == ("Bearer image-token" if owner else None)
        assert payload == {"image_url": source["file_url"], "language": "any_zh", "segment": False}
        return httpx.Response(200, json={"status": "success", "files": [output], "data": []})

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: client_class(transport=httpx.MockTransport(handle), **kwargs),
    )
    with user_scope(owner):
        original, result, content, data = call_translation_api.translate_image_content(
            b"image", "a.png"
        )
    assert original == source and result == output and content == b"translated" and data == []


@pytest.mark.asyncio
async def test_direct_image_translation_accepts_current_rest_contract(monkeypatch):
    monkeypatch.setenv("FILE_TRANSLATION_IMAGE_SERVICE_TOKEN", "image-token")

    def respond(request):
        import json

        payload = json.loads(request.content)
        assert request.headers["Authorization"] == "Bearer image-token"
        assert request.headers["X-User-ID"] == "alice"
        assert set(payload) == {"image_url", "language", "segment"}
        return httpx.Response(
            200,
            json={
                "status": "success",
                "files": [{"file_id": REPORT_ID, "file_url": "https://files.test/result"}],
                "data": [],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        translator = LayoutDocumentTranslator(client, Settings(), MemoryFiles({A_ID: b"image"}))
        with user_scope("alice"):
            result = await translator.translate_image(TranslationCommand(A_ID))
    assert result.files[0]["file_id"] == REPORT_ID and result.translations == []


@pytest.mark.asyncio
@pytest.mark.parametrize("file_type", [FileType.PDF, FileType.DOCX, FileType.XLSX])
async def test_packaged_translator_roundtrip(
    file_type: FileType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FILE_TRANSLATION_PDF_FONT_PATH", raising=False)

    def translate(**kwargs: object) -> list[str]:
        return ["你好"]

    monkeypatch.setattr(call_translation_api, "call_inference_api_v2", translate)
    monkeypatch.setattr(pdf_translation, "call_inference_api_v2", translate)
    stream = BytesIO()
    if file_type is FileType.PDF:
        with fitz.open() as pdf:
            pdf.new_page().insert_text((72, 72), "Hello")
            raw = pdf.tobytes()
    elif file_type is FileType.DOCX:
        doc = Document()
        doc.add_paragraph("Hello")
        doc.save(stream)
        raw = stream.getvalue()
    else:
        workbook = openpyxl.Workbook()
        workbook.active["A1"] = "Hello"
        workbook.save(stream)
        raw = stream.getvalue()
    async with httpx.AsyncClient() as client:
        engine = LayoutDocumentTranslator(client, Settings(), MemoryFiles())
        output, _ = await engine.translate(
            file_type,
            raw,
            TranslationCommand(
                REPORT_ID,
                filename=f"test.{file_type.value}",
                options=TranslationOptions(convert_to_images=False),
            ),
        )
    assert isinstance(output, bytes)
    if file_type is FileType.PDF:
        with fitz.open(stream=output, filetype="pdf") as restored:
            assert "你好" in restored[0].get_text()
    elif file_type is FileType.DOCX:
        assert Document(BytesIO(output)).paragraphs[0].text == "你好"
    else:
        assert openpyxl.load_workbook(BytesIO(output)).active["A1"].value == "你好"
