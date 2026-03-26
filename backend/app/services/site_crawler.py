"""
Tier 1 — Site Crawler

Entrypoint: crawl_site(site_id, db)

Strategy: BFS across the full category tree.

  1. Load seller homepage via Playwright
  2. Extract any products found directly on the page
  3. Collect all same-domain links and classify them:
       - Category/listing links  → add to BFS queue
       - Individual product links → visit and extract directly
  4. Process queue level by level:
       - For each page, extract products + collect new category links
       - Add new unseen category links back to the queue
  5. Continue until queue is empty or caps are hit:
       - MAX_PRODUCTS  = 500  (stop discovering once we have enough)
       - MAX_PAGES     = 200  (max page fetches total)
  6. Persist incrementally — products are written to DB as each page
     is processed, so partial results survive if the crawl is interrupted.

Product card patterns tried in order:
  - WooCommerce : ul.products li.product
  - Shopify     : .product-grid-item, .grid__item .card--product
  - Magento     : .product-item, .products-grid .item, .product-items .product-item-info
  - Generic     : .product-card, [class*="product-card"], [class*="product-item"], .product
"""

import logging
import re
from collections import deque
from datetime import datetime, timezone
from typing import List, Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.models.tracked_site import TrackedSite, DiscoveredProduct

logger = logging.getLogger(__name__)

# ── Caps ──────────────────────────────────────────────────────────────────────
MAX_PRODUCTS = 500    # stop after this many unique products discovered
MAX_PAGES    = 200    # max total page fetches (category + product pages)

# ── Product card CSS patterns — tried in order, first match wins ──────────────
PRODUCT_CARD_PATTERNS = [
    "ul.products li.product",           # WooCommerce
    ".product-grid-item",               # Shopify
    ".grid__item .card--product",       # Shopify
    ".product-item",                    # Magento
    ".products-grid .item",             # Magento
    ".product-items .product-item-info",# Magento
    ".product-card",                    # Generic
    "[class*='product-card']",          # Generic
    "[class*='product-item']",          # Generic
    ".product",                         # Generic fallback
]

# ── URL classification ────────────────────────────────────────────────────────

# Path segments that strongly indicate a category/listing page.
# URLs containing these are added to the BFS queue.
CATEGORY_SIGNALS = {
    "category", "categories", "collection", "collections",
    "shop", "store", "products", "catalogue", "catalog",
    "range", "ranges", "brand", "brands", "type", "types",
    "department", "departments", "section", "sections",
    "bathroom", "bathrooms", "kitchen", "kitchens",
    "shower", "showers", "bath", "taps", "tiles",
    "heating", "plumbing", "furniture", "accessories",
    "c",        # Magento short category prefix
    "l",        # some stores use /l/ for listings
}

# Path segments or patterns that indicate NON-product, NON-category pages.
# URLs matching these are skipped entirely.
SKIP_SIGNALS = {
    "blog", "news", "article", "articles", "post", "posts",
    "inspiration", "guide", "guides", "advice", "tips",
    "about", "about-us", "contact", "contact-us",
    "faq", "help", "support", "delivery", "returns",
    "privacy", "terms", "cookie", "cookies", "sitemap",
    "login", "register", "account", "my-account", "wishlist",
    "basket", "cart", "checkout",
    "search", "tag", "tags",
    "trade", "trade-account",
    "media", "press",
}

# File extensions to skip
SKIP_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg",
                   ".css", ".js", ".xml", ".json", ".zip"}


# ── URL helpers ───────────────────────────────────────────────────────────────

def _strip_www(hostname: str) -> str:
    return hostname[4:] if hostname.startswith("www.") else hostname


def _is_same_domain(base_url: str, candidate_url: str) -> bool:
    try:
        base_host = _strip_www(urlparse(base_url).hostname or "")
        cand_host = _strip_www(urlparse(candidate_url).hostname or "")
        return base_host == cand_host
    except Exception:
        return False


def _normalise_url(url: str) -> str:
    """Strip query string and fragment for deduplication purposes."""
    parsed = urlparse(url)
    return parsed._replace(query="", fragment="").geturl().rstrip("/")


def _url_path_segments(url: str) -> list[str]:
    path = urlparse(url).path.strip("/").lower()
    return [s for s in path.split("/") if s]


def _has_skip_signal(url: str) -> bool:
    """Return True if the URL looks like a blog, help, account, or other non-product page."""
    segments = _url_path_segments(url)
    for seg in segments:
        # Check exact segment match
        if seg in SKIP_SIGNALS:
            return True
        # Check partial match for compound slugs like "about-us", "contact-us"
        for skip in SKIP_SIGNALS:
            if skip in seg and len(skip) > 4:
                return True
    # Also skip by file extension
    path = urlparse(url).path.lower()
    for ext in SKIP_EXTENSIONS:
        if path.endswith(ext):
            return True
    return False


def _looks_like_category(url: str) -> bool:
    """
    Return True if the URL looks like a category or listing page rather than
    an individual product page.

    Heuristics:
    - Path segments contain a known category signal word
    - Short path (1-3 segments) — product pages tend to be deeper
    - No numeric ID at the very end (product pages often end in /12345 or /slug-12345)
    """
    segments = _url_path_segments(url)
    depth = len(segments)

    # Too shallow (homepage) or too deep (likely individual product)
    if depth == 0 or depth > 6:
        return False

    # Check for category signal words in any path segment
    for seg in segments:
        if seg in CATEGORY_SIGNALS:
            return True
        # Partial match for compound slugs like "bathroom-accessories"
        for signal in CATEGORY_SIGNALS:
            if signal in seg and len(signal) > 3:
                return True

    # Short paths (1-2 segments) with no skip signals are often categories
    if depth <= 2:
        return True

    return False


def _looks_like_product_page(url: str) -> bool:
    """
    Return True if the URL looks like an individual product detail page.

    Heuristics:
    - Longer path (4+ segments)
    - Contains /p/, /product/, /dp/, /item/ in path
    - Ends with a slug that contains digits (product IDs)
    """
    path = urlparse(url).path.lower()
    segments = _url_path_segments(url)

    # Explicit product path markers
    product_markers = {"/p/", "/product/", "/products/", "/dp/", "/item/", "/items/"}
    for marker in product_markers:
        if marker in path:
            return True

    # Ends with a slug containing digits (common for product pages)
    if segments:
        last = segments[-1]
        if re.search(r"\d{3,}", last):  # at least 3 consecutive digits
            return True

    return False


# ── Price parser ──────────────────────────────────────────────────────────────

def _parse_price(text: str) -> Optional[float]:
    if not text:
        return None
    text = text.strip()
    cleaned = re.sub(r"[^\d.,]", "", text)
    if not cleaned:
        return None
    if re.match(r"^\d{1,3}(\.\d{3})+(,\d+)?$", cleaned):
        cleaned = cleaned.replace(".", "").replace(",", ".")
    else:
        cleaned = cleaned.replace(",", "")
    try:
        val = float(cleaned)
        return val if val > 0 else None
    except ValueError:
        return None


# ── Product extraction ────────────────────────────────────────────────────────

def _extract_products_from_html(html: str, base_url: str) -> List[dict]:
    """
    Try each PRODUCT_CARD_PATTERNS selector against the page HTML.
    Returns a list of product dicts. Returns [] if no pattern matches
    or fewer than 2 cards found (single card = probably not a listing).
    """
    soup = BeautifulSoup(html, "html.parser")

    for pattern in PRODUCT_CARD_PATTERNS:
        cards = soup.select(pattern)
        if len(cards) < 2:
            continue

        products = []
        for card in cards:
            # name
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

            # url
            link_el = card.select_one("a[href]")
            raw_href = link_el["href"] if link_el else None
            product_url = urljoin(base_url, raw_href) if raw_href else None

            # price
            price_el = (
                card.select_one(".price")
                or card.select_one("[class*='price']")
                or card.select_one("[class*='Price']")
            )
            raw_price_text = price_el.get_text(strip=True) if price_el else None
            price = _parse_price(raw_price_text) if raw_price_text else None

            # image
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


# ── Link collection ───────────────────────────────────────────────────────────

def _collect_links(html: str, base_url: str) -> tuple[list[str], list[str]]:
    """
    Parse all links from a page and classify them into:
      - category_urls: listing/category pages to add to BFS queue
      - product_urls:  individual product pages to visit directly

    Both lists contain only same-domain URLs that haven't been flagged
    as skip pages (blogs, account pages, etc.).
    """
    soup = BeautifulSoup(html, "html.parser")
    category_urls = []
    product_urls = []
    seen = set()

    for a in soup.select("a[href]"):
        href = a.get("href", "").strip()
        if not href or href.startswith("#") or href.startswith("javascript"):
            continue

        full_url = urljoin(base_url, href)
        norm = _normalise_url(full_url)

        if norm in seen:
            continue
        seen.add(norm)

        if not _is_same_domain(base_url, full_url):
            continue

        if _has_skip_signal(full_url):
            continue

        if _looks_like_product_page(full_url):
            product_urls.append(full_url)
        elif _looks_like_category(full_url):
            category_urls.append(full_url)
        # else: ambiguous link — skip it; BFS will reach it via category pages

    return category_urls, product_urls


# ── Playwright fetch ──────────────────────────────────────────────────────────

async def _fetch_page(url: str) -> str:
    """
    Load a URL with Playwright and return the full page HTML.
    networkidle with 15s cap, falls back to domcontentloaded.
    Retries once with --disable-http2 on HTTP/2 errors.
    """
    async with async_playwright() as p:
        for attempt, extra_args in enumerate([[], ["--disable-http2"]]):
            browser = await p.chromium.launch(
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                    "--disable-dev-shm-usage",
                ] + extra_args,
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
                await page.wait_for_timeout(2000)
                html = await page.content()
                await browser.close()
                return html
            except Exception as exc:
                await browser.close()
                if "ERR_HTTP2_PROTOCOL_ERROR" in str(exc) and attempt == 0:
                    logger.warning("HTTP/2 error on %s — retrying", url)
                    continue
                raise
    return ""


# ── DB helpers ────────────────────────────────────────────────────────────────

def _get_site(site_id: int, db: Session) -> Optional[TrackedSite]:
    return db.query(TrackedSite).filter(TrackedSite.id == site_id).first()


def _set_status(site_id: int, status: str, db: Session) -> None:
    try:
        site = _get_site(site_id, db)
        if site:
            site.crawl_status = status
            db.commit()
    except StaleDataError:
        db.rollback()
        logger.warning("Crawler: site %d deleted mid-crawl", site_id)


def _persist_products(
    site_id: int,
    products: list[dict],
    seen_names: set[str],
    db: Session,
) -> int:
    """
    Write new products to DB, skipping any whose name we've already saved
    in this crawl run (dedup by name). Returns count of newly written rows.
    """
    written = 0
    for p in products:
        name = p.get("name", "").strip()
        if not name or name.lower() in seen_names:
            continue
        seen_names.add(name.lower())
        db.add(DiscoveredProduct(
            site_id=site_id,
            name=name,
            url=p.get("url") or "",
            price=p.get("price"),
            raw_price_text=p.get("raw_price_text"),
            image_url=p.get("image_url"),
        ))
        written += 1
    if written:
        try:
            db.commit()
        except StaleDataError:
            db.rollback()
    return written


# ── Main crawl entrypoint ─────────────────────────────────────────────────────

async def crawl_site(site_id: int, db: Session) -> None:
    """
    BFS crawl of the entire site category tree.

    Visits category pages recursively, extracts products from each,
    stops when MAX_PRODUCTS or MAX_PAGES is reached or the queue is empty.

    Persists products incrementally so partial results survive interruption.
    """
    site = _get_site(site_id, db)
    if site is None:
        logger.warning("Crawler: site %d not found, aborting", site_id)
        return

    _set_status(site_id, "crawling", db)
    logger.info("Crawler: BFS crawl starting for site %d — %s", site_id, site.url)

    base_url = site.url

    # Clear previous results before this crawl run
    db.query(DiscoveredProduct).filter(DiscoveredProduct.site_id == site_id).delete()
    db.commit()

    # BFS state
    queue: deque[str] = deque()
    visited: set[str] = set()       # normalised URLs we've fetched
    seen_names: set[str] = set()    # product names we've already saved (lowercase)
    total_products = 0
    total_pages = 0

    # Seed the queue with the homepage
    queue.append(base_url)
    visited.add(_normalise_url(base_url))

    try:
        while queue and total_products < MAX_PRODUCTS and total_pages < MAX_PAGES:

            # Check site hasn't been deleted
            if _get_site(site_id, db) is None:
                logger.warning("Crawler: site %d deleted mid-crawl, stopping", site_id)
                return

            url = queue.popleft()
            total_pages += 1

            logger.info(
                "Crawler [%d/%d pages, %d products]: fetching %s",
                total_pages, MAX_PAGES, total_products, url,
            )

            try:
                html = await _fetch_page(url)
            except Exception as exc:
                logger.warning("Crawler: failed to fetch %s — %s", url, exc)
                continue

            # ── Extract products from this page ───────────────────────────────
            products = _extract_products_from_html(html, url)
            if products:
                written = _persist_products(site_id, products, seen_names, db)
                total_products += written
                logger.info(
                    "Crawler: +%d products from %s (total: %d)",
                    written, url, total_products,
                )
                if total_products >= MAX_PRODUCTS:
                    logger.info("Crawler: MAX_PRODUCTS (%d) reached, stopping", MAX_PRODUCTS)
                    break

            # ── Collect links for BFS ─────────────────────────────────────────
            category_urls, product_urls = _collect_links(html, base_url)

            # Queue unseen category pages
            for cat_url in category_urls:
                norm = _normalise_url(cat_url)
                if norm not in visited:
                    visited.add(norm)
                    queue.append(cat_url)

            # Queue individual product pages (they may have prices not on listing)
            # Only if we haven't already found products on this page via card patterns
            if not products:
                for prod_url in product_urls:
                    norm = _normalise_url(prod_url)
                    if norm not in visited and total_pages < MAX_PAGES:
                        visited.add(norm)
                        queue.append(prod_url)

        # ── Finalise ──────────────────────────────────────────────────────────
        site = _get_site(site_id, db)
        if site is None:
            logger.warning("Crawler: site %d deleted before finalise", site_id)
            return

        site.last_crawled_at = datetime.now(timezone.utc)

        try:
            _set_status(site_id, "done", db)
        except StaleDataError:
            db.rollback()
            logger.warning("Crawler: site %d deleted just before final commit", site_id)
            return

        logger.info(
            "Crawler: site %d DONE — %d products from %d pages fetched",
            site_id, total_products, total_pages,
        )

    except Exception as exc:
        logger.error("Crawler: site %d FAILED — %s", site_id, exc, exc_info=True)
        _set_status(site_id, "failed", db)