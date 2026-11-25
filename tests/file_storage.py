from uuid import uuid4

from file_translation.domain.models import SourceFileNotFoundError

REPORT_ID = "00000000-0000-0000-0000-000000000010"
A_ID = "00000000-0000-0000-0000-000000000011"
B_ID = "00000000-0000-0000-0000-000000000012"
MISSING_ID = "00000000-0000-0000-0000-000000000013"


class MemoryFiles:
    def __init__(self, objects=None):
        self.objects = objects or {}
        self.revoked = set()
        self.names = {REPORT_ID: "report.pdf", A_ID: "a.png", B_ID: "b.png"}

    async def resolve(self, file_id):
        if file_id not in self.objects or file_id in self.revoked:
            raise SourceFileNotFoundError(file_id)
        return dict(
            file_id=file_id,
            filename=self.names.get(file_id, "file.bin"),
            file_url=f"https://files.test/api/file-service/v1/files/{file_id}/content?token=test",
            mime_type="application/octet-stream",
            size_bytes=len(self.objects[file_id]),
            expires_at="2099-01-01T00:00:00Z",
        )

    async def download(self, file_id):
        await self.resolve(file_id)
        return self.objects[file_id]

    async def upload(self, filename, content):
        file_id = str(uuid4())
        self.names[file_id] = filename
        self.objects[file_id] = content
        return await self.resolve(file_id)

    async def ping(self):
        return True

    async def close(self):
        return None
