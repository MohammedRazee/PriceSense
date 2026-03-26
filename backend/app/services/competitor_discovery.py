"""
Tier 2 — Competitor Discovery Service
Searches Serper.dev for competitor URLs for each DiscoveredProduct on a site,
then auto-creates Competitor records feeding into the Tier 3 scraping engine.

If a DiscoveredProduct has no matching Product record, one is auto-created
using the name and price from the Tier 1 crawl.
"""

import logging
from urllib.parse import urlparse

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.tracked_site import TrackedSite, DiscoveredProduct
from app.models.competitor import Competitor
from app.models.product import Product

logger = logging.getLogger(__name__)

SERPER_URL = "https://google.serper.dev/search"
MAX_COMPETITORS_PER_PRODUCT = 3


def _root_domain(url: str) -> str:
    """Return bare domain without www., e.g. 'amazon.co.uk'."""
    host = urlparse(url).netloc.lower()
    return host.removeprefix("www.")


def _build_query(product_name: str) -> str:
    """
    Build a UK-targeted search query.
    Quotes the product name so Serper treats it as an exact phrase,
    then appends 'buy uk' to surface retail product pages.
    """
    return f'"{product_name}" buy uk'


async def _search_serper(query: str) -> list[dict]:
    """
    Call Serper.dev and return the organic results list.
    Returns [] on any error so a single bad search never aborts the whole run.
    """
    if not settings.SERPER_API_KEY:
        raise RuntimeError("SERPER_API_KEY is not set in environment variables.")

    headers = {
        "X-API-KEY": settings.SERPER_API_KEY,
        "Content-Type": "application/json",
    }
    payload = {
        "q": query,
        "gl": "uk",   # geolocation — UK results
        "hl": "en",   # language — English
        "num": 10,    # fetch 10, we'll take top 3 unique domains
    }

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(SERPER_URL, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            return data.get("organic", [])
    except httpx.HTTPStatusError as e:
        logger.error("Serper HTTP error for query '%s': %s", query, e)
        return []
    except Exception as e:
        logger.error("Serper unexpected error for query '%s': %s", query, e)
        return []


def _pick_top_competitors(
    organic_results: list[dict],
    seller_domain: str,
    existing_domains: set[str],
) -> list[dict]:
    """
    From Serper organic results, return up to MAX_COMPETITORS_PER_PRODUCT
    results that:
    - Are not the seller's own domain
    - Are not already in existing_domains (dedup across products on this run)
    - One result per domain (no duplicate domains)
    Each returned dict has keys: title, link
    """
    seen_domains: set[str] = set()
    picked: list[dict] = []

    for result in organic_results:
        url = result.get("link", "")
        if not url:
            continue

        domain = _root_domain(url)

        # Skip seller's own site
        if domain == seller_domain:
            continue

        # Skip domains already queued/created in this discovery run
        if domain in existing_domains:
            continue

        # One result per domain within this product's results
        if domain in seen_domains:
            continue

        seen_domains.add(domain)
        picked.append({"title": result.get("title", ""), "link": url})

        if len(picked) >= MAX_COMPETITORS_PER_PRODUCT:
            break

    return picked


def _get_or_create_product(
    dp: DiscoveredProduct,
    owner_id: int,
    db: Session,
) -> tuple[Product, bool]:
    """
    Find an existing Product by name (case-insensitive, scoped to owner),
    or create one from the DiscoveredProduct data.

    Returns (product, created) where created is True if a new record was made.
    """
    product = (
        db.query(Product)
        .filter(
            Product.name.ilike(dp.name),
            Product.owner_id == owner_id,
        )
        .first()
    )

    if product:
        return product, False

    # Auto-create from Tier 1 crawl data
    product = Product(
        name=dp.name,
        our_price=dp.price if dp.price is not None else 0.0,
        owner_id=owner_id,
        sku=None,
        description=None,
    )
    db.add(product)
    db.flush()  # get product.id without a full commit
    logger.info(
        "Auto-created Product '%s' (id=%d, price=%.2f) from Tier 1 crawl.",
        product.name,
        product.id,
        product.our_price,
    )
    return product, True


async def run_discovery(site_id: int, db: Session) -> dict:
    """
    Main entry point.
    For every DiscoveredProduct on the site:
      1. Find or auto-create a matching Product record
      2. Search Serper for competitor URLs
      3. Create Competitor records linked to that Product

    Returns a summary dict:
      {
        "products_searched": int,
        "products_created": int,
        "competitors_created": int,
        "errors": int,
      }
    """
    # --- Load site ---
    site: TrackedSite | None = db.query(TrackedSite).filter(
        TrackedSite.id == site_id
    ).first()
    if not site:
        raise ValueError(f"Site {site_id} not found.")

    seller_domain = _root_domain(site.url)
    discovered_products: list[DiscoveredProduct] = (
        db.query(DiscoveredProduct)
        .filter(DiscoveredProduct.site_id == site_id)
        .all()
    )

    if not discovered_products:
        logger.info(
            "Site %d has no discovered products — nothing to discover.", site_id
        )
        return {
            "products_searched": 0,
            "products_created": 0,
            "competitors_created": 0,
            "errors": 0,
        }

    # Track domains already added in this run to avoid cross-product duplicates
    domains_used_this_run: set[str] = set()

    stats = {
        "products_searched": 0,
        "products_created": 0,
        "competitors_created": 0,
        "errors": 0,
    }

    for dp in discovered_products:
        logger.info("Processing: %s", dp.name)

        # --- Find or auto-create Product ---
        try:
            product, was_created = _get_or_create_product(dp, site.user_id, db)
        except Exception as e:
            logger.error("Failed to get/create Product for '%s': %s", dp.name, e)
            stats["errors"] += 1
            continue

        if was_created:
            stats["products_created"] += 1

        # --- Search Serper ---
        query = _build_query(dp.name)
        stats["products_searched"] += 1

        try:
            organic = await _search_serper(query)
        except RuntimeError as e:
            # API key not set — abort the whole run immediately
            db.rollback()
            raise e
        except Exception as e:
            logger.error("Search failed for '%s': %s", dp.name, e)
            stats["errors"] += 1
            continue

        # --- Pick top competitor URLs ---
        picks = _pick_top_competitors(organic, seller_domain, domains_used_this_run)

        if not picks:
            logger.info("No competitor results found for '%s'.", dp.name)

        # --- Create Competitor records ---
        for pick in picks:
            domain = _root_domain(pick["link"])
            domains_used_this_run.add(domain)

            # Check this URL isn't already a competitor for this product
            already_exists = (
                db.query(Competitor)
                .filter(
                    Competitor.product_id == product.id,
                    Competitor.url == pick["link"],
                )
                .first()
            )
            if already_exists:
                logger.info(
                    "Competitor already exists for product %d: %s",
                    product.id,
                    pick["link"],
                )
                continue

            competitor = Competitor(
                product_id=product.id,
                url=pick["link"],
                name=pick["title"] or domain,
                site_key=None,      # Tier 3 selector discovery will fill this in
                css_selector=None,
            )
            db.add(competitor)
            stats["competitors_created"] += 1
            logger.info(
                "Created competitor: %s → %s", dp.name, pick["link"]
            )

        db.commit()

    logger.info(
        "Discovery complete for site %d: %s",
        site_id,
        stats,
    )
    return stats