from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.db import get_db
from app.services.auth import AuthContext, get_current_user
from app.services import carton_schedule_coverage as service
from app.schemas.carton_schedule_coverage import MissingReview

router = APIRouter(prefix="/api/carton-procurement/schedule-coverage", tags=["carton-schedule-coverage"])


@router.post("/missing/{identifier}/review")
def review(identifier: str, payload: MissingReview, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    return service.review(db, user, identifier, payload)
