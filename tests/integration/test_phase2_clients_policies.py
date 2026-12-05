"""Phase 2 integration tests: 50-client diversity, policy validation/versioning, and isolation."""

from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from src.clients.repository import ClientRepository
from src.clients.seed import seed_assets, seed_clients
from src.core.constants import (
    AssetClass,
    CashEntryType,
    InvestmentObjective,
    PermissionType,
    RiskTolerance,
)
from src.core.exceptions import ClientIsolationError, PolicyValidationError
from src.main import create_app
from src.persistence import models as _models  # noqa: F401
from src.persistence.base import Base
from src.persistence.models.client_policy import ClientPolicy
from src.persistence.models.portfolio import CashLedger
from src.persistence.session import get_db
from src.policies.schemas import (
    PolicyAssetRuleInput,
    PolicyClassRuleInput,
    PolicyCreateRequest,
)
from src.policies.service import PolicyService
from src.policies.validator import resolve_effective_asset_constraints, validate_policy_payload


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn, _conn_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    session_factory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    with session_factory() as session:
        yield session


def test_seed_50_diverse_clients_and_idempotency(db_session) -> None:
    created_first = seed_clients(db_session, count=50, seed=42)
    assert created_first == 50

    created_second = seed_clients(db_session, count=50, seed=42)
    assert created_second == 0

    app = create_app()

    def override_db():
        yield db_session

    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)

    resp = client.get("/api/v1/clients?limit=100")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 50
    assert len(data["items"]) == 50

    # Verify diversity across objectives, risk tolerances, and initial capital
    objectives = {item["profile"]["investment_objective"] for item in data["items"]}
    risks = {item["profile"]["risk_tolerance"] for item in data["items"]}
    capitals = {item["primary_account"]["initial_capital"] for item in data["items"]}
    assert len(objectives) == 4
    assert len(risks) == 3
    assert len(capitals) >= 20

    # Filter test
    cons_resp = client.get("/api/v1/clients?risk_tolerance=CONSERVATIVE")
    assert cons_resp.status_code == 200
    assert 0 < cons_resp.json()["total"] < 50


def test_policy_validation_rejects_contradictions_and_infeasibility(db_session) -> None:
    assets = seed_assets(db_session)
    assets_by_id = {a.id: a for a in assets.values()}
    xom = assets["XOM"]
    spy = assets["SPY"]

    # 1. Contradictory: ALLOWED asset inside RESTRICTED class
    contradictory = PolicyCreateRequest(
        objective=InvestmentObjective.BALANCED,
        risk_tolerance=RiskTolerance.MODERATE,
        min_liquidity_weight=Decimal("0.10"),
        max_asset_concentration=Decimal("0.30"),
        class_rules=[
            PolicyClassRuleInput(
                asset_class=AssetClass.EQUITY,
                permission=PermissionType.RESTRICTED,
                min_weight=Decimal("0"),
                max_weight=Decimal("0"),
            )
        ],
        asset_rules=[
            PolicyAssetRuleInput(
                asset_id=xom.id,
                permission=PermissionType.ALLOWED,
                min_weight=Decimal("0"),
                max_weight=Decimal("0.20"),
            )
        ],
    )
    with pytest.raises(PolicyValidationError):
        validate_policy_payload(contradictory, assets_by_id)

    # 2. Infeasible: sum(class min_weights) > 1 - min_liquidity_weight
    infeasible = PolicyCreateRequest(
        objective=InvestmentObjective.INCOME,
        risk_tolerance=RiskTolerance.CONSERVATIVE,
        min_liquidity_weight=Decimal("0.30"),
        max_asset_concentration=Decimal("0.50"),
        class_rules=[
            PolicyClassRuleInput(
                asset_class=AssetClass.GOVERNMENT_BOND,
                permission=PermissionType.ALLOWED,
                min_weight=Decimal("0.50"),
                max_weight=Decimal("0.80"),
            ),
            PolicyClassRuleInput(
                asset_class=AssetClass.EQUITY,
                permission=PermissionType.ALLOWED,
                min_weight=Decimal("0.30"),
                max_weight=Decimal("0.50"),
            ),
        ],
    )
    with pytest.raises(PolicyValidationError):
        validate_policy_payload(infeasible, assets_by_id)

    # 3. Restricted asset with min_weight > 0
    bad_restricted = PolicyCreateRequest(
        objective=InvestmentObjective.GROWTH,
        risk_tolerance=RiskTolerance.AGGRESSIVE,
        min_liquidity_weight=Decimal("0.05"),
        max_asset_concentration=Decimal("0.40"),
        asset_rules=[
            PolicyAssetRuleInput(
                asset_id=spy.id,
                permission=PermissionType.RESTRICTED,
                min_weight=Decimal("0.10"),
                max_weight=Decimal("0.10"),
            )
        ],
    )
    with pytest.raises(PolicyValidationError):
        validate_policy_payload(bad_restricted, assets_by_id)

    # 4. Unknown asset ID
    unknown_asset = PolicyCreateRequest(
        objective=InvestmentObjective.BALANCED,
        risk_tolerance=RiskTolerance.MODERATE,
        min_liquidity_weight=Decimal("0.05"),
        max_asset_concentration=Decimal("0.40"),
        asset_rules=[
            PolicyAssetRuleInput(
                asset_id=uuid4(),
                permission=PermissionType.ALLOWED,
                min_weight=Decimal("0"),
                max_weight=Decimal("0.20"),
            )
        ],
    )
    with pytest.raises(PolicyValidationError):
        validate_policy_payload(unknown_asset, assets_by_id)


def test_immutable_policy_versioning_precedence_and_client_isolation(db_session) -> None:
    assets = seed_assets(db_session)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    client = TestClient(app)

    def _create_payload(code: str, acct: str) -> dict:
        return {
            "client_code": code,
            "display_name": f"Client {code}",
            "account_code": acct,
            "initial_capital": "500000.0000",
            "profile": {
                "investment_objective": "BALANCED",
                "risk_tolerance": "MODERATE",
                "investment_horizon_months": 36,
                "liquidity_requirement": "0.100000",
                "investment_experience": "EXPERIENCED",
            },
            "initial_policy": {
                "objective": "BALANCED",
                "risk_tolerance": "MODERATE",
                "max_portfolio_volatility": "0.1500",
                "max_drawdown": "0.1500",
                "min_liquidity_weight": "0.1000000000",
                "max_portfolio_turnover": "0.4000",
                "max_asset_concentration": "0.2500000000",
                "class_rules": [
                    {
                        "asset_class": "COMMODITY",
                        "permission": "RESTRICTED",
                        "min_weight": "0",
                        "max_weight": "0",
                    }
                ],
                "asset_rules": [
                    {
                        "asset_id": str(assets["XOM"].id),
                        "permission": "RESTRICTED",
                        "min_weight": "0",
                        "max_weight": "0",
                    }
                ],
            },
        }

    r1 = client.post("/api/v1/clients", json=_create_payload("CLI_A", "ACC_A"))
    r2 = client.post("/api/v1/clients", json=_create_payload("CLI_B", "ACC_B"))
    assert r1.status_code == 201
    assert r2.status_code == 201

    c1_id = r1.json()["client"]["id"]
    a1_id = r1.json()["accounts"][0]["id"]
    p1_id = r1.json()["active_policy"]["id"]
    c2_id = r2.json()["client"]["id"]
    a2_id = r2.json()["accounts"][0]["id"]

    # Initial cash ledger entry reconciled
    ledger = db_session.scalars(
        select(CashLedger).where(CashLedger.account_id == ClientRepository.get_account_for_client(
            db_session, ClientRepository.get_by_code(db_session, "CLI_A").id,
            ClientRepository.get_account_by_code(db_session, "ACC_A").id,
        ).id)
    ).all()
    assert len(ledger) == 1
    assert ledger[0].entry_type == CashEntryType.INITIAL_FUNDING.value
    assert ledger[0].balance_after == Decimal("500000.0000")

    # Duplicate client_code rejected cleanly
    dup = client.post("/api/v1/clients", json=_create_payload("CLI_A", "ACC_OTHER"))
    assert dup.status_code == 422

    # Update policy creates version 2 and keeps version 1 immutable
    upd = client.put(
        f"/api/v1/clients/{c1_id}/policy",
        json={
            "objective": "GROWTH",
            "risk_tolerance": "AGGRESSIVE",
            "max_portfolio_volatility": "0.2200",
            "max_drawdown": "0.2500",
            "min_liquidity_weight": "0.0500000000",
            "max_portfolio_turnover": "0.7500",
            "max_asset_concentration": "0.3500000000",
            "class_rules": [
                {
                    "asset_class": "COMMODITY",
                    "permission": "RESTRICTED",
                    "min_weight": "0",
                    "max_weight": "0",
                }
            ],
            "asset_rules": [
                {
                    "asset_id": str(assets["SPY"].id),
                    "permission": "ALLOWED",
                    "min_weight": "0.05",
                    "max_weight": "0.20",
                }
            ],
        },
    )
    assert upd.status_code == 200
    assert upd.json()["version"] == 2
    assert upd.json()["is_active"] is True

    hist = client.get(f"/api/v1/clients/{c1_id}/policies")
    assert hist.status_code == 200
    versions = hist.json()
    assert [v["version"] for v in versions] == [2, 1]
    assert versions[1]["is_active"] is False
    assert versions[1]["effective_until"] is not None
    assert versions[1]["objective"] == "BALANCED"

    # Precedence check on v2 policy
    v2_orm = db_session.get(ClientPolicy, UUID(versions[0]["id"]))
    assert v2_orm is not None
    constraints = resolve_effective_asset_constraints(v2_orm, list(assets.values()))
    assert constraints[assets["GLD"].id].is_allowed is False
    assert constraints[assets["GLD"].id].restriction_reason == "ASSET_CLASS_RESTRICTION"
    assert constraints[assets["SPY"].id].max_weight == Decimal("0.2000000000")
    assert constraints[assets["AAPL"].id].max_weight == Decimal("0.3500000000")

    # Client isolation INV-01: cross-client account & policy access must raise ClientIsolationError
    with pytest.raises(ClientIsolationError):
        ClientRepository.get_account_for_client(db_session, UUID(c1_id), UUID(a2_id))
    with pytest.raises(ClientIsolationError):
        PolicyService.get_policy_for_client(db_session, UUID(c2_id), UUID(p1_id))
    # Verify own access succeeds
    own_acct = ClientRepository.get_account_for_client(db_session, UUID(c1_id), UUID(a1_id))
    assert own_acct.account_code == "ACC_A"


def test_adversarial_regressions_deadlock_policy_whitespace_and_nan(db_session) -> None:
    from sqlalchemy.exc import IntegrityError
    from src.persistence.models.account import Account
    from src.persistence.models.client import Client
    from src.persistence.session import dispose_engine, get_session_factory

    # BUG-001 regression: cold-start get_session_factory() must not deadlock
    dispose_engine()
    factory = get_session_factory()
    assert factory is not None
    dispose_engine()

    assets = seed_assets(db_session)
    assets_by_id = {a.id: a for a in assets.values()}
    universe = list(assets.values())

    # 1. Combined class + unclassed asset min_weight > 1 - min_liquidity_weight
    combined_infeasible = PolicyCreateRequest(
        objective=InvestmentObjective.BALANCED,
        risk_tolerance=RiskTolerance.MODERATE,
        min_liquidity_weight=Decimal("0.10"),
        max_asset_concentration=Decimal("0.60"),
        class_rules=[
            PolicyClassRuleInput(
                asset_class=AssetClass.EQUITY,
                permission=PermissionType.ALLOWED,
                min_weight=Decimal("0.50"),
                max_weight=Decimal("0.60"),
            )
        ],
        asset_rules=[
            PolicyAssetRuleInput(
                asset_id=assets["TLT"].id,
                permission=PermissionType.ALLOWED,
                min_weight=Decimal("0.50"),
                max_weight=Decimal("0.60"),
            )
        ],
    )
    with pytest.raises(PolicyValidationError):
        validate_policy_payload(combined_infeasible, assets_by_id, universe_assets=universe)

    # 2. Class min_weight exceeding universe capacity under concentration cap
    cap_infeasible = PolicyCreateRequest(
        objective=InvestmentObjective.BALANCED,
        risk_tolerance=RiskTolerance.MODERATE,
        min_liquidity_weight=Decimal("0.05"),
        max_asset_concentration=Decimal("0.10"),
        class_rules=[
            PolicyClassRuleInput(
                asset_class=AssetClass.COMMODITY,
                permission=PermissionType.ALLOWED,
                min_weight=Decimal("0.50"),
                max_weight=Decimal("0.60"),
            )
        ],
    )
    with pytest.raises(PolicyValidationError):
        validate_policy_payload(cap_infeasible, assets_by_id, universe_assets=universe)

    # 3. Untradable asset with min_weight > 0 rejected
    assets["XOM"].is_tradable = False
    untradable_req = PolicyCreateRequest(
        objective=InvestmentObjective.GROWTH,
        risk_tolerance=RiskTolerance.MODERATE,
        min_liquidity_weight=Decimal("0.05"),
        max_asset_concentration=Decimal("0.40"),
        asset_rules=[
            PolicyAssetRuleInput(
                asset_id=assets["XOM"].id,
                permission=PermissionType.ALLOWED,
                min_weight=Decimal("0.10"),
                max_weight=Decimal("0.20"),
            )
        ],
    )
    with pytest.raises(PolicyValidationError):
        validate_policy_payload(untradable_req, assets_by_id, universe_assets=universe)
    assets["XOM"].is_tradable = True

    # 4. RESTRICTED defaults max_weight to 0, but explicit max_weight > 0 is rejected
    default_restricted = PolicyAssetRuleInput(
        asset_id=assets["XOM"].id, permission=PermissionType.RESTRICTED
    )
    assert default_restricted.max_weight == Decimal("0")
    explicit_bad_restricted = PolicyCreateRequest(
        objective=InvestmentObjective.BALANCED,
        risk_tolerance=RiskTolerance.MODERATE,
        min_liquidity_weight=Decimal("0.05"),
        max_asset_concentration=Decimal("0.40"),
        asset_rules=[
            PolicyAssetRuleInput(
                asset_id=assets["XOM"].id,
                permission=PermissionType.RESTRICTED,
                min_weight=Decimal("0"),
                max_weight=Decimal("0.25"),
            )
        ],
    )
    with pytest.raises(PolicyValidationError):
        validate_policy_payload(explicit_bad_restricted, assets_by_id, universe_assets=universe)

    # 5. Sub-1e-10 quantization rounding overflow rejected
    quant_overflow = PolicyCreateRequest(
        objective=InvestmentObjective.BALANCED,
        risk_tolerance=RiskTolerance.MODERATE,
        min_liquidity_weight=Decimal("0.10000000006"),
        max_asset_concentration=Decimal("0.50"),
        asset_rules=[
            PolicyAssetRuleInput(
                asset_id=assets["SPY"].id,
                permission=PermissionType.ALLOWED,
                min_weight=Decimal("0.44999999996"),
                max_weight=Decimal("0.50"),
            ),
            PolicyAssetRuleInput(
                asset_id=assets["TLT"].id,
                permission=PermissionType.ALLOWED,
                min_weight=Decimal("0.44999999996"),
                max_weight=Decimal("0.50"),
            ),
        ],
    )
    with pytest.raises(PolicyValidationError):
        validate_policy_payload(quant_overflow, assets_by_id, universe_assets=universe)

    # 6. API whitespace, raw JSON NaN -> 422, rollback on invalid policy, & partial unique index
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    client = TestClient(app)

    base_payload = {
        "client_code": "CLI_REG",
        "display_name": "Regression Client",
        "account_code": "ACC_REG",
        "initial_capital": "250000.0000",
        "profile": {
            "investment_objective": "BALANCED",
            "risk_tolerance": "MODERATE",
            "investment_horizon_months": 24,
            "liquidity_requirement": "0.100000",
        },
        "initial_policy": {
            "objective": "BALANCED",
            "risk_tolerance": "MODERATE",
            "min_liquidity_weight": "0.10",
            "max_asset_concentration": "0.30",
        },
    }
    assert client.post("/api/v1/clients", json=base_payload).status_code == 201

    # Whitespace-padded duplicate must return 422, not 500
    padded_dup = dict(base_payload)
    padded_dup["client_code"] = " CLI_REG "
    padded_dup["account_code"] = "ACC_REG_2"
    assert client.post("/api/v1/clients", json=padded_dup).status_code == 422

    # Whitespace-only must return 422
    blank_code = dict(base_payload)
    blank_code["client_code"] = "   "
    blank_code["account_code"] = "ACC_REG_3"
    assert client.post("/api/v1/clients", json=blank_code).status_code == 422

    # Invalid initial_policy must roll back client, account, and cash_ledger cleanly
    bad_policy_client = dict(base_payload)
    bad_policy_client["client_code"] = "CLI_ROLLBACK"
    bad_policy_client["account_code"] = "ACC_ROLLBACK"
    bad_policy_client["initial_policy"] = {
        "objective": "BALANCED",
        "risk_tolerance": "MODERATE",
        "min_liquidity_weight": "0.50",
        "max_asset_concentration": "0.50",
        "class_rules": [
            {
                "asset_class": "EQUITY",
                "permission": "ALLOWED",
                "min_weight": "0.60",
                "max_weight": "0.70",
            }
        ],
    }
    assert client.post("/api/v1/clients", json=bad_policy_client).status_code == 422
    assert db_session.scalar(select(Client).where(Client.client_code == "CLI_ROLLBACK")) is None
    assert db_session.scalar(select(Account).where(Account.account_code == "ACC_ROLLBACK")) is None

    # Raw JSON NaN returns HTTP 422, not HTTP 500
    cli_id = db_session.scalar(select(Client.id).where(Client.client_code == "CLI_REG"))
    raw_nan_resp = client.put(
        f"/api/v1/clients/{cli_id}/policy",
        content=(
            '{"objective": "BALANCED", "risk_tolerance": "MODERATE", '
            '"min_liquidity_weight": NaN, "max_asset_concentration": 0.30}'
        ),
        headers={"Content-Type": "application/json"},
    )
    assert raw_nan_resp.status_code == 422

    # DB-level partial unique index prevents two active policies for same client (DB-06)
    db_session.add(
        ClientPolicy(
            client_id=cli_id,
            version=99,
            objective="BALANCED",
            risk_tolerance="MODERATE",
            min_liquidity_weight=Decimal("0.10"),
            max_asset_concentration=Decimal("0.30"),
            is_active=True,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()
