"""Streamable HTTP endpoint and the lifetime of translations submitted through it."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from file_translation.application.services import TranslationJob, TranslationService
from file_translation.domain.models import TranslationCommand
from file_translation.infrastructure.config import Settings
from file_translation.mcp.server import create_mcp_server

logger = logging.getLogger(__name__)


async def _run_job(job: TranslationJob) -> None:
    try:
        await job()
    except Exception:
        # A repository or tracking failure in one job must not cancel its siblings.
        logger.exception("Could not finish background translation")


class MCPTransport:
    path = "/mcp"

    def __init__(self) -> None:
        self._app: ASGIApp | None = None

    @asynccontextmanager
    async def run(self, service: TranslationService, settings: Settings) -> AsyncIterator[None]:
        async with asyncio.TaskGroup() as jobs:

            def schedule(job: TranslationJob) -> None:
                jobs.create_task(_run_job(job))

            async def submit(command: TranslationCommand) -> str:
                return await service.submit(command, schedule)

            server = create_mcp_server(submit, service)
            app = server.streamable_http_app(
                streamable_http_path=self.path,
                host=settings.host,
                stateless_http=True,
                json_response=True,
                transport_security=TransportSecuritySettings(
                    enable_dns_rebinding_protection=True,
                    allowed_hosts=settings.mcp_allowed_hosts,
                    allowed_origins=settings.mcp_allowed_origins,
                ),
            )
            async with server.session_manager.run():
                self._app = app
                try:
                    yield
                finally:
                    self._app = None
            # Drain accepted work before the parent lifespan closes the container.

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self._app is None:
            await PlainTextResponse("Service unavailable", status_code=503)(scope, receive, send)
            return
        await self._app(scope, receive, send)
