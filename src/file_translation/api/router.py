from fastapi import APIRouter

from file_translation.api import files, health, translation, web

router = APIRouter()
router.include_router(health.router)
router.include_router(translation.router)
router.include_router(files.router)
router.include_router(web.router)
