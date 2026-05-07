# Import all models here so SQLAlchemy can resolve all string-based
# relationship references (e.g. "Product", "Competitor") regardless of
# which endpoint is loaded first.
#
# Without this, endpoints that only import User (like /auth/me) would
# fail with InvalidRequestError when SQLAlchemy tries to resolve the
# User.products → "Product" back-reference at mapper configuration time.
#
# This file is imported by app/main.py on startup to guarantee all
# models are registered before any request is handled.

from app.models.user import User  # noqa: F401
from app.models.product import Product  # noqa: F401
from app.models.competitor import Competitor  # noqa: F401
from app.models.price_log import PriceLog  # noqa: F401
from app.models.tracked_site import TrackedSite, DiscoveredProduct  # noqa: F401
from app.models.shopify_product import ShopifyProduct  # noqa: F401
from app.models.tag import Tag, ProductTag  # noqa: F401
