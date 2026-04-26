"""
services/pipeline.py — Full Autonomous Pipeline

Chains Tier 1 → Tier 2 → Tier 3 in a single background task:

  1. Tier 1: Run site crawl (if not already done, or force re-crawl)
  2. Tier 2: Run competitor discovery for all discovered products
  3. Tier 3: For each new competitor —
               a. Run discover_selector() using the best available price hint
               b. Save css_selector to the competitor record
               c. Scrape the competitor immediately

Price hint priority in _build_price_hint_map:
  1. DiscoveredProduct.raw_price_text (cleaned) — crawl-extracted price text
  2. Product.our_price — fallback when raw_price_text is NULL (e.g. London Road)

Tracks overall progress on TrackedSite.pipeline_status so the frontend
can poll a single endpoint for the whole pipeline state.

State machine on TrackedSite:
  pipeline_status: None → "running" → "done" / "failed"
"""

import logging
import re
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models.tracked_site import TrackedSite, DiscoveredProduct
from app.models.competitor import Competitor
from app.models.product import Product
from app.services.site_crawler import crawl_site
from app.services.competitor_discovery import run_discovery
from app.services.scraper import scrape_competitor, discover_selector, ScrapeError

logger = logging.getLogger(__name__)


async def run_full_pipeline(site_id: int) -> None:
    """
    Background task entry point. Opens its own DB session.

    Never call this directly from a request handler — always schedule via
    FastAPI BackgroundTasks so the request session is already closed.
    """
    db: Session = SessionLocal()
    try:
        await _pipeline(site_id, db)
    except Exception as e:
        logger.error("Pipeline failed for site %d: %s", site_id, e)
        _set_pipeline_status(site_id, "failed", db)
    finally:
        db.close()


async def _pipeline(site_id: int, db: Session) -> None:
    """Core pipeline logic — runs inside the background session."""

    # ── Load site ─────────────────────────────────────────────────────────────
    site: TrackedSite | None = db.query(TrackedSite).filter(
        TrackedSite.id == site_id
    ).first()

    if not site:
        logger.error("Pipeline: site %d not found.", site_id)
        return

    logger.info("Pipeline starting for site %d (%s)", site_id, site.name)

    # Mark pipeline as running
    site.pipeline_status = "running"
    site.last_pipeline_at = datetime.now(timezone.utc)
    db.commit()

    # ── Tier 1 — Site Crawl ───────────────────────────────────────────────────
    # Skip crawl if it already completed successfully.
    # Re-crawl only if status is pending/failed.
    if site.crawl_status not in ("done",):
        logger.info("Pipeline [T1]: starting crawl for site %d", site_id)
        try:
            await crawl_site(site_id, db)
        except Exception as e:
            logger.error("Pipeline [T1]: crawl failed for site %d: %s", site_id, e)
            _set_pipeline_status(site_id, "failed", db)
            return

        # Re-fetch after crawl to get updated status
        db.expire_all()
        site = db.query(TrackedSite).filter(TrackedSite.id == site_id).first()
        if not site or site.crawl_status != "done":
            logger.error(
                "Pipeline [T1]: crawl did not complete successfully for site %d "
                "(status=%s)", site_id, site.crawl_status if site else "deleted"
            )
            _set_pipeline_status(site_id, "failed", db)
            return

        logger.info("Pipeline [T1]: crawl complete for site %d", site_id)
    else:
        logger.info(
            "Pipeline [T1]: skipped — site %d already crawled successfully.", site_id
        )

    # ── Tier 2 — Competitor Discovery ─────────────────────────────────────────
    logger.info("Pipeline [T2]: starting discovery for site %d", site_id)

    site = db.query(TrackedSite).filter(TrackedSite.id == site_id).first()
    if not site:
        return
    site.discovery_status = "running"
    db.commit()

    discovery_stats: dict = {}
    try:
        discovery_stats = await run_discovery(site_id, db)
    except Exception as e:
        logger.error("Pipeline [T2]: discovery failed for site %d: %s", site_id, e)
        _set_discovery_status(site_id, "failed", db)
        _set_pipeline_status(site_id, "failed", db)
        return

    _set_discovery_status(site_id, "done", db)
    logger.info(
        "Pipeline [T2]: discovery complete for site %d — %s",
        site_id, discovery_stats
    )

    # ── Tier 3 — Selector Discovery + Initial Scrape ──────────────────────────
    # Find all active competitors that have never been scraped and have no
    # css_selector yet. These are the ones Tier 2 just created.
    new_competitors = (
        db.query(Competitor)
        .filter(
            Competitor.is_active == True,
            Competitor.last_scraped_at == None,   # noqa: E711
            Competitor.css_selector == None,      # noqa: E711
            Competitor.site_key == None,          # noqa: E711
        )
        .all()
    )

    if not new_competitors:
        logger.info(
            "Pipeline [T3]: no new competitors to process for site %d.", site_id
        )
        _set_pipeline_status(site_id, "done", db)
        return

    logger.info(
        "Pipeline [T3]: processing %d new competitor(s) for site %d",
        len(new_competitors), site_id
    )

    # Build a lookup: product_id → best available price hint string
    # Falls back to our_price when raw_price_text is missing (e.g. sites
    # where the crawler couldn't extract a price from listing pages)
    price_hint_map = _build_price_hint_map(site_id, db)

    scrape_success = 0
    scrape_fail = 0

    for comp in new_competitors:
        # ── Step A: discover CSS selector ─────────────────────────────────────
        price_hint = price_hint_map.get(comp.product_id)

        if not price_hint:
            logger.warning(
                "Pipeline [T3]: no price hint for competitor %d (product_id=%d) — skipping",
                comp.id, comp.product_id
            )
            scrape_fail += 1
            continue

        logger.info(
            "Pipeline [T3]: discovering selector for competitor %d (%s) with hint '%s'",
            comp.id, comp.url, price_hint
        )

        try:
            selector = await discover_selector(comp.url, price_hint)
        except ScrapeError as e:
            logger.warning(
                "Pipeline [T3]: selector discovery failed for competitor %d (%s): %s",
                comp.id, comp.url, e
            )
            scrape_fail += 1
            continue
        except Exception as e:
            logger.error(
                "Pipeline [T3]: unexpected error during selector discovery for competitor %d: %s",
                comp.id, e
            )
            scrape_fail += 1
            continue

        # Save the discovered selector
        comp.css_selector = selector
        db.commit()
        logger.info(
            "Pipeline [T3]: saved selector '%s' for competitor %d", selector, comp.id
        )

        # ── Step B: scrape with the newly discovered selector ─────────────────
        try:
            result = await scrape_competitor(comp.id, db)
            logger.info(
                "Pipeline [T3]: scraped '%s' → %s",
                result.competitor_name, result.price
            )
            scrape_success += 1
        except ScrapeError as e:
            logger.warning(
                "Pipeline [T3]: scrape failed for competitor %d (%s): %s",
                comp.id, comp.url, e
            )
            scrape_fail += 1
        except Exception as e:
            logger.error(
                "Pipeline [T3]: unexpected error scraping competitor %d: %s",
                comp.id, e
            )
            scrape_fail += 1

    logger.info(
        "Pipeline [T3]: done for site %d — %d scraped, %d failed",
        site_id, scrape_success, scrape_fail
    )

    _set_pipeline_status(site_id, "done", db)
    logger.info("Pipeline complete for site %d", site_id)


def _build_price_hint_map(site_id: int, db: Session) -> dict[int, str]:
    """
    Build a mapping of product_id → best available price hint string.

    Priority:
      1. DiscoveredProduct.raw_price_text (cleaned) — most accurate, extracted
         directly from the seller's own listing page by the crawler.
         e.g. "£691.60" → "691.60"
      2. Product.our_price — fallback when raw_price_text is NULL.
         This happens when the crawler found the product name but couldn't
         extract a price (e.g. London Road Bathrooms where products are
         categories at the listing level). Formatted to 2dp.
         e.g. 691.6 → "691.60"

    The hint is passed to discover_selector() which searches the competitor
    page for an element whose text contains those digits.
    """
    # Get all discovered products for this site
    discovered = (
        db.query(DiscoveredProduct)
        .filter(DiscoveredProduct.site_id == site_id)
        .all()
    )

    hint_map: dict[int, str] = {}

    for dp in discovered:
        # Find the matching Product record
        product = (
            db.query(Product)
            .filter(Product.name.ilike(dp.name))
            .first()
        )
        if not product:
            continue

        hint: str | None = None

        # Priority 1: raw_price_text from the crawl
        if dp.raw_price_text:
            cleaned = re.sub(r"[^\d.,]", "", dp.raw_price_text.strip())
            if cleaned:
                hint = cleaned
                logger.debug(
                    "Price hint for product %d from raw_price_text: '%s'",
                    product.id, hint
                )

        # Priority 2: our_price from the Product record
        if not hint and product.our_price and product.our_price > 0:
            hint = f"{product.our_price:.2f}"
            logger.debug(
                "Price hint for product %d from our_price fallback: '%s'",
                product.id, hint
            )

        if hint:
            hint_map[product.id] = hint
        else:
            logger.warning(
                "No price hint available for product %d ('%s') — "
                "no raw_price_text and our_price is 0 or null",
                product.id, product.name
            )

    logger.info(
        "Built price hint map for site %d: %d/%d products have hints",
        site_id, len(hint_map), len(discovered)
    )
    return hint_map


# ── Helpers ───────────────────────────────────────────────────────────────────

def _set_pipeline_status(site_id: int, status: str, db: Session) -> None:
    """Update pipeline_status on the site record. Safe to call after failures."""
    try:
        site = db.query(TrackedSite).filter(TrackedSite.id == site_id).first()
        if site:
            site.pipeline_status = status
            site.last_pipeline_at = datetime.now(timezone.utc)
            db.commit()
    except Exception as e:
        logger.error("Failed to set pipeline_status=%s for site %d: %s", status, site_id, e)
        try:
            db.rollback()
        except Exception:
            pass


def _set_discovery_status(site_id: int, status: str, db: Session) -> None:
    """Update discovery_status on the site record."""
    try:
        site = db.query(TrackedSite).filter(TrackedSite.id == site_id).first()
        if site:
            site.discovery_status = status
            if status == "done":
                site.last_discovered_at = datetime.now(timezone.utc)
            db.commit()
    except Exception as e:
        logger.error(
            "Failed to set discovery_status=%s for site %d: %s", status, site_id, e
        )
        try:
            db.rollback()
        except Exception:
            pass