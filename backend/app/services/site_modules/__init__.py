"""
Site-specific price extractor modules.

Each module exposes a single function:
    extract_price(html: str) -> float

The registry maps site_key strings (stored on the Competitor model)
to their extractor. Add a new entry here whenever a new site module
is created.
"""

from app.services.site_modules import amazon, flipkart

SITE_REGISTRY: dict[str, callable] = {
    "amazon": amazon.extract_price,
    "flipkart": flipkart.extract_price,
}
