"""0004b_discovered_product_tags_raw — add tags_raw to discovered_products

Stores breadcrumb-derived category tags as a pipe-separated string on the
DiscoveredProduct record. Read by pipeline.py when promoting to Product.

Revision ID: 0004b
Revises: 0004
Create Date: 2026-05-06
"""

from alembic import op
import sqlalchemy as sa

revision = "0004b"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "discovered_products",
        sa.Column("tags_raw", sa.String(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("discovered_products", "tags_raw")
