"""0004c_product_site_id — add site_id FK to products

Links products back to the TrackedSite they were crawled or synced from.
Nullable — manually created products have no site.

Revision ID: 0004c
Revises: 0004b
Create Date: 2026-05-07
"""

from alembic import op
import sqlalchemy as sa

revision = "0004c"
down_revision = "0004b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "products",
        sa.Column("site_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "products_site_id_fkey",
        "products", "tracked_sites",
        ["site_id"], ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("products_site_id_fkey", "products", type_="foreignkey")
    op.drop_column("products", "site_id")
