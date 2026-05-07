"""add shopify_products table

Revision ID: 0003_shopify_products
Revises: 0002_shopify_user_fields
Create Date: 2026-05-06

Creates the shopify_products table to store products pulled from a
merchant's Shopify store via the Admin API.

Each row represents one Shopify product (first variant price used).
product_id is a nullable FK to products — set when the corresponding
Product record is auto-created during sync.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0003_shopify_products"
down_revision: Union[str, None] = "0002_shopify_user_fields"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "shopify_products",
        sa.Column("id", sa.Integer(), nullable=False),

        # Shopify identifiers
        sa.Column("shopify_product_id", sa.BigInteger(), nullable=False),
        sa.Column("shopify_variant_id", sa.BigInteger(), nullable=True),

        # Product data from Shopify
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("vendor", sa.String(255), nullable=True),
        sa.Column("handle", sa.String(255), nullable=True),
        sa.Column("price", sa.Float(), nullable=True),
        sa.Column("image_url", sa.String(1000), nullable=True),

        # Sync metadata
        sa.Column("synced_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),

        # Foreign keys
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=True),

        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),

        # One row per Shopify product per user — prevents duplicate syncs
        sa.UniqueConstraint("user_id", "shopify_product_id", name="uq_shopify_products_user_product"),
    )
    op.create_index("ix_shopify_products_id", "shopify_products", ["id"])
    op.create_index("ix_shopify_products_user_id", "shopify_products", ["user_id"])
    op.create_index("ix_shopify_products_shopify_product_id", "shopify_products", ["shopify_product_id"])


def downgrade() -> None:
    op.drop_index("ix_shopify_products_shopify_product_id", table_name="shopify_products")
    op.drop_index("ix_shopify_products_user_id", table_name="shopify_products")
    op.drop_index("ix_shopify_products_id", table_name="shopify_products")
    op.drop_table("shopify_products")
