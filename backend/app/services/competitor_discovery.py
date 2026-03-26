"""
Tier 2 — Competitor Discovery Service
Searches Serper.dev for competitor URLs for each DiscoveredProduct on a site,
then auto-creates Competitor records feeding into the Tier 3 scraping engine.

If a DiscoveredProduct has no matching Product record, one is auto-created
using the name and price from the Tier 1 crawl.
"""

import logging
import re
from urllib.parse import urlparse, urlunparse, urlencode, parse_qs

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.tracked_site import TrackedSite, DiscoveredProduct
from app.models.competitor import Competitor
from app.models.product import Product

logger = logging.getLogger(__name__)

SERPER_URL = "https://google.serper.dev/search"
MAX_COMPETITORS_PER_PRODUCT = 3

# ── URL cleaning ──────────────────────────────────────────────────────────────

# Tracking/referral parameters that cause inconsistent page states.
TRACKING_PARAMS = {
    "srsltid", "utm_source", "utm_medium", "utm_campaign",
    "utm_term", "utm_content", "gclid", "gbraid", "wbraid",
    "fbclid", "msclkid", "ref", "referrer", "aff", "affiliate",
}

# ── URL quality filtering ─────────────────────────────────────────────────────

# TLDs that indicate non-UK foreign sites — unlikely to be relevant competitors
# for a UK seller. We still allow .com since many UK retailers use it.
FOREIGN_TLDS = {
    ".it", ".fr", ".de", ".es", ".nl", ".pl", ".ru", ".cn", ".jp",
    ".br", ".au", ".in", ".mx", ".kr", ".se", ".no", ".dk", ".fi",
    ".pt", ".ro", ".cz", ".hu", ".gr", ".tr", ".za", ".sg", ".hk",
}

# Path patterns that indicate listing/search/category pages rather than
# individual product pages. We want product pages only.
NON_PRODUCT_PATH_PATTERNS = [
    r"/search",
    r"/category",
    r"/categories",
    r"/browse",
    r"/listing",
    r"/results",
    r"/srpsearch",      # Gumtree search
    r"/for-sale/",      # Gumtree classifieds
    r"/c/",             # common category prefix (e.g. tapwarehouse.com/c/...)
    r"/collections/",   # Shopify collections
    r"/shop/",
    r"\?q=",
    r"\?s=",
    r"\?search",
    r"\?query",
    r"\?keyword",
]

# Domains that are classifieds, aggregators, or otherwise not direct retailers
EXCLUDED_DOMAINS = {
    "gumtree.com",
    "ebay.co.uk",
    "ebay.com",
    "facebook.com",
    "instagram.com",
    "pinterest.com",
    "youtube.com",
    "reddit.com",
    "quora.com",
    "trustpilot.com",
    "tripadvisor.com",
    "yelp.com",
    "pricespy.co.uk",
    "pricerunner.com",
    "google.com",
    "google.co.uk",
    "wikipedia.org",
}


def _root_domain(url: str) -> str:
    """Return bare domain without www., e.g. 'amazon.co.uk'."""
    host = urlparse(url).netloc.lower()
    return host.removeprefix("www.")


def _clean_url(url: str) -> str:
    """Strip known tracking/referral query parameters from a URL."""
    try:
        parsed = urlparse(url)
        original_params = parse_qs(parsed.query, keep_blank_values=True)
        cleaned_params = {
            k: v for k, v in original_params.items()
            if k.lower() not in TRACKING_PARAMS
        }
        new_query = urlencode(cleaned_params, doseq=True)
        cleaned = urlunparse((
            parsed.scheme, parsed.netloc, parsed.path,
            parsed.params, new_query, parsed.fragment,
        ))
        if cleaned != url:
            logger.debug("Cleaned URL: %s → %s", url, cleaned)
        return cleaned
    except Exception:
        return url


def _is_product_page_url(url: str) -> bool:
    """
    Return True if the URL looks like a specific product page.

    Rejects:
    - Foreign TLD domains (non-UK, non-.com)
    - Known excluded domains (classifieds, aggregators)
    - URLs whose path matches listing/search/category patterns
    """
    try:
        parsed = urlparse(url)
        domain = parsed.netloc.lower().removeprefix("www.")
        path = parsed.path.lower()
        query = parsed.query.lower()

        # Reject excluded domains
        for excluded in EXCLUDED_DOMAINS:
            if domain == excluded or domain.endswith("." + excluded):
                logger.debug("Rejected excluded domain: %s", domain)
                return False

        # Reject foreign TLDs
        for tld in FOREIGN_TLDS:
            if domain.endswith(tld):
                logger.debug("Rejected foreign TLD domain: %s", domain)
                return False

        # Reject listing/search/category path patterns
        full_path_and_query = path + ("?" + query if query else "")
        for pattern in NON_PRODUCT_PATH_PATTERNS:
            if re.search(pattern, full_path_and_query):
                logger.debug(
                    "Rejected non-product URL pattern '%s': %s", pattern, url
                )
                return False

        return True

    except Exception:
        return True  # If parsing fails, allow through and let scraper handle it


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
        "gl": "uk",
        "hl": "en",
        "num": 10,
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
    results that pass all quality filters:
    - Not the seller's own domain
    - Not already used in this discovery run
    - One per domain
    - Passes _is_product_page_url() check (UK domain, not a listing/search page)
    """
    seen_domains: set[str] = set()
    picked: list[dict] = []

    for result in organic_results:
        url = result.get("link", "")
        if not url:
            continue

        # Clean tracking params first
        url = _clean_url(url)

        # Quality filter — reject foreign sites, classifieds, category pages
        if not _is_product_page_url(url):
            continue

        domain = _root_domain(url)

        if domain == seller_domain:
            continue

        if domain in existing_domains:
            continue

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

    product = Product(
        name=dp.name,
        our_price=dp.price if dp.price is not None else 0.0,
        owner_id=owner_id,
        sku=None,
        description=None,
    )
    db.add(product)
    db.flush()
    logger.info(
        "Auto-created Product '%s' (id=%d, price=%.2f) from Tier 1 crawl.",
        product.name, product.id, product.our_price,
    )
    return product, True


async def run_discovery(site_id: int, db: Session) -> dict:
    """
    Main entry point.
    For every DiscoveredProduct on the site:
      1. Find or auto-create a matching Product record
      2. Search Serper for competitor URLs
      3. Filter to UK product pages only
      4. Create Competitor records with clean URLs
    """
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
        logger.info("Site %d has no discovered products — nothing to discover.", site_id)
        return {"products_searched": 0, "products_created": 0, "competitors_created": 0, "errors": 0}

    domains_used_this_run: set[str] = set()
    stats = {"products_searched": 0, "products_created": 0, "competitors_created": 0, "errors": 0}

    for dp in discovered_products:
        logger.info("Processing: %s", dp.name)

        try:
            product, was_created = _get_or_create_product(dp, site.user_id, db)
        except Exception as e:
            logger.error("Failed to get/create Product for '%s': %s", dp.name, e)
            stats["errors"] += 1
            continue

        if was_created:
            stats["products_created"] += 1

        query = _build_query(dp.name)
        stats["products_searched"] += 1

        try:
            organic = await _search_serper(query)
        except RuntimeError as e:
            db.rollback()
            raise e
        except Exception as e:
            logger.error("Search failed for '%s': %s", dp.name, e)
            stats["errors"] += 1
            continue

        picks = _pick_top_competitors(organic, seller_domain, domains_used_this_run)

        if not picks:
            logger.info("No qualifying competitor results found for '%s'.", dp.name)

        for pick in picks:
            domain = _root_domain(pick["link"])
            domains_used_this_run.add(domain)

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
                    product.id, pick["link"],
                )
                continue

            competitor = Competitor(
                product_id=product.id,
                url=pick["link"],
                name=pick["title"] or domain,
                site_key=None,
                css_selector=None,
            )
            db.add(competitor)
            stats["competitors_created"] += 1
            logger.info("Created competitor: %s → %s", dp.name, pick["link"])

        db.commit()

    logger.info("Discovery complete for site %d: %s", site_id, stats)
    return stats