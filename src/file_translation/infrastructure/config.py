from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv


def load_environment() -> None:
    """Load checkout configuration, or cwd configuration for an installed wheel."""
    module_path = Path(__file__).resolve()
    if module_path.parents[2].name == "src":
        env_file = module_path.parents[3] / ".env"
    else:
        env_file = Path.cwd() / ".env"
    load_dotenv(env_file, override=False, encoding="utf-8")


# Run before Settings defaults and document clients read process environment variables.
load_environment()


def _csv(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


@dataclass(frozen=True, slots=True)
class Settings:
    environment: str = field(
        default_factory=lambda: os.getenv("FILE_TRANSLATION_ENVIRONMENT", "development")
    )
    host: str = field(default_factory=lambda: os.getenv("FILE_TRANSLATION_HOST", "0.0.0.0"))
    port: int = field(default_factory=lambda: int(os.getenv("FILE_TRANSLATION_PORT", "8035")))
    log_level: str = field(
        default_factory=lambda: os.getenv("FILE_TRANSLATION_LOG_LEVEL", "INFO").upper()
    )
    cors_origins: list[str] = field(
        default_factory=lambda: _csv("FILE_TRANSLATION_CORS_ORIGINS", "http://localhost:3000")
    )
    redis_url: str = field(
        default_factory=lambda: os.getenv("FILE_TRANSLATION_REDIS_URL", "redis://127.0.0.1:6379/0")
    )
    task_backend: str = field(
        default_factory=lambda: os.getenv("FILE_TRANSLATION_TASK_BACKEND", "redis")
    )
    image_translation_url: str = field(
        default_factory=lambda: os.getenv(
            "FILE_TRANSLATION_IMAGE_TRANSLATION_URL",
            "http://127.0.0.1:8030/llm/image-translate",
        )
    )
    converter_base_url: str = field(
        default_factory=lambda: os.getenv("FILE_TRANSLATION_CONVERTER_BASE_URL", "")
    )
    http_timeout_seconds: float = field(
        default_factory=lambda: float(os.getenv("FILE_TRANSLATION_HTTP_TIMEOUT_SECONDS", "60"))
    )
    url_import_allowed_hosts: list[str] = field(
        default_factory=lambda: _csv("FILE_TRANSLATION_URL_IMPORT_ALLOWED_HOSTS")
    )
    mcp_allowed_hosts: list[str] = field(
        default_factory=lambda: _csv(
            "MCP_ALLOWED_HOSTS",
            "localhost,localhost:*,127.0.0.1,127.0.0.1:*,[::1],[::1]:*,"
            "file-translation,file-translation:*,host.docker.internal,host.docker.internal:*",
        )
    )
    mcp_allowed_origins: list[str] = field(
        default_factory=lambda: _csv(
            "MCP_ALLOWED_ORIGINS",
            "http://localhost,http://localhost:*,http://127.0.0.1,http://127.0.0.1:*,"
            "http://[::1],http://[::1]:*",
        )
    )
