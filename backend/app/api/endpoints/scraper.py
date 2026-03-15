"""
Manual scrape trigger endpoint.

POST /api/v1/scrape/{competitor_id}

Triggers an immediate scrape for a single competitor. The competitor must
belong to the authenticated user (enforced via product → user ownership check).

Useful for:
  - Testing a new competitor's css_selector or site_key
  - Forcing a price refresh outside the scheduler window
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from pydantic import BaseModel
from datetime import datetime

from app.db.session import get_db
from app.models.competitor import Competitor
from app.models.product import Product
from app.models.user import User
from app.services.auth import get_current_user
from app.services.scraper import scrape_competitor, ScrapeError

router = APIRouter()


class ScrapeResponse(BaseModel):
    competitor_id: int
    competitor_name: str
    url: str
    price: float
    strategy_used: str
    scraped_at: datetime


@router.post(
    "/scrape/{competitor_id}",
    response_model=ScrapeResponse,
    summary="Manually trigger a price scrape for a competitor",
)
async def trigger_scrape(
    competitor_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Trigger an immediate scrape for the given competitor.

    - The competitor must belong to one of the current user's products.
    - Returns the scraped price and metadata on success.
    - Returns 404 if the competitor doesn't exist or belongs to another user.
    - Returns 422 if the competitor has no site_key or css_selector configured.
    - Returns 502 if the external site is unreachable or returns an error.
    """
    # Ownership check: competitor → product → user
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
            detail="Competitor not found",
        )

    try:
        result = await scrape_competitor(competitor_id, db)
    except ScrapeError as e:
        error_msg = str(e)
        # Distinguish config errors (422) from network/site errors (502)
        if "no site_key or css_selector" in error_msg or "Unknown site_key" in error_msg:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=error_msg)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=error_msg)

    return ScrapeResponse(
        competitor_id=result.competitor_id,
        competitor_name=result.competitor_name,
        url=result.url,
        price=result.price,
        strategy_used=result.strategy_used,
        scraped_at=result.scraped_at,
    )
