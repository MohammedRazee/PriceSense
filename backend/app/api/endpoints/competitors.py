from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.user import User
from app.models.product import Product
from app.models.competitor import Competitor
from app.schemas.competitor import CompetitorCreate, CompetitorRead, CompetitorUpdate
from app.services.auth import get_current_user
from app.services.scraper import discover_selector, scrape_competitor, ScrapeError

router = APIRouter(tags=["Competitors"])

# ── Known platform detection ──────────────────────────────────────────────────

# Domains that have dedicated site modules — no CSS selector discovery needed.
# scraper.py routes these through site_modules/amazon.py etc. automatically.
KNOWN_PLATFORM_DOMAINS = {
    "amazon.co.uk":   "amazon",
    "amazon.com":     "amazon",
    "amazon.in":      "amazon",
    "flipkart.com":   "flipkart",
}


def _detect_site_key(url: str) -> str | None:
    """
    Return the site_key for known platforms, or None for generic sites.
    Strips www. before matching.
    """
    try:
        host = urlparse(url).netloc.lower().removeprefix("www.")
        return KNOWN_PLATFORM_DOMAINS.get(host)
    except Exception:
        return None


def _get_product_or_403(product_id: int, user_id: int, db: Session) -> Product:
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

    url = str(payload.url)

    # Auto-detect known platforms (Amazon, Flipkart).
    # These use dedicated site modules — no CSS selector discovery needed.
    auto_site_key = _detect_site_key(url)
    resolved_site_key = auto_site_key or (
        payload.site_key if payload.site_key not in (None, "custom") else None
    )

    css_selector = payload.css_selector
    latch_failed = False

    if resolved_site_key:
        # Known platform — skip discover_selector entirely.
        # The scraper will use the site module directly.
        css_selector = None
        latch_failed = False
    elif payload.price_hint:
        # Generic site with price hint — attempt CSS selector discovery.
        try:
            css_selector = await discover_selector(url, payload.price_hint)
        except ScrapeError:
            latch_failed = True
            css_selector = None
        except Exception:
            latch_failed = True
            css_selector = None

    # Build display name from URL if not provided
    try:
        hostname = urlparse(url).netloc.lower().removeprefix("www.")
    except Exception:
        hostname = url
    name = payload.name or hostname

    competitor = Competitor(
        name=name,
        url=url,
        product_id=payload.product_id,
        css_selector=css_selector,
        site_key=resolved_site_key,
        is_active=not latch_failed,
    )
    db.add(competitor)
    db.commit()
    db.refresh(competitor)

    # Trigger immediate scrape if we have a way to scrape it
    if not latch_failed and (css_selector or resolved_site_key):
        try:
            await scrape_competitor(competitor.id, db)
            db.refresh(competitor)
        except Exception:
            pass  # Non-fatal — scheduler will retry

    if latch_failed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "message": "Could not latch onto a price element on this page. The competitor has been saved but is inactive. You can delete it and try again with a different URL or price value.",
                "competitor_id": competitor.id,
                "latch_failed": True,
            }
        )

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
