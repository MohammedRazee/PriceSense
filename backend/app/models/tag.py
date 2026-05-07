"""
models/tag.py — Tag and ProductTag (join table)

Tags are derived from breadcrumb categories during T1 crawl.
A Tag is unique by name. Products can have many tags; tags can
belong to many products (many-to-many via product_tags).
"""

from sqlalchemy import Column, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import relationship

from app.db.session import Base


class Tag(Base):
    __tablename__ = "tags"

    id   = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False, unique=True, index=True)

    # Back-reference to products via the join table
    products = relationship(
        "Product",
        secondary="product_tags",
        back_populates="tags",
    )

    def __repr__(self) -> str:
        return f"<Tag id={self.id} name={self.name!r}>"


class ProductTag(Base):
    """
    Explicit join table model. Using an explicit model (rather than
    Table()) allows SQLAlchemy to handle cascade deletes via the FK
    constraints defined in the Alembic migration.
    """
    __tablename__ = "product_tags"

    product_id = Column(
        Integer,
        ForeignKey("products.id", ondelete="CASCADE"),
        primary_key=True,
    )
    tag_id = Column(
        Integer,
        ForeignKey("tags.id", ondelete="CASCADE"),
        primary_key=True,
    )
