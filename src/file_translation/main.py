from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from file_translation.infrastructure.tracking import tracking

from file_translation.api.errors import register_exception_handlers
from file_translation.api.router import router
from file_translation.api.web import router as web_router
from file_translation.bootstrap import Container
from file_translation.infrastructure.config import Settings


def create_app(
    settings: Settings | None = None,
    *,
    container: Container | None = None,
) -> FastAPI:
    resolved_settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        resolved_container = container or Container.build(resolved_settings)
        app.state.container = resolved_container
        try:
            yield
        finally:
            await resolved_container.close()

    logging.basicConfig(
        level=resolved_settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    app = FastAPI(
        title="File Translation API",
        version="0.1.0",
        lifespan=lifespan,
    )
    allow_all = resolved_settings.cors_origins == ["*"]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=not allow_all,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    tracking.install(app)
    register_exception_handlers(app)
    app.include_router(router)
    app.include_router(web_router)
    return app


app = create_app()


def run() -> None:
    settings = Settings()
    uvicorn.run(
        "file_translation.main:app",
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    run()
