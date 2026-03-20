"""
api/endpoints/analytics.py — Phase 3 analytics endpoints.

Routes
------
GET /api/v1/analytics/{competitor_id}
    Full analytics for a single competitor.
    Query params: window_days (default 30), forecast_days (default 7)

GET /api/v1/analytics/product/{product_id}
    Analytics for every competitor belonging to a product.
    Query params: window_days (default 30), forecast_days (default 7)

Auth
----
Both endpoints are JWT-protected and user-scoped.
Users can only query their own products/competitors (HTTP 404 otherwise).
"""

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.competitor import Competitor
from app.models.product import Product
from app.schemas.analytics import AnalyticsResult, ProductAnalyticsResult
from app.services.analytics import (
    DEFAULT_FORECAST_DAYS,
    DEFAULT_WINDOW_DAYS,
    analyse_competitor,
)
from app.services.auth import get_current_user
from app.models.user import User

router = APIRouter(prefix="/analytics", tags=["analytics"])


# ── Dependency helpers ────────────────────────────────────────────────────────

def _get_owned_competitor(
    competitor_id: int,
    db: Session,
    current_user: User,
) -> Competitor:
    """
    Fetch a Competitor that belongs to the current user.
    Raises 404 if it doesn't exist or belongs to another user.
    """
    competitor = (
        db.query(Competitor)
        .join(Product, Competitor.product_id == Product.id)
        .filter(
            Competitor.id == competitor_id,
            Product.owner_id == current_user.id,
        )
        .first()
    )
    if not competitor:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Competitor not found.",
        )
    return competitor


def _get_owned_product(
    product_id: int,
    db: Session,
    current_user: User,
) -> Product:
    """
    Fetch a Product that belongs to the current user.
    Raises 404 if it doesn't exist or belongs to another user.
    """
    product = (
        db.query(Product)
        .filter(
            Product.id == product_id,
            Product.owner_id == current_user.id,
        )
        .first()
    )
    if not product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found.",
        )
    return product


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get(
    "/{competitor_id}",
    response_model=AnalyticsResult,
    summary="Get analytics for a single competitor",
)
def get_competitor_analytics(
    competitor_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    window_days: Annotated[int, Query(ge=1, le=365, description="Lookback window in days.")] = DEFAULT_WINDOW_DAYS,
    forecast_days: Annotated[int, Query(ge=1, le=90, description="Forecast horizon in days.")] = DEFAULT_FORECAST_DAYS,
) -> AnalyticsResult:
    competitor = _get_owned_competitor(competitor_id, db, current_user)
    return analyse_competitor(
        db,
        competitor,
        window_days=window_days,
        forecast_days=forecast_days,
    )


@router.get(
    "/product/{product_id}",
    response_model=ProductAnalyticsResult,
    summary="Get analytics for all competitors of a product",
)
def get_product_analytics(
    product_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    window_days: Annotated[int, Query(ge=1, le=365, description="Lookback window in days.")] = DEFAULT_WINDOW_DAYS,
    forecast_days: Annotated[int, Query(ge=1, le=90, description="Forecast horizon in days.")] = DEFAULT_FORECAST_DAYS,
) -> ProductAnalyticsResult:
    product = _get_owned_product(product_id, db, current_user)

    results = [
        analyse_competitor(
            db,
            competitor,
            window_days=window_days,
            forecast_days=forecast_days,
        )
        for competitor in product.competitors
    ]

    return ProductAnalyticsResult(
        product_id=product_id,
        competitors=results,
        computed_at=datetime.now(timezone.utc),
    )
