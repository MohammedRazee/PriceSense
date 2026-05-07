"""
Shopify Product Sync Endpoints

POST  /api/v1/shopify/sync      — Pull all products from merchant's Shopify store,
                                   then trigger T2→T3 pipeline if a TrackedSite exists
GET   /api/v1/shopify/products  — List all synced ShopifyProduct rows for current user

Both endpoints require the current user to be a Shopify merchant
(shopify_access_token must be set). JWT-only users receive 403.
"""

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.shopify_product import ShopifyProduct
from app.schemas.shopify_product import ShopifyProductRead, ShopifySyncResult
from app.services.auth import get_current_user
from app.services.shopify_sync import fetch_all_shopify_products, upsert_shopify_products
from app.services.pipeline import run_full_pipeline

logger = logging.getLogger(__name__)

router = APIRouter()


def _require_shopify_merchant(current_user):
    """
    Guard: raise 403 if the current user is not a Shopify merchant.
    A Shopify merchant is any user whose shopify_access_token is set.
    """
    if not current_user.shopify_access_token or not current_user.shopify_domain:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "This endpoint is only available to Shopify merchants. "
                "Please install the app via Shopify to enable product sync."
            ),
        )


@router.post(
    "/sync",
    response_model=ShopifySyncResult,
    status_code=status.HTTP_200_OK,
    summary="Sync products from Shopify store",
    description=(
        "Pulls all products from the merchant's Shopify store via the Admin API "
        "and upserts them into PriceSense. For each new product, a corresponding "
        "Product record is auto-created so the pricing pipeline can run immediately. "
        "If the merchant has a registered TrackedSite, T2→T3 competitor discovery "
        "and scraping are triggered automatically in the background after sync. "
        "Safe to call multiple times — re-syncing updates existing records."
    ),
)
async def sync_shopify_products(
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """
    Trigger a full product sync from the merchant's Shopify store.
    If the merchant has a TrackedSite, the T2→T3 pipeline runs in the
    background after sync completes so competitor prices are discovered
    without any extra action from the merchant.
    """
    _require_shopify_merchant(current_user)

    logger.info(
        "Shopify product sync triggered for user %d (shop: %s)",
        current_user.id, current_user.shopify_domain,
    )

    try:
        raw_products = await fetch_all_shopify_products(
            shop_domain=current_user.shopify_domain,
            access_token=current_user.shopify_access_token,
        )
    except Exception as exc:
        logger.error(
            "Shopify API error for user %d (shop: %s): %s",
            current_user.id, current_user.shopify_domain, exc,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                f"Failed to fetch products from Shopify: {exc}. "
                "Check that your access token is still valid."
            ),
        )

    counts = upsert_shopify_products(
        raw_products=raw_products,
        user_id=current_user.id,
        db=db,
    )

    fetched          = counts["shopify_products_fetched"]
    created          = counts["shopify_products_created"]
    updated          = counts["shopify_products_updated"]
    products_created = counts["products_created"]
    site_id          = counts["site_id"]   # None if no TrackedSite

    # ── Trigger T2→T3 pipeline in background if a TrackedSite exists ──────────
    # run_full_pipeline opens its own DB session — safe to call here.
    # T1 crawl is skipped because crawl_status will be "done" or None (not pending),
    # so the pipeline jumps straight to T2 (competitor discovery) → T3 (scraping).
    if site_id:
        logger.info(
            "Shopify sync: scheduling pipeline for site %d after sync (user %d)",
            site_id, current_user.id,
        )
        background_tasks.add_task(run_full_pipeline, site_id)
        pipeline_note = " Competitor discovery is running in the background."
    else:
        logger.info(
            "Shopify sync: no TrackedSite for user %d — pipeline not triggered. "
            "Merchant can add competitors manually from the product page.",
            current_user.id,
        )
        pipeline_note = ""

    message = (
        f"Sync complete. {fetched} products fetched from Shopify — "
        f"{created} new, {updated} updated. "
        f"{products_created} PriceSense product records auto-created."
        f"{pipeline_note}"
    )

    return ShopifySyncResult(
        shopify_products_fetched=fetched,
        shopify_products_created=created,
        shopify_products_updated=updated,
        products_created=products_created,
        message=message,
    )


@router.get(
    "/products",
    response_model=list[ShopifyProductRead],
    summary="List synced Shopify products",
    description="Returns all products previously synced from the merchant's Shopify store.",
)
def list_shopify_products(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Return all ShopifyProduct rows for the current merchant."""
    _require_shopify_merchant(current_user)

    return (
        db.query(ShopifyProduct)
        .filter(ShopifyProduct.user_id == current_user.id)
        .order_by(ShopifyProduct.synced_at.desc())
        .all()
    )
