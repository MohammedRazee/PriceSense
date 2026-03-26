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


def analyse_product(
    db: Session,
    product: Product,
    *,
    window_days: int = DEFAULT_WINDOW_DAYS,
    forecast_days: int = DEFAULT_FORECAST_DAYS,
) -> dict:
    """
    Aggregate analytics across ALL active competitors for a single product.

    Strategy:
      1. Run analyse_competitor() for each active competitor that has price data.
      2. Collect all non-partial forecasted prices.
      3. Compute the market floor (minimum forecasted price across competitors).
      4. Derive one suggested price for the product owner using the same
         threshold logic as the single-competitor path.
      5. Summarise trend signals (majority vote).

    Returns a dict:
      {
        "product_id": int,
        "our_price": float | None,
        "competitor_count": int,          # total active competitors
        "analysed_count": int,            # competitors with enough data
        "market_floor": float | None,     # lowest forecasted competitor price
        "market_ceiling": float | None,   # highest forecasted competitor price
        "market_avg": float | None,       # mean forecasted competitor price
        "dominant_trend": str | None,     # "rising" / "falling" / "stable"
        "suggested_price": float | None,  # AI-derived suggested price
        "suggestion_basis": str,          # human-readable explanation
        "competitors": list[dict],        # per-competitor summary
      }
    """
    our_price: Optional[float] = product.our_price

    active_competitors = (
        db.query(Competitor)
        .filter(
            Competitor.product_id == product.id,
            Competitor.is_active == True,
        )
        .all()
    )

    if not active_competitors:
        return {
            "product_id": product.id,
            "our_price": our_price,
            "competitor_count": 0,
            "analysed_count": 0,
            "market_floor": None,
            "market_ceiling": None,
            "market_avg": None,
            "dominant_trend": None,
            "suggested_price": None,
            "suggestion_basis": "No active competitors found.",
            "competitors": [],
        }

    competitor_summaries = []
    forecasted_prices: list[float] = []
    trend_votes: list[str] = []

    for comp in active_competitors:
        result = analyse_competitor(
            db, comp,
            window_days=window_days,
            forecast_days=forecast_days,
        )

        summary = {
            "competitor_id": comp.id,
            "competitor_name": comp.name,
            "competitor_url": comp.url,
            "last_known_price": result.last_known_price,
            "forecasted_price": result.forecasted_price,
            "trend_direction": result.trend_direction.value if hasattr(result.trend_direction, 'value') else result.trend_direction,
            "volatility_score": result.volatility_score,
            "recommendation": result.recommendation.value if hasattr(result.recommendation, 'value') else result.recommendation,
            "partial": result.partial,
            "warning": result.warning,
        }
        competitor_summaries.append(summary)

        # Only include non-partial results with a valid forecast in aggregates
        if not result.partial and result.forecasted_price is not None:
            forecasted_prices.append(result.forecasted_price)
            if result.trend_direction:
                trend_votes.append(result.trend_direction.value if hasattr(result.trend_direction, 'value') else result.trend_direction)

    # ── Aggregate stats ───────────────────────────────────────────────────────
    if not forecasted_prices:
        # Fall back to last_known_prices if no forecasts available
        known_prices = [
            s["last_known_price"]
            for s in competitor_summaries
            if s["last_known_price"] is not None
        ]
        if known_prices:
            market_floor = min(known_prices)
            market_ceiling = max(known_prices)
            market_avg = sum(known_prices) / len(known_prices)
            basis = "Based on last known competitor prices (insufficient history for forecasting)."
        else:
            return {
                "product_id": product.id,
                "our_price": our_price,
                "competitor_count": len(active_competitors),
                "analysed_count": 0,
                "market_floor": None,
                "market_ceiling": None,
                "market_avg": None,
                "dominant_trend": None,
                "suggested_price": None,
                "suggestion_basis": "No competitor price data available yet. Run a scrape first.",
                "competitors": competitor_summaries,
            }
    else:
        market_floor = min(forecasted_prices)
        market_ceiling = max(forecasted_prices)
        market_avg = sum(forecasted_prices) / len(forecasted_prices)
        basis = f"Based on {len(forecasted_prices)} competitor forecast(s) over {forecast_days} days."

    # ── Dominant trend (majority vote) ────────────────────────────────────────
    dominant_trend: Optional[str] = None
    if trend_votes:
        from collections import Counter
        counts = Counter(trend_votes)
        dominant_trend = counts.most_common(1)[0][0]

    # ── Suggested price ───────────────────────────────────────────────────────
    # Use market_floor (lowest forecasted competitor price) as the reference.
    # Same threshold logic as single-competitor path.
    suggested_price: Optional[float] = None
    if our_price and our_price > 0 and market_floor is not None:
        diff_fraction = (market_floor - our_price) / our_price

        if diff_fraction >= LOWER_THRESHOLD:
            # Market floor is above us — we have room to raise
            suggested_price = round(market_floor * 0.99, 4)
            basis += " Competitors are priced higher — consider raising your price."
        elif diff_fraction <= -RAISE_THRESHOLD:
            # Market floor is below us — we need to lower to stay competitive
            suggested_price = round(market_floor * 0.99, 4)
            basis += " A competitor is priced lower — consider lowering to stay competitive."
        else:
            # Within threshold — hold current price
            suggested_price = round(our_price, 4)
            basis += " Your price is competitive. No change recommended."
    elif our_price is None:
        basis += " Set your product price to receive a pricing suggestion."

    return {
        "product_id": product.id,
        "our_price": our_price,
        "competitor_count": len(active_competitors),
        "analysed_count": len(forecasted_prices),
        "market_floor": round(market_floor, 4) if market_floor is not None else None,
        "market_ceiling": round(market_ceiling, 4) if market_ceiling is not None else None,
        "market_avg": round(market_avg, 4) if market_avg is not None else None,
        "dominant_trend": dominant_trend,
        "suggested_price": suggested_price,
        "suggestion_basis": basis,
        "competitors": competitor_summaries,
    }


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