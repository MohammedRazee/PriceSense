"""
Core scraping service.

Entrypoint: scrape_competitor(competitor_id, db)

Flow:
  1. Load the competitor record (raises ScrapeError if not found or inactive)
  2. Fetch the page via httpx (site_key) or Playwright (css_selector)
  3. Route to the right extraction strategy:
       - If competitor.site_key is set → use the matching site module
       - Else if competitor.css_selector is set → use generic CSS extraction
       - Else → raise a descriptive error
  4. Write a new PriceLog row
  5. Update competitor.last_price and competitor.last_scraped_at
  6. Return a ScrapeResult summary

discover_selector(url, price_hint):
  Fetches the page via Playwright and finds the best CSS selector for the
  product price element using a two-strategy approach:

    Strategy 1 — GBP structural heuristics (preferred):
      Finds elements whose text contains £, parses to a valid non-zero float,
      passes all noise/strikethrough/aggregator-text filters, and produces a
      unique parseable CSS selector. Does NOT rely on class name conventions —
      works on any UK retail site regardless of CSS framework.

    Strategy 2 — Price hint value matching (fallback):
      If Strategy 1 finds nothing, searches for an element whose text contains
      the supplied price digits. Used when Strategy 1 fails (e.g. price only
      rendered as pence, unusual currency display).

Proxy support:
  When PROXY_URL is set in config, both _fetch_page_httpx and _fetch_page_attempt
  route all requests through the configured proxy. Credentials are injected via
  PROXY_USERNAME / PROXY_PASSWORD. When PROXY_URL is not set, direct connections
  are used — no behaviour change for sites that already work.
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
from app.services.scrape_utils import (
    parse_price_string,
    is_in_noise_section,
    is_strikethrough_price,
    selector_is_parseable,
    SelectorInNoiseError,
)

logger = logging.getLogger(__name__)
settings = get_settings()


# ── Data classes / exceptions ─────────────────────────────────────────────────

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


# ── Public entrypoints ────────────────────────────────────────────────────────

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
        SelectorInNoiseError: saved selector resolves to a noise element.
                     Caller should clear css_selector and last_scraped_at.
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

    try:
        price, strategy = _extract_price(html, competitor)
    except SelectorInNoiseError:
        # Saved selector now points at a noise element (site redesign / DOM change).
        # Clear it so the pipeline re-discovers on the next cycle.
        competitor.css_selector = None
        competitor.last_scraped_at = None
        db.commit()
        logger.warning(
            "Competitor %d (%s): selector resolved to noise element — cleared for re-discovery.",
            competitor_id, competitor.name,
        )
        raise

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


async def discover_selector(url: str, price_hint: str) -> str:
    """
    Fetch a page via Playwright and find the CSS selector for the product
    price element using a two-strategy approach.

    Strategy 1 — GBP structural heuristics (preferred):
      Finds elements whose text contains £, parses to a valid non-zero float,
      is ≤30 chars, passes all noise/strikethrough/aggregator-text filters,
      and produces a unique parseable CSS selector. Works on any UK retail site
      regardless of CSS framework — does not rely on class name conventions.

    Strategy 2 — Price hint value matching (fallback):
      If Strategy 1 finds nothing, searches for an element whose text contains
      the supplied price digits. Used as a last resort.

    Args:
        url:        The product page URL to fetch.
        price_hint: The price string to use as fallback hint, e.g. "439.99".
                    This is our own product price — it will only match on
                    competitor pages by coincidence. Strategy 1 is preferred.

    Returns:
        A CSS selector string, e.g. "#product-price span.amount".

    Raises:
        ScrapeError: if the page can't be fetched or no matching element found
                     by either strategy.
    """
    html = await _fetch_page(url, wait_ms=4000)
    soup = BeautifulSoup(html, "html.parser")

    # ── Strategy 1: GBP content + structural heuristics ──────────────────────
    selector = _discover_by_gbp_heuristics(soup, url)
    if selector:
        logger.info(
            "discover_selector [S1]: found '%s' for %s", selector, url
        )
        return selector

    logger.info(
        "discover_selector [S1]: no GBP candidate found on %s — trying hint fallback", url
    )

    # ── Strategy 2: Price hint value matching ─────────────────────────────────
    if not price_hint:
        raise ScrapeError(
            f"Strategy 1 found no GBP price on {url} and no price_hint was supplied."
        )

    selector = _discover_by_hint(soup, price_hint, url)
    if selector:
        logger.info(
            "discover_selector [S2]: found '%s' using hint '%s' on %s",
            selector, price_hint, url,
        )
        return selector

    raise ScrapeError(
        f"Could not find price selector on {url}. "
        f"Strategy 1 (GBP heuristics) and Strategy 2 (hint '{price_hint}') both failed."
    )


# ── Strategy 1 — GBP structural heuristics ───────────────────────────────────

# Text fragments that indicate aggregator/summary price elements, not the
# primary product price. Elements whose text (lowercased) contains any of
# these are rejected by Strategy 1.
_AGGREGATOR_SIGNALS = {"from", "rrp", "save", "saving", "was", "%"}

# Negative class signals: if these appear in an element's own classes or its
# direct children's classes, the element is a price wrapper, not the price.
_NEGATIVE_CLASS_SIGNALS = {
    "compare", "compare-at", "compare_at", "was", "rrp", "original",
    "old-price", "old_price", "price-old", "price-was", "crossed",
    "strikethrough", "list-price", "list_price",
}


def _discover_by_gbp_heuristics(soup: BeautifulSoup, url: str) -> str | None:
    """
    Find the product price element using GBP content and structural heuristics.

    An element is a candidate if ALL of the following are true:
      1. Its text contains '£'
      2. Its text is ≤ 30 characters (rejects large container elements)
      3. It contains exactly one '£' symbol (rejects summary elements like
         "RRP£588 save25% From£439.99")
      4. Its text does not contain aggregator signals (from/rrp/save/was/%)
      5. parse_price_string() returns a valid non-zero float
      6. It is not inside a noise section (is_in_noise_section)
      7. It is not a strikethrough/was-price element (is_strikethrough_price)
      8. Its direct children do not carry negative class signals (wrapper guard)
      9. _build_selector() returns a non-None selector
     10. That selector is parseable by BeautifulSoup (selector_is_parseable)
     11. That selector matches exactly one element on the page (unique)

    Among all candidates, picks the one with the lowest position score
    (earliest in DOM) and fewest children (most leaf-like).

    Returns the selector string, or None if no candidate passes all filters.
    """
    all_elements = soup.find_all(True)
    total_elements = len(all_elements)
    candidates = []

    for idx, element in enumerate(all_elements):
        if element.name in ("script", "style", "meta", "head", "html", "body", "noscript"):
            continue

        text = element.get_text(strip=True)
        if not text:
            continue

        # Must contain £
        if "£" not in text:
            continue

        # Must be short — reject container elements
        if len(text) > 30:
            continue

        # Must contain exactly one £ (rejects "RRP£588 save25% From£439.99")
        if text.count("£") > 1:
            continue

        # Must not contain aggregator signals
        text_lower = text.lower()
        if any(sig in text_lower for sig in _AGGREGATOR_SIGNALS):
            continue

        # Must parse to a valid non-zero price
        parsed = parse_price_string(text)
        if not parsed or parsed <= 0:
            continue

        # Must not be inside a noise section
        if is_in_noise_section(element):
            logger.debug("discover_selector [S1]: noise section — skipping: %s", text[:40])
            continue

        # Must not be a strikethrough/was-price element
        if is_strikethrough_price(element):
            logger.debug("discover_selector [S1]: strikethrough — skipping: %s", text[:40])
            continue

        # Wrapper guard: reject elements whose direct children carry negative
        # class signals (e.g. a <div> wrapping both the sale price and the
        # compare-at price — the wrapper itself contains "£" but is not the
        # leaf price element we want)
        child_has_negative = any(
            any(sig in cls.lower() for sig in _NEGATIVE_CLASS_SIGNALS for cls in child.get("class", []))
            for child in element.children
            if hasattr(child, "get")
        )
        if child_has_negative:
            logger.debug("discover_selector [S1]: negative-class child — skipping: %s", text[:40])
            continue

        # Build selector — returns None if no unique selector can be built
        selector = _build_selector(element, soup)
        if selector is None:
            logger.debug("discover_selector [S1]: no buildable selector — skipping: %s", text[:40])
            continue

        # Guard against Tailwind colon-syntax classes crashing BeautifulSoup
        if not selector_is_parseable(selector, soup):
            logger.debug("discover_selector [S1]: unparseable selector — skipping: %s", selector)
            continue

        # Must be unique on the page
        matches = soup.select(selector)
        if len(matches) != 1:
            continue

        position_score = idx / max(total_elements, 1)
        child_count = len(list(element.children))
        candidates.append((position_score, child_count, len(text), selector))

    if not candidates:
        return None

    candidates.sort(key=lambda x: (x[0], x[1], x[2]))
    return candidates[0][3]


# ── Strategy 2 — Price hint value matching ────────────────────────────────────

def _discover_by_hint(soup: BeautifulSoup, price_hint: str, url: str) -> str | None:
    """
    Find an element whose text contains the price hint digits.

    This is the original discover_selector logic, now used only as a fallback
    when Strategy 1 finds nothing. The hint is our own product price — it will
    only match on a competitor page if they happen to sell at the same price,
    so this strategy is unreliable as a primary approach.

    Returns the selector string, or None if nothing matches.
    """
    hint_clean = price_hint.strip()
    hint_digits = re.sub(r"[^\d]", "", hint_clean)
    hint_digits_nodecimal = re.sub(r"[^\d]", "", re.sub(r"\.\d+$", "", hint_clean))

    if not hint_digits:
        logger.warning("discover_selector [S2]: price hint '%s' contains no digits", price_hint)
        return None

    all_elements = soup.find_all(True)
    total_elements = len(all_elements)
    candidates = []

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

        parsed = parse_price_string(text)
        if parsed is None or parsed == 0.0:
            continue

        if is_in_noise_section(element):
            continue

        if is_strikethrough_price(element):
            continue

        selector = _build_selector(element, soup)
        if selector is None:
            continue

        if not selector_is_parseable(selector, soup):
            continue

        matches = soup.select(selector)
        is_unique = len(matches) == 1
        position_score = idx / max(total_elements, 1)
        child_count = len(list(element.children))

        candidates.append((not is_unique, position_score, child_count, len(text), selector))

    if not candidates:
        return None

    candidates.sort(key=lambda x: (x[0], x[1], x[2], x[3]))
    return candidates[0][4]


# ── Selector building ─────────────────────────────────────────────────────────

def _build_selector(element, soup: BeautifulSoup) -> str | None:
    """
    Build the most specific unique CSS selector for a BeautifulSoup element.

    Strategies tried in order (first unique match wins):
      1. Element's own id              → #element-id
      2. tag + each class individually → span.price-item--last
      3. tag + all classes combined    → span.price-item.price-item--sale
      4. Walk up ancestors (6 levels):
         a. Ancestor id + element      → #product-price span.amount  (critical for
                                         Shopify section ids, WooCommerce wrappers)
         b. Ancestor tag + each class  → div.price__sale span.amount
         c. Ancestor tag alone         → div span.amount

    Returns None if no unique selector can be built. Callers must handle None
    and skip the candidate — never save a non-unique fallback selector.
    """
    tag = element.name
    classes = element.get("class", [])

    # Strategy 1: element's own id
    el_id = element.get("id")
    if el_id:
        selector = f"#{el_id}"
        if selector_is_parseable(selector, soup) and len(soup.select(selector)) == 1:
            return selector

    if not classes:
        # No classes and no id — can't build a meaningful selector
        return None

    if soup is not None:
        base_with_all_classes = f"{tag}.{'.'.join(classes)}"

        # Strategy 2: tag + each class individually
        for cls in classes:
            selector = f"{tag}.{cls}"
            if selector_is_parseable(selector, soup) and len(soup.select(selector)) == 1:
                return selector

        # Strategy 3: tag + all classes combined
        if len(classes) > 1:
            selector = base_with_all_classes
            if selector_is_parseable(selector, soup) and len(soup.select(selector)) == 1:
                return selector

        # Strategy 4: walk up ancestors
        # Use tag + all classes as the element part of the scoped selector
        element_part = base_with_all_classes

        ancestor = element.parent
        for _ in range(6):
            if ancestor is None or ancestor.name in ("html", "body", None):
                break

            anc_tag = ancestor.name
            anc_id = ancestor.get("id")
            anc_classes = ancestor.get("class", [])

            # 4a: ancestor id (most specific — critical for Shopify/WooCommerce)
            if anc_id:
                selector = f"#{anc_id} {element_part}"
                if selector_is_parseable(selector, soup) and len(soup.select(selector)) == 1:
                    return selector

            # 4b: ancestor tag + each class
            for acls in anc_classes:
                selector = f"{anc_tag}.{acls} {element_part}"
                if selector_is_parseable(selector, soup) and len(soup.select(selector)) == 1:
                    return selector

            # 4c: ancestor tag alone
            selector = f"{anc_tag} {element_part}"
            if selector_is_parseable(selector, soup) and len(soup.select(selector)) == 1:
                return selector

            ancestor = ancestor.parent

    # No unique selector found — caller must skip this candidate
    return None


# ── Price extraction ──────────────────────────────────────────────────────────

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


def _extract_by_css_selector(html: str, selector: str) -> float:
    """
    Find the first element matching selector, parse its text as a price float.

    Post-extraction noise validation: if the matched element is inside a known
    noise section, raises SelectorInNoiseError so scrape_competitor() can clear
    the selector for re-discovery on the next pipeline cycle.

    Raises:
        SelectorInNoiseError: selector resolves to a noise element.
        ValueError: selector finds nothing or text is not a valid price.
    """
    soup = BeautifulSoup(html, "html.parser")

    if not selector_is_parseable(selector, soup):
        raise ValueError(f"CSS selector '{selector}' is not parseable (contains invalid syntax)")

    element = soup.select_one(selector)
    if not element:
        raise ValueError(f"CSS selector '{selector}' matched no elements on page")

    # Post-extraction noise check — catches selector drift after site redesigns
    if is_in_noise_section(element):
        raise SelectorInNoiseError(
            f"CSS selector '{selector}' resolved to an element inside a noise section"
        )

    raw = element.get_text(strip=True)
    price = parse_price_string(raw)
    if price is None:
        raise ValueError(f"CSS selector '{selector}' found '{raw}' which is not a valid price")
    return price


# ── Persistence ───────────────────────────────────────────────────────────────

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


# ── Page fetching ─────────────────────────────────────────────────────────────

async def _fetch_page_httpx(url: str) -> str:
    """
    Fetch a page using httpx — fast and lightweight.
    Used for known site modules (Amazon etc.) that don't need JS rendering.

    Routes through proxy if PROXY_URL is configured, otherwise direct.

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

    proxy_url = _build_proxy_url()
    proxies = {"http://": proxy_url, "https://": proxy_url} if proxy_url else None

    if proxy_url:
        logger.debug("_fetch_page_httpx: using proxy for %s", url)

    try:
        async with httpx.AsyncClient(
            follow_redirects=True,
            timeout=settings.SCRAPE_REQUEST_TIMEOUT,
            proxies=proxies,
        ) as client:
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

    Tries with HTTP/2 enabled first. If the page returns an HTTP/2 protocol
    error, retries with HTTP/2 disabled.

    Routes through proxy if PROXY_URL is configured, otherwise direct.

    Args:
        url:     The page URL to fetch.
        wait_ms: Extra milliseconds to wait after page load (default 2000).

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
    Single Playwright fetch attempt.

    Returns HTML string on success, None on HTTP/2 error (so caller can retry),
    raises ScrapeError on other failures.

    Injects proxy into the Playwright browser context when PROXY_URL is set.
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

    proxy_url = _build_proxy_url()
    proxy_config = None
    if proxy_url:
        proxy_config = {"server": proxy_url}
        if settings.PROXY_USERNAME:
            proxy_config["username"] = settings.PROXY_USERNAME
        if settings.PROXY_PASSWORD:
            proxy_config["password"] = settings.PROXY_PASSWORD
        logger.debug("_fetch_page_attempt: using proxy for %s", url)

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True, args=base_args)

            context_kwargs = dict(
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
            if proxy_config:
                context_kwargs["proxy"] = proxy_config

            context = await browser.new_context(**context_kwargs)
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


# ── Proxy helper ──────────────────────────────────────────────────────────────

def _build_proxy_url() -> str | None:
    """
    Build the full proxy URL from config, or return None if proxy is not
    configured. Credentials are embedded in the URL for httpx compatibility.

    For Playwright, credentials are passed separately in the proxy_config dict
    (see _fetch_page_attempt) since Playwright's proxy API accepts them as
    discrete fields.

    Returns:
        e.g. "http://user:pass@proxy.example.com:8080"
        or   "http://proxy.example.com:8080"  (no credentials)
        or   None (proxy not configured)
    """
    if not settings.PROXY_URL:
        return None

    if settings.PROXY_USERNAME and settings.PROXY_PASSWORD:
        parsed = settings.PROXY_URL
        # Insert credentials into URL: http://user:pass@host:port
        if "://" in parsed:
            scheme, rest = parsed.split("://", 1)
            return f"{scheme}://{settings.PROXY_USERNAME}:{settings.PROXY_PASSWORD}@{rest}"

    return settings.PROXY_URL