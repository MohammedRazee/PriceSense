"""
services/analytics.py — Phase 3 AI Engine

Reads from price_logs for a given competitor and computes:
  - Trend direction + slope (linear regression)
  - Volatility score (normalised std dev, 0–1)
  - Price forecast (regression projected N days forward)
  - Repricing recommendation (hold / lower / raise + suggested price)

Design decisions (confirmed):
  - Data window: configurable, default 30 days
  - Forecast horizon: configurable, default 7 days
  - Insufficient data: returns partial result with warning flag (not an error)
  - Minimum points for full analysis: 3
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.models.competitor import Competitor
from app.models.price_log import PriceLog
from app.models.product import Product
from app.schemas.analytics import AnalyticsResult, TrendDirection, Recommendation

logger = logging.getLogger(__name__)

# ── Constants ────────────────────────────────────────────────────────────────

DEFAULT_WINDOW_DAYS: int = 30
DEFAULT_FORECAST_DAYS: int = 7

# Minimum data points required for a full (non-partial) analysis.
MIN_POINTS_FULL: int = 3

# Repricing thresholds — how far forecasted competitor price must deviate
# from our price before we recommend action (expressed as a fraction).
LOWER_THRESHOLD: float = 0.02   # competitor forecast ≥ 2% above ours → we can raise
RAISE_THRESHOLD: float = 0.02   # competitor forecast ≥ 2% below ours → we should lower


# ── Public API ───────────────────────────────────────────────────────────────

def analyse_competitor(
    db: Session,
    competitor: Competitor,
    *,
    window_days: int = DEFAULT_WINDOW_DAYS,
    forecast_days: int = DEFAULT_FORECAST_DAYS,
) -> AnalyticsResult:
    """
    Run the full analytics pipeline for a single competitor.

    Returns an AnalyticsResult. If there are fewer than MIN_POINTS_FULL
    data points the result is marked partial=True and a warning is included.
    Fields that cannot be computed with insufficient data are set to None.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=window_days)

    logs = (
        db.query(PriceLog)
        .filter(
            PriceLog.competitor_id == competitor.id,
            PriceLog.scraped_at >= cutoff,
        )
        .order_by(PriceLog.scraped_at.asc())
        .all()
    )

    n = len(logs)
    our_price: Optional[float] = competitor.product.our_price if competitor.product else None

    # ── Not enough data ──────────────────────────────────────────────────────
    if n == 0:
        return AnalyticsResult(
            competitor_id=competitor.id,
            partial=True,
            warning="No price data found in the selected window.",
            data_points_used=0,
            window_days=window_days,
            forecast_days=forecast_days,
            computed_at=datetime.now(timezone.utc),
        )

    if n == 1:
        return AnalyticsResult(
            competitor_id=competitor.id,
            partial=True,
            warning="Only 1 data point available. Need at least 3 for trend analysis.",
            data_points_used=1,
            window_days=window_days,
            forecast_days=forecast_days,
            last_known_price=logs[0].price,
            computed_at=datetime.now(timezone.utc),
        )

    # ── Build time series ────────────────────────────────────────────────────
    df = _build_dataframe(logs)

    # ── Trend (linear regression) ────────────────────────────────────────────
    slope, intercept = _linear_regression(df)
    trend_direction = _classify_trend(slope, df["price"].mean())
    trend_slope = round(float(slope), 6)

    # ── Volatility ───────────────────────────────────────────────────────────
    volatility_score = _volatility(df)

    # ── Partial result (2 points — trend ok, but flag it) ────────────────────
    if n < MIN_POINTS_FULL:
        return AnalyticsResult(
            competitor_id=competitor.id,
            partial=True,
            warning=f"Only {n} data points available. Results may be unreliable.",
            data_points_used=n,
            window_days=window_days,
            forecast_days=forecast_days,
            trend_direction=trend_direction,
            trend_slope=trend_slope,
            volatility_score=volatility_score,
            last_known_price=logs[-1].price,
            computed_at=datetime.now(timezone.utc),
        )

    # ── Forecast ─────────────────────────────────────────────────────────────
    forecasted_price = _forecast(df, slope, intercept, forecast_days)

    # ── Repricing recommendation ─────────────────────────────────────────────
    recommendation, suggested_price = _recommend(
        forecasted_price, our_price
    )

    return AnalyticsResult(
        competitor_id=competitor.id,
        partial=False,
        data_points_used=n,
        window_days=window_days,
        forecast_days=forecast_days,
        trend_direction=trend_direction,
        trend_slope=trend_slope,
        volatility_score=volatility_score,
        last_known_price=round(float(logs[-1].price), 4),
        forecasted_price=round(float(forecasted_price), 4),
        recommendation=recommendation,
        suggested_price=round(float(suggested_price), 4) if suggested_price is not None else None,
        computed_at=datetime.now(timezone.utc),
    )


# ── Internal helpers ─────────────────────────────────────────────────────────

def _build_dataframe(logs: list[PriceLog]) -> pd.DataFrame:
    """Convert price_log rows to a tidy DataFrame with a numeric time axis."""
    records = [
        {
            "scraped_at": log.scraped_at
            if log.scraped_at.tzinfo
            else log.scraped_at.replace(tzinfo=timezone.utc),
            "price": float(log.price),
        }
        for log in logs
    ]
    df = pd.DataFrame(records).sort_values("scraped_at").reset_index(drop=True)

    # Express time as fractional days from first observation — keeps the
    # regression numerically stable regardless of absolute timestamps.
    t0 = df["scraped_at"].iloc[0]
    df["t_days"] = (df["scraped_at"] - t0).dt.total_seconds() / 86_400.0
    return df


def _linear_regression(df: pd.DataFrame) -> tuple[float, float]:
    """Return (slope, intercept) of OLS fit on (t_days, price)."""
    x = df["t_days"].to_numpy()
    y = df["price"].to_numpy()
    # np.polyfit degree-1 → [slope, intercept]
    slope, intercept = np.polyfit(x, y, 1)
    return float(slope), float(intercept)


def _classify_trend(slope: float, mean_price: float) -> TrendDirection:
    """
    Classify slope relative to the mean price so the threshold is
    percentage-based rather than absolute (works across price ranges).
    """
    if mean_price == 0:
        return TrendDirection.STABLE
    relative = slope / mean_price
    if relative > 0.001:       # >0.1% per day → rising
        return TrendDirection.RISING
    if relative < -0.001:      # <-0.1% per day → falling
        return TrendDirection.FALLING
    return TrendDirection.STABLE


def _volatility(df: pd.DataFrame) -> float:
    """
    Normalised volatility index in [0, 1].

    Uses coefficient of variation (std / mean) capped at 1.0 so that
    extreme outliers don't produce a score above 1.
    """
    mean = df["price"].mean()
    if mean == 0:
        return 0.0
    cv = df["price"].std(ddof=1) / mean
    return round(min(float(cv), 1.0), 4)


def _forecast(
    df: pd.DataFrame,
    slope: float,
    intercept: float,
    forecast_days: int,
) -> float:
    """Project the regression line forward by forecast_days from the last observation."""
    last_t = float(df["t_days"].iloc[-1])
    future_t = last_t + forecast_days
    return slope * future_t + intercept


def _recommend(
    forecasted_price: float,
    our_price: Optional[float],
) -> tuple[Recommendation, Optional[float]]:
    """
    Compare forecasted competitor price to our price and return
    (recommendation, suggested_price).

    If our_price is unknown, returns HOLD with no suggestion.
    """
    if our_price is None or our_price <= 0:
        return Recommendation.HOLD, None

    diff_fraction = (forecasted_price - our_price) / our_price

    if diff_fraction >= LOWER_THRESHOLD:
        # Competitor is (forecast to be) above us → we can raise our price.
        # Suggest matching competitor minus a small competitive margin (1%).
        suggested = forecasted_price * 0.99
        return Recommendation.RAISE, suggested

    if diff_fraction <= -RAISE_THRESHOLD:
        # Competitor is (forecast to be) below us → we should lower our price.
        suggested = forecasted_price * 0.99
        return Recommendation.LOWER, suggested

    return Recommendation.HOLD, our_price
