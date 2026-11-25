from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, Mock

import httpx
from mcp import Client

from file_storage import MISSING_ID, REPORT_ID, MemoryFiles
from file_translation.application.services import TranslationService
from file_translation.bootstrap import Container
from file_translation.infrastructure.config import Settings
from file_translation.infrastructure.repositories import InMemoryTaskRepository
from file_translation.infrastructure.service_identity import delegated_user_id
from file_translation.infrastructure.tracking import tracking
from file_translation.main import create_app
from file_translation.mcp import create_mcp_server


async def test_mcp_discovery_and_dry_run():
    submit = AsyncMock()
    service = Mock(spec=TranslationService)
    async with Client(create_mcp_server(submit, service), raise_exceptions=True) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        assert set(tools) == {"translate_file", "get_translation_task"}
        assert tools["get_translation_task"].annotations.read_only_hint
        schema = tools["translate_file"].input_schema
        assert schema["required"] == ["file_id"]
        assert schema["properties"]["file_id"]["format"] == "uuid"
        assert schema["properties"]["dry_run"]["default"] is False
        plan = await client.call_tool(
            "translate_file", {"file_id": REPORT_ID, "language": "any_en", "dry_run": True}
        )
        assert not plan.is_error
        assert plan.structured_content["status"] == "dry_run"
        assert plan.structured_content["arguments"]["file_id"] == REPORT_ID
        assert plan.structured_content["arguments"]["language"] == "any_en"
        invalid = await client.call_tool(
            "translate_file", {"file_id": "not-a-uuid", "dry_run": True}
        )
        assert invalid.is_error
    submit.assert_not_called()
    service.get_task.assert_not_called()


async def test_mcp_http_submission_status_and_permissions(monkeypatch):
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", "test-token")
    monkeypatch.setattr(tracking, "enabled", False)
    settings = Settings(task_backend="memory")
    tasks = InMemoryTaskRepository()
    storage = MemoryFiles({REPORT_ID: b"source"})
    release = asyncio.Event()
    owners = []

    async def translate(*args):
        owners.append(delegated_user_id())
        await asyncio.wait_for(release.wait(), timeout=5)
        return b"translated", []

    translator = AsyncMock()
    translator.translate.side_effect = translate
    service = TranslationService(tasks, storage, translator, AsyncMock())
    container = Container(settings, service, tasks, storage, httpx.AsyncClient())
    app = create_app(settings, container=container)

    headers = {
        "Accept": "application/json, text/event-stream",
        "X-User-ID": "alice",
        "Authorization": "Bearer test-token",
        "MCP-Protocol-Version": "2025-11-25",
    }
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost", headers=headers
        ) as client,
    ):

        async def rpc(method, params):
            response = await client.post(
                "/mcp",
                json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
            )
            assert response.status_code == 200, response.text
            return response.json()["result"]

        initialized = await rpc(
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "smoke", "version": "1"},
            },
        )
        assert initialized["serverInfo"]["name"] == "file-translation"
        rejected = await client.post("/mcp", headers={"Authorization": "invalid"})
        assert rejected.status_code == 401
        arguments = {"file_id": REPORT_ID, "is_convert_to_image": False}
        accepted = await rpc("tools/call", {"name": "translate_file", "arguments": arguments})
        task_id = accepted["structuredContent"]["task_id"]
        query = {"name": "get_translation_task", "arguments": {"task_id": task_id}}
        try:
            running = await rpc("tools/call", query)
            assert running["structuredContent"]["task_status"] == "running"
            repeat = await rpc("tools/call", {"name": "translate_file", "arguments": arguments})
            assert repeat["structuredContent"] == {"task_id": task_id}
        finally:
            release.set()
        async with asyncio.timeout(5):
            while True:
                status = (await rpc("tools/call", query))["structuredContent"]
                if status["task_status"] != "running":
                    break
                await asyncio.sleep(0.01)
        assert status["task_status"] == "completed", status
        assert status["result"]["files"][0]["filename"] == "translated_report.pdf"
        assert owners == ["alice"]
        rest = await client.get(
            "/process_file/translation/task_status", params={"task_id": task_id}
        )
        assert rest.json() == status
        storage.revoked.add(REPORT_ID)
        denied = await rpc("tools/call", query)
        assert denied["isError"]
        assert "Source file is missing" in denied["content"][0]["text"]
        missing = await rpc(
            "tools/call", {"name": "get_translation_task", "arguments": {"task_id": MISSING_ID}}
        )
        assert missing["isError"]
        assert "Translation task not found" in missing["content"][0]["text"]
