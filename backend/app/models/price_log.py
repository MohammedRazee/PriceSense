from datetime import datetime, timezone
from sqlalchemy import Float, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class PriceLog(Base):
    __tablename__ = "price_logs"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="USD")
    scraped_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )

    # Foreign keys
    competitor_id: Mapped[int] = mapped_column(
        ForeignKey("competitors.id"), nullable=False, index=True
    )

    # Relationships
    competitor: Mapped["Competitor"] = relationship(back_populates="price_logs")  # noqa: F821
