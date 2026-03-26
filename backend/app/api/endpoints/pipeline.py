"""
Pipeline + Analytics Endpoints

POST /api/v1/sites/{site_id}/run-pipeline
    Kick off the full T1→T2→T3 autonomous pipeline (returns 202).

GET  /api/v1/sites/{site_id}/pipeline-status
    Single polling target — returns crawl, discovery, and scrape state.

GET  /api/v1/analytics/products/{product_id}/suggested-price
    Aggregate AI-suggested price across all competitors for one product.
"""

import logging
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.auth import get_current_user
from app.models.user import User
from app.models.tracked_site import TrackedSite, DiscoveredProduct
from app.models.competitor import Competitor
from app.models.product import Product
from app.services.pipeline import run_full_pipeline
from app.services.analytics import analyse_product
from app.schemas.tracked_site import PipelineStatusResponse

logger = logging.getLogger(__name__)

router = APIRouter()


# ── Pipeline trigger ──────────────────────────────────────────────────────────

@router.post("/sites/{site_id}/run-pipeline", status_code=202)
async def trigger_pipeline(
    site_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Start the full autonomous pipeline for a site:
      Tier 1 (crawl) → Tier 2 (competitor discovery) → Tier 3 (initial scrape)

    Returns 202 immediately. Poll GET /sites/{id}/pipeline-status for progress.

    Guards:
    - Site must belong to current user.
    - Pipeline must not already be running.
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

    if site.pipeline_status == "running":
        raise HTTPException(
            status_code=409,
            detail="Pipeline is already running for this site.",
        )

    # run_full_pipeline opens its own DB session — safe to pass site_id only
    background_tasks.add_task(run_full_pipeline, site_id)

    logger.info(
        "Pipeline triggered for site %d (%s) by user %d",
        site_id, site.name, current_user.id,
    )

    return {
        "message": "Pipeline started.",
        "site_id": site_id,
        "site_name": site.name,
        "stages": ["crawl", "discover", "scrape"],
    }


# ── Pipeline status ───────────────────────────────────────────────────────────

@router.get("/sites/{site_id}/pipeline-status", response_model=PipelineStatusResponse)
def get_pipeline_status(
    site_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Returns the full pipeline state for a site.
    Frontend polls this every few seconds while pipeline_status == "running".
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

    # Tier 1 — discovered products
    discovered_count = (
        db.query(DiscoveredProduct)
        .filter(DiscoveredProduct.site_id == site_id)
        .count()
    )

    # Tier 2 — matched products + competitor count
    discovered_names = [
        dp.name for dp in
        db.query(DiscoveredProduct.name)
        .filter(DiscoveredProduct.site_id == site_id)
        .all()
    ]

    if discovered_names:
        matched_products = (
            db.query(Product)
            .filter(
                Product.name.in_(discovered_names),
                Product.owner_id == current_user.id,
            )
            .all()
        )
        matched_ids = [p.id for p in matched_products]
        competitor_count = (
            db.query(Competitor)
            .filter(Competitor.product_id.in_(matched_ids))
            .count()
        ) if matched_ids else 0
        matched_product_count = len(matched_products)
    else:
        matched_product_count = 0
        competitor_count = 0

    # Tier 3 — has any competitor been scraped yet?
    scrape_triggered = False
    if competitor_count > 0:
        scrape_triggered = (
            db.query(Competitor)
            .filter(
                Competitor.product_id.in_(matched_ids if discovered_names else []),
                Competitor.last_scraped_at != None,  # noqa: E711
            )
            .count()
        ) > 0

    return PipelineStatusResponse(
        site_id=site.id,
        site_name=site.name,
        crawl_status=site.crawl_status,
        last_crawled_at=site.last_crawled_at,
        discovered_product_count=discovered_count,
        discovery_status=site.discovery_status,
        last_discovered_at=site.last_discovered_at,
        matched_product_count=matched_product_count,
        competitor_count=competitor_count,
        scrape_triggered=scrape_triggered,
        pipeline_status=site.pipeline_status,
        last_pipeline_at=site.last_pipeline_at,
    )


# ── Product suggested price ───────────────────────────────────────────────────

@router.get("/analytics/products/{product_id}/suggested-price")
def get_suggested_price(
    product_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Aggregate AI analysis across all active competitors for this product.
    Returns a single suggested price + market summary.

    Ownership check: product must belong to current user (owner_id).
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
        raise HTTPException(status_code=404, detail="Product not found.")

    result = analyse_product(db, product)
    return result
