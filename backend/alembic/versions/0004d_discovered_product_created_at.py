"""0004d_discovered_product_created_at — add created_at to discovered_products

The DiscoveredProduct SQLAlchemy model defines created_at but the column was
never added in any prior migration. This adds it with a server-side default
so existing rows get a sensible timestamp and new rows are stamped on insert.

Revision ID: 0004d
Revises: 0004c
Create Date: 2026-05-07
"""

from alembic import op
import sqlalchemy as sa

revision = "0004d"
down_revision = "0004c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "discovered_products",
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("discovered_products", "created_at")
