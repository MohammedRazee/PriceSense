"""
Tier 1 — Site Crawler

Entrypoint: crawl_site(site_id, db)

Strategy: Sitemap-first, BFS fallback.

  1. Try to fetch /sitemap.xml.
       - If it's a <sitemapindex>, fetch each child sitemap and collect product URLs.
       - If it's a flat <urlset>, filter URLs to product-like paths.
       - If no sitemap, fall through to BFS.
  2. BFS fallback (server-rendered sites with no sitemap):
       - Load seller homepage via httpx
       - Extract any products found directly on the page
       - Collect all same-domain links and classify them:
           - Category/listing links  → add to BFS queue
           - Individual product links → visit and extract directly
       - Process queue level by level
       - Continue until queue is empty or caps are hit:
           - MAX_PRODUCTS  = 50  (stop discovering once we have enough)
           - MAX_PAGES     = 30  (max page fetches total)
  3. Persist incrementally — products are written to DB as each page
     is processed, so partial results survive if the crawl is interrupted.

Product card patterns tried in order:
  - books.toscrape.com : article.product_pod
  - WooCommerce : ul.products li.product
  - Shopify     : .product-grid-item, .grid__item .card--product
  - Magento     : .product-item, .products-grid .item, .product-items .product-item-info
  - Generic     : .product-card, [class*="product-card"], [class*="product-item"], .product

Breadcrumb tag extraction (Phase 3.3):
  - Each product page's breadcrumb trail is parsed for category names.
  - e.g. "Bathroom > Showers > Shower Trays" → tags ["Bathroom", "Showers", "Shower Trays"]
  - Tags are stored as raw strings in the product dict and persisted to
    the tags + product_tags tables during _persist_products().
"""

import logging
import re
from collections import deque
from datetime import datetime, timezone
from typing import List, Optional
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.models.tracked_site import TrackedSite, DiscoveredProduct

logger = logging.getLogger(__name__)

# ── Caps ──────────────────────────────────────────────────────────────────────
MAX_PRODUCTS = 10    # stop after this many unique products discovered
MAX_PAGES    = 15    # max total page fetches (category + product pages)

# Max product URLs to visit from sitemap (avoids scraping 50k-URL sitemaps)
MAX_SITEMAP_PRODUCT_URLS = 30

# ── Product card CSS patterns — tried in order, first match wins ──────────────
PRODUCT_CARD_PATTERNS = [
    "article.product_pod",              # books.toscrape.com + many generic sites
    "ul.products li.product",           # WooCommerce
    ".product-grid-item",               # Shopify
    ".grid__item .card--product",       # Shopify
    ".product-item",                    # Magento
    ".products-grid .item",             # Magento
    ".product-items .product-item-info",# Magento
    "li.product",                       # Sanctuary Bathrooms + WooCommerce variants
    ".product.mod-padded",              # Sanctuary Bathrooms
    ".product-card",                    # Generic
    "[class*='product-card']",          # Generic
    "[class*='product-item']",          # Generic
    ".product",                         # Generic fallback
]

# ── URL classification ────────────────────────────────────────────────────────

CATEGORY_SIGNALS = {
    "category", "categories", "collection", "collections",
    "shop", "store", "products", "catalogue", "catalog",
    "range", "ranges", "brand", "brands", "type", "types",
    "department", "departments", "section", "sections",
    "bathroom", "bathrooms", "kitchen", "kitchens",
    "shower", "showers", "bath", "baths", "taps", "tiles",
    "heating", "plumbing", "furniture", "accessories",
    "toilet", "toilets", "basin", "basins", "mirror", "mirrors",
    "suite", "suites", "radiator", "radiators", "towel",
    "c",        # Magento short category prefix
    "l",        # some stores use /l/ for listings
}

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

SKIP_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg",
                   ".css", ".js", ".xml", ".json", ".zip"}

# Path segments that indicate a URL is a product detail page (used in sitemap filtering)
PRODUCT_PATH_SIGNALS = {
    "/p/", "/product/", "/products/", "/dp/", "/item/", "/items/",
    "/pd/", "/prd/", "/prod/",
}

# Sitemap URL path segments that indicate non-product sitemaps — skip these
# child sitemaps entirely when parsing a <sitemapindex>.
SITEMAP_SKIP_NAMES = {
    "categories", "category", "brands", "brand", "blog", "news",
    "article", "articles", "pages", "collections", "assistive",
}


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
    segments = _url_path_segments(url)
    for seg in segments:
        if seg in SKIP_SIGNALS:
            return True
        for skip in SKIP_SIGNALS:
            if skip in seg and len(skip) > 4:
                return True
    path = urlparse(url).path.lower()
    for ext in SKIP_EXTENSIONS:
        if path.endswith(ext):
            return True
    return False


def _looks_like_category(url: str) -> bool:
    segments = _url_path_segments(url)
    depth = len(segments)

    if depth == 0 or depth > 6:
        return False

    for seg in segments:
        if seg in CATEGORY_SIGNALS:
            return True
        for signal in CATEGORY_SIGNALS:
            if signal in seg and len(signal) > 3:
                return True

    if depth <= 2:
        return True

    return False


def _looks_like_product_page(url: str) -> bool:
    path = urlparse(url).path.lower()
    segments = _url_path_segments(url)

    product_markers = {"/p/", "/product/", "/products/", "/dp/", "/item/", "/items/"}
    for marker in product_markers:
        if marker in path:
            return True

    if segments:
        last = segments[-1]
        if re.search(r"\d{3,}", last):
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


# ── Breadcrumb tag extraction ─────────────────────────────────────────────────

BREADCRUMB_PATTERNS = [
    "nav.breadcrumb",
    "nav[aria-label*='breadcrumb']",
    "ol.breadcrumb",
    "ul.breadcrumb",
    ".breadcrumb",
    ".breadcrumbs",
    "[class*='breadcrumb']",
    "[class*='Breadcrumb']",
    "nav ol",
    "nav ul",
]

BREADCRUMB_SKIP_WORDS = {
    "home", "homepage", "main", "shop", "store", "all", "all products",
    "products", "catalogue", "catalog", "back",
}


def _extract_breadcrumb_tags(soup: BeautifulSoup) -> list[str]:
    crumb_container = None
    for pattern in BREADCRUMB_PATTERNS:
        crumb_container = soup.select_one(pattern)
        if crumb_container:
            break

    if not crumb_container:
        return []

    items = crumb_container.select("li, a, span")
    if not items:
        raw_text = crumb_container.get_text(" > ", strip=True)
        items_text = [t.strip() for t in re.split(r"[>/»|]", raw_text) if t.strip()]
    else:
        items_text = [el.get_text(strip=True) for el in items if el.get_text(strip=True)]

    seen: set[str] = set()
    unique_items: list[str] = []
    for text in items_text:
        if text and text not in seen:
            seen.add(text)
            unique_items.append(text)

    if len(unique_items) < 3:
        return []

    middle_items = unique_items[1:-1]

    tags = [
        item for item in middle_items
        if item.lower() not in BREADCRUMB_SKIP_WORDS
        and len(item) > 1
        and len(item) < 80
    ]

    return tags


# ── Product extraction ────────────────────────────────────────────────────────

def _extract_products_from_html(html: str, base_url: str) -> List[dict]:
    soup = BeautifulSoup(html, "html.parser")
    page_tags = _extract_breadcrumb_tags(soup)

    for pattern in PRODUCT_CARD_PATTERNS:
        cards = soup.select(pattern)
        if len(cards) < 2:
            continue

        products = []
        for card in cards:
            name_el = (
                card.select_one(".woocommerce-loop-product__title")
                or card.select_one(".product-item-name")
                or card.select_one(".product-title")
                or card.select_one(".product-name")
                or card.select_one("h2")
                or card.select_one("h3")
                or card.select_one("h4")
                or card.select_one("[class*='title']")
                or card.select_one("[class*='name']")
            )
            name = name_el.get_text(strip=True) if name_el else None
            if not name:
                continue

            link_el = card.select_one("a[href]")
            raw_href = link_el["href"] if link_el else None
            product_url = urljoin(base_url, raw_href) if raw_href else None

            price_el = (
                card.select_one(".price_color")
                or card.select_one(".product-price-now")
                or card.select_one(".product-price")
                or card.select_one(".price")
                or card.select_one("[class*='price']")
                or card.select_one("[class*='Price']")
            )
            raw_price_text = price_el.get_text(strip=True) if price_el else None
            price = _parse_price(raw_price_text) if raw_price_text else None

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
                "tags": page_tags,
            })

        if len(products) >= 2:
            logger.info(
                "Crawler: pattern '%s' matched %d products on %s (tags: %s)",
                pattern, len(products), base_url, page_tags or "none",
            )
            return products

    return []


# ── Link collection ───────────────────────────────────────────────────────────

def _collect_links(html: str, base_url: str) -> tuple[list[str], list[str]]:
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

    return category_urls, product_urls


# ── Sitemap crawl strategy ────────────────────────────────────────────────────

def _sitemap_child_is_product(sitemap_url: str) -> bool:
    """
    Return True if a child sitemap URL looks like it contains product URLs.
    Skips category, brand, blog, and other non-product sitemaps.
    """
    path = urlparse(sitemap_url).path.lower()
    filename = path.split("/")[-1].replace(".xml", "").replace("-sitemap", "").replace("_sitemap", "")
    for skip in SITEMAP_SKIP_NAMES:
        if skip in filename:
            return False
    return True


def _is_product_url_from_sitemap(url: str, base_url: str) -> bool:
    """
    Filter a URL from a flat sitemap to determine if it's a product page.
    More permissive than the BFS filter since sitemap URLs are already
    on the right domain and tend to be well-structured.
    """
    if not _is_same_domain(base_url, url):
        return False

    if _has_skip_signal(url):
        return False

    path = urlparse(url).path.lower()
    segments = _url_path_segments(url)

    # Explicit product path markers
    for marker in PRODUCT_PATH_SIGNALS:
        if marker in path:
            return True

    # Ends with a slug containing digits (product IDs)
    if segments:
        last = segments[-1]
        if re.search(r"\d{3,}", last):
            return True

    # Deep paths (4+ segments) that aren't category/listing pages
    if len(segments) >= 3 and not _looks_like_category(url):
        return True

    return False


async def _parse_sitemap_index(xml: str, base_url: str, client: httpx.AsyncClient) -> list[str]:
    """
    Parse a <sitemapindex> XML and fetch product URLs from qualifying child sitemaps.
    Returns a flat list of product page URLs.
    """
    soup = BeautifulSoup(xml, "lxml-xml")
    child_urls = [loc.get_text(strip=True) for loc in soup.select("sitemap > loc")]

    product_urls: list[str] = []

    for child_url in child_urls:
        if not _sitemap_child_is_product(child_url):
            logger.debug("Sitemap: skipping non-product child sitemap %s", child_url)
            continue

        logger.info("Sitemap: fetching child sitemap %s", child_url)
        try:
            resp = await client.get(child_url, follow_redirects=True, timeout=15.0)
            resp.raise_for_status()
            child_soup = BeautifulSoup(resp.text, "lxml-xml")
            locs = [loc.get_text(strip=True) for loc in child_soup.select("url > loc")]
            filtered = [u for u in locs if _is_product_url_from_sitemap(u, base_url)]
            product_urls.extend(filtered)
            logger.info(
                "Sitemap: child %s → %d URLs, %d product-like",
                child_url, len(locs), len(filtered),
            )
        except Exception as e:
            logger.warning("Sitemap: failed to fetch child sitemap %s — %s", child_url, e)

        if len(product_urls) >= MAX_SITEMAP_PRODUCT_URLS:
            break

    return product_urls[:MAX_SITEMAP_PRODUCT_URLS]


async def _parse_flat_sitemap(xml: str, base_url: str) -> list[str]:
    """
    Parse a flat <urlset> sitemap and return product-like URLs.
    """
    soup = BeautifulSoup(xml, "lxml-xml")
    locs = [loc.get_text(strip=True) for loc in soup.select("url > loc")]
    filtered = [u for u in locs if _is_product_url_from_sitemap(u, base_url)]
    logger.info(
        "Sitemap: flat sitemap — %d total URLs, %d product-like",
        len(locs), len(filtered),
    )
    return filtered[:MAX_SITEMAP_PRODUCT_URLS]


async def _crawl_via_sitemap(
    site_id: int,
    site_url: str,
    client: httpx.AsyncClient,
    seen_names: set[str],
    db: Session,
) -> int:
    """
    Attempt sitemap-based crawl. Returns number of products discovered.
    Returns 0 if no sitemap found or sitemap yields no product URLs.
    """
    sitemap_url = site_url.rstrip("/") + "/sitemap.xml"
    logger.info("Sitemap: trying %s", sitemap_url)

    try:
        resp = await client.get(sitemap_url, follow_redirects=True, timeout=15.0)
        if resp.status_code != 200:
            logger.info("Sitemap: not found at %s (status %d)", sitemap_url, resp.status_code)
            return 0
    except Exception as e:
        logger.info("Sitemap: fetch failed for %s — %s", sitemap_url, e)
        return 0

    xml = resp.text
    soup = BeautifulSoup(xml, "lxml-xml")

    # Detect format
    if soup.find("sitemapindex"):
        logger.info("Sitemap: detected <sitemapindex> format")
        product_urls = await _parse_sitemap_index(xml, site_url, client)
    elif soup.find("urlset"):
        logger.info("Sitemap: detected flat <urlset> format")
        product_urls = await _parse_flat_sitemap(xml, site_url)
    else:
        logger.info("Sitemap: unrecognised XML format at %s", sitemap_url)
        return 0

    if not product_urls:
        logger.info("Sitemap: no product URLs extracted from sitemap")
        return 0

    logger.info("Sitemap: %d product URLs to visit", len(product_urls))

    total_products = 0

    for url in product_urls:
        if total_products >= MAX_PRODUCTS:
            break

        logger.info("Sitemap [%d products]: fetching %s", total_products, url)
        html = await _fetch_page(url, client)
        if not html:
            continue

        products = _extract_products_from_html(html, url)

        # Sitemap visits individual product pages — each page is one product.
        # If the card extractor found nothing, try to extract name from <title>/<h1>.
        if not products:
            products = _extract_single_product_from_page(html, url)

        if products:
            written = _persist_products(site_id, products, seen_names, db)
            total_products += written

    logger.info("Sitemap crawl: %d products discovered for site %d", total_products, site_id)
    return total_products


def _extract_single_product_from_page(html: str, url: str) -> list[dict]:
    """
    Fallback for individual product pages that don't match any card pattern.
    Tries to extract a single product from <h1> + price elements.
    """
    soup = BeautifulSoup(html, "html.parser")

    # Name from h1
    h1 = soup.select_one("h1")
    name = h1.get_text(strip=True) if h1 else None
    if not name or len(name) > 200:
        return []

    # Price — try common selectors
    price_el = (
        soup.select_one(".price")
        or soup.select_one("[class*='price']")
        or soup.select_one("[class*='Price']")
        or soup.select_one("[itemprop='price']")
    )
    raw_price_text = price_el.get_text(strip=True) if price_el else None
    price = _parse_price(raw_price_text) if raw_price_text else None

    # Breadcrumb tags
    tags = _extract_breadcrumb_tags(soup)

    # Image
    img_el = soup.select_one("img[src*='product']") or soup.select_one("img")
    image_url = None
    if img_el:
        image_url = img_el.get("src") or img_el.get("data-src")
        if image_url:
            image_url = urljoin(url, image_url)

    return [{
        "name": name,
        "url": url,
        "price": price,
        "raw_price_text": raw_price_text,
        "image_url": image_url,
        "tags": tags,
    }]


# ── httpx fetch ───────────────────────────────────────────────────────────────

CRAWL_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-GB,en;q=0.5",
}


async def _fetch_page(url: str, client: httpx.AsyncClient) -> str:
    try:
        response = await client.get(url, follow_redirects=True, timeout=15.0)
        response.raise_for_status()
        return response.text
    except Exception as exc:
        logger.warning("Crawler: failed to fetch %s — %s", url, exc)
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
    written = 0
    for p in products:
        name = p.get("name", "").strip()
        if not name or name.lower() in seen_names:
            continue
        seen_names.add(name.lower())

        tag_names: list[str] = p.get("tags") or []
        tags_str = "|".join(tag_names) if tag_names else None

        db.add(DiscoveredProduct(
            site_id=site_id,
            name=name,
            url=p.get("url") or "",
            price=p.get("price"),
            raw_price_text=p.get("raw_price_text"),
            image_url=p.get("image_url"),
            tags_raw=tags_str,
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
    Crawl a site for products.

    Strategy order:
      1. Sitemap-based crawl — fast, works on JS-rendered sites
      2. BFS httpx crawl — fallback for server-rendered sites without a sitemap

    Persists products incrementally so partial results survive interruption.
    """
    site = _get_site(site_id, db)
    if site is None:
        logger.warning("Crawler: site %d not found, aborting", site_id)
        return

    _set_status(site_id, "crawling", db)
    logger.info("Crawler: starting for site %d — %s", site_id, site.url)

    base_url = site.url

    # Clear previous results before this crawl run
    db.query(DiscoveredProduct).filter(DiscoveredProduct.site_id == site_id).delete()
    db.commit()

    seen_names: set[str] = set()
    total_products = 0

    try:
        async with httpx.AsyncClient(
            headers=CRAWL_HEADERS,
            follow_redirects=True,
            timeout=15.0,
        ) as client:

            # ── Strategy 1: Sitemap ───────────────────────────────────────────
            total_products = await _crawl_via_sitemap(
                site_id, base_url, client, seen_names, db
            )

            if total_products > 0:
                logger.info(
                    "Crawler: sitemap strategy found %d products for site %d — skipping BFS",
                    total_products, site_id,
                )
            else:
                # ── Strategy 2: BFS ───────────────────────────────────────────
                logger.info(
                    "Crawler: sitemap yielded 0 products for site %d — falling back to BFS",
                    site_id,
                )

                queue: deque[str] = deque()
                visited: set[str] = set()
                total_pages = 0

                queue.append(base_url)
                visited.add(_normalise_url(base_url))

                while queue and total_products < MAX_PRODUCTS and total_pages < MAX_PAGES:

                    if _get_site(site_id, db) is None:
                        logger.warning("Crawler: site %d deleted mid-crawl, stopping", site_id)
                        return

                    url = queue.popleft()
                    total_pages += 1

                    logger.info(
                        "Crawler BFS [%d/%d pages, %d products]: fetching %s",
                        total_pages, MAX_PAGES, total_products, url,
                    )

                    html = await _fetch_page(url, client)
                    if not html:
                        continue

                    products = _extract_products_from_html(html, url)
                    if products:
                        written = _persist_products(site_id, products, seen_names, db)
                        total_products += written
                        logger.info(
                            "Crawler BFS: +%d products from %s (total: %d)",
                            written, url, total_products,
                        )
                        if total_products >= MAX_PRODUCTS:
                            logger.info("Crawler BFS: MAX_PRODUCTS (%d) reached, stopping", MAX_PRODUCTS)
                            break

                    category_urls, product_urls = _collect_links(html, base_url)

                    for cat_url in category_urls:
                        norm = _normalise_url(cat_url)
                        if norm not in visited:
                            visited.add(norm)
                            queue.append(cat_url)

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
            "Crawler: site %d DONE — %d products discovered",
            site_id, total_products,
        )

    except Exception as exc:
        logger.error("Crawler: site %d FAILED — %s", site_id, exc, exc_info=True)
        _set_status(site_id, "failed", db)