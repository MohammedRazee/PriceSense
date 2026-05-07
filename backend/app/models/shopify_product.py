from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class ShopifyProduct(Base):
    """
    Represents a product pulled from a merchant's Shopify store via
    the Admin API during a sync operation.

    One row per Shopify product per user. shopify_product_id + user_id
    has a unique constraint — re-syncing updates existing rows rather
    than inserting duplicates.

    product_id is nullable. It is set when the corresponding Product
    record is auto-created during sync. If product_id is None, the
    linked Product has not yet been created (should not happen under
    normal sync flow, but guards against partial failures).
    """

    __tablename__ = "shopify_products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)

    # Shopify identifiers
    shopify_product_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    shopify_variant_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)

    # Product data pulled from Shopify
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    vendor: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    handle: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    image_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)

    # When this row was last synced from Shopify
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # FK → users (required — every ShopifyProduct belongs to a merchant)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # FK → products (nullable — set after auto-create during sync)
    product_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("products.id", ondelete="SET NULL"), nullable=True
    )

    # Relationships
    user: Mapped["User"] = relationship("User")  # noqa: F821
    product: Mapped[Optional["Product"]] = relationship("Product")  # noqa: F821
