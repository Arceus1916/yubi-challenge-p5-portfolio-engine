"""Client and policy management REST API routes."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from src.clients.schemas import ClientCreateRequest, ClientDetailResponse, ClientListResponse
from src.clients.service import ClientService
from src.core.constants import ClientStatus, InvestmentObjective, RiskTolerance
from src.persistence.session import get_db
from src.policies.schemas import PolicyCreateRequest, PolicyResponse
from src.policies.service import PolicyService

router = APIRouter(prefix="/api/v1/clients", tags=["Clients & Policies"])


@router.post("", response_model=ClientDetailResponse, status_code=status.HTTP_201_CREATED)
def create_client(
    payload: ClientCreateRequest,
    db: Session = Depends(get_db),
) -> ClientDetailResponse:
    """Create a new client with profile, initial funded account, and policy v1."""
    return ClientService.create_client(db, payload)


@router.get("", response_model=ClientListResponse)
def list_clients(
    search: str | None = Query(default=None),
    risk_tolerance: RiskTolerance | None = Query(default=None),
    investment_objective: InvestmentObjective | None = Query(default=None),
    client_status: ClientStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> ClientListResponse:
    """List registered clients with filtering and pagination."""
    total, items = ClientService.list_clients(
        db,
        search=search,
        risk_tolerance=risk_tolerance.value if risk_tolerance else None,
        investment_objective=investment_objective.value if investment_objective else None,
        status=client_status.value if client_status else None,
        limit=limit,
        offset=offset,
    )
    return ClientListResponse(total=total, items=items)


@router.get("/{client_id}", response_model=ClientDetailResponse)
def get_client(
    client_id: UUID,
    db: Session = Depends(get_db),
) -> ClientDetailResponse:
    """Retrieve a single client's full profile, accounts, and active investment policy."""
    return ClientService.get_client_detail(db, client_id)


@router.get("/{client_id}/policies", response_model=list[PolicyResponse])
def list_client_policies(
    client_id: UUID,
    db: Session = Depends(get_db),
) -> list[PolicyResponse]:
    """List all immutable policy versions for a client (newest first)."""
    policies = PolicyService.list_policies_for_client(db, client_id)
    return [PolicyResponse.model_validate(p) for p in policies]


@router.put("/{client_id}/policy", response_model=PolicyResponse)
def update_client_policy(
    client_id: UUID,
    payload: PolicyCreateRequest,
    db: Session = Depends(get_db),
) -> PolicyResponse:
    """Create a new immutable active policy version without overwriting prior versions."""
    policy = PolicyService.create_policy_version(db, client_id, payload)
    return PolicyResponse.model_validate(policy)
