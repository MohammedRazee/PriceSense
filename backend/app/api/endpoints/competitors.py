from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.user import User
from app.models.product import Product
from app.models.competitor import Competitor
from app.schemas.competitor import CompetitorCreate, CompetitorRead, CompetitorUpdate
from app.services.auth import get_current_user
from app.services.scraper import discover_selector, ScrapeError

router = APIRouter(tags=["Competitors"])


def _get_product_or_403(product_id: int, user_id: int, db: Session) -> Product:
    """Ensure product exists and belongs to the current user."""
    product = db.query(Product).filter(
        Product.id == product_id, Product.owner_id == user_id
    ).first()
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    return product


@router.post("/", response_model=CompetitorRead, status_code=status.HTTP_201_CREATED)
async def create_competitor(
    payload: CompetitorCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _get_product_or_403(payload.product_id, current_user.id, db)

    # If a price_hint is provided and site is custom, auto-discover the selector
    css_selector = payload.css_selector
    if payload.price_hint and payload.site_key == "custom":
        try:
            css_selector = await discover_selector(str(payload.url), payload.price_hint)
        except ScrapeError as e:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Could not discover price selector: {e}",
            )

    competitor = Competitor(
        name=payload.name,
        url=str(payload.url),
        product_id=payload.product_id,
        css_selector=css_selector,
        site_key=payload.site_key if payload.site_key != "custom" else None,
        is_active=payload.is_active,
    )
    db.add(competitor)
    db.commit()
    db.refresh(competitor)
    return competitor


@router.get("/product/{product_id}", response_model=list[CompetitorRead])
def list_competitors_for_product(
    product_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _get_product_or_403(product_id, current_user.id, db)
    return db.query(Competitor).filter(Competitor.product_id == product_id).all()


@router.get("/{competitor_id}", response_model=CompetitorRead)
def get_competitor(
    competitor_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    competitor = (
        db.query(Competitor)
        .join(Product)
        .filter(Competitor.id == competitor_id, Product.owner_id == current_user.id)
        .first()
    )
    if not competitor:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Competitor not found")
    return competitor


@router.patch("/{competitor_id}", response_model=CompetitorRead)
def update_competitor(
    competitor_id: int,
    payload: CompetitorUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    competitor = (
        db.query(Competitor)
        .join(Product)
        .filter(Competitor.id == competitor_id, Product.owner_id == current_user.id)
        .first()
    )
    if not competitor:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Competitor not found")

    for field, value in payload.model_dump(exclude_unset=True).items():
        if field == "url" and value is not None:
            value = str(value)
        setattr(competitor, field, value)

    db.commit()
    db.refresh(competitor)
    return competitor


@router.delete("/{competitor_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_competitor(
    competitor_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    competitor = (
        db.query(Competitor)
        .join(Product)
        .filter(Competitor.id == competitor_id, Product.owner_id == current_user.id)
        .first()
    )
    if not competitor:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Competitor not found")

    db.delete(competitor)
    db.commit()
