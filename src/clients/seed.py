"""Deterministic seed generator for baseline asset universe and 50 distinct clients."""

import random
from decimal import ROUND_HALF_EVEN, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.clients.schemas import ClientCreateRequest, ClientProfileInput
from src.clients.service import ClientService
from src.core.constants import (
    AssetClass,
    InvestmentObjective,
    PermissionType,
    RiskTolerance,
)
from src.core.decimal_math import PROFILE_LIQ_QUANT, quantize_money, quantize_weight
from src.persistence.base import utc_now
from src.persistence.models.client import Client
from src.persistence.models.market_data import Asset
from src.persistence.session import transaction_scope
from src.policies.schemas import (
    PolicyAssetRuleInput,
    PolicyClassRuleInput,
    PolicyCreateRequest,
)

DEFAULT_ASSET_UNIVERSE: list[dict[str, str]] = [
    {
        "symbol": "SPY",
        "name": "SPDR S&P 500 ETF Trust",
        "asset_class": AssetClass.ETF.value,
        "exchange": "NYSEARCA",
        "sector": "Broad Market",
    },
    {
        "symbol": "QQQ",
        "name": "Invesco QQQ Trust",
        "asset_class": AssetClass.ETF.value,
        "exchange": "NASDAQ",
        "sector": "Technology ETF",
    },
    {
        "symbol": "AAPL",
        "name": "Apple Inc.",
        "asset_class": AssetClass.EQUITY.value,
        "exchange": "NASDAQ",
        "sector": "Technology",
    },
    {
        "symbol": "MSFT",
        "name": "Microsoft Corporation",
        "asset_class": AssetClass.EQUITY.value,
        "exchange": "NASDAQ",
        "sector": "Technology",
    },
    {
        "symbol": "JNJ",
        "name": "Johnson & Johnson",
        "asset_class": AssetClass.EQUITY.value,
        "exchange": "NYSE",
        "sector": "Healthcare",
    },
    {
        "symbol": "JPM",
        "name": "JPMorgan Chase & Co.",
        "asset_class": AssetClass.EQUITY.value,
        "exchange": "NYSE",
        "sector": "Financials",
    },
    {
        "symbol": "XOM",
        "name": "Exxon Mobil Corporation",
        "asset_class": AssetClass.EQUITY.value,
        "exchange": "NYSE",
        "sector": "Energy",
    },
    {
        "symbol": "PG",
        "name": "Procter & Gamble Co.",
        "asset_class": AssetClass.EQUITY.value,
        "exchange": "NYSE",
        "sector": "Consumer Staples",
    },
    {
        "symbol": "TLT",
        "name": "iShares 20+ Year Treasury Bond ETF",
        "asset_class": AssetClass.GOVERNMENT_BOND.value,
        "exchange": "NASDAQ",
        "sector": "Sovereign Debt",
    },
    {
        "symbol": "IEF",
        "name": "iShares 7-10 Year Treasury Bond ETF",
        "asset_class": AssetClass.GOVERNMENT_BOND.value,
        "exchange": "NASDAQ",
        "sector": "Sovereign Debt",
    },
    {
        "symbol": "LQD",
        "name": "iShares iBoxx Investment Grade Corporate Bond ETF",
        "asset_class": AssetClass.CORPORATE_BOND.value,
        "exchange": "NYSEARCA",
        "sector": "Corporate Credit",
    },
    {
        "symbol": "HYG",
        "name": "iShares iBoxx High Yield Corporate Bond ETF",
        "asset_class": AssetClass.CORPORATE_BOND.value,
        "exchange": "NYSEARCA",
        "sector": "High Yield Credit",
    },
    {
        "symbol": "GLD",
        "name": "SPDR Gold Shares",
        "asset_class": AssetClass.COMMODITY.value,
        "exchange": "NYSEARCA",
        "sector": "Precious Metals",
    },
    {
        "symbol": "DBC",
        "name": "Invesco DB Commodity Index Tracking Fund",
        "asset_class": AssetClass.COMMODITY.value,
        "exchange": "NYSEARCA",
        "sector": "Broad Commodities",
    },
    {
        "symbol": "BIL",
        "name": "SPDR Bloomberg 1-3 Month T-Bill ETF",
        "asset_class": AssetClass.CASH_EQUIVALENT.value,
        "exchange": "NYSEARCA",
        "sector": "Money Market",
    },
]

_PROFILE_ARCHETYPES: list[tuple[InvestmentObjective, RiskTolerance]] = [
    (InvestmentObjective.PRESERVATION, RiskTolerance.CONSERVATIVE),
    (InvestmentObjective.INCOME, RiskTolerance.CONSERVATIVE),
    (InvestmentObjective.INCOME, RiskTolerance.MODERATE),
    (InvestmentObjective.BALANCED, RiskTolerance.MODERATE),
    (InvestmentObjective.GROWTH, RiskTolerance.MODERATE),
    (InvestmentObjective.GROWTH, RiskTolerance.AGGRESSIVE),
]

_EXPERIENCE_LEVELS = ["NOVICE", "INTERMEDIATE", "EXPERIENCED", "INSTITUTIONAL"]


def seed_assets(db: Session) -> dict[str, Asset]:
    """Idempotently ensure the default multi-asset universe exists."""
    existing = {a.symbol: a for a in db.scalars(select(Asset)).all()}
    now = utc_now()
    with transaction_scope(db):
        for item in DEFAULT_ASSET_UNIVERSE:
            if item["symbol"] not in existing:
                asset = Asset(
                    symbol=item["symbol"],
                    name=item["name"],
                    asset_class=item["asset_class"],
                    currency="USD",
                    exchange=item["exchange"],
                    sector=item["sector"],
                    is_tradable=True,
                    is_active=True,
                    created_at=now,
                )
                db.add(asset)
                db.flush()
                existing[asset.symbol] = asset
    return existing


def _build_policy_for_client(
    idx: int,
    rng: random.Random,
    objective: InvestmentObjective,
    risk_tolerance: RiskTolerance,
    assets: dict[str, Asset],
) -> tuple[PolicyCreateRequest, Decimal]:
    """Construct distinct, valid client policy rules based on archetype and deterministic RNG."""
    if risk_tolerance == RiskTolerance.CONSERVATIVE:
        min_liq = quantize_weight(
            Decimal("0.12") + Decimal(str(rng.randint(0, 8))) / Decimal("100")
        )
        max_conc = quantize_weight(
            Decimal("0.18") + Decimal(str(rng.randint(0, 5))) / Decimal("100")
        )
        max_vol = Decimal("0.0900") + Decimal(str(rng.randint(0, 30))) / Decimal("1000")
        max_dd = Decimal("0.0800") + Decimal(str(rng.randint(0, 40))) / Decimal("1000")
        max_turnover = Decimal("0.3000")
        class_rules = [
            PolicyClassRuleInput(
                asset_class=AssetClass.EQUITY,
                permission=PermissionType.ALLOWED,
                min_weight=Decimal("0.05"),
                max_weight=Decimal("0.30"),
            ),
            PolicyClassRuleInput(
                asset_class=AssetClass.GOVERNMENT_BOND,
                permission=PermissionType.ALLOWED,
                min_weight=Decimal("0.20"),
                max_weight=Decimal("0.65"),
            ),
            PolicyClassRuleInput(
                asset_class=AssetClass.CORPORATE_BOND,
                permission=PermissionType.ALLOWED,
                min_weight=Decimal("0.05"),
                max_weight=Decimal("0.35"),
            ),
            PolicyClassRuleInput(
                asset_class=AssetClass.COMMODITY,
                permission=PermissionType.RESTRICTED,
                min_weight=Decimal("0"),
                max_weight=Decimal("0"),
            ),
        ]
        restricted_candidates = ["HYG", "QQQ"]
    elif risk_tolerance == RiskTolerance.MODERATE:
        min_liq = quantize_weight(
            Decimal("0.06") + Decimal(str(rng.randint(0, 6))) / Decimal("100")
        )
        max_conc = quantize_weight(
            Decimal("0.22") + Decimal(str(rng.randint(0, 6))) / Decimal("100")
        )
        max_vol = Decimal("0.1500") + Decimal(str(rng.randint(0, 40))) / Decimal("1000")
        max_dd = Decimal("0.1400") + Decimal(str(rng.randint(0, 50))) / Decimal("1000")
        max_turnover = Decimal("0.5000")
        class_rules = [
            PolicyClassRuleInput(
                asset_class=AssetClass.EQUITY,
                permission=PermissionType.ALLOWED,
                min_weight=Decimal("0.15"),
                max_weight=Decimal("0.60"),
            ),
            PolicyClassRuleInput(
                asset_class=AssetClass.ETF,
                permission=PermissionType.ALLOWED,
                min_weight=Decimal("0.05"),
                max_weight=Decimal("0.45"),
            ),
            PolicyClassRuleInput(
                asset_class=AssetClass.GOVERNMENT_BOND,
                permission=PermissionType.ALLOWED,
                min_weight=Decimal("0.10"),
                max_weight=Decimal("0.45"),
            ),
            PolicyClassRuleInput(
                asset_class=AssetClass.COMMODITY,
                permission=PermissionType.ALLOWED
                if idx % 2 == 0
                else PermissionType.RESTRICTED,
                min_weight=Decimal("0"),
                max_weight=Decimal("0.15") if idx % 2 == 0 else Decimal("0"),
            ),
        ]
        restricted_candidates = ["XOM", "HYG", "DBC"] if idx % 2 == 0 else ["XOM", "HYG"]
    else:
        min_liq = quantize_weight(
            Decimal("0.03") + Decimal(str(rng.randint(0, 4))) / Decimal("100")
        )
        max_conc = quantize_weight(
            Decimal("0.28") + Decimal(str(rng.randint(0, 10))) / Decimal("100")
        )
        max_vol = Decimal("0.2400") + Decimal(str(rng.randint(0, 60))) / Decimal("1000")
        max_dd = Decimal("0.2200") + Decimal(str(rng.randint(0, 80))) / Decimal("1000")
        max_turnover = Decimal("0.8500")
        class_rules = [
            PolicyClassRuleInput(
                asset_class=AssetClass.EQUITY,
                permission=PermissionType.ALLOWED,
                min_weight=Decimal("0.25"),
                max_weight=Decimal("0.85"),
            ),
            PolicyClassRuleInput(
                asset_class=AssetClass.ETF,
                permission=PermissionType.ALLOWED,
                min_weight=Decimal("0.05"),
                max_weight=Decimal("0.60"),
            ),
            PolicyClassRuleInput(
                asset_class=AssetClass.COMMODITY,
                permission=PermissionType.ALLOWED,
                min_weight=Decimal("0"),
                max_weight=Decimal("0.25"),
            ),
        ]
        restricted_candidates = ["XOM", "TLT"]

    restricted_sym = restricted_candidates[idx % len(restricted_candidates)]
    asset_rules: list[PolicyAssetRuleInput] = []
    if restricted_sym in assets:
        asset_rules.append(
            PolicyAssetRuleInput(
                asset_id=assets[restricted_sym].id,
                permission=PermissionType.RESTRICTED,
                min_weight=Decimal("0"),
                max_weight=Decimal("0"),
            )
        )

    # Add a distinct per-client cap on SPY or AAPL when allowed
    capped_sym = "SPY" if idx % 3 == 0 else "AAPL"
    if capped_sym in assets and capped_sym != restricted_sym:
        asset_rules.append(
            PolicyAssetRuleInput(
                asset_id=assets[capped_sym].id,
                permission=PermissionType.ALLOWED,
                min_weight=Decimal("0"),
                max_weight=min(max_conc, Decimal("0.2000000000")),
            )
        )

    policy = PolicyCreateRequest(
        objective=objective,
        risk_tolerance=risk_tolerance,
        max_portfolio_volatility=max_vol,
        max_drawdown=max_dd,
        min_liquidity_weight=min_liq,
        max_portfolio_turnover=max_turnover,
        max_asset_concentration=max_conc,
        asset_rules=asset_rules,
        class_rules=class_rules,
    )
    return policy, min_liq.quantize(PROFILE_LIQ_QUANT, rounding=ROUND_HALF_EVEN)


def seed_clients(db: Session, *, count: int = 50, seed: int = 42) -> int:
    """Idempotently seed `count` diverse client accounts, profiles, and versioned policies."""
    assets = seed_assets(db)
    rng = random.Random(seed)
    existing_codes = set(db.scalars(select(Client.client_code)).all())
    created_count = 0

    for idx in range(1, count + 1):
        client_code = f"CLIENT_{idx:03d}"
        account_code = f"ACCT_{idx:03d}"
        objective, risk_tolerance = _PROFILE_ARCHETYPES[(idx - 1) % len(_PROFILE_ARCHETYPES)]
        horizon = 12 * rng.choice([2, 3, 5, 7, 10])
        experience = _EXPERIENCE_LEVELS[(idx + rng.randint(0, 3)) % len(_EXPERIENCE_LEVELS)]
        capital_thousands = rng.randint(100, 5000)
        initial_capital = quantize_money(Decimal(capital_thousands) * Decimal("1000"))
        policy_req, profile_liq = _build_policy_for_client(
            idx, rng, objective, risk_tolerance, assets
        )

        if client_code in existing_codes:
            continue

        req = ClientCreateRequest(
            client_code=client_code,
            display_name=f"Portfolio Account {idx:03d} ({objective.value.title()})",
            email=None,
            account_code=account_code,
            account_type="DISCRETIONARY",
            base_currency="USD",
            initial_capital=initial_capital,
            profile=ClientProfileInput(
                investment_objective=objective,
                risk_tolerance=risk_tolerance,
                investment_horizon_months=horizon,
                liquidity_requirement=profile_liq,
                investment_experience=experience,
            ),
            initial_policy=policy_req,
        )
        ClientService.create_client(db, req)
        created_count += 1

    return created_count
