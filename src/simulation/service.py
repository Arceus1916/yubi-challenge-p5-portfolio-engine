"""Simulation configuration validation, isolated state initialization, and state machine."""

import hashlib
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.core.constants import (
    ALLOWED_SIMULATION_TRANSITIONS,
    AccountStatus,
    ActorType,
    CashEntryType,
    ClientStatus,
    DataQuality,
    DatasetStatus,
    SimulationAccountStatus,
    SimulationStatus,
)
from src.core.decimal_math import quantize_money
from src.core.exceptions import (
    EntityNotFoundError,
    InvalidStateTransitionError,
    ValidationError,
)
from src.market_data.service import MarketDataService
from src.persistence.base import utc_now
from src.persistence.models.account import Account
from src.persistence.models.audit_performance import AuditEvent
from src.persistence.models.client import Client
from src.persistence.models.client_policy import ClientPolicy
from src.persistence.models.market_data import Asset, MarketPrice
from src.persistence.models.simulation import (
    Simulation,
    SimulationAccount,
    SimulationAccountState,
    SimulationCashLedger,
    SimulationCycle,
)
from src.persistence.session import transaction_scope
from src.simulation.schemas import (
    SimulationAccountSummary,
    SimulationCreateRequest,
    SimulationDetailResponse,
    SimulationResponse,
)


class SimulationInitService:
    """Handles simulation validation, state transitions, and isolated account initialization."""

    @staticmethod
    def transition_status(
        db: Session,
        simulation: Simulation,
        target_status: SimulationStatus,
    ) -> Simulation:
        """Enforce explicit simulation state transitions (INV-10)."""
        current = SimulationStatus(simulation.status)
        if target_status not in ALLOWED_SIMULATION_TRANSITIONS[current]:
            raise InvalidStateTransitionError(
                f"Invalid simulation transition: {current.value} -> {target_status.value}",
                details={
                    "simulation_id": str(simulation.id),
                    "current_status": current.value,
                    "target_status": target_status.value,
                },
            )
        simulation.status = target_status.value
        now = utc_now()
        if target_status == SimulationStatus.RUNNING and simulation.started_at is None:
            simulation.started_at = now
        if target_status in (SimulationStatus.COMPLETED, SimulationStatus.STOPPED):
            simulation.completed_at = now
        db.flush()
        return simulation

    @staticmethod
    def create_and_initialize_simulation(
        db: Session,
        payload: SimulationCreateRequest,
        *,
        correlation_id: UUID | None = None,
    ) -> SimulationDetailResponse:
        """Validate dataset/accounts/policies and initialize isolated simulation state."""
        corr_id = correlation_id or uuid4()

        if payload.end_date <= payload.start_date:
            raise ValidationError(
                "Simulation end_date must be later than start_date",
                details={
                    "start_date": payload.start_date.isoformat(),
                    "end_date": payload.end_date.isoformat(),
                },
            )

        with transaction_scope(db):
            dataset = MarketDataService.get_dataset_or_404(db, payload.dataset_id)
            if dataset.status != DatasetStatus.VALIDATED.value:
                raise ValidationError(
                    "Market dataset must be VALIDATED before creating a simulation",
                    details={"dataset_id": str(dataset.id), "status": dataset.status},
                )
            if dataset.base_currency != payload.base_currency:
                raise ValidationError(
                    "Simulation base_currency must match dataset base_currency",
                    details={
                        "simulation_currency": payload.base_currency,
                        "dataset_currency": dataset.base_currency,
                    },
                )
            if payload.start_date < dataset.start_date or payload.end_date > dataset.end_date:
                raise ValidationError(
                    "Simulation date range exceeds dataset historical coverage",
                    details={
                        "dataset_range": [
                            dataset.start_date.isoformat(),
                            dataset.end_date.isoformat(),
                        ],
                        "requested_range": [
                            payload.start_date.isoformat(),
                            payload.end_date.isoformat(),
                        ],
                    },
                )

            eval_dates = MarketDataService.get_evaluation_dates(
                db,
                dataset.id,
                payload.start_date,
                payload.end_date,
                payload.evaluation_frequency,
            )

            # Validate benchmark_symbol exists and has valid dataset coverage
            benchmark_sym = payload.benchmark_symbol.strip().upper()
            benchmark_asset = db.scalar(select(Asset).where(Asset.symbol == benchmark_sym))
            if benchmark_asset is None:
                raise ValidationError(
                    f"Unknown benchmark_symbol: {benchmark_sym}",
                    details={"benchmark_symbol": benchmark_sym},
                )
            benchmark_obs_count = int(
                db.scalar(
                    select(func.count())
                    .select_from(MarketPrice)
                    .where(
                        MarketPrice.dataset_id == dataset.id,
                        MarketPrice.asset_id == benchmark_asset.id,
                        MarketPrice.observation_date >= payload.start_date,
                        MarketPrice.observation_date <= payload.end_date,
                        MarketPrice.data_quality == DataQuality.VALID.value,
                    )
                )
                or 0
            )
            if benchmark_obs_count == 0:
                raise ValidationError(
                    f"Benchmark {benchmark_sym} has no valid observations in dataset "
                    f"within [{payload.start_date.isoformat()}, {payload.end_date.isoformat()}]",
                    details={"benchmark_symbol": benchmark_sym, "dataset_id": str(dataset.id)},
                )

            # Resolve participating accounts (None => all ACTIVE; [] => invalid)
            if payload.account_ids is not None:
                if len(payload.account_ids) == 0:
                    raise ValidationError("account_ids cannot be empty when explicitly specified")
                unique_ids = list(dict.fromkeys(payload.account_ids))
                accounts = list(
                    db.scalars(
                        select(Account)
                        .where(Account.id.in_(unique_ids))
                        .order_by(Account.account_code.asc())
                    ).all()
                )
                if len(accounts) != len(unique_ids):
                    found_ids = {a.id for a in accounts}
                    missing = [str(aid) for aid in unique_ids if aid not in found_ids]
                    raise EntityNotFoundError(
                        "One or more selected accounts were not found",
                        details={"missing_account_ids": missing},
                    )
            else:
                accounts = list(
                    db.scalars(
                        select(Account)
                        .join(Client, Account.client_id == Client.id)
                        .where(
                            Account.status == AccountStatus.ACTIVE.value,
                            Client.status == ClientStatus.ACTIVE.value,
                        )
                        .order_by(Account.account_code.asc())
                    ).all()
                )

            if not accounts:
                raise ValidationError("At least one ACTIVE account is required for simulation")

            # Verify every participating account & owner client is ACTIVE with an active policy
            account_policy_pairs: list[tuple[Account, ClientPolicy]] = []
            for acct in accounts:
                owner_client = db.get(Client, acct.client_id)
                if owner_client is None or owner_client.status != ClientStatus.ACTIVE.value:
                    raise ValidationError(
                        f"Owning client for account {acct.account_code} is not ACTIVE",
                        details={"account_id": str(acct.id), "client_id": str(acct.client_id)},
                    )
                if acct.status != AccountStatus.ACTIVE.value:
                    raise ValidationError(
                        f"Account {acct.account_code} is not ACTIVE ({acct.status})",
                        details={"account_id": str(acct.id), "status": acct.status},
                    )
                if acct.base_currency != payload.base_currency:
                    raise ValidationError(
                        f"Account {acct.account_code} currency ({acct.base_currency}) "
                        f"does not match simulation currency ({payload.base_currency})"
                    )
                policy = db.scalar(
                    select(ClientPolicy).where(
                        ClientPolicy.client_id == acct.client_id,
                        ClientPolicy.is_active.is_(True),
                    )
                )
                if policy is None:
                    raise ValidationError(
                        f"Client {acct.client_id} lacks an active policy",
                        details={"account_id": str(acct.id), "client_id": str(acct.client_id)},
                    )
                account_policy_pairs.append((acct, policy))

            now = utc_now()
            config_json = {
                "benchmark_symbol": payload.benchmark_symbol.upper(),
                "commission_bps": payload.commission_bps,
                "slippage_bps": payload.slippage_bps,
                "lookback_days": payload.lookback_days,
                "rebalance_threshold": payload.rebalance_threshold,
                "dataset_checksum": dataset.file_checksum,
            }

            sim = Simulation(
                name=payload.name,
                dataset_id=dataset.id,
                start_date=payload.start_date,
                end_date=payload.end_date,
                evaluation_frequency=payload.evaluation_frequency.value,
                base_currency=payload.base_currency,
                random_seed=payload.random_seed,
                status=SimulationStatus.CREATED.value,
                configuration=config_json,
                created_at=now,
            )
            db.add(sim)
            db.flush()

            SimulationInitService.transition_status(db, sim, SimulationStatus.VALIDATING)

            sim_accounts: list[SimulationAccount] = []
            for acct, policy in account_policy_pairs:
                initial_cash = quantize_money(acct.initial_capital)
                state_payload = (
                    f"{sim.id}:{acct.id}:{initial_cash}:{policy.id}:{policy.version}"
                )
                state_hash = hashlib.sha256(state_payload.encode("utf-8")).hexdigest()

                sim_acct = SimulationAccount(
                    simulation_id=sim.id,
                    account_id=acct.id,
                    initial_cash=initial_cash,
                    initial_policy_id=policy.id,
                    initial_state_hash=state_hash,
                    status=SimulationAccountStatus.ACTIVE.value,
                    created_at=now,
                )
                db.add(sim_acct)
                db.flush()
                sim_accounts.append(sim_acct)

                db.add(
                    SimulationAccountState(
                        simulation_account_id=sim_acct.id,
                        cash_balance=initial_cash,
                        state_version=1,
                        last_completed_cycle=0,
                        updated_at=now,
                    )
                )
                db.add(
                    SimulationCashLedger(
                        simulation_account_id=sim_acct.id,
                        simulation_transaction_id=None,
                        entry_type=CashEntryType.INITIAL_FUNDING.value,
                        amount=initial_cash,
                        balance_after=initial_cash,
                        reference_id=sim.id,
                        created_at=now,
                    )
                )

            # Pre-create chronological cycle schedule
            for idx, m_date in enumerate(eval_dates, start=1):
                db.add(
                    SimulationCycle(
                        simulation_id=sim.id,
                        cycle_number=idx,
                        market_date=m_date,
                        created_at=now,
                    )
                )

            SimulationInitService.transition_status(db, sim, SimulationStatus.READY)

            db.add(
                AuditEvent(
                    simulation_id=sim.id,
                    actor_type=ActorType.USER.value,
                    event_type="SIMULATION_INITIALIZED",
                    entity_type="simulation",
                    entity_id=sim.id,
                    event_data={
                        "name": sim.name,
                        "account_count": len(sim_accounts),
                        "total_cycles": len(eval_dates),
                        "dataset_checksum": dataset.file_checksum,
                    },
                    correlation_id=corr_id,
                    occurred_at=now,
                )
            )
            db.flush()

        return SimulationInitService.get_simulation_detail(db, sim.id)

    @staticmethod
    def get_simulation_detail(db: Session, simulation_id: UUID) -> SimulationDetailResponse:
        sim = db.get(Simulation, simulation_id)
        if sim is None:
            raise EntityNotFoundError(
                f"Simulation {simulation_id} not found",
                details={"simulation_id": str(simulation_id)},
            )
        accounts = list(
            db.scalars(
                select(SimulationAccount)
                .where(SimulationAccount.simulation_id == simulation_id)
                .order_by(SimulationAccount.created_at.asc())
            ).all()
        )
        total_cycles = int(
            db.scalar(
                select(func.count())
                .select_from(SimulationCycle)
                .where(SimulationCycle.simulation_id == simulation_id)
            )
            or 0
        )
        sim_resp = SimulationResponse(
            id=sim.id,
            name=sim.name,
            dataset_id=sim.dataset_id,
            start_date=sim.start_date,
            end_date=sim.end_date,
            evaluation_frequency=sim.evaluation_frequency,
            base_currency=sim.base_currency,
            random_seed=sim.random_seed,
            status=SimulationStatus(sim.status),
            configuration=sim.configuration,
            started_at=sim.started_at,
            completed_at=sim.completed_at,
            created_at=sim.created_at,
            account_count=len(accounts),
            total_cycles=total_cycles,
        )
        return SimulationDetailResponse(
            simulation=sim_resp,
            accounts=[SimulationAccountSummary.model_validate(a) for a in accounts],
        )

    @staticmethod
    def list_simulations(db: Session) -> list[SimulationResponse]:
        sims = list(db.scalars(select(Simulation).order_by(Simulation.created_at.desc())).all())
        if not sims:
            return []

        acct_counts = dict(
            db.execute(
                select(SimulationAccount.simulation_id, func.count(SimulationAccount.id)).group_by(
                    SimulationAccount.simulation_id
                )
            ).all()
        )
        cycle_counts = dict(
            db.execute(
                select(SimulationCycle.simulation_id, func.count(SimulationCycle.id)).group_by(
                    SimulationCycle.simulation_id
                )
            ).all()
        )

        return [
            SimulationResponse(
                id=sim.id,
                name=sim.name,
                dataset_id=sim.dataset_id,
                start_date=sim.start_date,
                end_date=sim.end_date,
                evaluation_frequency=sim.evaluation_frequency,
                base_currency=sim.base_currency,
                random_seed=sim.random_seed,
                status=SimulationStatus(sim.status),
                configuration=sim.configuration,
                started_at=sim.started_at,
                completed_at=sim.completed_at,
                created_at=sim.created_at,
                account_count=int(acct_counts.get(sim.id, 0)),
                total_cycles=int(cycle_counts.get(sim.id, 0)),
            )
            for sim in sims
        ]
