"""add shopify fields to users

Revision ID: 0002_shopify_user_fields
Revises: 0001_initial
Create Date: 2026-05-06

Adds three nullable columns to the users table to support Shopify OAuth:
  shopify_domain       — the merchant's myshopify.com domain, e.g. "mystore.myshopify.com"
  shopify_access_token — the offline access token issued after OAuth approval
  shopify_scope        — the scopes granted, e.g. "read_products,write_products"

All three are nullable so existing JWT-only users are unaffected.
shopify_domain has a unique constraint — one User row per Shopify store.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0002_shopify_user_fields"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("shopify_domain", sa.String(255), nullable=True))
    op.add_column("users", sa.Column("shopify_access_token", sa.String(255), nullable=True))
    op.add_column("users", sa.Column("shopify_scope", sa.String(500), nullable=True))
    op.create_unique_constraint("uq_users_shopify_domain", "users", ["shopify_domain"])
    op.create_index("ix_users_shopify_domain", "users", ["shopify_domain"])


def downgrade() -> None:
    op.drop_index("ix_users_shopify_domain", table_name="users")
    op.drop_constraint("uq_users_shopify_domain", "users", type_="unique")
    op.drop_column("users", "shopify_scope")
    op.drop_column("users", "shopify_access_token")
    op.drop_column("users", "shopify_domain")
