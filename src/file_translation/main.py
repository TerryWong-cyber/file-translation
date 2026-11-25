"""ASGI and console entry points for the file translation service."""

import uvicorn

from file_translation.api.main import create_app
from file_translation.infrastructure.config import Settings

app = create_app()


def run() -> None:
    settings = Settings()
    uvicorn.run(app, host=settings.host, port=settings.port, log_level=settings.log_level.lower())


if __name__ == "__main__":
    run()
