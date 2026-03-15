"""
Flipkart price extractor.

Flipkart uses React-rendered pages. The final price is typically injected
into the DOM under one of the selectors below. The ._30jeq3 class is the
most stable across product types as of 2024.
"""

import re
from bs4 import BeautifulSoup


_SELECTORS = [
    "._30jeq3",          # Standard product price (most common)
    "._16Jk6d",          # Alternate price class (older layout)
    "._25b18c ._30jeq3", # Price inside offer block
    "[class*='_30jeq3']",# Partial match fallback
]


def extract_price(html: str) -> float:
    """
    Parse a Flipkart product page and return the price as a float.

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

    raise ValueError("Flipkart: no price element found on page")


def _parse_price_string(raw: str) -> float | None:
    """Strip ₹ symbol, commas, and whitespace then cast to float."""
    cleaned = re.sub(r"[^\d.,]", "", raw)
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None
