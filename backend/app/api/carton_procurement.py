"""Register the carton warehouse HTTP routes under their shared prefix."""
from fastapi import APIRouter

from app.api.carton_procurement_customers import router as customers_router
from app.api.carton_procurement_orders import router as orders_router
from app.api.carton_procurement_schedules import router as schedules_router
from app.api.carton_procurement_imports import router as imports_router
from app.api.carton_procurement_receiving import router as receiving_router
from app.api.carton_procurement_inventory import router as inventory_router
from app.api.carton_procurement_operations import router as operations_router
from app.api.carton_procurement_closing import router as closing_router


from app.api.carton_schedule_huakang_b import router as huakang_b_router

router = APIRouter(prefix="/api/carton-procurement", tags=["carton-procurement"])
router.include_router(customers_router)
router.include_router(orders_router)
router.include_router(schedules_router)
router.include_router(imports_router)
router.include_router(huakang_b_router)
router.include_router(receiving_router)
router.include_router(inventory_router)
router.include_router(operations_router)
router.include_router(closing_router)
