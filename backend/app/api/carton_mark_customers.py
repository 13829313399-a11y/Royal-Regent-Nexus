"""Carton-mark customer matching and reference data endpoints."""

from fastapi import Depends, Query, Request, status
from sqlalchemy.orm import Session
from app.db import get_db
from app.schemas.carton_mark import (
    CartonMarkCustomerCreateRequest,
    CartonMarkCustomerInitializationCandidate,
    CartonMarkCustomerInitializationOut,
    CartonMarkCustomerInitializationRequest,
    CartonMarkCustomerOptionOut,
    CartonMarkCustomerOut,
    CartonMarkCustomerRecognitionOut,
    CartonMarkCustomerRecognitionRequest,
    CartonMarkCustomerUpdateRequest,
)
from app.services.auth import AuthContext, get_current_user
from app.services.carton_mark_library import (
    CARTON_MARK_READ_DEPARTMENTS,
    ensure_carton_mark_scope,
    list_carton_mark_customer_options,
)
from app.services.carton_mark_customers import (
    create_carton_mark_customer,
    delete_carton_mark_customer,
    list_carton_mark_customers,
    update_carton_mark_customer,
)
from app.services import carton_mark_customer_matching as customer_matching
from fastapi import APIRouter

router = APIRouter()


@router.get(
    "/api/carton-mark/customer-options",
    response_model=list[CartonMarkCustomerOptionOut],
)
def get_carton_mark_customer_options(
    factory_id: str,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = ensure_carton_mark_scope(
        db,
        current_user,
        "carton_mark:read",
        factory_id,
        CARTON_MARK_READ_DEPARTMENTS,
    )
    return list_carton_mark_customer_options(db, factory_id)


@router.get(
    "/api/carton-mark/customers",
    response_model=list[CartonMarkCustomerOut],
)
def get_carton_mark_customers(
    factory_id: str = Query(min_length=1, max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    factory_id = ensure_carton_mark_scope(
        db,
        current_user,
        "carton_mark:read",
        factory_id,
        CARTON_MARK_READ_DEPARTMENTS,
    )
    return list_carton_mark_customers(db, factory_id=factory_id)


@router.post("/api/carton-mark/customer-recognition", response_model=CartonMarkCustomerRecognitionOut)
def recognize_carton_mark_customer(
    payload: CartonMarkCustomerRecognitionRequest,
    factory_id: str = Query(min_length=1, max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return customer_matching.recognize_customer(db, current_user, factory_id, payload)


@router.get("/api/carton-mark/customers/initialization-candidates", response_model=list[CartonMarkCustomerInitializationCandidate])
def get_carton_mark_customer_initialization_candidates(
    factory_id: str = Query(min_length=1, max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return customer_matching.initialization_candidates(db, current_user, factory_id)


@router.post("/api/carton-mark/customers/initialize", response_model=CartonMarkCustomerInitializationOut)
def initialize_carton_mark_customers(
    payload: CartonMarkCustomerInitializationRequest,
    request: Request,
    factory_id: str = Query(min_length=1, max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return customer_matching.initialize_customers(db, current_user, factory_id, payload, request)


@router.post(
    "/api/carton-mark/customers",
    response_model=CartonMarkCustomerOut,
    status_code=status.HTTP_201_CREATED,
)
def post_carton_mark_customer(
    payload: CartonMarkCustomerCreateRequest,
    request: Request,
    factory_id: str = Query(min_length=1, max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return create_carton_mark_customer(
        db,
        current_user,
        factory_id=factory_id,
        payload=payload,
        request=request,
    )


@router.put(
    "/api/carton-mark/customers/{customer_id}",
    response_model=CartonMarkCustomerOut,
)
def put_carton_mark_customer(
    customer_id: str,
    payload: CartonMarkCustomerUpdateRequest,
    request: Request,
    factory_id: str = Query(min_length=1, max_length=64),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    return update_carton_mark_customer(
        db,
        current_user,
        factory_id=factory_id,
        customer_id=customer_id,
        payload=payload,
        request=request,
    )


@router.delete(
    "/api/carton-mark/customers/{customer_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_carton_mark_customer(
    customer_id: str,
    request: Request,
    factory_id: str = Query(min_length=1, max_length=64),
    revision: int = Query(ge=1),
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    delete_carton_mark_customer(
        db,
        current_user,
        factory_id=factory_id,
        customer_id=customer_id,
        revision=revision,
        request=request,
    )
    return None
