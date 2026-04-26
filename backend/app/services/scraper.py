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
  Fetches the page via Playwright and finds the CSS selector for the primary
  product price element using a two-strategy approach:

  Strategy 1 — Structural heuristics (no price value needed):
    Scans elements whose class names contain known "current price" signals
    (price-now, current-price, sale-price, offer-price, etc.) while
    rejecting known noise signals (was, rrp, old, compare, save, etc.).
    Works on competitor pages without knowing their price in advance.

  Strategy 2 — Price-hint value matching (fallback):
    If Strategy 1 finds nothing, falls back to searching for an element
    whose text contains the supplied price digits. Useful for manually-added
    competitors where the user provides the exact price shown on the page.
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
    for disable_http2 in (False, True):
        result = await _fetch_page_attempt(url, wait_ms=wait_ms, disable_http2=disable_http2)
        if result is not None:
            return result
        if disable_http2:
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
                networkidle_timeout = min(timeout_ms, 15000)
                await page.goto(url, wait_until="networkidle", timeout=networkidle_timeout)
            except PlaywrightTimeout:
                await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)

            await page.wait_for_timeout(wait_ms)
            html = await page.content()
            await browser.close()

            if len(html) < 2000 and "ERR_HTTP2" in html:
                return None

            return html

    except PlaywrightTimeout:
        raise ScrapeError(f"Page load timed out after {settings.SCRAPE_REQUEST_TIMEOUT}s: {url}")
    except Exception as e:
        error_str = str(e)
        if "ERR_HTTP2" in error_str:
            return None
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
    Parse a price string into a float, handling GBP/EU/Indian formatting.

    Handles:
      - "£83.00"      → 83.0
      - "7,989.00"    → 7989.0   (thousands separator + decimal)
      - "1,23,456.00" → 123456.0 (Indian lakh formatting)
      - "7.989,00"    → 7989.0   (European format)
      - "7989"        → 7989.0

    Returns None if the string cannot be parsed as a price.
    """
    cleaned = re.sub(r"[^\d.,]", "", raw.strip())
    if not cleaned:
        return None

    if "," in cleaned and "." in cleaned:
        last_comma = cleaned.rfind(",")
        last_dot = cleaned.rfind(".")
        if last_dot > last_comma:
            cleaned = cleaned.replace(",", "")
        else:
            cleaned = cleaned.replace(".", "").replace(",", ".")

    elif "," in cleaned:
        parts = cleaned.split(",")
        last_part = parts[-1]
        if len(parts) > 2:
            cleaned = cleaned.replace(",", "")
        elif len(last_part) == 3:
            cleaned = cleaned.replace(",", "")
        else:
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


# ── Negative class-name signals ───────────────────────────────────────────────
# Used by both Strategy 1 and Strategy 2 to reject was/RRP/old price elements
# that happen to contain a £ symbol or matching digits.

_PRICE_NEGATIVE_SIGNALS = {
    "was", "rrp", "original", "old", "before",
    "compare", "compare-at", "compare_at", "compareat",
    "regular", "list", "msrp", "strikethrough", "strike",
    "crossed", "save", "saving", "discount-amount",
    "price-was", "price_was", "price-old", "price_old",
    "price-rrp", "price_rrp", "price-compare", "price_compare",
    "price-original", "price_original",
    "product-price-was", "product_price_was",
    "product-details-price-was", "product_details_price_was",
    "product-details-price-rrp", "product_details_price_rrp",
}

# Noise section signals — ancestors with these class/id fragments are skipped
_NOISE_SECTION_SIGNALS = {
    "related", "recommended", "recommendation", "similar", "also-viewed",
    "also_viewed", "also-bought", "upsell", "cross-sell", "crosssell",
    "carousel", "slider", "recently-viewed", "recently_viewed",
    "people-also", "customers-also", "you-may-also", "you_may",
    "viewed-products", "product-suggestions", "suggested-products",
    "basket-summary", "cart-summary", "order-summary", "mini-cart",
    "minicart", "mini_cart", "cart-total", "basket-total",
    "site-footer", "site-header", "page-footer", "page-header",
    "footer-", "header-",
    "breadcrumb", "navigation", "nav-",
    "klarna", "clearpay", "laybuy", "afterpay", "paybright",
    "instalment", "installment", "payment-option",
}

# Strikethrough/was-price class signals
_STRIKETHROUGH_SIGNALS = {
    "was", "rrp", "original", "old-price", "old_price", "price-old",
    "price-was", "price_was", "compare", "compare-at", "compare_at",
    "before", "before-price", "regular-price", "regular_price",
    "list-price", "list_price", "crossed", "strike", "strikethrough",
    "price-rrp", "price_rrp", "save", "saving",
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
        el_id = (ancestor.get("id") or "").lower()
        for signal in _NOISE_SECTION_SIGNALS:
            if signal in el_id:
                return True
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
    """
    if element.name in ("s", "del", "strike"):
        return True
    if element.parent and element.parent.name in ("s", "del", "strike"):
        return True

    for el in (element, element.parent):
        if el is None:
            continue
        for cls in el.get("class", []):
            cls_lower = cls.lower()
            for signal in _STRIKETHROUGH_SIGNALS:
                if signal in cls_lower:
                    return True
    return False


def _has_negative_price_signal(element) -> bool:
    """
    Return True if the element has any class fragment that matches a known
    'was/RRP/noise' price signal.
    """
    for cls in [c.lower() for c in element.get("class", [])]:
        for signal in _PRICE_NEGATIVE_SIGNALS:
            if signal in cls:
                return True
    return False


def _children_have_negative_signal(element) -> bool:
    """
    Return True if any direct child element has a negative price class signal.

    Catches wrapper elements like puffinbathrooms' span.product__price-wrap
    which itself has no negative class but wraps a span.product__price--compare
    child. Without this check the wrapper passes all filters but only contains
    a compare/RRP price.
    """
    for child in element.children:
        if not hasattr(child, "get"):
            continue  # NavigableString — skip
        for cls in [c.lower() for c in child.get("class", [])]:
            for signal in _PRICE_NEGATIVE_SIGNALS:
                if signal in cls:
                    return True
    return False

def _build_selector(element, soup: BeautifulSoup = None) -> str:
    """
    Build the most specific CSS selector for a BeautifulSoup element.

    Strategy order (first unique match wins):
      1. Element's own id → #element-id
      2. tag + each class individually → span.price-now
      3. tag + all classes combined → span.price-now.price--active
      4. Walk ancestors (6 levels):
         a. Ancestor id → #ancestor-id tag.class
         b. Ancestor tag + each class → div.product__price tag.class
         c. Ancestor tag alone → div tag.class
      5. Fall back to tag + first class (non-unique, caller handles)
    """
    tag = element.name
    classes = element.get("class", [])

    if soup is None:
        return f"{tag}.{classes[0]}" if classes else tag

    # Strategy 1: element's own id
    el_id = element.get("id")
    if el_id:
        selector = f"#{el_id}"
        if len(soup.select(selector)) == 1:
            return selector

    if not classes:
        return tag

    # Strategy 2: tag + each class individually
    for cls in classes:
        selector = f"{tag}.{cls}"
        if len(soup.select(selector)) == 1:
            return selector

    # Strategy 3: tag + all classes combined
    if len(classes) > 1:
        combined = ".".join(classes)
        selector = f"{tag}.{combined}"
        if len(soup.select(selector)) == 1:
            return selector

    # Strategy 4: walk ancestors and scope
    base = f"{tag}.{classes[0]}"
    ancestor = element.parent
    for _ in range(6):
        if ancestor is None or ancestor.name in ("html", "body", None):
            break
        anc_tag = ancestor.name
        anc_classes = ancestor.get("class", [])

        # 4a: ancestor id
        anc_id = ancestor.get("id")
        if anc_id:
            selector = f"#{anc_id} {base}"
            if len(soup.select(selector)) == 1:
                return selector

        # 4b: ancestor tag + each class
        for acls in anc_classes:
            selector = f"{anc_tag}.{acls} {base}"
            if len(soup.select(selector)) == 1:
                return selector

        # 4c: ancestor tag alone
        selector = f"{anc_tag} {base}"
        if len(soup.select(selector)) == 1:
            return selector

        ancestor = ancestor.parent

    # Strategy 5: non-unique fallback — caller scores on uniqueness
    return f"{tag}.{classes[0]}"


async def discover_selector(url: str, price_hint: str = "") -> str:
    """
    Fetch a page and find the CSS selector for the primary product price element.

    Uses two strategies in order:

    Strategy 1 — GBP content + structural heuristics (preferred):
      Finds ALL elements whose text starts with '£' and parses to a valid
      non-zero price. Does not rely on class names at all — works on any
      UK retail site regardless of CSS framework (Tailwind, Styled Components,
      custom, minified, etc.).

      Filters out:
        - Noise sections (related products, cart, footer, etc.)
        - Strikethrough / was / RRP elements (by tag or class)
        - Elements with negative class-name signals (was, rrp, old, compare)
        - Container elements (too many children — prefer leaf nodes)
        - Text too long to be a standalone price (>30 chars)

      Scores candidates by:
        1. Uniqueness of selector (unique = preferred)
        2. Position in DOM (earlier = preferred — primary price comes first)
        3. Child count (fewer = more leaf-like = preferred)
        4. Text length (shorter = more price-specific)

    Strategy 2 — Price-hint value matching (fallback):
      If Strategy 1 finds nothing (e.g. price rendered entirely client-side
      after JS execution, or no £ symbol used), falls back to searching for
      an element whose text contains the supplied price digits.

    Args:
        url:        The product page URL to fetch.
        price_hint: Optional price string e.g. "83.00". Used only as fallback.

    Returns:
        A CSS selector string, e.g. "span.f-22" or "h2.TradePriceBlock__PriceMain".

    Raises:
        ScrapeError: if the page can't be fetched or no price element found.
    """
    html = await _fetch_page(url, wait_ms=4000)
    soup = BeautifulSoup(html, "html.parser")
    all_elements = soup.find_all(True)
    total_elements = len(all_elements)

    # ── Strategy 1: GBP content + structural heuristics ──────────────────────
    logger.info("discover_selector [S1]: scanning for £ price elements on %s", url)

    s1_candidates = []

    for idx, element in enumerate(all_elements):
        if element.name in ("script", "style", "meta", "head", "html", "body", "noscript"):
            continue

        full_text = element.get_text(strip=True)
        if not full_text:
            continue

        # Must contain a £ symbol — this is a UK price scraper
        if "£" not in full_text:
            continue

        # Reject price summary containers — these have multiple £ symbols,
        # or contain aggregator words like RRP, From, Save, % which indicate
        # the element wraps several price components rather than being a
        # single price. e.g. "RRP£588save25%From£439.99" on drench.co.uk
        if full_text.count("£") > 1:
            logger.debug("discover_selector [S1]: skipping multi-£ container: '%s'", full_text[:60])
            continue
        if any(word in full_text.lower() for word in ("from ", "rrp", "save", "was ")):
            logger.debug("discover_selector [S1]: skipping price-summary container: '%s'", full_text[:60])
            continue
        if "%" in full_text:
            logger.debug("discover_selector [S1]: skipping %%- container: '%s'", full_text[:60])
            continue

        # Text must be short enough to be a standalone price
        if len(full_text) > 30:
            continue

        # Must parse to a valid non-zero price
        parsed = _parse_price_string(full_text)
        if parsed is None or parsed <= 0:
            continue

        # Skip noise sections (related products, cart, footer, etc.)
        if _is_in_noise_section(element):
            logger.debug("discover_selector [S1]: skipping noise section: '%s'", full_text)
            continue

        # Skip strikethrough / was-price elements (tag-based check)
        if _is_strikethrough_price(element):
            logger.debug("discover_selector [S1]: skipping strikethrough: '%s'", full_text)
            continue

        # Skip elements whose own class names signal was/rrp/old prices
        if _has_negative_price_signal(element):
            logger.debug("discover_selector [S1]: skipping negative class signal: '%s'", full_text)
            continue

        # Skip wrapper elements whose direct children carry negative signals.
        # e.g. puffinbathrooms: span.product__price-wrap contains a child
        # span.product__price--compare — the wrapper passes our class check
        # but it only wraps a compare/RRP price.
        if _children_have_negative_signal(element):
            logger.debug("discover_selector [S1]: skipping wrapper over negative child: '%s'", full_text)
            continue

        # Build selector and check uniqueness
        selector = _build_selector(element, soup)

        # Skip selectors with characters that break CSS parsing (e.g. Tailwind
        # pseudo-class colons in class names like "hover:bg-textGrey")
        if _selector_is_parseable(selector, soup):
            is_unique = len(soup.select(selector)) == 1
        else:
            logger.debug(
                "discover_selector [S1]: skipping unparseable selector '%s'", selector
            )
            continue

        position_score = idx / max(total_elements, 1)
        child_count = len(list(element.children))
        text_length = len(full_text)

        s1_candidates.append((
            not is_unique,      # prefer unique selectors
            position_score,     # prefer earlier in DOM
            child_count,        # prefer leaf nodes
            text_length,        # prefer shorter text
            element,
            selector,
        ))
        logger.debug(
            "discover_selector [S1]: candidate %s → '%s' price=%.2f unique=%s",
            selector, full_text, parsed, is_unique
        )

    if s1_candidates:
        s1_candidates.sort(key=lambda x: (x[0], x[1], x[2], x[3]))
        selector = s1_candidates[0][5]
        logger.info("discover_selector [S1]: found '%s' on %s", selector, url)
        return selector

    logger.info(
        "discover_selector [S1]: no £ price candidates found on %s — "
        "falling back to price-hint matching", url
    )

    # ── Strategy 2: Price-hint value matching (fallback) ──────────────────────
    if not price_hint or not price_hint.strip():
        raise ScrapeError(
            f"No price element found on {url}. The price may be rendered "
            "dynamically after page load, or the page may be blocking scraping."
        )

    hint_clean = price_hint.strip()
    hint_digits = re.sub(r"[^\d]", "", hint_clean)
    hint_digits_nodecimal = re.sub(r"[^\d]", "", re.sub(r"\.\d+$", "", hint_clean))

    if not hint_digits:
        raise ScrapeError("Price hint contains no numeric digits")

    logger.info("discover_selector [S2]: searching for hint '%s' on %s", price_hint, url)

    s2_candidates = []

    for idx, element in enumerate(all_elements):
        if element.name in ("script", "style", "meta", "head", "html", "body", "noscript"):
            continue

        text = element.get_text(strip=True)
        if not text:
            continue

        text_digits = re.sub(r"[^\d]", "", text)
        matched = (hint_digits and hint_digits in text_digits) or \
                  (hint_digits_nodecimal and hint_digits_nodecimal in text_digits)
        if not matched:
            continue

        parsed = _parse_price_string(text)
        if parsed is None or parsed == 0.0:
            continue

        if _is_in_noise_section(element):
            continue
        if _is_strikethrough_price(element):
            continue
        if _has_negative_price_signal(element):
            continue

        selector = _build_selector(element, soup)
        if not _selector_is_parseable(selector, soup):
            continue

        is_unique = len(soup.select(selector)) == 1
        position_score = idx / max(total_elements, 1)
        child_count = len(list(element.children))
        text_length = len(text)

        s2_candidates.append((
            not is_unique, position_score, child_count, text_length,
            element, selector
        ))

    if not s2_candidates:
        raise ScrapeError(
            f"Could not find any price element on {url}. "
            "The price may be rendered dynamically after page load, "
            "or the page may be blocking scraping."
        )

    s2_candidates.sort(key=lambda x: (x[0], x[1], x[2], x[3]))
    selector = s2_candidates[0][5]
    logger.info(
        "discover_selector [S2]: found '%s' for hint '%s' on %s",
        selector, price_hint, url
    )
    return selector


def _selector_is_parseable(selector: str, soup: BeautifulSoup) -> bool:
    """
    Return True if the selector can be safely passed to soup.select() without
    raising a CSS parse error.

    Tailwind utility classes use colons (e.g. 'hover:bg-textGrey') which
    BeautifulSoup's CSS parser misreads as pseudo-classes and raises an error.
    We catch the exception here rather than letting it crash the caller.
    """
    try:
        soup.select(selector)
        return True
    except Exception:
        return False