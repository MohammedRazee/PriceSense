"""
Tier 1 — Site Crawler

Entrypoint: crawl_site(site_id, db)

Flow:
  1. Load seller homepage via Playwright
  2. Try to extract product cards directly from homepage
  3. If none found, collect candidate listing URLs from nav/category links
  4. Try each candidate (up to depth 3, max 6 page attempts) until products found
  5. Persist discovered products as DiscoveredProduct rows
  6. Update TrackedSite.crawl_status → "done" or "failed"

Product card patterns tried in order:
  - WooCommerce : ul.products li.product
  - Shopify     : .product-grid-item, .grid__item .card--product
  - Magento     : .product-item, .products-grid .item, .product-items .product-item-info
  - Generic     : .product-card, [class*="product-card"], [class*="product-item"], .product
"""

import logging
import re
from typing import List, Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.models.tracked_site import TrackedSite, DiscoveredProduct

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Product card CSS patterns — tried in order, first match wins
# ---------------------------------------------------------------------------
PRODUCT_CARD_PATTERNS = [
    # WooCommerce
    "ul.products li.product",
    # Shopify
    ".product-grid-item",
    ".grid__item .card--product",
    # Magento
    ".product-item",
    ".products-grid .item",
    ".product-items .product-item-info",
    # Generic fallbacks
    ".product-card",
    "[class*='product-card']",
    "[class*='product-item']",
    ".product",
]

# Max number of category/listing pages to attempt before giving up
MAX_PAGE_ATTEMPTS = 6

# Max depth of URL path segments to consider a listing page (avoids single-product URLs)
MAX_URL_DEPTH = 3


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _strip_www(hostname: str) -> str:
    """Remove leading 'www.' for same-domain comparisons."""
    return hostname[4:] if hostname.startswith("www.") else hostname


def _is_same_domain(base_url: str, candidate_url: str) -> bool:
    """True if candidate is on the same domain as base (www-insensitive)."""
    try:
        base_host = _strip_www(urlparse(base_url).hostname or "")
        cand_host = _strip_www(urlparse(candidate_url).hostname or "")
        return base_host == cand_host
    except Exception:
        return False


def _url_depth(url: str) -> int:
    """Count path segments. https://example.com/a/b/c → 3"""
    path = urlparse(url).path.strip("/")
    return len([s for s in path.split("/") if s])


def _parse_price(text: str) -> Optional[float]:
    """
    Extract a numeric price from a raw price string.
    Handles: £1,299.00 / ₹7,989 / 1.299,00 / 1,23,456
    Returns None if no number found.
    """
    if not text:
        return None
    text = text.strip()
    # Remove currency symbols and whitespace
    cleaned = re.sub(r"[^\d.,]", "", text)
    if not cleaned:
        return None
    # European format: 1.299,00 → 1299.00
    if re.match(r"^\d{1,3}(\.\d{3})+(,\d+)?$", cleaned):
        cleaned = cleaned.replace(".", "").replace(",", ".")
    else:
        # Indian / English: remove thousands commas, keep decimal dot
        cleaned = cleaned.replace(",", "")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _extract_products_from_html(html: str, base_url: str) -> List[dict]:
    """
    Try each PRODUCT_CARD_PATTERNS selector against the page HTML.
    Returns a list of dicts with keys: name, url, price, raw_price_text, image_url.
    Returns [] if no pattern matches or fewer than 2 cards found.
    """
    soup = BeautifulSoup(html, "html.parser")

    for pattern in PRODUCT_CARD_PATTERNS:
        cards = soup.select(pattern)
        if len(cards) < 2:
            continue

        products = []
        for card in cards:
            # --- name ---
            name_el = (
                card.select_one(".woocommerce-loop-product__title")
                or card.select_one(".product-item-name")
                or card.select_one(".product-title")
                or card.select_one("h2")
                or card.select_one("h3")
                or card.select_one("h4")
                or card.select_one("[class*='title']")
                or card.select_one("[class*='name']")
            )
            name = name_el.get_text(strip=True) if name_el else None
            if not name:
                continue

            # --- url ---
            link_el = card.select_one("a[href]")
            raw_href = link_el["href"] if link_el else None
            product_url = urljoin(base_url, raw_href) if raw_href else None

            # --- price ---
            price_el = (
                card.select_one(".price")
                or card.select_one("[class*='price']")
                or card.select_one("[class*='Price']")
            )
            raw_price_text = price_el.get_text(strip=True) if price_el else None
            price = _parse_price(raw_price_text) if raw_price_text else None

            # --- image ---
            img_el = card.select_one("img")
            image_url = None
            if img_el:
                image_url = (
                    img_el.get("src")
                    or img_el.get("data-src")
                    or img_el.get("data-lazy-src")
                )
                if image_url:
                    image_url = urljoin(base_url, image_url)

            products.append({
                "name": name,
                "url": product_url,
                "price": price,
                "raw_price_text": raw_price_text,
                "image_url": image_url,
            })

        if len(products) >= 2:
            logger.info(
                "Crawler: pattern '%s' matched %d products on %s",
                pattern, len(products), base_url,
            )
            return products

    return []


def _find_listing_urls(html: str, base_url: str) -> List[str]:
    """
    Collect candidate product listing URLs from page links.
    Rules:
      - Same domain
      - Path depth 1–3 (avoids individual product pages which are deeper)
      - Deduped, ordered by depth ascending (shallower pages first)
      - .html extension pages included (Magento uses these)
    """
    soup = BeautifulSoup(html, "html.parser")
    seen = set()
    candidates = []

    for a in soup.select("a[href]"):
        href = a.get("href", "").strip()
        if not href or href.startswith("#") or href.startswith("javascript"):
            continue
        full_url = urljoin(base_url, href)
        # Strip query/fragment for dedup
        clean = full_url.split("?")[0].split("#")[0]
        if clean in seen:
            continue
        seen.add(clean)
        if not _is_same_domain(base_url, clean):
            continue
        depth = _url_depth(clean)
        if depth < 1 or depth > MAX_URL_DEPTH:
            continue
        candidates.append((depth, clean))

    # Sort by depth so we try shallow pages first
    candidates.sort(key=lambda x: x[0])
    return [url for _, url in candidates]


# ---------------------------------------------------------------------------
# Playwright fetch
# ---------------------------------------------------------------------------

async def _fetch_page(url: str) -> str:
    """
    Load a URL with Playwright and return the full page HTML.
    Uses networkidle with a 15s cap, falls back to domcontentloaded.
    Retries once with --disable-http2 on HTTP/2 protocol errors.
    """
    async with async_playwright() as p:
        for attempt, args in enumerate([[], ["--disable-http2"]]):
            browser = await p.chromium.launch(
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                    "--disable-dev-shm-usage",
                ] + args,
            )
            context = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
                locale="en-GB",
            )
            page = await context.new_page()
            try:
                try:
                    await page.goto(url, timeout=20000, wait_until="networkidle")
                except PlaywrightTimeout:
                    await page.goto(url, timeout=20000, wait_until="domcontentloaded")
                await page.wait_for_timeout(3000)
                html = await page.content()
                await browser.close()
                return html
            except Exception as exc:
                await browser.close()
                if "ERR_HTTP2_PROTOCOL_ERROR" in str(exc) and attempt == 0:
                    logger.warning("HTTP/2 error on %s — retrying without HTTP/2", url)
                    continue
                raise
    return ""  # unreachable but satisfies type checker


# ---------------------------------------------------------------------------
# Main crawl entrypoint
# ---------------------------------------------------------------------------

async def crawl_site(site_id: int, db: Session) -> None:
    """
    Crawl a registered site and persist discovered products.
    Updates TrackedSite.crawl_status throughout.
    Safe to call as a background task — handles StaleDataError if site
    is deleted mid-crawl.
    """

    def _get_site() -> Optional[TrackedSite]:
        """Re-fetch site from DB — guards against deletion mid-crawl."""
        return db.query(TrackedSite).filter(TrackedSite.id == site_id).first()

    def _set_status(status: str, site: Optional[TrackedSite] = None) -> None:
        """Update crawl_status. Silently does nothing if site no longer exists."""
        target = site or _get_site()
        if target is None:
            return
        try:
            target.crawl_status = status
            db.commit()
        except StaleDataError:
            db.rollback()
            logger.warning("Crawler: site %d deleted mid-crawl, aborting status update", site_id)

    # ── Mark as crawling ──────────────────────────────────────────────────────
    site = _get_site()
    if site is None:
        logger.warning("Crawler: site %d not found, aborting", site_id)
        return

    _set_status("crawling", site)
    logger.info("Crawler: starting crawl for site %d — %s", site_id, site.url)

    try:
        base_url = site.url

        # ── Step 1: try homepage ──────────────────────────────────────────────
        homepage_html = await _fetch_page(base_url)
        products = _extract_products_from_html(homepage_html, base_url)

        # ── Step 2: try listing pages if homepage had nothing ─────────────────
        if not products:
            listing_urls = _find_listing_urls(homepage_html, base_url)
            logger.info(
                "Crawler: no products on homepage, found %d candidate URLs",
                len(listing_urls),
            )
            attempts = 0
            for candidate_url in listing_urls:
                if attempts >= MAX_PAGE_ATTEMPTS:
                    break
                # Skip if site was deleted while we were crawling
                if _get_site() is None:
                    logger.warning("Crawler: site %d deleted mid-crawl, stopping", site_id)
                    return
                attempts += 1
                logger.info("Crawler: trying listing page %s", candidate_url)
                try:
                    page_html = await _fetch_page(candidate_url)
                    products = _extract_products_from_html(page_html, candidate_url)
                    if products:
                        break
                except Exception as exc:
                    logger.warning("Crawler: failed to fetch %s — %s", candidate_url, exc)
                    continue

        # ── Step 3: persist ───────────────────────────────────────────────────
        site = _get_site()
        if site is None:
            logger.warning("Crawler: site %d deleted before persist, aborting", site_id)
            return

        # Clear previous results before writing new ones
        db.query(DiscoveredProduct).filter(DiscoveredProduct.site_id == site_id).delete()

        for p in products:
            db.add(DiscoveredProduct(
                site_id=site_id,
                name=p["name"],
                url=p["url"] or "",
                price=p["price"],
                raw_price_text=p["raw_price_text"],
                image_url=p["image_url"],
            ))

        from datetime import datetime, timezone
        site.last_crawled_at = datetime.now(timezone.utc)

        try:
            _set_status("done", site)
            logger.info(
                "Crawler: site %d done — %d products found", site_id, len(products)
            )
        except StaleDataError:
            db.rollback()
            logger.warning("Crawler: site %d deleted just before final commit", site_id)

    except Exception as exc:
        logger.error("Crawler: site %d failed — %s", site_id, exc, exc_info=True)
        _set_status("failed")
