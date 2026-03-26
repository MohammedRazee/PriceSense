"""
Tier 2 — Competitor Discovery Endpoints

POST /api/v1/sites/{site_id}/discover        — run discovery for all products on a site
GET  /api/v1/sites/{site_id}/discover/status — check competitor counts (poll for progress)
"""

import logging
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from sqlalchemy.orm import Session

from app.db.session import get_db, SessionLocal
from app.services.auth import get_current_user
from app.models.user import User
from app.models.tracked_site import TrackedSite, DiscoveredProduct
from app.models.competitor import Competitor
from app.models.product import Product
from app.services.competitor_discovery import run_discovery

logger = logging.getLogger(__name__)
router = APIRouter()


async def _discover_with_own_session(site_id: int) -> None:
    """
    Background task wrapper — opens its own DB session.
    Never pass the request session here; it will already be closed.
    """
    db: Session = SessionLocal()
    try:
        stats = await run_discovery(site_id, db)
        logger.info(
            "Background discovery finished for site %d: %s", site_id, stats
        )
    except Exception as e:
        logger.error("Background discovery failed for site %d: %s", site_id, e)
    finally:
        db.close()


@router.post("/{site_id}/discover", status_code=202)
async def trigger_discovery(
    site_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Kick off Tier 2 competitor discovery for all DiscoveredProducts on this site.
    Returns 202 immediately; discovery runs in the background.

    Guards:
    - Site must belong to current user
    - Site crawl_status must be 'done' (Tier 1 must have completed)
    """
    site = (
        db.query(TrackedSite)
        .filter(
            TrackedSite.id == site_id,
            TrackedSite.user_id == current_user.id,
        )
        .first()
    )

    if not site:
        raise HTTPException(status_code=404, detail="Site not found.")

    if site.crawl_status != "done":
        raise HTTPException(
            status_code=400,
            detail=(
                "Site must be fully crawled (status: done) before running discovery. "
                f"Current status: {site.crawl_status}"
            ),
        )

    background_tasks.add_task(_discover_with_own_session, site_id)

    return {
        "message": "Discovery started.",
        "site_id": site_id,
        "site_name": site.name,
    }


@router.get("/{site_id}/discover/status")
async def discovery_status(
    site_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Returns discovered product count, matched/created Product records,
    and total competitors created for this site.
    Poll this endpoint to track discovery progress.
    """
    # Verify site belongs to current user
    site = (
        db.query(TrackedSite)
        .filter(
            TrackedSite.id == site_id,
            TrackedSite.user_id == current_user.id,
        )
        .first()
    )

    if not site:
        raise HTTPException(status_code=404, detail="Site not found.")

    # Get all discovered products for this site
    discovered = (
        db.query(DiscoveredProduct)
        .filter(DiscoveredProduct.site_id == site_id)
        .all()
    )
    total_discovered = len(discovered)

    if not discovered:
        return {
            "site_id": site_id,
            "site_name": site.name,
            "crawl_status": site.crawl_status,
            "total_discovered_products": 0,
            "matched_products": 0,
            "total_competitors_created": 0,
        }

    # Find Product records by name, scoped to the site owner.
    # ilike() is case-insensitive — matches even if capitalisation differs.
    discovered_names = [dp.name for dp in discovered]

    matched_products = (
        db.query(Product)
        .filter(
            Product.name.in_(discovered_names),
            Product.owner_id == current_user.id,
        )
        .all()
    )
    matched_product_ids = [p.id for p in matched_products]

    competitor_count = (
        db.query(Competitor)
        .filter(Competitor.product_id.in_(matched_product_ids))
        .count()
        if matched_product_ids
        else 0
    )

    return {
        "site_id": site_id,
        "site_name": site.name,
        "crawl_status": site.crawl_status,
        "total_discovered_products": total_discovered,
        "matched_products": len(matched_products),
        "total_competitors_created": competitor_count,
    }