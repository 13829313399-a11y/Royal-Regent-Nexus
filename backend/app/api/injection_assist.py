from typing import Annotated
from fastapi import APIRouter, Depends, Request, Query
from sqlalchemy.orm import Session
from app.db import get_db
from app.schemas.injection_assist import (
    ApplyProposal,
    Proposal,
    QueueQuery,
    Recommendation,
    Timeline,
)
from app.services.injection_planning import local_plan, recommendations, timeline
from app.services.injection_planning.authz import Scope, get_scope, revalidator

router = APIRouter(prefix="/assist")
S = Depends(get_scope)
DB = Depends(get_db)


@router.post("/window")
def window(body: Timeline, scope: Scope = S, db: Session = DB):
    return timeline.timeline(db, scope, body)


@router.post("/queue")
def queue(body: QueueQuery, scope: Scope = S, db: Session = DB):
    return timeline.machine_queue(db, scope, body)


@router.post("/recommendations")
def machines(body: Recommendation, scope: Scope = S, db: Session = DB):
    return recommendations.recommend(db, scope, body)


@router.post("/preview")
def preview(
    body: Proposal,
    scope: Scope = S,
    db: Session = DB,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 40,
):
    return local_plan.preview(db, scope, body, offset, limit)


@router.post("/apply")
def apply(body: ApplyProposal, request: Request, scope: Scope = S, db: Session = DB):
    return local_plan.apply_proposal(db, scope, body, revalidator(request, db))
