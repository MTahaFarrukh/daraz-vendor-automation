"""Store source selection decisions as suggestion-only learning signals.

Revision ID: f2a7c9410d63
Revises: c8d4e1f72a90
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f2a7c9410d63"
down_revision: str | None = "c8d4e1f72a90"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "source_selection_learning",
        sa.Column("channel_id", sa.Uuid(), nullable=False),
        sa.Column("identity_key", sa.String(length=600), nullable=False),
        sa.Column("inventory_source_id", sa.Uuid(), nullable=False),
        sa.Column("inventory_item_id", sa.Uuid(), nullable=False),
        sa.Column("mapping_id", sa.Uuid(), nullable=True),
        sa.Column("order_item_id", sa.Uuid(), nullable=True),
        sa.Column("suggested_source_id", sa.Uuid(), nullable=True),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("selected_by", sa.String(length=120), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["channel_id"], ["daraz_channels.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["inventory_source_id"], ["inventory_sources.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["inventory_item_id"], ["inventory_items.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["mapping_id"], ["product_mappings.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["order_item_id"], ["daraz_order_items.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["suggested_source_id"], ["inventory_sources.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_source_selection_learning_identity_source",
        "source_selection_learning",
        ["channel_id", "identity_key", "inventory_source_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_source_selection_learning_identity_source",
        table_name="source_selection_learning",
    )
    op.drop_table("source_selection_learning")
