from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.user import User
from app.models.competitor import Competitor
from app.models.product import Product
from app.models.price_log import PriceLog
from app.schemas.price_log import PriceLogRead
from app.services.auth import get_current_user

router = APIRouter(prefix="/price-logs", tags=["Price Logs"])


@router.get("/competitor/{competitor_id}", response_model=list[PriceLogRead])
def get_price_history(
    competitor_id: int,
    limit: int = Query(default=100, le=1000),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Ensure competitor belongs to current user's product
    competitor = (
        db.query(Competitor)
        .join(Product)
        .filter(Competitor.id == competitor_id, Product.owner_id == current_user.id)
        .first()
    )
    if not competitor:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Competitor not found")

    logs = (
        db.query(PriceLog)
        .filter(PriceLog.competitor_id == competitor_id)
        .order_by(PriceLog.scraped_at.desc())
        .limit(limit)
        .all()
    )
    return logs
