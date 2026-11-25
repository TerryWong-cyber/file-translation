"""Authenticated File Service adapter; consumers never address object storage."""

from __future__ import annotations

import httpx

from file_translation.infrastructure.file_service_client import FileServiceClient


class FileServiceStorage:
    def __init__(self, client: httpx.AsyncClient | None = None):
        self.files = FileServiceClient()
        self.client = client

    async def resolve(self, file_id):
        if self.client is not None:
            return await self.files.resolve(self.client, file_id)
        async with httpx.AsyncClient() as client:
            return await self.files.resolve(client, file_id)

    async def download(self, file_id):
        return await self.files.download_bytes(file_id)

    async def upload(self, filename, content):
        async with httpx.AsyncClient() as client:
            return await self.files.upload(
                client, filename, content, metadata={"source": "file-translation"}
            )

    async def ping(self):
        try:
            async with httpx.AsyncClient() as client:
                await self.files.request(client, "GET", params={"limit": 1})
            return True
        except Exception:
            return False

    async def close(self):
        return None
