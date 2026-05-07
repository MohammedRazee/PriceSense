"""
Tier 2 — Competitor Discovery Service

Two entry points:
  run_discovery(site_id, db)      — discovers competitors for all products on a site
  discover_for_product(product, db) — discovers competitors for a single product
                                      works for manually created products with no site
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

TRACKING_PARAMS = {
    "srsltid", "utm_source", "utm_medium", "utm_campaign",
    "utm_term", "utm_content", "gclid", "gbraid", "wbraid",
    "fbclid", "msclkid", "ref", "referrer", "aff", "affiliate",
}

FOREIGN_TLDS = {
    ".it", ".fr", ".de", ".es", ".nl", ".pl", ".ru", ".cn", ".jp",
    ".br", ".au", ".in", ".mx", ".kr", ".se", ".no", ".dk", ".fi",
    ".pt", ".ro", ".cz", ".hu", ".gr", ".tr", ".za", ".sg", ".hk",
}

NON_PRODUCT_PATH_PATTERNS = [
    r"/search",
    r"/category",
    r"/categories",
    r"/browse",
    r"/listing",
    r"/results",
    r"/srpsearch",
    r"/for-sale/",
    r"/c/",
    r"/collections/",
    r"/shop/",
    r"\?q=",
    r"\?s=",
    r"\?search",
    r"\?query",
    r"\?keyword",
]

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
    host = urlparse(url).netloc.lower()
    return host.removeprefix("www.")


def _clean_url(url: str) -> str:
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
        return cleaned
    except Exception:
        return url


def _is_product_page_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        domain = parsed.netloc.lower().removeprefix("www.")
        path = parsed.path.lower()
        query = parsed.query.lower()

        for excluded in EXCLUDED_DOMAINS:
            if domain == excluded or domain.endswith("." + excluded):
                return False

        for tld in FOREIGN_TLDS:
            if domain.endswith(tld):
                return False

        full_path_and_query = path + ("?" + query if query else "")
        for pattern in NON_PRODUCT_PATH_PATTERNS:
            if re.search(pattern, full_path_and_query):
                return False

        return True
    except Exception:
        return True


def _build_query(product_name: str) -> str:
    return f'"{product_name}" buy uk'


async def _search_serper(query: str) -> list[dict]:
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
    seen_domains: set[str] = set()
    picked: list[dict] = []

    for result in organic_results:
        url = result.get("link", "")
        if not url:
            continue

        url = _clean_url(url)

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


# ── Product-level discovery (single product, no site required) ────────────────

async def discover_for_product(product: Product, db: Session) -> dict:
    """
    Run competitor discovery for a single Product record.

    Works for manually created products with no site_id.
    Uses the product name to build a Serper query.
    Skips the seller's own domain if the product has a site with a URL.

    Returns a dict with competitors_found count.
    """
    logger.info(
        "Product-level discovery for product %d ('%s')", product.id, product.name
    )

    # Determine seller domain — use site URL if available, otherwise no exclusion
    seller_domain = ""
    if product.site_id:
        site = db.query(TrackedSite).filter(TrackedSite.id == product.site_id).first()
        if site and site.url:
            seller_domain = _root_domain(site.url)

    # Get existing competitor domains to avoid duplicates
    existing_competitors = (
        db.query(Competitor)
        .filter(Competitor.product_id == product.id)
        .all()
    )
    existing_domains = {_root_domain(c.url) for c in existing_competitors}

    query = _build_query(product.name)
    logger.info("Searching Serper: %s", query)

    try:
        organic = await _search_serper(query)
    except RuntimeError as e:
        raise e
    except Exception as e:
        logger.error("Serper search failed for product %d: %s", product.id, e)
        return {"competitors_found": 0, "error": str(e)}

    picks = _pick_top_competitors(organic, seller_domain, existing_domains)

    if not picks:
        logger.info(
            "No qualifying competitors found for product %d ('%s')",
            product.id, product.name
        )
        return {"competitors_found": 0}

    created = 0
    for pick in picks:
        domain = _root_domain(pick["link"])
        existing_domains.add(domain)

        already_exists = (
            db.query(Competitor)
            .filter(
                Competitor.product_id == product.id,
                Competitor.url == pick["link"],
            )
            .first()
        )
        if already_exists:
            continue

        competitor = Competitor(
            product_id=product.id,
            url=pick["link"],
            name=pick["title"] or domain,
            site_key=None,
            css_selector=None,
        )
        db.add(competitor)
        created += 1
        logger.info(
            "Created competitor for product %d: %s", product.id, pick["link"]
        )

    db.commit()
    logger.info(
        "Product-level discovery complete for product %d — %d competitors created",
        product.id, created
    )
    return {"competitors_found": created}


# ── Site-level discovery (all products on a site) ─────────────────────────────

async def run_discovery(site_id: int, db: Session) -> dict:
    """
    Discovers competitors for all DiscoveredProducts on a site.
    Called by the full pipeline (T1 → T2 → T3).
    """
    site: TrackedSite | None = db.query(TrackedSite).filter(
        TrackedSite.id == site_id
    ).first()
    if not site:
        raise ValueError(f"Site {site_id} not found.")

    seller_domain = _root_domain(site.url) if site.url else ""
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

        db.commit()

    logger.info("Discovery complete for site %d: %s", site_id, stats)
    return stats
