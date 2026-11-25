from fastapi import APIRouter, HTTPException, status

from file_translation.api.dependencies import ContainerDependency
from file_translation.api.schemas import HealthResponse

router = APIRouter()


@router.get("/health/live", response_model=HealthResponse, tags=["health"])
async def liveness() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get("/health/ready", response_model=HealthResponse, tags=["health"])
async def readiness(container: ContainerDependency) -> HealthResponse:
    checks: dict[str, bool] = {}
    dependencies = (
        ("task_repository", container.tasks),
        ("object_storage", container.storage),
    )
    for name, dependency in dependencies:
        try:
            checks[name] = await dependency.ping()
        except Exception:
            checks[name] = False
    if not all(checks.values()):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"checks": checks},
        )
    return HealthResponse(status="ready", checks=checks)
