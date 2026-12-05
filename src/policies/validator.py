"""Deterministic policy consistency validation and precedence resolution.

Precedence order (Backend Schema Sec. 6.3):
1. Explicit asset restriction.
2. Asset-class restriction.
3. Asset-specific allocation boundaries.
4. Asset-class allocation boundaries.
5. Portfolio-level limits (max_asset_concentration).
6. Minimum liquidity requirements (min_liquidity_weight).
"""

from decimal import Decimal
from uuid import UUID

from src.core.constants import AssetClass, PermissionType
from src.core.decimal_math import quantize_weight
from src.core.exceptions import PolicyValidationError
from src.persistence.models.client_policy import ClientPolicy
from src.persistence.models.market_data import Asset
from src.policies.schemas import EffectiveAssetConstraint, PolicyCreateRequest


def validate_policy_payload(
    payload: PolicyCreateRequest,
    assets_by_id: dict[UUID, Asset],
    *,
    universe_assets: list[Asset] | None = None,
) -> None:
    """Reject contradictory, unknown-asset, or mathematically infeasible policy payloads."""
    errors: list[str] = []

    min_liq = quantize_weight(payload.min_liquidity_weight)
    max_conc = quantize_weight(payload.max_asset_concentration)
    max_investable = Decimal("1") - min_liq

    # Validate unique class rules & boundaries
    class_map: dict[AssetClass, tuple[PermissionType, Decimal, Decimal]] = {}
    for cr in payload.class_rules:
        if cr.asset_class in class_map:
            errors.append(f"Duplicate asset-class rule for {cr.asset_class.value}")
            continue
        c_min = quantize_weight(cr.min_weight)
        c_max = quantize_weight(cr.max_weight if cr.max_weight is not None else Decimal("1"))
        if c_min > c_max:
            errors.append(
                f"Class {cr.asset_class.value}: min_weight ({c_min}) exceeds max_weight ({c_max})"
            )
        if cr.permission == PermissionType.RESTRICTED:
            if c_min > Decimal("0"):
                errors.append(
                    f"Restricted class {cr.asset_class.value} cannot require min_weight > 0"
                )
            if c_max > Decimal("0"):
                errors.append(
                    f"Restricted class {cr.asset_class.value} cannot specify max_weight > 0"
                )
        class_map[cr.asset_class] = (cr.permission, c_min, c_max)

    # Validate unique asset rules, existence, tradability, and non-contradiction
    seen_assets: set[UUID] = set()
    asset_min_by_class: dict[AssetClass, Decimal] = {}

    for ar in payload.asset_rules:
        if ar.asset_id in seen_assets:
            errors.append(f"Duplicate asset rule for asset_id {ar.asset_id}")
            continue
        seen_assets.add(ar.asset_id)

        asset = assets_by_id.get(ar.asset_id)
        if asset is None:
            errors.append(f"Unknown asset_id {ar.asset_id} in asset_rules")
            continue

        a_min = quantize_weight(ar.min_weight)
        a_max = quantize_weight(ar.max_weight if ar.max_weight is not None else Decimal("1"))
        if a_min > a_max:
            errors.append(
                f"Asset {asset.symbol}: min_weight ({a_min}) exceeds max_weight ({a_max})"
            )

        if ar.permission == PermissionType.RESTRICTED:
            if a_min > Decimal("0"):
                errors.append(f"Restricted asset {asset.symbol} cannot require min_weight > 0")
            if a_max > Decimal("0"):
                errors.append(f"Restricted asset {asset.symbol} cannot specify max_weight > 0")

        asset_cls = AssetClass(asset.asset_class)
        cls_rule = class_map.get(asset_cls)
        if cls_rule is not None and cls_rule[0] == PermissionType.RESTRICTED:
            if ar.permission == PermissionType.ALLOWED:
                errors.append(
                    f"Contradictory rule: asset {asset.symbol} is ALLOWED while its class "
                    f"{asset_cls.value} is RESTRICTED"
                )

        if ar.permission == PermissionType.ALLOWED:
            if (not asset.is_active or not asset.is_tradable) and a_min > Decimal("0"):
                errors.append(
                    f"Untradable/inactive asset {asset.symbol} cannot require min_weight > 0"
                )
            if a_min > max_conc:
                errors.append(
                    f"Asset {asset.symbol} min_weight ({a_min}) exceeds "
                    f"max_asset_concentration ({max_conc})"
                )
            if cls_rule is not None and a_min > cls_rule[2]:
                errors.append(
                    f"Asset {asset.symbol} min_weight ({a_min}) exceeds class "
                    f"{asset_cls.value} max_weight ({cls_rule[2]})"
                )
            asset_min_by_class[asset_cls] = (
                asset_min_by_class.get(asset_cls, Decimal("0")) + a_min
            )

    # Combined cross-class + unclassed-asset minimum allocation feasibility
    combined_min_total = Decimal("0")
    all_classes = set(class_map.keys()) | set(asset_min_by_class.keys())
    for cls in all_classes:
        cls_min = class_map[cls][1] if cls in class_map else Decimal("0")
        cls_asset_min = asset_min_by_class.get(cls, Decimal("0"))
        if cls in class_map and cls_asset_min > class_map[cls][2]:
            errors.append(
                f"Sum of asset min_weights in {cls.value} ({cls_asset_min}) "
                f"exceeds class max_weight ({class_map[cls][2]})"
            )
        combined_min_total += max(cls_min, cls_asset_min)

    if combined_min_total > max_investable:
        errors.append(
            f"Combined minimum allocation ({combined_min_total}) exceeds investable capacity "
            f"1 - min_liquidity_weight ({max_investable})"
        )

    # Verify universe capacity per class when full universe is supplied
    if universe_assets is not None:
        restricted_asset_ids = {
            ar.asset_id
            for ar in payload.asset_rules
            if ar.permission == PermissionType.RESTRICTED
        }
        asset_max_map = {
            ar.asset_id: quantize_weight(
                ar.max_weight if ar.max_weight is not None else Decimal("1")
            )
            for ar in payload.asset_rules
            if ar.permission == PermissionType.ALLOWED
        }
        for cls, (perm, c_min, _c_max) in class_map.items():
            if perm == PermissionType.ALLOWED and c_min > Decimal("0"):
                eligible_cap = Decimal("0")
                for a in universe_assets:
                    if (
                        AssetClass(a.asset_class) == cls
                        and a.is_active
                        and a.is_tradable
                        and a.id not in restricted_asset_ids
                    ):
                        eligible_cap += min(max_conc, asset_max_map.get(a.id, max_conc))
                if c_min > eligible_cap:
                    errors.append(
                        f"Class {cls.value} min_weight ({c_min}) exceeds maximum eligible "
                        f"universe capacity ({eligible_cap}) under concentration limit {max_conc}"
                    )

    if errors:
        raise PolicyValidationError(
            "Investment policy validation failed",
            details={"errors": errors},
        )


def resolve_effective_asset_constraints(
    policy: ClientPolicy,
    assets: list[Asset],
) -> dict[UUID, EffectiveAssetConstraint]:
    """Compute effective per-asset investable boundaries using strict precedence."""
    asset_rule_map = {rule.asset_id: rule for rule in policy.asset_rules}
    class_rule_map = {AssetClass(rule.asset_class): rule for rule in policy.class_rules}

    max_conc = quantize_weight(policy.max_asset_concentration)
    max_investable = max(Decimal("0"), Decimal("1") - quantize_weight(policy.min_liquidity_weight))

    resolved: dict[UUID, EffectiveAssetConstraint] = {}
    for asset in assets:
        asset_cls = AssetClass(asset.asset_class)
        a_rule = asset_rule_map.get(asset.id)
        c_rule = class_rule_map.get(asset_cls)

        if not asset.is_active or not asset.is_tradable:
            resolved[asset.id] = EffectiveAssetConstraint(
                asset_id=asset.id,
                symbol=asset.symbol,
                asset_class=asset_cls,
                is_allowed=False,
                min_weight=Decimal("0"),
                max_weight=Decimal("0"),
                restriction_reason="ASSET_NOT_TRADABLE",
            )
            continue

        if a_rule is not None and a_rule.permission == PermissionType.RESTRICTED.value:
            resolved[asset.id] = EffectiveAssetConstraint(
                asset_id=asset.id,
                symbol=asset.symbol,
                asset_class=asset_cls,
                is_allowed=False,
                min_weight=Decimal("0"),
                max_weight=Decimal("0"),
                restriction_reason="EXPLICIT_ASSET_RESTRICTION",
            )
            continue

        if c_rule is not None and c_rule.permission == PermissionType.RESTRICTED.value:
            resolved[asset.id] = EffectiveAssetConstraint(
                asset_id=asset.id,
                symbol=asset.symbol,
                asset_class=asset_cls,
                is_allowed=False,
                min_weight=Decimal("0"),
                max_weight=Decimal("0"),
                restriction_reason="ASSET_CLASS_RESTRICTION",
            )
            continue

        min_w = quantize_weight(a_rule.min_weight) if a_rule is not None else Decimal("0")
        upper_candidates = [max_conc, max_investable]
        if a_rule is not None:
            upper_candidates.append(quantize_weight(a_rule.max_weight))
        if c_rule is not None:
            upper_candidates.append(quantize_weight(c_rule.max_weight))

        max_w = min(upper_candidates)
        if max_w < min_w:
            raise PolicyValidationError(
                f"Infeasible effective bounds for asset {asset.symbol}: "
                f"min_weight ({min_w}) > max_weight ({max_w})"
            )

        resolved[asset.id] = EffectiveAssetConstraint(
            asset_id=asset.id,
            symbol=asset.symbol,
            asset_class=asset_cls,
            is_allowed=True,
            min_weight=quantize_weight(min_w),
            max_weight=quantize_weight(max_w),
        )

    return resolved
