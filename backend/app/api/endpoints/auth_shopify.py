"""
Shopify OAuth endpoints.

Flow:
  1. Merchant clicks "Install" on the Shopify App Store listing (or install URL).
  2. Shopify calls GET /api/v1/auth/shopify?shop=mystore.myshopify.com
  3. We validate the shop param and redirect the merchant's browser to the
     Shopify OAuth consent screen.
  4. Merchant approves. Shopify redirects to:
     GET /api/v1/auth/shopify/callback?shop=...&code=...&hmac=...&...
  5. We validate the HMAC signature, exchange the code for a permanent
     access token, upsert a User record, issue a JWT, and redirect the
     merchant into the app.

Security:
  - HMAC validation on the callback ensures the request genuinely came from
    Shopify and has not been tampered with.
  - The nonce (state) parameter guards against CSRF during the OAuth flow.
    We use the shop domain as a simple deterministic nonce for the dev phase;
    a production implementation should use a signed, time-limited token stored
    in a server-side session or Redis.

JWT system stays:
  - Shopify OAuth issues the merchant a JWT via the same create_access_token()
    function used by the existing /auth/login endpoint.
  - All existing API endpoints continue to work unchanged.
  - Shopify OAuth and JWT are separate concerns — do not conflate them.
"""

import hashlib
import hmac
import logging
from urllib.parse import urlencode, urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import create_access_token
from app.db.session import get_db
from app.models.user import User

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Shopify Auth"])

# Shopify OAuth scopes we request from the merchant.
# Must match the scopes registered in the Shopify Partners dashboard.
SHOPIFY_SCOPES = "read_products,write_products"


# ── Helpers ───────────────────────────────────────────────────────────────────

def _validate_shop_domain(shop: str) -> bool:
    """
    Validate that the shop parameter is a well-formed myshopify.com domain.
    Rejects anything that doesn't look like 'something.myshopify.com' to
    prevent open redirect attacks.
    """
    if not shop:
        return False
    # Allow only myshopify.com domains — no subdomains of subdomains, no paths
    parts = shop.lower().split(".")
    return (
        len(parts) == 3
        and parts[1] == "myshopify"
        and parts[2] == "com"
        and len(parts[0]) > 0
        and all(c.isalnum() or c == "-" for c in parts[0])
    )


def _validate_hmac(params: dict, secret: str) -> bool:
    """
    Validate the HMAC signature Shopify includes on the OAuth callback.

    Shopify signs the callback params (excluding 'hmac' itself) using
    HMAC-SHA256 with the app secret. We recompute and compare.

    Returns True if the signature is valid, False otherwise.
    """
    received_hmac = params.get("hmac", "")
    # Build the message: sorted key=value pairs, excluding hmac
    sorted_pairs = sorted(
        f"{k}={v}" for k, v in params.items() if k != "hmac"
    )
    message = "&".join(sorted_pairs)
    computed = hmac.new(
        secret.encode("utf-8"),
        message.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(computed, received_hmac)


def _get_or_create_shopify_user(shop: str, access_token: str, scope: str, db: Session) -> User:
    """
    Find an existing User by shopify_domain, or create a new one.

    New users get a placeholder email (shop@shopify) and a blank
    hashed_password — they authenticate exclusively via Shopify OAuth
    and never use the password login flow.

    Existing users have their access_token and scope updated in case
    the merchant re-installs or re-authorises with different scopes.
    """
    user = db.query(User).filter(User.shopify_domain == shop).first()

    if user:
        user.shopify_access_token = access_token
        user.shopify_scope = scope
        db.commit()
        db.refresh(user)
        logger.info("Updated Shopify user for shop %s (id=%d)", shop, user.id)
        return user

    # New install — create a User record for this merchant
    user = User(
        email=f"{shop.replace('.', '-')}@pricesense-app.com",
        full_name=shop,
        hashed_password="",          # Shopify-only user — no password
        is_active=True,
        is_admin=False,
        shopify_domain=shop,
        shopify_access_token=access_token,
        shopify_scope=scope,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    logger.info("Created new Shopify user for shop %s (id=%d)", user.id, shop)
    return user


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/shopify")
async def shopify_auth_begin(
    shop: str = Query(..., description="The merchant's myshopify.com domain"),
):
    """
    Step 1 — Begin Shopify OAuth.

    Shopify calls this when a merchant initiates app installation.
    We validate the shop domain and redirect to Shopify's OAuth consent screen.

    The merchant's browser is redirected to:
      https://{shop}/admin/oauth/authorize?client_id=...&scope=...&redirect_uri=...&state=...
    """
    if not settings.SHOPIFY_API_KEY:
        raise HTTPException(status_code=500, detail="SHOPIFY_API_KEY is not configured.")
    if not settings.APP_URL:
        raise HTTPException(status_code=500, detail="APP_URL is not configured.")

    if not _validate_shop_domain(shop):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid shop domain: '{shop}'. Must be a valid myshopify.com domain.",
        )

    redirect_uri = f"{settings.APP_URL.rstrip('/')}/api/v1/auth/shopify/callback"

    # State = shop domain as a simple nonce (upgrade to signed token in Phase 5)
    params = {
        "client_id": settings.SHOPIFY_API_KEY,
        "scope": SHOPIFY_SCOPES,
        "redirect_uri": redirect_uri,
        "state": shop,
        "grant_options[]": "per-user",
    }

    oauth_url = f"https://{shop}/admin/oauth/authorize?{urlencode(params)}"
    logger.info("Shopify OAuth: redirecting shop '%s' to consent screen", shop)
    return RedirectResponse(url=oauth_url)


@router.get("/shopify/callback")
async def shopify_auth_callback(
    shop: str = Query(...),
    code: str = Query(...),
    hmac: str = Query(...),
    state: str = Query(...),
    host: str = Query(None),
    timestamp: str = Query(None),
    db: Session = Depends(get_db),
):
    """
    Step 2 — Handle Shopify OAuth callback.

    Shopify redirects here after the merchant approves the app.
    We:
      1. Validate the shop domain
      2. Validate the HMAC signature (proves request came from Shopify)
      3. Exchange the code for a permanent access token
      4. Upsert the User record
      5. Issue a JWT and redirect into the app

    The merchant's browser ends up at:
      {APP_URL}/?token={jwt}
    so the React frontend can pick up the token and store it.
    """
    if not settings.SHOPIFY_API_KEY or not settings.SHOPIFY_API_SECRET:
        raise HTTPException(status_code=500, detail="Shopify credentials are not configured.")
    if not settings.APP_URL:
        raise HTTPException(status_code=500, detail="APP_URL is not configured.")

    # Validate shop domain
    if not _validate_shop_domain(shop):
        raise HTTPException(status_code=400, detail=f"Invalid shop domain: '{shop}'.")

    # Validate HMAC — all query params must be included
    all_params = {"shop": shop, "code": code, "hmac": hmac, "state": state}
    if host:
        all_params["host"] = host
    if timestamp:
        all_params["timestamp"] = timestamp

    if not _validate_hmac(all_params, settings.SHOPIFY_API_SECRET):
        logger.warning("Shopify OAuth: HMAC validation failed for shop '%s'", shop)
        raise HTTPException(status_code=403, detail="HMAC validation failed.")

    # Validate state matches shop (CSRF guard)
    if state != shop:
        logger.warning(
            "Shopify OAuth: state mismatch for shop '%s' (state='%s')", shop, state
        )
        raise HTTPException(status_code=403, detail="State parameter mismatch.")

    # Exchange code for permanent access token
    token_url = f"https://{shop}/admin/oauth/access_token"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(token_url, json={
                "client_id": settings.SHOPIFY_API_KEY,
                "client_secret": settings.SHOPIFY_API_SECRET,
                "code": code,
            })
            resp.raise_for_status()
            token_data = resp.json()
    except httpx.HTTPStatusError as e:
        logger.error("Shopify token exchange failed for shop '%s': %s", shop, e)
        raise HTTPException(
            status_code=502,
            detail=f"Failed to exchange code for access token: HTTP {e.response.status_code}",
        )
    except Exception as e:
        logger.error("Shopify token exchange error for shop '%s': %s", shop, e)
        raise HTTPException(status_code=502, detail="Token exchange request failed.")

    access_token = token_data.get("access_token")
    scope = token_data.get("scope", "")

    if not access_token:
        raise HTTPException(
            status_code=502,
            detail="Shopify did not return an access token.",
        )

    # Upsert user record
    user = _get_or_create_shopify_user(shop, access_token, scope, db)

    # Issue JWT using the same function as the existing /auth/login endpoint
    jwt_token = create_access_token(data={"sub": str(user.id)})

    # Redirect merchant into the app with JWT in query param.
    # The React frontend reads ?token= on load and stores it as ps_token.
    app_url = settings.APP_URL.rstrip("/")
    redirect_url = f"{app_url}/?token={jwt_token}"

    logger.info(
        "Shopify OAuth complete for shop '%s' (user_id=%d) — redirecting to app",
        shop, user.id,
    )
    return RedirectResponse(url=redirect_url)
