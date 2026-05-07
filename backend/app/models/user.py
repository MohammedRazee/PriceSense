from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import String, Boolean, DateTime
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    # Shopify OAuth fields (nullable — JWT-only users have these as None)
    # Added in migration 0002_shopify_user_fields.
    # shopify_domain is unique — one User row per Shopify store.
    shopify_domain: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, unique=True, index=True, default=None
    )
    shopify_access_token: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, default=None
    )
    shopify_scope: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, default=None
    )

    # Relationships
    products: Mapped[list["Product"]] = relationship(back_populates="owner", cascade="all, delete-orphan")  # noqa: F821
