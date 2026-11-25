from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated, Literal, TypeVar
from uuid import UUID

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, RootModel

from file_translation.application.services import TranslationService
from file_translation.contracts.translation import (
    TaskAcceptedResponse,
    TaskResponse,
    TranslationRequest,
)
from file_translation.domain.models import TranslationCommand, TranslationError
from file_translation.infrastructure.file_service_client import FileServiceError
from file_translation.infrastructure.tracking import tracking

T = TypeVar("T")


class TranslationDryRun(BaseModel):
    status: Literal["dry_run"] = "dry_run"
    dry_run: Literal[True] = True
    provider: Literal["file_translation"] = "file_translation"
    tool_name: Literal["translate_file"] = "translate_file"
    arguments: TranslationRequest


class SubmissionResult(RootModel[TaskAcceptedResponse | TranslationDryRun]):
    # MCP requires object-shaped structured results, including unions of objects.
    model_config = ConfigDict(json_schema_extra={"type": "object"})


async def _call_service(operation: Awaitable[T]) -> T:
    try:
        return await operation
    except (TranslationError, FileServiceError) as exc:
        raise ToolError(str(exc)) from exc


def create_mcp_server(
    submit: Callable[[TranslationCommand], Awaitable[str]],
    service: TranslationService,
) -> MCPServer:
    server = MCPServer(
        name="file-translation",
        title="File Translation",
        version="0.1.0",
        instructions=(
            "Use translate_file with a File Service file_id to translate a PDF, DOCX, XLSX "
            "or image. It returns a task_id. Call get_translation_task with that ID to "
            "check progress and read the translated files when the task completes."
        ),
        middleware=[tracking.mcp_context],
    )

    @server.tool(
        title="Translate a file",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=True,
        ),
    )
    async def translate_file(
        file_id: Annotated[UUID, Field(description="UUID of the source file in File Service.")],
        language: Annotated[
            str,
            Field(
                min_length=1,
                description=(
                    "Document text is translated into Chinese. For standalone images and PDF "
                    "image regions, choose an image translation direction such as any_zh or any_en."
                ),
            ),
        ] = "any_zh",
        is_process_image: Annotated[bool, Field(description="Translate embedded images.")] = False,
        is_process_vectorgraph: Annotated[
            bool, Field(description="Translate vector graphics where supported.")
        ] = False,
        is_convert_to_image: Annotated[
            bool, Field(description="Generate source and translated page previews where supported.")
        ] = True,
        dry_run: Annotated[
            bool,
            Field(description="Validate arguments without accessing files or creating a task."),
        ] = False,
    ) -> SubmissionResult:
        """Submit a file for background translation and return its task_id."""
        request = TranslationRequest(
            file_id=file_id,
            language=language,
            is_process_image=is_process_image,
            is_process_vectorgraph=is_process_vectorgraph,
            is_convert_to_image=is_convert_to_image,
        )
        if dry_run:
            return SubmissionResult(TranslationDryRun(arguments=request))
        task_id = await _call_service(submit(request.to_command()))
        return SubmissionResult(TaskAcceptedResponse(task_id=task_id))

    @server.tool(
        title="Get translation task",
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True),
    )
    async def get_translation_task(
        task_id: Annotated[UUID, Field(description="Task ID returned by translate_file.")],
    ) -> TaskResponse:
        """Return task status, errors and the available output files with fresh download URLs."""
        task = await _call_service(service.get_task(task_id=str(task_id), file_id=None))
        return TaskResponse.from_domain(task)

    return server
