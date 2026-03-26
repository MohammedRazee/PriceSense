"""
Tier 1 — Sites API

Endpoints:
  POST   /api/v1/sites/           Register a new site
  GET    /api/v1/sites/           List all sites for current user
  GET    /api/v1/sites/{id}       Site detail + discovered products
  POST   /api/v1/sites/{id}/crawl Trigger background crawl (202)
  DELETE /api/v1/sites/{id}       Delete site + cascade
"""

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import get_db, SessionLocal
from app.models.tracked_site import TrackedSite
from app.schemas.tracked_site import TrackedSiteCreate, TrackedSiteRead, TrackedSiteDetail
from app.services.auth import get_current_user
from app.services.site_crawler import crawl_site

logger = logging.getLogger(__name__)

router = APIRouter()


async def _crawl_with_own_session(site_id: int) -> None:
    """
    Run crawl_site with a dedicated DB session that we own entirely.
    The request session is closed before BackgroundTasks run, so the
    crawler must open and close its own session.
    SessionLocal is the raw SQLAlchemy session factory from session.py.
    """
    db: Session = SessionLocal()
    try:
        await crawl_site(site_id, db)
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_site_or_404(site_id: int, user_id: int, db: Session) -> TrackedSite:
    """Fetch a site that belongs to the current user, or raise 404."""
    site = (
        db.query(TrackedSite)
        .filter(TrackedSite.id == site_id, TrackedSite.user_id == user_id)
        .first()
    )
    if not site:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Site not found")
    return site


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/", response_model=TrackedSiteRead, status_code=status.HTTP_201_CREATED)
def register_site(
    payload: TrackedSiteCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Register a new seller site to track."""
    site = TrackedSite(
        user_id=current_user.id,
        url=payload.url,
        name=payload.name,
        crawl_status="pending",
    )
    db.add(site)
    db.commit()
    db.refresh(site)
    logger.info("Registered site %d — %s (user %d)", site.id, site.url, current_user.id)
    return site


@router.get("/", response_model=list[TrackedSiteRead])
def list_sites(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Return all sites registered by the current user."""
    return (
        db.query(TrackedSite)
        .filter(TrackedSite.user_id == current_user.id)
        .order_by(TrackedSite.created_at.desc())
        .all()
    )


@router.get("/{site_id}", response_model=TrackedSiteDetail)
def get_site(
    site_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Return a site with all its discovered products."""
    return _get_site_or_404(site_id, current_user.id, db)


@router.post("/{site_id}/crawl", status_code=status.HTTP_202_ACCEPTED)
def trigger_crawl(
    site_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """
    Kick off a background crawl for the site.
    Returns 202 immediately — poll GET /{site_id} to check crawl_status.
    """
    site = _get_site_or_404(site_id, current_user.id, db)

    if site.crawl_status == "crawling":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A crawl is already in progress for this site.",
        )

    # FastAPI BackgroundTasks runs after the response is sent.
    # We use _crawl_with_own_session so the crawler gets a fresh DB
    # session — the request session will already be closed by then.
    background_tasks.add_task(_crawl_with_own_session, site_id)

    logger.info("Crawl triggered for site %d (user %d)", site_id, current_user.id)
    return {"detail": "Crawl started", "site_id": site_id}


@router.delete("/{site_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_site(
    site_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Delete a site and all its discovered products (cascade)."""
    site = _get_site_or_404(site_id, current_user.id, db)
    db.delete(site)
    db.commit()
    logger.info("Deleted site %d (user %d)", site_id, current_user.id)