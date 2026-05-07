"""
scrape_utils.py — Shared scraping utilities.

Single source of truth for:
  - Price string parsing
  - Noise section detection
  - Strikethrough/was-price detection
  - CSS selector parseability guard

Never duplicate these inline. Always import from here.
"""

import re
import logging
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


# ── Exceptions ────────────────────────────────────────────────────────────────

class SelectorInNoiseError(Exception):
    """
    Raised by _extract_by_css_selector (in scraper.py) when a saved CSS
    selector resolves to an element inside a known noise section (related
    products, basket summary, etc.).

    scrape_competitor() catches this, clears competitor.css_selector and
    competitor.last_scraped_at, commits, then re-raises so the pipeline
    can re-discover the selector on the next cycle.
    """
    pass


# ── Price parsing ─────────────────────────────────────────────────────────────

def parse_price_string(raw: str) -> float | None:
    """
    Parse a price string into a float, handling GBP and common international
    formatting variants.

    Handles:
      - "£439.99"      → 439.99   (GBP with symbol)
      - "£1,160.00"    → 1160.0   (GBP thousands separator)
      - "7,989"        → 7989.0   (Indian thousands separator, no decimal)
      - "7,989.00"     → 7989.0   (Indian thousands separator + decimal)
      - "1,23,456.00"  → 123456.0 (Indian lakh formatting)
      - "7.989,00"     → 7989.0   (European format — comma is decimal)
      - "7989"         → 7989.0   (plain integer)
      - "₹7,989.00"    → 7989.0   (with INR symbol)

    Returns None if the string cannot be parsed as a valid non-negative price.
    """
    if not raw:
        return None

    cleaned = re.sub(r"[^\d.,]", "", raw.strip())
    if not cleaned:
        return None

    if "," in cleaned and "." in cleaned:
        last_comma = cleaned.rfind(",")
        last_dot = cleaned.rfind(".")
        if last_dot > last_comma:
            # e.g. "1,160.00" — dot is decimal, commas are thousands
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
        value = float(cleaned)
        return value if value >= 0 else None
    except ValueError:
        return None


# ── Noise section detection ───────────────────────────────────────────────────

# CSS class/id fragments that indicate noise sections on product pages.
# Elements inside ancestors with these strings in class or id are skipped.
_NOISE_SECTION_SIGNALS = {
    # Related / recommended product carousels
    "related", "recommended", "recommendation", "similar", "also-viewed",
    "also_viewed", "also-bought", "upsell", "cross-sell", "crosssell",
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

# CSS class fragments that indicate a strikethrough/was/RRP price element.
_STRIKETHROUGH_CLASS_SIGNALS = {
    "was", "rrp", "original", "old-price", "old_price", "price-old",
    "price-was", "price_was", "compare", "compare-at", "compare_at",
    "before", "before-price", "regular-price", "regular_price",
    "list-price", "list_price", "crossed", "strike", "strikethrough",
    "price-rrp", "price_rrp", "save", "saving",
}


def is_in_noise_section(element) -> bool:
    """
    Walk up ancestors (up to 8 levels) and return True if any ancestor
    has a class or id that matches a known noise section signal.

    Used to skip price elements that appear inside related product carousels,
    basket summaries, payment instalment blocks, headers, footers, etc.
    """
    ancestor = element.parent
    for _ in range(8):
        if ancestor is None or ancestor.name in ("html", "body", None):
            break
        # Check id attribute
        el_id = (ancestor.get("id") or "").lower()
        for signal in _NOISE_SECTION_SIGNALS:
            if signal in el_id:
                return True
        # Check class attributes
        for cls in ancestor.get("class", []):
            cls_lower = cls.lower()
            for signal in _NOISE_SECTION_SIGNALS:
                if signal in cls_lower:
                    return True
        ancestor = ancestor.parent
    return False


def is_strikethrough_price(element) -> bool:
    """
    Return True if the element itself or its immediate parent looks like
    a strikethrough / was-price / RRP element.

    Checks:
    - Tag name: <s>, <del>, <strike>
    - Class names containing known was/rrp/compare signals
    """
    # Strikethrough HTML tags
    if element.name in ("s", "del", "strike"):
        return True
    if element.parent and element.parent.name in ("s", "del", "strike"):
        return True

    for el in (element, element.parent):
        if el is None:
            continue
        for cls in el.get("class", []):
            cls_lower = cls.lower()
            for signal in _STRIKETHROUGH_CLASS_SIGNALS:
                if signal in cls_lower:
                    return True
    return False


# ── CSS selector parseability guard ──────────────────────────────────────────

def selector_is_parseable(selector: str, soup: BeautifulSoup) -> bool:
    """
    Return True if BeautifulSoup can parse the CSS selector without error.

    Tailwind utility classes use colons in their names (e.g. hover:bg-textGrey,
    md:text-lg) which BeautifulSoup's CSS parser misreads as pseudo-class
    syntax and raises a ValueError or NotImplementedError. This guard catches
    that before any soup.select() call so those exceptions never surface as
    pipeline failures.

    Always call this before soup.select() on any selector that was not
    hand-crafted by the application (i.e. any selector auto-discovered from
    a third-party page).
    """
    try:
        soup.select(selector)
        return True
    except Exception:
        logger.debug("selector_is_parseable: unparseable selector rejected: %s", selector)
        return False
