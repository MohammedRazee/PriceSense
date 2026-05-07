"""
services/pipeline.py — Full Autonomous Pipeline

Chains Tier 1 → Tier 2 → Tier 3 in a single background task:

  1. Tier 1: Run site crawl (if not already done, or force re-crawl)
     → Auto-promote all DiscoveredProducts to Product records immediately
       after crawl completes. Tags from breadcrumbs are applied here.
  2. Tier 2: Run competitor discovery for all products linked to this site
  3. Tier 3: For each new competitor —
               a. Run discover_selector() using the product's raw_price_text as hint
               b. Save css_selector to the competitor record
               c. Scrape the competitor immediately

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

    # ── Auto-promote DiscoveredProducts → Products ────────────────────────────
    # Runs immediately after T1 regardless of whether we just crawled or
    # skipped. Idempotent — products already linked to this site are skipped.
    _promote_discovered_products(site_id, db)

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

    # Build a lookup: product_id → cleaned price hint string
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


# ── Auto-promotion: DiscoveredProduct → Product ───────────────────────────────

def _promote_discovered_products(site_id: int, db: Session) -> None:
    """
    Promote every DiscoveredProduct for this site to a full Product record.

    Rules:
    - Skip if a Product with the same name (case-insensitive) already exists
      for this site — idempotent, safe to call multiple times.
    - Set site_id on the new Product so it's linked back to the TrackedSite.
    - Parse tags_raw (pipe-separated) and attach Tag records via product_tags.
    - owner_id is taken from the site's user_id.

    Merchant-facing Products page shows these immediately after T1 completes.
    DiscoveredProduct records remain as the crawler's working table and are
    cleared at the start of the next crawl.
    """
    from app.models.tag import Tag

    site = db.query(TrackedSite).filter(TrackedSite.id == site_id).first()
    if not site:
        return

    discovered = (
        db.query(DiscoveredProduct)
        .filter(DiscoveredProduct.site_id == site_id)
        .all()
    )

    if not discovered:
        logger.info("Pipeline [promote]: no DiscoveredProducts for site %d", site_id)
        return

    # Build a set of existing product names for this site (lowercase) to
    # avoid creating duplicates on re-runs.
    existing_names: set[str] = {
        p.name.lower()
        for p in db.query(Product.name).filter(Product.site_id == site_id).all()
    }

    promoted = 0
    skipped = 0

    for dp in discovered:
        name = dp.name.strip()
        if not name or name.lower() in existing_names:
            skipped += 1
            continue

        # Create the Product — our_price from the discovered price (may be None)
        product = Product(
            name=name,
            our_price=dp.price or 0.0,
            owner_id=site.user_id,
            site_id=site_id,
        )
        db.add(product)
        db.flush()  # get product.id before attaching tags

        # Parse and attach tags
        if dp.tags_raw:
            tag_names = [t.strip() for t in dp.tags_raw.split("|") if t.strip()]
            for tag_name in tag_names:
                tag = db.query(Tag).filter(Tag.name == tag_name).first()
                if not tag:
                    tag = Tag(name=tag_name)
                    db.add(tag)
                    db.flush()
                if tag not in product.tags:
                    product.tags.append(tag)

        existing_names.add(name.lower())
        promoted += 1

    try:
        db.commit()
    except Exception as e:
        logger.error("Pipeline [promote]: commit failed for site %d: %s", site_id, e)
        db.rollback()
        return

    logger.info(
        "Pipeline [promote]: site %d — %d products promoted, %d skipped (already exist)",
        site_id, promoted, skipped,
    )


# ── Price hint map ────────────────────────────────────────────────────────────

def _build_price_hint_map(site_id: int, db: Session) -> dict[int, str]:
    """
    Build a mapping of product_id → cleaned price hint string.

    After auto-promotion, Products are linked to the site via site_id.
    We match DiscoveredProduct → Product by name (ilike) to get the
    raw_price_text, then strip the currency symbol.

    e.g. "£691.60" → "691.60"
    """
    discovered = (
        db.query(DiscoveredProduct)
        .filter(
            DiscoveredProduct.site_id == site_id,
            DiscoveredProduct.raw_price_text != None,  # noqa: E711
        )
        .all()
    )

    hint_map: dict[int, str] = {}

    for dp in discovered:
        product = (
            db.query(Product)
            .filter(
                Product.site_id == site_id,
                Product.name.ilike(dp.name),
            )
            .first()
        )
        if not product:
            # Fallback: match by name without site_id constraint (Shopify-synced products)
            product = db.query(Product).filter(Product.name.ilike(dp.name)).first()
        if not product:
            continue

        # Strip everything except digits, commas, and decimal points
        # "£691.60" → "691.60",  "£1,160.00" → "1,160.00"
        cleaned = re.sub(r"[^\d.,]", "", dp.raw_price_text.strip())
        if cleaned:
            hint_map[product.id] = cleaned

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
