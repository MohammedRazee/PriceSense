"""
Core scraping service.

Entrypoint: scrape_competitor(competitor_id, db)

Flow:
  1. Load the competitor record (raises ScrapeError if not found or inactive)
  2. Fetch the fully-rendered page HTML via browserless (headless Chrome)
  3. Route to the right extraction strategy:
       - If competitor.site_key is set → use the matching site module
       - Else if competitor.css_selector is set → use generic CSS extraction
       - Else → raise a descriptive error
  4. Write a new PriceLog row
  5. Update competitor.last_price and competitor.last_scraped_at
  6. Return a ScrapeResult summary
"""

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx
from bs4 import BeautifulSoup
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


async def _fetch_page(url: str) -> str:
    """
    Fetch a fully JS-rendered page via the browserless headless Chrome service.

    Sends a /content request to browserless, which loads the page in a real
    Chromium instance, waits for the network to settle, and returns the final
    rendered HTML. This handles React, Next.js, and any other JS-rendered sites.

    Raises ScrapeError on timeout, HTTP errors, or network failures.
    """
    browserless_url = f"{settings.BROWSERLESS_URL}/content"

    payload = {
        "url": url,
        "waitFor": 2000,            # ms to wait after page load for JS to settle
        "gotoOptions": {
            "waitUntil": "networkidle2",
            "timeout": int(settings.SCRAPE_REQUEST_TIMEOUT) * 1000,
        },
    }

    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    }

    try:
        async with httpx.AsyncClient(timeout=settings.SCRAPE_REQUEST_TIMEOUT + 10) as client:
            response = await client.post(
                browserless_url,
                content=json.dumps(payload),
                headers=headers,
            )
            response.raise_for_status()
            return response.text
    except httpx.TimeoutException:
        raise ScrapeError(f"Browserless timed out fetching: {url}")
    except httpx.HTTPStatusError as e:
        raise ScrapeError(f"Browserless returned HTTP {e.response.status_code} for: {url}")
    except httpx.RequestError as e:
        raise ScrapeError(f"Could not reach browserless service: {e}")


def _extract_price(html: str, competitor: Competitor) -> tuple[float, str]:
    """
    Route to the correct extraction strategy and return (price, strategy_label).

    Priority:
      1. site_key  → site module  (more reliable for known platforms)
      2. css_selector → generic BeautifulSoup extraction (for everything else)
    """
    # Strategy 1: site module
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

    # Strategy 2: generic CSS selector
    if competitor.css_selector:
        try:
            price = _extract_by_css_selector(html, competitor.css_selector)
            return price, f"css_selector:{competitor.css_selector}"
        except ValueError as e:
            raise ScrapeError(str(e))

    # Should not reach here due to the guard in scrape_competitor()
    raise ScrapeError("No extraction strategy available")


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
    import re
    cleaned = re.sub(r"[^\d.,]", "", raw)
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        raise ValueError(f"CSS selector '{selector}' found '{raw}' which is not a valid price")


def _persist(db: Session, competitor: Competitor, price: float) -> None:
    """Write a PriceLog row and update the competitor snapshot fields."""
    now = datetime.now(timezone.utc)

    log = PriceLog(
        price=price,
        currency="USD",          # TODO: make configurable per competitor
        scraped_at=now,
        competitor_id=competitor.id,
    )
    db.add(log)

    competitor.last_price = price
    competitor.last_scraped_at = now

    db.commit()
    db.refresh(competitor)
