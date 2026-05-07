"""
shopify_sync.py — Shopify Product Sync Service

Pulls all products from a merchant's Shopify store via the Admin API
and upserts them into the shopify_products table. For each new
ShopifyProduct, a corresponding Product record is auto-created so the
existing T2→T3 pipeline can run against it without any manual entry.

Key behaviours:
- Paginates through all Shopify products using page_info cursor (limit=250).
- Upserts on (user_id, shopify_product_id) — re-syncing is safe and idempotent.
- Only the first variant's price and variant ID are stored (Option A).
- A Product record is created only if one does not already exist for
  this ShopifyProduct (product_id is None). Existing links are preserved.
- If the merchant has a TrackedSite, site_id is set on auto-created Products
  so the T2→T3 pipeline can be triggered by the caller after sync completes.
- All DB writes happen in the caller's session — no background task here.
"""

import logging
from datetime import datetime, timezone
from typing import Optional

import httpx
from sqlalchemy.orm import Session

from app.models.shopify_product import ShopifyProduct
from app.models.product import Product

logger = logging.getLogger(__name__)

SHOPIFY_API_VERSION = "2024-01"
PRODUCTS_PER_PAGE = 250


def _shopify_headers(access_token: str) -> dict:
    return {
        "X-Shopify-Access-Token": access_token,
        "Content-Type": "application/json",
    }


def _parse_price(variants: list) -> tuple[Optional[float], Optional[int]]:
    if not variants:
        return None, None
    first = variants[0]
    variant_id = first.get("id")
    raw_price = first.get("price")
    try:
        price = float(raw_price) if raw_price is not None else None
    except (ValueError, TypeError):
        price = None
    return price, variant_id


def _extract_image_url(product_data: dict) -> Optional[str]:
    image = product_data.get("image")
    if image and isinstance(image, dict):
        return image.get("src")
    return None


async def fetch_all_shopify_products(
    shop_domain: str,
    access_token: str,
) -> list[dict]:
    """
    Fetch all products from the merchant's Shopify store using
    cursor-based pagination (page_info). Returns a flat list of
    raw product dicts from the Shopify API.
    """
    all_products: list[dict] = []
    base_url = f"https://{shop_domain}/admin/api/{SHOPIFY_API_VERSION}/products.json"
    params = {"limit": PRODUCTS_PER_PAGE, "fields": "id,title,vendor,handle,variants,image"}

    async with httpx.AsyncClient(timeout=30.0) as client:
        url = base_url
        while url:
            response = await client.get(
                url,
                headers=_shopify_headers(access_token),
                params=params if url == base_url else None,
            )
            response.raise_for_status()
            data = response.json()
            products = data.get("products", [])
            all_products.extend(products)

            logger.debug(
                "Fetched %d products from %s (total so far: %d)",
                len(products), shop_domain, len(all_products)
            )

            link_header = response.headers.get("Link", "")
            url = _parse_next_link(link_header)
            params = None

    logger.info("Fetched %d total products from %s", len(all_products), shop_domain)
    return all_products


def _parse_next_link(link_header: str) -> Optional[str]:
    if not link_header:
        return None
    for part in link_header.split(","):
        part = part.strip()
        if 'rel="next"' in part:
            url_part = part.split(";")[0].strip()
            if url_part.startswith("<") and url_part.endswith(">"):
                return url_part[1:-1]
    return None


def _find_merchant_site_id(user_id: int, db: Session) -> Optional[int]:
    """
    Return the site_id of the first TrackedSite belonging to this user,
    or None if they haven't registered a site yet.
    Used to link auto-created Products to a site so T2→T3 can run.
    """
    from app.models.tracked_site import TrackedSite
    site = (
        db.query(TrackedSite.id)
        .filter(TrackedSite.user_id == user_id)
        .order_by(TrackedSite.id)
        .first()
    )
    return site.id if site else None


def upsert_shopify_products(
    raw_products: list[dict],
    user_id: int,
    db: Session,
) -> dict:
    """
    Upsert ShopifyProduct rows and auto-create linked Product records.

    For each product in raw_products:
      1. Look up existing ShopifyProduct by (user_id, shopify_product_id).
      2. If found — update title, vendor, handle, price, image_url, synced_at.
      3. If not found — create new ShopifyProduct row.
      4. If the ShopifyProduct has no linked Product (product_id is None),
         create a Product record and link it. Sets site_id if the merchant
         has a TrackedSite so the pipeline can run after sync.

    Returns a dict with counts for the API response, plus the site_id
    (may be None) so the caller can decide whether to trigger the pipeline.
    """
    created_count = 0
    updated_count = 0
    products_created_count = 0
    now = datetime.now(timezone.utc)

    # Look up the merchant's site once — same for all products in this sync
    site_id = _find_merchant_site_id(user_id, db)
    if site_id:
        logger.info(
            "Shopify sync: merchant user %d has TrackedSite %d — "
            "new Products will be linked and pipeline will run after sync",
            user_id, site_id,
        )
    else:
        logger.info(
            "Shopify sync: merchant user %d has no TrackedSite — "
            "Products created with site_id=None, pipeline will not run automatically",
            user_id,
        )

    for raw in raw_products:
        shopify_product_id = raw.get("id")
        if not shopify_product_id:
            logger.warning("Skipping product with missing id: %s", raw)
            continue

        title = raw.get("title") or "Untitled"
        vendor = raw.get("vendor")
        handle = raw.get("handle")
        price, variant_id = _parse_price(raw.get("variants", []))
        image_url = _extract_image_url(raw)

        existing: Optional[ShopifyProduct] = (
            db.query(ShopifyProduct)
            .filter(
                ShopifyProduct.user_id == user_id,
                ShopifyProduct.shopify_product_id == shopify_product_id,
            )
            .first()
        )

        if existing:
            existing.title = title
            existing.vendor = vendor
            existing.handle = handle
            existing.price = price
            existing.shopify_variant_id = variant_id
            existing.image_url = image_url
            existing.synced_at = now
            shopify_product = existing
            updated_count += 1
        else:
            shopify_product = ShopifyProduct(
                shopify_product_id=shopify_product_id,
                shopify_variant_id=variant_id,
                title=title,
                vendor=vendor,
                handle=handle,
                price=price,
                image_url=image_url,
                synced_at=now,
                user_id=user_id,
                product_id=None,
            )
            db.add(shopify_product)
            db.flush()
            created_count += 1

        # Auto-create a Product record if not yet linked
        if shopify_product.product_id is None:
            product = Product(
                name=title,
                sku=None,
                description=None,
                our_price=price if price is not None else 0.0,
                owner_id=user_id,
                site_id=site_id,   # None if no TrackedSite — pipeline won't run
            )
            db.add(product)
            db.flush()
            shopify_product.product_id = product.id
            products_created_count += 1
            logger.debug(
                "Auto-created Product id=%d (site_id=%s) for ShopifyProduct shopify_id=%d",
                product.id, site_id, shopify_product_id,
            )

    db.commit()

    logger.info(
        "Sync complete for user %d: %d created, %d updated, %d Products auto-created",
        user_id, created_count, updated_count, products_created_count,
    )

    return {
        "shopify_products_fetched": len(raw_products),
        "shopify_products_created": created_count,
        "shopify_products_updated": updated_count,
        "products_created": products_created_count,
        "site_id": site_id,   # passed back to endpoint to decide on pipeline trigger
    }
