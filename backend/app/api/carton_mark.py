"""Compose the internal carton-mark routes."""
from fastapi import APIRouter

from app.api.carton_mark_quick import router as quick_router
from app.api.carton_mark_assets import router as assets_router
from app.api.carton_mark_verification import router as verification_router
from app.api.carton_mark_customers import router as customers_router
from app.api.carton_mark_photo import router as photo_router
from app.api.carton_mark_common import _upload_database_error as _upload_database_error

router = APIRouter()
router.include_router(quick_router)
router.include_router(assets_router)
router.include_router(verification_router)
router.include_router(customers_router)
router.include_router(photo_router)
