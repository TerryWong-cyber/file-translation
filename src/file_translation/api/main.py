from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from file_translation.api.errors import register_exception_handlers
from file_translation.api.router import router
from file_translation.bootstrap import Container
from file_translation.infrastructure.config import Settings
from file_translation.infrastructure.service_identity import UserContextMiddleware
from file_translation.infrastructure.tracking import tracking
from file_translation.mcp.transport import MCPTransport


def create_app(
    settings: Settings | None = None,
    *,
    container: Container | None = None,
) -> FastAPI:
    resolved_settings = settings or Settings()
    mcp = MCPTransport()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        resources = container or Container.build(resolved_settings)
        app.state.container = resources
        try:
            async with mcp.run(resources.service, resolved_settings):
                yield
        finally:
            await resources.close()

    logging.basicConfig(
        level=resolved_settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    app = FastAPI(title="File Translation API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=resolved_settings.cors_origins != ["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    tracking.install(app, user_auth=False)
    # Authenticate with the route's credential before the tracker binds the request owner.
    app.add_middleware(
        UserContextMiddleware,
        token=lambda scope: (
            tracking.token
            if scope["path"].startswith("/internal/task-tracking/")
            else os.getenv("INTERNAL_SERVICE_TOKEN") or tracking.token
        ),
    )
    register_exception_handlers(app)
    app.include_router(router)
    app.add_route(mcp.path, mcp, name="mcp", include_in_schema=False)
    return app
