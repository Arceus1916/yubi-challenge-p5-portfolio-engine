"""Policy database repository operations."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from src.persistence.models.client_policy import ClientPolicy
from src.persistence.models.market_data import Asset


class PolicyRepository:
    """Data access layer for immutable versioned client policies."""

    @staticmethod
    def get_active_policy(db: Session, client_id: UUID) -> ClientPolicy | None:
        stmt = (
            select(ClientPolicy)
            .where(ClientPolicy.client_id == client_id, ClientPolicy.is_active.is_(True))
            .options(
                selectinload(ClientPolicy.asset_rules),
                selectinload(ClientPolicy.class_rules),
            )
        )
        return db.scalar(stmt)

    @staticmethod
    def get_policy_by_id(db: Session, policy_id: UUID) -> ClientPolicy | None:
        stmt = (
            select(ClientPolicy)
            .where(ClientPolicy.id == policy_id)
            .options(
                selectinload(ClientPolicy.asset_rules),
                selectinload(ClientPolicy.class_rules),
            )
        )
        return db.scalar(stmt)

    @staticmethod
    def list_policies_for_client(db: Session, client_id: UUID) -> list[ClientPolicy]:
        stmt = (
            select(ClientPolicy)
            .where(ClientPolicy.client_id == client_id)
            .options(
                selectinload(ClientPolicy.asset_rules),
                selectinload(ClientPolicy.class_rules),
            )
            .order_by(ClientPolicy.version.desc())
        )
        return list(db.scalars(stmt).all())

    @staticmethod
    def get_next_version(db: Session, client_id: UUID) -> int:
        max_ver = db.scalar(
            select(func.max(ClientPolicy.version)).where(ClientPolicy.client_id == client_id)
        )
        return (int(max_ver) if max_ver is not None else 0) + 1

    @staticmethod
    def load_assets_by_ids(db: Session, asset_ids: list[UUID]) -> dict[UUID, Asset]:
        if not asset_ids:
            return {}
        rows = db.scalars(select(Asset).where(Asset.id.in_(asset_ids))).all()
        return {asset.id: asset for asset in rows}

    @staticmethod
    def list_all_assets(db: Session) -> list[Asset]:
        return list(db.scalars(select(Asset)).all())
