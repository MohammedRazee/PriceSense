"""0004f_tracked_site_url_nullable — make tracked_sites.url nullable

Stores can now be added without a website URL (manual product entry flow).
The URL is only required when the user wants to run the site crawler.

Revision ID: 0004f
Revises: 0004e
Create Date: 2026-05-07
"""

from alembic import op
import sqlalchemy as sa

revision = "0004f"
down_revision = "0004e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "tracked_sites",
        "url",
        existing_type=sa.String(),
        nullable=True,
    )


def downgrade() -> None:
    # Backfill NULLs before re-adding NOT NULL constraint
    op.execute("UPDATE tracked_sites SET url = '' WHERE url IS NULL")
    op.alter_column(
        "tracked_sites",
        "url",
        existing_type=sa.String(),
        nullable=False,
    )
