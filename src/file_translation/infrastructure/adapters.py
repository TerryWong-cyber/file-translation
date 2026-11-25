from __future__ import annotations

import asyncio
import importlib
from typing import Any

import httpx

from file_translation.application.ports import DocumentConverter, DocumentTranslator
from file_translation.domain.models import FileType, TranslationCommand, TranslationResult
from file_translation.infrastructure.config import Settings
from file_translation.infrastructure.upstream import delegated_headers


class LayoutDocumentTranslator(DocumentTranslator):
    """Keeps document-layout algorithms behind the application translation port."""

    def __init__(self, http_client: httpx.AsyncClient, settings: Settings, storage) -> None:
        self._http = http_client
        self._settings = settings
        self._storage = storage

    async def translate(
        self, file_type: FileType, content: bytes, command: TranslationCommand
    ) -> tuple[bytes | None, list[dict[str, Any]]]:
        if file_type is FileType.PDF:
            module = importlib.import_module(
                "file_translation.infrastructure.documents.pdf_translation"
            )
            output, translations = await asyncio.to_thread(
                module.translate_pdf,
                content,
                command.filename,
                command.options.process_images,
                command.options.process_vector_graphs,
                command.options.language,
            )
            if not isinstance(output, bytes) or not output:
                raise RuntimeError("PDF translator returned no document bytes")
            return output, translations
        if file_type is FileType.DOCX:
            module = importlib.import_module(
                "file_translation.infrastructure.documents.docx_translation"
            )
            return await asyncio.to_thread(
                module.translate_docx,
                content,
                command.filename,
                command.options.process_images,
            )
        if file_type is FileType.XLSX:
            module = importlib.import_module(
                "file_translation.infrastructure.documents.xlsx_translation"
            )
            output = await asyncio.to_thread(
                module.translate_xlsx,
                content,
                command.filename,
                command.options.process_images,
            )
            return output, []
        raise ValueError(f"Document translator cannot process {file_type}")

    async def translate_image(self, command: TranslationCommand) -> TranslationResult:
        source = await self._storage.resolve(command.file_id)
        response = await self._http.post(
            self._settings.image_translation_url,
            headers=delegated_headers("FILE_TRANSLATION_IMAGE_SERVICE_TOKEN"),
            json={
                "image_url": source["file_url"],
                "language": command.options.language,
                "segment": False,
            },
        )
        response.raise_for_status()
        payload = response.json()
        if not payload.get("files"):
            raise RuntimeError("Image translation returned no File Service result")
        return TranslationResult(
            source_url=source["file_url"],
            translated_url=payload["files"][0]["file_url"],
            source_files=[source],
            files=payload["files"],
            translations=payload["data"],
        )


class HttpDocumentConverter(DocumentConverter):
    def __init__(self, http_client, settings, storage):
        self._http, self._settings, self._storage = http_client, settings, storage

    async def convert(self, file_type, file_id):
        pdf_id = file_id
        if file_type is not FileType.PDF:
            base = self._settings.converter_base_url.rstrip("/")
            if not base:
                return []
            source = await self._storage.resolve(file_id)
            headers = delegated_headers("FILE_TRANSLATION_CONVERTER_TOKEN")
            response = await self._http.post(
                base + "/api/files/import-url",
                headers=headers,
                json={"file_url": source["file_url"], "filename": source["filename"]},
            )
            response.raise_for_status()
            item = response.json()
            if "pdf" not in item["targets"]:
                return []
            response = await self._http.post(
                base + f"/api/files/{item['id']}/convert", json={"target": "pdf"}, headers=headers
            )
            response.raise_for_status()
            job = response.json()
            async with asyncio.timeout(self._settings.http_timeout_seconds):
                while job["status"] in {"queued", "converting"}:
                    await asyncio.sleep(0.5)
                    response = await self._http.get(
                        base + f"/api/jobs/{job['id']}", headers=headers
                    )
                    response.raise_for_status()
                    job = response.json()
            if job["status"] != "completed" or not job.get("files"):
                raise RuntimeError("Document preview conversion failed")
            pdf_id = job["files"][0]["file_id"]
        content = await self._storage.download(pdf_id)

        def render():
            import fitz

            with fitz.open(stream=content, filetype="pdf") as doc:
                if len(doc) > 500:
                    raise ValueError("Document preview exceeds 500 pages")
                pages = []
                total = 0
                for page in doc:
                    if page.rect.width * page.rect.height > 16_000_000:
                        raise ValueError("Preview page too large")
                    image = page.get_pixmap().tobytes("png")
                    total += len(image)
                    if total > 100 * 1024 * 1024:
                        raise ValueError("Document preview exceeds 100 MiB")
                    pages.append(image)
                return pages

        pages = await asyncio.to_thread(render)
        return [
            await self._storage.upload(f"page-{index + 1}.png", image)
            for index, image in enumerate(pages)
        ]

    async def close(self):
        return None
