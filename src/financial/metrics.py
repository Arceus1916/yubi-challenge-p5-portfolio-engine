"""Vectorized NumPy/SciPy risk and performance analytics (TRD Sec. 5.5).

Conventions:
- Daily return observations R_t = (P_t - P_{t-1}) / P_{t-1}.
- Annualization factor: 252 trading observations/year.
- Historical simulation VaR_alpha = -Quantile_{1-alpha}(R) (reported as positive loss magnitude).
- Expected Shortfall ES_alpha = -mean(R[R <= Quantile_{1-alpha}(R)]) (positive loss magnitude).
"""

from dataclasses import dataclass

import numpy as np

from src.core.constants import DEFAULT_RISK_FREE_RATE_ANNUAL, TRADING_DAYS_PER_YEAR


@dataclass(frozen=True)
class ReturnSeriesMetrics:
    """Quantitative portfolio performance and downside risk summary."""

    observation_count: int
    total_return: float | None
    annualized_return: float | None
    volatility_annual: float | None
    sharpe_ratio: float | None
    maximum_drawdown: float
    value_at_risk_95: float | None
    expected_shortfall_95: float | None


@dataclass(frozen=True)
class AssetStatistics:
    """Estimated annualized asset return vector, covariance matrix, and volatility."""

    symbols: list[str]
    observation_count: int
    mu_annual: np.ndarray
    cov_annual: np.ndarray
    vol_annual: np.ndarray
    daily_returns: np.ndarray


def compute_asset_statistics(
    symbols: list[str],
    price_matrix: np.ndarray,
) -> AssetStatistics:
    """Compute daily returns, annualized expected returns, and regularized covariance matrix.

    Args:
        symbols: Ordered asset symbols matching columns of `price_matrix`.
        price_matrix: 2D array of shape (T, N) ordered chronologically (oldest -> newest).
    """
    if price_matrix.ndim != 2 or price_matrix.shape[1] != len(symbols):
        raise ValueError("price_matrix shape must match (T, len(symbols))")
    if not np.all(np.isfinite(price_matrix)) or np.any(price_matrix <= 0):
        raise ValueError("price_matrix must contain strictly positive finite prices")
    n_assets = len(symbols)
    if price_matrix.shape[0] < 2:
        return AssetStatistics(
            symbols=symbols,
            observation_count=0,
            mu_annual=np.zeros(n_assets, dtype=float),
            cov_annual=np.eye(n_assets, dtype=float) * 1e-4,
            vol_annual=np.zeros(n_assets, dtype=float),
            daily_returns=np.empty((0, n_assets), dtype=float),
        )

    returns = np.diff(price_matrix, axis=0) / price_matrix[:-1]
    n_obs = returns.shape[0]
    mu_daily = np.mean(returns, axis=0)
    mu_annual = mu_daily * TRADING_DAYS_PER_YEAR

    if n_obs >= 2:
        cov_daily = np.cov(returns, rowvar=False, ddof=1)
        if cov_daily.ndim == 0:
            cov_daily = np.array([[float(cov_daily)]], dtype=float)
    else:
        cov_daily = np.eye(n_assets, dtype=float) * 1e-4

    # Shrink slightly toward diagonal to ensure positive semidefinite stability
    cov_annual = cov_daily * TRADING_DAYS_PER_YEAR
    cov_annual = 0.98 * cov_annual + 0.02 * np.diag(np.diag(cov_annual) + 1e-6)
    vol_annual = np.sqrt(np.maximum(np.diag(cov_annual), 0.0))

    return AssetStatistics(
        symbols=symbols,
        observation_count=n_obs,
        mu_annual=mu_annual,
        cov_annual=cov_annual,
        vol_annual=vol_annual,
        daily_returns=returns,
    )


def compute_return_series_metrics(
    values: list[float],
    *,
    periods_per_year: int = TRADING_DAYS_PER_YEAR,
    risk_free_annual: float = DEFAULT_RISK_FREE_RATE_ANNUAL,
    confidence: float = 0.95,
) -> ReturnSeriesMetrics:
    """Compute cumulative/annualized return, volatility, Sharpe, MDD, VaR, and ES."""
    if len(values) < 2:
        return ReturnSeriesMetrics(
            observation_count=0,
            total_return=0.0 if len(values) == 1 else None,
            annualized_return=None,
            volatility_annual=None,
            sharpe_ratio=None,
            maximum_drawdown=0.0,
            value_at_risk_95=None,
            expected_shortfall_95=None,
        )

    arr = np.asarray(values, dtype=float)
    if np.any(arr <= 0):
        raise ValueError("Portfolio valuation series must remain positive for return analytics")

    rets = np.diff(arr) / arr[:-1]
    n_obs = len(rets)
    total_ret = float((arr[-1] / arr[0]) - 1.0)
    years = n_obs / float(periods_per_year)
    ann_ret = float((arr[-1] / arr[0]) ** (1.0 / years) - 1.0) if years > 0 else total_ret

    vol_ann: float | None = None
    sharpe: float | None = None
    if n_obs >= 2:
        vol_ann = float(np.std(rets, ddof=1) * np.sqrt(periods_per_year))
        if vol_ann > 1e-12:
            sharpe = float((ann_ret - risk_free_annual) / vol_ann)

    peaks = np.maximum.accumulate(arr)
    drawdowns = (peaks - arr) / peaks
    mdd = float(np.max(drawdowns))

    alpha_tail = 1.0 - confidence
    q_tail = float(np.quantile(rets, alpha_tail))
    var_val = float(max(0.0, -q_tail))
    tail_losses = rets[rets <= q_tail]
    es_val = float(max(0.0, -np.mean(tail_losses))) if len(tail_losses) > 0 else var_val

    return ReturnSeriesMetrics(
        observation_count=n_obs,
        total_return=total_ret,
        annualized_return=ann_ret,
        volatility_annual=vol_ann,
        sharpe_ratio=sharpe,
        maximum_drawdown=mdd,
        value_at_risk_95=var_val,
        expected_shortfall_95=es_val,
    )


def estimate_portfolio_risk_from_weights(
    weights: np.ndarray,
    stats: AssetStatistics,
    *,
    confidence: float = 0.95,
) -> tuple[float | None, float | None, float | None]:
    """Estimate post-trade annualized volatility, daily VaR, and daily ES from asset history."""
    if stats.observation_count < 2 or len(weights) != len(stats.symbols):
        return None, None, None

    port_var = float(weights @ stats.cov_annual @ weights)
    vol_annual = float(np.sqrt(max(0.0, port_var)))

    port_daily_rets = stats.daily_returns @ weights
    if len(port_daily_rets) < 5:
        return vol_annual, None, None

    q_tail = float(np.quantile(port_daily_rets, 1.0 - confidence))
    var_val = float(max(0.0, -q_tail))
    tail = port_daily_rets[port_daily_rets <= q_tail]
    es_val = float(max(0.0, -np.mean(tail))) if len(tail) > 0 else var_val
    return vol_annual, var_val, es_val
