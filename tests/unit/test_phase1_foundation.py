"""Phase 1 foundation unit tests: Decimal math, logging, transactions, state machines, and API."""

import json
import logging
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateTable
from src.core.constants import (
    ALLOWED_ORDER_TRANSITIONS,
    ALLOWED_PROPOSAL_TRANSITIONS,
    ALLOWED_SIMULATION_TRANSITIONS,
    OrderStatus,
    ProposalStatus,
    SimulationStatus,
)
from src.core.decimal_math import (
    compute_fee_from_bps,
    float_weights_to_decimal,
    quantize_fee,
    quantize_money,
    quantize_price,
    quantize_quantity,
    quantize_weight,
    to_decimal,
)
from src.core.exceptions import ComplianceRejectionError
from src.core.logging import JsonLogFormatter, _redact, correlation_id_var
from src.main import create_app
from src.persistence import models as _models  # noqa: F401
from src.persistence.base import Base
from src.persistence.models.client import Client
from src.persistence.session import get_db, transaction_scope

EXPECTED_TABLES = {
    "clients",
    "accounts",
    "client_profiles",
    "client_policies",
    "policy_asset_rules",
    "policy_class_rules",
    "assets",
    "market_datasets",
    "market_prices",
    "market_snapshots",
    "portfolio_holdings",
    "portfolio_snapshots",
    "portfolio_snapshot_holdings",
    "cash_ledger",
    "simulations",
    "simulation_accounts",
    "simulation_cycles",
    "simulation_account_states",
    "simulation_holdings",
    "simulation_cash_ledger",
    "agent_definitions",
    "agent_executions",
    "agent_task_dependencies",
    "trade_proposals",
    "proposed_trades",
    "risk_assessments",
    "compliance_checks",
    "orders",
    "transactions",
    "simulation_orders",
    "simulation_transactions",
    "audit_events",
    "performance_metrics",
    "benchmark_results",
}


def test_decimal_precision_rounding_and_non_finite_rejection() -> None:
    assert quantize_money(Decimal("1234.56785")) == Decimal("1234.5678")
    assert quantize_money(Decimal("1234.56795")) == Decimal("1234.5680")
    assert quantize_price("101.123456789") == Decimal("101.12345679")
    assert quantize_quantity("10.500000004") == Decimal("10.50000000")
    assert quantize_fee("1.234567895") == Decimal("1.23456790")
    assert quantize_weight(0.25) == Decimal("0.2500000000")
    assert compute_fee_from_bps(Decimal("10000.0000"), 5, 5) == Decimal("10.00000000")

    # Tiny negative solver rounding noise clamps to zero; large negative fails
    weights = float_weights_to_decimal({"AAPL": 0.6, "TLT": 0.4, "NOISE": -1e-9})
    assert weights["AAPL"] == Decimal("0.6000000000")
    assert weights["NOISE"] == Decimal("0.0000000000")

    with pytest.raises(ValueError):
        float_weights_to_decimal({"AAPL": -0.05})
    with pytest.raises(ValueError):
        float_weights_to_decimal({"AAPL": float("nan")})

    for bad in (
        float("nan"),
        float("inf"),
        float("-inf"),
        "nan",
        "Infinity",
        Decimal("NaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
        "not-a-number",
        True,
    ):
        with pytest.raises(ValueError):
            to_decimal(bad)  # type: ignore[arg-type]


def test_state_machines_cover_all_states_and_terminal_rejections() -> None:
    assert set(ALLOWED_SIMULATION_TRANSITIONS.keys()) == set(SimulationStatus)
    assert set(ALLOWED_PROPOSAL_TRANSITIONS.keys()) == set(ProposalStatus)
    assert set(ALLOWED_ORDER_TRANSITIONS.keys()) == set(OrderStatus)

    assert SimulationStatus.VALIDATING in ALLOWED_SIMULATION_TRANSITIONS[SimulationStatus.CREATED]
    assert SimulationStatus.RUNNING in ALLOWED_SIMULATION_TRANSITIONS[SimulationStatus.RECOVERABLE]
    assert ALLOWED_SIMULATION_TRANSITIONS[SimulationStatus.COMPLETED] == frozenset()
    assert ALLOWED_SIMULATION_TRANSITIONS[SimulationStatus.STOPPED] == frozenset()

    for rejected in (
        ProposalStatus.RISK_REJECTED,
        ProposalStatus.COMPLIANCE_REJECTED,
        ProposalStatus.EXPIRED,
    ):
        assert ALLOWED_PROPOSAL_TRANSITIONS[rejected] == frozenset()

    assert OrderStatus.EXECUTED in ALLOWED_ORDER_TRANSITIONS[OrderStatus.APPROVED]
    assert ALLOWED_ORDER_TRANSITIONS[OrderStatus.REJECTED] == frozenset()


def test_logging_redaction_and_json_formatting() -> None:
    redacted = _redact(
        {
            "db_password": "secret123",
            "database_url": "postgresql+psycopg://user:supersecret@localhost:5432/db",
            "nested": ("Bearer abc.def.ghi", {"client_email": "a@b.com"}),
            123: "ok",
        }
    )
    assert redacted["db_password"] == "***REDACTED***"
    assert "supersecret" not in redacted["database_url"]
    assert "abc.def.ghi" not in redacted["nested"][0]
    assert redacted["nested"][1]["client_email"] == "***REDACTED***"
    assert redacted["123"] == "ok"

    formatter = JsonLogFormatter()
    token = correlation_id_var.set("corr-log-1")
    try:
        record = logging.LogRecord(
            name="test.logger",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="Connect postgresql://u:pw123@db:5432/app",
            args=(),
            exc_info=None,
        )
        record.extra_data = {"api_key": "secret-key"}
        parsed = json.loads(formatter.format(record))
        assert parsed["correlation_id"] == "corr-log-1"
        assert "pw123" not in parsed["message"]
        assert parsed["data"]["api_key"] == "***REDACTED***"
    finally:
        correlation_id_var.reset(token)


def test_transaction_scope_commit_rollback_and_nested_savepoint() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with session_factory() as db:
        with transaction_scope(db):
            db.add(Client(client_code="C001", display_name="Client One"))

        assert db.query(Client).count() == 1

        with pytest.raises(RuntimeError):
            with transaction_scope(db):
                db.add(Client(client_code="C002", display_name="Should Rollback"))
                raise RuntimeError("boom")

        assert db.query(Client).count() == 1

        # Nested savepoint rolls back inner only while outer survives
        with transaction_scope(db):
            db.add(Client(client_code="C003", display_name="Outer Client"))
            with pytest.raises(ValueError):
                with transaction_scope(db):
                    db.add(Client(client_code="C004", display_name="Inner Fails"))
                    raise ValueError("inner boom")

        codes = {c.client_code for c in db.query(Client).all()}
        assert codes == {"C001", "C003"}


def test_orm_metadata_contains_all_tables_and_compiles_for_postgres() -> None:
    actual_tables = set(Base.metadata.tables.keys())
    assert EXPECTED_TABLES.issubset(actual_tables)

    pg_dialect = postgresql.dialect()
    for table_name in EXPECTED_TABLES:
        ddl = str(CreateTable(Base.metadata.tables[table_name]).compile(dialect=pg_dialect))
        assert f"CREATE TABLE {table_name}" in ddl


def test_health_and_error_handlers_with_decimal_uuid_and_fallback() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    local_session = sessionmaker(bind=engine)

    app = create_app()

    def override_db():
        db = local_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db

    err_uid = uuid4()

    @app.get("/_test/error")
    def trigger_error():
        raise ComplianceRejectionError(
            "Blocked by test",
            details={"rule": "TEST_RULE", "amount": Decimal("125.5000"), "id": err_uid},
        )

    @app.get("/_test/crash")
    def trigger_crash():
        raise RuntimeError("Unexpected secret failure")

    client = TestClient(app, raise_server_exceptions=False)

    resp = client.get("/api/v1/health", headers={"X-Correlation-ID": "cid-123"})
    assert resp.status_code == 200
    assert resp.headers["X-Correlation-ID"] == "cid-123"
    assert resp.json()["database"] == "ok"

    # Blank correlation ID gets regenerated
    root_health = client.get("/health", headers={"X-Correlation-ID": "   "})
    assert root_health.status_code == 200
    assert len(root_health.headers["X-Correlation-ID"]) > 0

    err_resp = client.get("/_test/error", headers={"X-Correlation-ID": "cid-456"})
    assert err_resp.status_code == 422
    err_body = err_resp.json()["error"]
    assert err_body["code"] == "COMPLIANCE_REJECTED"
    assert err_body["details"]["amount"] == "125.5000"
    assert err_body["details"]["id"] == str(err_uid)

    crash_resp = client.get("/_test/crash")
    assert crash_resp.status_code == 500
    assert crash_resp.json()["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert "Unexpected secret failure" not in crash_resp.text

    # Degraded DB health returns 503
    class BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise ConnectionError("db down")

    app.dependency_overrides[get_db] = lambda: BrokenSession()
    degraded = client.get("/api/v1/health")
    assert degraded.status_code == 503
    assert degraded.json()["database"] == "unavailable"
