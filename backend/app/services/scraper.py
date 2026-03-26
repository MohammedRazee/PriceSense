"""
Core scraping service.

Entrypoint: scrape_competitor(competitor_id, db)

Flow:
  1. Load the competitor record (raises ScrapeError if not found or inactive)
  2. Fetch the fully JS-rendered page HTML via Playwright (headless Chromium)
  3. Route to the right extraction strategy:
       - If competitor.site_key is set → use the matching site module
       - Else if competitor.css_selector is set → use generic CSS extraction
       - Else → raise a descriptive error
  4. Write a new PriceLog row
  5. Update competitor.last_price and competitor.last_scraped_at
  6. Return a ScrapeResult summary

discover_selector(url, price_hint):
  Fetches the page via Playwright and searches for an element whose text
  contains the user-supplied price value. Returns the best CSS selector for
  that element so it can be saved to competitor.css_selector.
"""

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.competitor import Competitor
from app.models.price_log import PriceLog
from app.services.site_modules import SITE_REGISTRY

logger = logging.getLogger(__name__)
settings = get_settings()


@dataclass
class ScrapeResult:
    competitor_id: int
    competitor_name: str
    url: str
    price: float
    strategy_used: str      # "site_module:<key>" or "css_selector:<selector>"
    scraped_at: datetime


class ScrapeError(Exception):
    """Raised when scraping fails for any expected reason."""
    pass


async def scrape_competitor(competitor_id: int, db: Session) -> ScrapeResult:
    """
    Scrape a single competitor and persist the result.

    Args:
        competitor_id: Primary key of the Competitor row.
        db: SQLAlchemy session (caller is responsible for lifecycle).

    Returns:
        ScrapeResult with price and metadata.

    Raises:
        ScrapeError: competitor not found, inactive, misconfigured,
                     HTTP failure, or price extraction failure.
    """
    competitor = db.query(Competitor).filter(Competitor.id == competitor_id).first()

    if not competitor:
        raise ScrapeError(f"Competitor {competitor_id} not found")
    if not competitor.is_active:
        raise ScrapeError(f"Competitor {competitor_id} ({competitor.name}) is inactive — skipping")
    if not competitor.site_key and not competitor.css_selector:
        raise ScrapeError(
            f"Competitor {competitor_id} ({competitor.name}) has no site_key or css_selector. "
            "Set at least one before scraping."
        )

    logger.info(f"Scraping competitor {competitor_id} ({competitor.name}) — {competitor.url}")

    # Route to the right fetch strategy:
    # site_key → httpx (faster, works for known platforms like Amazon)
    # css_selector → Playwright (needed for JS-rendered custom sites)
    if competitor.site_key:
        html = await _fetch_page_httpx(competitor.url)
    else:
        html = await _fetch_page(competitor.url)
    price, strategy = _extract_price(html, competitor)

    _persist(db, competitor, price)

    result = ScrapeResult(
        competitor_id=competitor.id,
        competitor_name=competitor.name,
        url=competitor.url,
        price=price,
        strategy_used=strategy,
        scraped_at=datetime.now(timezone.utc),
    )
    logger.info(
        f"Scraped competitor {competitor_id} ({competitor.name}): "
        f"price={price} strategy={strategy}"
    )
    return result


async def _fetch_page_httpx(url: str) -> str:
    """
    Fetch a page using httpx — fast and lightweight.
    Used for known site modules (Amazon etc.) that don't need JS rendering
    and are not blocked by simple HTTP requests.

    Raises ScrapeError on HTTP errors or network failures.
    """
    headers = {
        "User-Agent": settings.SCRAPE_USER_AGENT,
        "Accept-Language": "en-GB,en;q=0.9",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-User": "?1",
        "Cache-Control": "max-age=0",
    }
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=settings.SCRAPE_REQUEST_TIMEOUT) as client:
            response = await client.get(url, headers=headers)
            response.raise_for_status()
            return response.text
    except httpx.TimeoutException:
        raise ScrapeError(f"Request timed out after {settings.SCRAPE_REQUEST_TIMEOUT}s: {url}")
    except httpx.HTTPStatusError as e:
        raise ScrapeError(f"HTTP {e.response.status_code} fetching {url}")
    except httpx.RequestError as e:
        raise ScrapeError(f"Network error fetching {url}: {e}")


async def _fetch_page(url: str, wait_ms: int = 2000) -> str:
    """
    Fetch a fully JS-rendered page using Playwright's headless Chromium.

    Tries with HTTP/2 enabled first (required by Amazon and most sites).
    If the page returns an HTTP/2 protocol error, retries with HTTP/2 disabled
    (required by some sites like Nykaa).

    Args:
        url:     The page URL to fetch.
        wait_ms: Extra milliseconds to wait after networkidle (default 2000).

    Raises:
        ScrapeError on navigation timeout, network errors, or browser failures.
    """
    # Try HTTP/2 first, fall back to HTTP/1.1 if needed
    for disable_http2 in (False, True):
        result = await _fetch_page_attempt(url, wait_ms=wait_ms, disable_http2=disable_http2)
        if result is not None:
            return result
        if disable_http2:
            # Both attempts failed
            break
        logger.info(f"HTTP/2 attempt failed for {url}, retrying with HTTP/2 disabled")

    raise ScrapeError(f"Failed to fetch page after HTTP/2 and HTTP/1.1 attempts: {url}")


async def _fetch_page_attempt(url: str, wait_ms: int, disable_http2: bool) -> str | None:
    """
    Single fetch attempt. Returns HTML string on success, None on HTTP/2 error
    (so caller can retry), raises ScrapeError on other failures.
    """
    timeout_ms = int(settings.SCRAPE_REQUEST_TIMEOUT) * 1000

    base_args = [
        "--no-sandbox",
        "--disable-setuid-sandbox",
        "--disable-dev-shm-usage",
        "--disable-gpu",
        "--disable-blink-features=AutomationControlled",
        "--disable-infobars",
        "--window-size=1920,1080",
    ]
    if disable_http2:
        base_args.append("--disable-http2")

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True, args=base_args)
            context = await browser.new_context(
                viewport={"width": 1920, "height": 1080},
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/123.0.0.0 Safari/537.36"
                ),
                locale="en-GB",
                timezone_id="Europe/London",
                extra_http_headers={
                    "Accept-Language": "en-GB,en;q=0.9",
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
                },
            )
            page = await context.new_page()

            # Block unnecessary resources to speed up load
            await page.route(
                "**/*",
                lambda route: route.abort()
                if route.request.resource_type in ("image", "media", "font")
                else route.continue_(),
            )

            try:
                # Try networkidle with a shorter timeout (15s max)
                # Many sites never reach networkidle due to long-polling
                networkidle_timeout = min(timeout_ms, 15000)
                await page.goto(url, wait_until="networkidle", timeout=networkidle_timeout)
            except PlaywrightTimeout:
                # Fall back to domcontentloaded — page DOM is ready even if
                # network activity has not fully settled
                await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)

            await page.wait_for_timeout(wait_ms)
            html = await page.content()
            await browser.close()

            # Detect HTTP/2 error pages (very short HTML with error text)
            if len(html) < 2000 and "ERR_HTTP2" in html:
                return None

            return html

    except PlaywrightTimeout:
        raise ScrapeError(f"Page load timed out after {settings.SCRAPE_REQUEST_TIMEOUT}s: {url}")
    except Exception as e:
        error_str = str(e)
        if "ERR_HTTP2" in error_str:
            return None  # Signal caller to retry with HTTP/2 disabled
        raise ScrapeError(f"Browser error fetching {url}: {e}")


def _extract_price(html: str, competitor: Competitor) -> tuple[float, str]:
    """
    Route to the correct extraction strategy and return (price, strategy_label).

    Priority:
      1. site_key  → site module  (more reliable for known platforms)
      2. css_selector → generic BeautifulSoup extraction (for everything else)
    """
    if competitor.site_key:
        key = competitor.site_key.lower()
        extractor = SITE_REGISTRY.get(key)
        if extractor is None:
            raise ScrapeError(
                f"Unknown site_key '{key}' for competitor {competitor.id}. "
                f"Available keys: {list(SITE_REGISTRY.keys())}"
            )
        try:
            price = extractor(html)
            return price, f"site_module:{key}"
        except ValueError as e:
            raise ScrapeError(str(e))

    if competitor.css_selector:
        try:
            price = _extract_by_css_selector(html, competitor.css_selector)
            return price, f"css_selector:{competitor.css_selector}"
        except ValueError as e:
            raise ScrapeError(str(e))

    raise ScrapeError("No extraction strategy available")


def _parse_price_string(raw: str) -> float | None:
    """
    Parse a price string into a float, handling Indian/international formatting.

    Handles:
      - "7,989"       → 7989.0   (Indian thousands separator, no decimal)
      - "7,989.00"    → 7989.0   (Indian thousands separator + decimal)
      - "1,23,456.00" → 123456.0 (Indian lakh formatting)
      - "7.989,00"    → 7989.0   (European format — comma is decimal)
      - "7989"        → 7989.0   (plain integer)
      - "₹7,989.00"   → 7989.0   (with currency symbol)

    Returns None if the string cannot be parsed as a price.
    """
    cleaned = re.sub(r"[^\d.,]", "", raw.strip())
    if not cleaned:
        return None

    if "," in cleaned and "." in cleaned:
        last_comma = cleaned.rfind(",")
        last_dot = cleaned.rfind(".")
        if last_dot > last_comma:
            # e.g. "7,989.00" — dot is decimal, commas are thousands
            cleaned = cleaned.replace(",", "")
        else:
            # e.g. "7.989,00" — comma is decimal, dots are thousands
            cleaned = cleaned.replace(".", "").replace(",", ".")

    elif "," in cleaned:
        parts = cleaned.split(",")
        last_part = parts[-1]
        if len(parts) > 2:
            # Multiple commas — Indian lakh format e.g. "1,23,456"
            cleaned = cleaned.replace(",", "")
        elif len(last_part) == 3:
            # "7,989" — thousands separator
            cleaned = cleaned.replace(",", "")
        else:
            # "7,99" — decimal separator (European)
            cleaned = cleaned.replace(",", ".")

    try:
        return float(cleaned)
    except ValueError:
        return None


def _extract_by_css_selector(html: str, selector: str) -> float:
    """
    Find the first element matching selector, parse its text as a price float.

    Raises:
        ValueError: if selector finds nothing or the text is not a valid price.
    """
    soup = BeautifulSoup(html, "html.parser")
    element = soup.select_one(selector)
    if not element:
        raise ValueError(f"CSS selector '{selector}' matched no elements on page")

    raw = element.get_text(strip=True)
    price = _parse_price_string(raw)
    if price is None:
        raise ValueError(f"CSS selector '{selector}' found '{raw}' which is not a valid price")
    return price


def _persist(db: Session, competitor: Competitor, price: float) -> None:
    """Write a PriceLog row and update the competitor snapshot fields."""
    now = datetime.now(timezone.utc)

    log = PriceLog(
        price=price,
        currency="GBP",
        scraped_at=now,
        competitor_id=competitor.id,
    )
    db.add(log)

    competitor.last_price = price
    competitor.last_scraped_at = now

    db.commit()
    db.refresh(competitor)


async def discover_selector(url: str, price_hint: str) -> str:
    """
    Fetch a page via Playwright and find the CSS selector for the element
    that contains the user-supplied price value.

    Uses a longer wait (4s) to give JS-heavy sites time to render prices.

    Args:
        url:        The product page URL to fetch.
        price_hint: The price the user sees, e.g. "6,999" or "7,994.00".

    Returns:
        A CSS selector string, e.g. "div.Nx9bqj" or "span._30jeq3".

    Raises:
        ScrapeError: if the page can't be fetched or no matching element found.
    """
    html = await _fetch_page(url, wait_ms=4000)
    soup = BeautifulSoup(html, "html.parser")

    hint_clean = price_hint.strip()
    hint_digits = re.sub(r"[^\d]", "", hint_clean)
    hint_digits_nodecimal = re.sub(r"[^\d]", "", re.sub(r"\.\d+$", "", hint_clean))

    if not hint_digits:
        raise ScrapeError("Price hint contains no numeric digits")

    candidates = []
    all_elements = soup.find_all(True)
    total_elements = len(all_elements)

    for idx, element in enumerate(all_elements):
        if element.name in ("script", "style", "meta", "head", "html", "body", "noscript"):
            continue

        text = element.get_text(strip=True)
        if not text:
            continue

        text_digits = re.sub(r"[^\d]", "", text)

        matched = False
        if hint_digits and hint_digits in text_digits:
            matched = True
        if not matched and hint_digits_nodecimal and hint_digits_nodecimal in text_digits:
            matched = True
        if not matched:
            continue

        # Skip elements whose parsed price is zero or None
        parsed = _parse_price_string(text)
        if parsed is None or parsed == 0.0:
            continue

        # ── Noise filter: skip elements inside known non-primary sections ──────
        # Walk up ancestors and check for class/id names that indicate
        # related products, recommendations, basket summaries, RRP strikethroughs
        if _is_in_noise_section(element):
            logger.debug("discover_selector: skipping noise-section element: %s", text[:40])
            continue

        # ── Skip strikethrough/was-price elements ─────────────────────────────
        if _is_strikethrough_price(element):
            logger.debug("discover_selector: skipping strikethrough element: %s", text[:40])
            continue

        child_count = len(list(element.children))
        text_length = len(text)

        selector = _build_selector(element, soup)
        is_unique = len(soup.select(selector)) == 1

        # Position score: elements appearing earlier in the DOM are more likely
        # to be the primary product price (0.0 = first, 1.0 = last)
        position_score = idx / max(total_elements, 1)

        # Score tuple — lower is better:
        # 1. non-unique selector (True > False)
        # 2. position in DOM (earlier = lower score = better)
        # 3. child count (fewer children = more leaf-like = better)
        # 4. text length (shorter = more price-specific)
        candidates.append((not is_unique, position_score, child_count, text_length, element, selector))

    if not candidates:
        raise ScrapeError(
            f"Could not find any element containing '{price_hint}' on the page. "
            "Double-check the price matches exactly what is shown, without currency symbols."
        )

    candidates.sort(key=lambda x: (x[0], x[1], x[2], x[3]))
    selector = candidates[0][5]
    logger.info("discover_selector: found '%s' for price hint '%s' on %s", selector, price_hint, url)
    return selector


# CSS class/id fragments that indicate noise sections on product pages.
# Elements inside ancestors with these strings in class or id are skipped.
_NOISE_SECTION_SIGNALS = {
    # Related / recommended product carousels
    "related", "recommended", "recommendation", "similar", "also-viewed",
    "also_viewed", "also-bought", "upsell", "upsell", "cross-sell", "crosssell",
    "carousel", "slider", "recently-viewed", "recently_viewed",
    "people-also", "customers-also", "you-may-also", "you_may",
    "viewed-products", "product-suggestions", "suggested-products",
    # Basket / cart summaries
    "basket-summary", "cart-summary", "order-summary", "mini-cart",
    "minicart", "mini_cart", "cart-total", "basket-total",
    # Footer / header noise
    "site-footer", "site-header", "page-footer", "page-header",
    "footer-", "header-",
    # Breadcrumb / navigation price mentions
    "breadcrumb", "navigation", "nav-",
    # Klarna / payment instalments
    "klarna", "clearpay", "laybuy", "afterpay", "paybright",
    "instalment", "installment", "payment-option",
}


def _is_in_noise_section(element) -> bool:
    """
    Walk up ancestors (up to 8 levels) and return True if any ancestor
    has a class or id that matches a known noise section signal.
    """
    ancestor = element.parent
    for _ in range(8):
        if ancestor is None or ancestor.name in ("html", "body", None):
            break
        # Check id
        el_id = (ancestor.get("id") or "").lower()
        for signal in _NOISE_SECTION_SIGNALS:
            if signal in el_id:
                return True
        # Check classes
        for cls in ancestor.get("class", []):
            cls_lower = cls.lower()
            for signal in _NOISE_SECTION_SIGNALS:
                if signal in cls_lower:
                    return True
        ancestor = ancestor.parent
    return False


def _is_strikethrough_price(element) -> bool:
    """
    Return True if the element itself or its immediate parent looks like
    a strikethrough / was-price / RRP element.

    Checks tag name (s, del, strike) and common class name patterns.
    """
    # Strikethrough HTML tags
    if element.name in ("s", "del", "strike"):
        return True
    if element.parent and element.parent.name in ("s", "del", "strike"):
        return True

    # Class-based was/rrp/original price signals
    price_noise_classes = {
        "was", "rrp", "original", "old-price", "old_price", "price-old",
        "price-was", "price_was", "compare", "compare-at", "compare_at",
        "before", "before-price", "regular-price", "regular_price",
        "list-price", "list_price", "crossed", "strike", "strikethrough",
        "price-rrp", "price_rrp", "save", "saving",
    }

    for el in (element, element.parent):
        if el is None:
            continue
        for cls in el.get("class", []):
            cls_lower = cls.lower()
            for signal in price_noise_classes:
                if signal in cls_lower:
                    return True
    return False


def _build_selector(element, soup: BeautifulSoup = None) -> str:
    """
    Build the most specific CSS selector for a BeautifulSoup element.

    Strategy:
      1. Try tag + each class individually — use if unique on page
      2. Try tag + all classes combined — use if unique
      3. Walk up ancestors (up to 4 levels) and try scoping:
         ancestor_tag.ancestor_class element_tag.element_class
      4. Fall back to tag + first class

    The uniqueness check prevents returning selectors like span.money that
    match multiple elements with different values across the page.
    """
    tag = element.name
    classes = element.get("class", [])

    if not classes:
        return tag

    if soup is not None:
        # Strategy 1: try each class individually
        for cls in classes:
            selector = f"{tag}.{cls}"
            if len(soup.select(selector)) == 1:
                return selector

        # Strategy 2: combine all classes
        if len(classes) > 1:
            combined = ".".join(classes)
            selector = f"{tag}.{combined}"
            if len(soup.select(selector)) == 1:
                return selector

        # Strategy 3: walk up ancestors and scope
        base = f"{tag}.{classes[0]}"
        ancestor = element.parent
        for _ in range(4):
            if ancestor is None or ancestor.name in ("html", "body", None):
                break
            anc_tag = ancestor.name
            anc_classes = ancestor.get("class", [])
            # Try ancestor tag alone
            selector = f"{anc_tag} {base}"
            if len(soup.select(selector)) == 1:
                return selector
            # Try ancestor tag + each class
            for acls in anc_classes:
                selector = f"{anc_tag}.{acls} {base}"
                if len(soup.select(selector)) == 1:
                    return selector
            ancestor = ancestor.parent

    # Fall back to first class
    return f"{tag}.{classes[0]}"