from __future__ import annotations

import asyncio
from typing import Any

import httpx
from fastapi.testclient import TestClient

from file_storage import MISSING_ID, REPORT_ID, MemoryFiles
from file_translation.application.services import TranslationService
from file_translation.bootstrap import Container
from file_translation.domain.models import FileType, TranslationCommand, TranslationResult
from file_translation.infrastructure.config import Settings
from file_translation.infrastructure.repositories import InMemoryTaskRepository
from file_translation.main import create_app


class ApiStorage(MemoryFiles):
    def __init__(self):
        super().__init__({REPORT_ID: b"pdf"})


class ApiTranslator:
    async def translate(
        self, file_type: FileType, content: bytes, command: TranslationCommand
    ) -> tuple[bytes, list[dict[str, Any]]]:
        return b"translated", []

    async def translate_image(self, command: TranslationCommand) -> TranslationResult:
        raise AssertionError("not used")


class NoopConverter:
    async def convert(self, file_type: FileType, file_id: str) -> list[dict]:
        return []

    async def close(self) -> None:
        return None


def test_api_contract_and_background_execution() -> None:
    settings = Settings(task_backend="memory")
    tasks = InMemoryTaskRepository()
    storage = ApiStorage()
    http_client = httpx.AsyncClient()
    service = TranslationService(tasks, storage, ApiTranslator(), NoopConverter())
    container = Container(settings, service, tasks, storage, http_client)
    app = create_app(settings, container=container)

    with TestClient(app) as client:
        assert client.get("/health/live").json() == {"status": "ok", "checks": None}
        assert client.get("/health/ready").status_code == 200

        response = client.post(
            "/process_file/translation",
            json={
                "file_id": REPORT_ID,
                "is_convert_to_image": False,
            },
        )
        assert response.status_code == 202
        task_id = response.json()["task_id"]

        status_response = client.get(
            "/process_file/translation/task_status", params={"task_id": task_id}
        )
        assert status_response.status_code == 200
        payload = status_response.json()
        assert payload["task_status"] == "completed"
        assert payload["result"]["files"][0]["file_id"] != REPORT_ID
        assert payload["result"]["translated_url"].startswith("https://files.test/")


def test_api_uses_http_error_codes() -> None:
    settings = Settings(task_backend="memory")
    tasks = InMemoryTaskRepository()
    storage = ApiStorage()
    http_client = httpx.AsyncClient()
    service = TranslationService(tasks, storage, ApiTranslator(), NoopConverter())
    container = Container(settings, service, tasks, storage, http_client)
    app = create_app(settings, container=container)

    with TestClient(app) as client:
        missing = client.post(
            "/process_file/translation",
            json={"file_id": MISSING_ID},
        )
        assert missing.status_code == 404

        invalid = client.post(
            "/process_file/translation",
            json={"key": "../secret.pdf", "bucket": "source"},
        )
        assert invalid.status_code == 422

        mismatch = client.post("/process_file/docx/translation", json={"file_id": REPORT_ID})
        assert mismatch.status_code == 422
        assert mismatch.json() == {"detail": "Expected a docx file, got report.pdf"}


def test_retry_endpoint_creates_new_task_without_clearing_history() -> None:
    settings = Settings(task_backend="memory")
    tasks = InMemoryTaskRepository()
    storage = ApiStorage()
    http_client = httpx.AsyncClient()
    service = TranslationService(tasks, storage, ApiTranslator(), NoopConverter())
    container = Container(settings, service, tasks, storage, http_client)
    app = create_app(settings, container=container)
    request = {"file_id": REPORT_ID, "is_convert_to_image": False}

    with TestClient(app) as client:
        first = client.post("/process_file/translation", json=request)
        assert first.status_code == 202
        first_id = first.json()["task_id"]

        cached = client.post("/process_file/translation", json=request)
        assert cached.json()["task_id"] == first_id

        retry = client.post("/process_file/translation/retry", json=request)
        assert retry.status_code == 202
        retry_id = retry.json()["task_id"]
        assert retry_id != first_id
        assert (
            client.get(
                "/process_file/translation/task_status", params={"task_id": first_id}
            ).json()["task_status"]
            == "completed"
        )
        assert (
            client.get(
                "/process_file/translation/task_status", params={"file_id": REPORT_ID}
            ).json()["task_id"]
            == retry_id
        )


def test_retry_endpoint_rejects_running_duplicate() -> None:
    settings = Settings(task_backend="memory")
    tasks = InMemoryTaskRepository()
    storage = ApiStorage()
    http_client = httpx.AsyncClient()
    service = TranslationService(tasks, storage, ApiTranslator(), NoopConverter())
    container = Container(settings, service, tasks, storage, http_client)
    command = TranslationCommand(REPORT_ID)
    running_id, _ = asyncio.run(service.prepare(command))

    with TestClient(create_app(settings, container=container)) as client:
        response = client.post(
            "/process_file/translation/retry",
            json={"file_id": REPORT_ID},
        )
    assert response.status_code == 409
    assert response.json()["task_id"] == running_id
