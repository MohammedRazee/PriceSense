"""
Amazon price extractor.

Amazon renders prices in several different layouts depending on the page
type (standard product, deal, Subscribe & Save, etc.). This module tries
each known selector in order and returns the first price it finds.

All selectors target the visible price string, e.g. "₹1,299" or "$24.99".
The price is cleaned and returned as a plain float.
"""

import re
from bs4 import BeautifulSoup


# Ordered list of CSS selectors to try, most common first.
_SELECTORS = [
    "#priceblock_ourprice",
    "#priceblock_dealprice",
    "#priceblock_saleprice",
    ".a-price .a-offscreen",  # New-style price (the visually hidden exact value)
    "#price_inside_buybox",
    "#newBuyBoxPrice",
    ".a-price-whole",         # Last resort — whole number only (no decimal)
]


def extract_price(html: str) -> float:
    """
    Parse an Amazon product page and return the price as a float.

    Raises:
        ValueError: if no price element is found on the page.
    """
    soup = BeautifulSoup(html, "html.parser")

    for selector in _SELECTORS:
        element = soup.select_one(selector)
        if element:
            raw = element.get_text(strip=True)
            price = _parse_price_string(raw)
            if price is not None:
                return price

    raise ValueError("Amazon: no price element found on page")


def _parse_price_string(raw: str) -> float | None:
    """
    Strip currency symbols, commas, and whitespace then cast to float.
    Returns None if the string contains no recognisable number.
    """
    # Remove currency symbols and thousand separators, keep digits and decimal
    cleaned = re.sub(r"[^\d.,]", "", raw)
    # Normalise: if both comma and dot present, the last one is the decimal sep
    if "," in cleaned and "." in cleaned:
        # e.g. "1,299.00" → remove commas → "1299.00"
        cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        # e.g. "1.299,00" (European) → "1299.00"
        cleaned = cleaned.replace(".", "").replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None
