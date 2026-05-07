from datetime import datetime, timezone
from sqlalchemy import String, Float, DateTime, ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    sku: Mapped[str] = mapped_column(String(100), nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=True)
    our_price: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    # Foreign keys
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    # Nullable — products created manually have no site; crawled/synced products link to their site
    site_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tracked_sites.id", ondelete="SET NULL"), nullable=True
    )

    # Relationships
    owner: Mapped["User"] = relationship(back_populates="products")  # noqa: F821
    site: Mapped["TrackedSite | None"] = relationship(back_populates="products")  # noqa: F821
    competitors: Mapped[list["Competitor"]] = relationship(  # noqa: F821
        back_populates="product", cascade="all, delete-orphan"
    )
    tags: Mapped[list["Tag"]] = relationship(  # noqa: F821
        secondary="product_tags",
        back_populates="products",
    )