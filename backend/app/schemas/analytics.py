"""
schemas/analytics.py — Pydantic models for Phase 3 analytics output.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class TrendDirection(str, Enum):
    RISING = "rising"
    FALLING = "falling"
    STABLE = "stable"


class Recommendation(str, Enum):
    HOLD = "hold"
    LOWER = "lower"
    RAISE = "raise"


class AnalyticsResult(BaseModel):
    """
    Full analytics result for a single competitor.

    Fields are Optional because a partial result (insufficient data)
    may not be able to populate every field.
    """

    competitor_id: int = Field(..., description="Competitor this result belongs to.")

    # ── Data quality ─────────────────────────────────────────────────────────
    partial: bool = Field(
        False,
        description="True when there are too few data points for reliable analysis.",
    )
    warning: Optional[str] = Field(
        None,
        description="Human-readable explanation when partial=True.",
    )
    data_points_used: int = Field(..., description="Number of price_log rows analysed.")
    window_days: int = Field(..., description="Lookback window used (days).")
    forecast_days: int = Field(..., description="Forecast horizon used (days).")

    # ── Trend ─────────────────────────────────────────────────────────────────
    trend_direction: Optional[TrendDirection] = Field(
        None,
        description="Overall price trend direction over the window.",
    )
    trend_slope: Optional[float] = Field(
        None,
        description="Regression slope in currency units per day. Negative = falling.",
    )

    # ── Volatility ────────────────────────────────────────────────────────────
    volatility_score: Optional[float] = Field(
        None,
        ge=0.0,
        le=1.0,
        description=(
            "Normalised volatility index 0–1. "
            "0 = perfectly stable price, 1 = extreme variation."
        ),
    )

    # ── Prices ───────────────────────────────────────────────────────────────
    last_known_price: Optional[float] = Field(
        None,
        description="Most recent scraped price within the window.",
    )
    forecasted_price: Optional[float] = Field(
        None,
        description="Projected competitor price N days from now.",
    )

    # ── Recommendation ────────────────────────────────────────────────────────
    recommendation: Optional[Recommendation] = Field(
        None,
        description="Repricing action: hold / lower / raise.",
    )
    suggested_price: Optional[float] = Field(
        None,
        description="Concrete price suggestion when recommendation is lower or raise.",
    )

    computed_at: datetime = Field(..., description="UTC timestamp when this result was computed.")

    model_config = {"use_enum_values": True}


class ProductAnalyticsResult(BaseModel):
    """Aggregate analytics for all competitors of a product."""

    product_id: int
    competitors: list[AnalyticsResult]
    computed_at: datetime
