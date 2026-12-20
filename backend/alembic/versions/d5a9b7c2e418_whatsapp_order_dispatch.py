"""whatsapp order dispatch

Revision ID: d5a9b7c2e418
Revises: c3e8a1b95d27
Create Date: 2026-12-18 07:50:16.980978

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "d5a9b7c2e418"
down_revision: str | None = "c3e8a1b95d27"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Existing rows are all sourcing messages: backfill via server defaults, then drop them
    # so the application (not the database) supplies values going forward.
    op.add_column(
        "whatsapp_messages",
        sa.Column(
            "kind",
            sa.Enum(
                "sourcing",
                "order_dispatch",
                name="whatsapp_message_kind",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
            server_default="sourcing",
        ),
    )
    op.add_column("whatsapp_messages", sa.Column("order_id", sa.Uuid(), nullable=True))
    op.add_column("whatsapp_messages", sa.Column("vendor_id", sa.Uuid(), nullable=True))
    op.add_column(
        "whatsapp_messages",
        sa.Column(
            "allocation_ids",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
    )
    op.add_column(
        "whatsapp_messages", sa.Column("provider_status", sa.String(length=30), nullable=True)
    )
    op.alter_column("whatsapp_messages", "kind", server_default=None)
    op.alter_column("whatsapp_messages", "allocation_ids", server_default=None)
    op.alter_column(
        "whatsapp_messages", "sourcing_request_id", existing_type=sa.UUID(), nullable=True
    )
    op.create_foreign_key(
        "fk_whatsapp_messages_order_id",
        "whatsapp_messages",
        "daraz_orders",
        ["order_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_whatsapp_messages_vendor_id",
        "whatsapp_messages",
        "vendors",
        ["vendor_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "ck_whatsapp_message_target",
        "whatsapp_messages",
        "(kind = 'sourcing' AND sourcing_request_id IS NOT NULL) OR "
        "(kind = 'order_dispatch' AND order_id IS NOT NULL AND vendor_id IS NOT NULL)",
    )
    op.create_index(
        "uq_whatsapp_no_duplicate_dispatch",
        "whatsapp_messages",
        ["order_id", "vendor_id", "body_hash"],
        unique=True,
        postgresql_where=sa.text(
            "kind = 'order_dispatch' AND status IN ('sending', 'sent', 'unknown')"
        ),
    )


def downgrade() -> None:
    # Dispatch messages have no sourcing request, so they cannot exist in the old schema.
    # Refuse rather than silently delete message history.
    bind = op.get_bind()
    count = bind.execute(
        sa.text("SELECT count(*) FROM whatsapp_messages WHERE kind = 'order_dispatch'")
    ).scalar()
    if count:
        raise RuntimeError(
            f"Cannot downgrade: {count} order-dispatch WhatsApp message(s) exist. "
            "Export or remove them deliberately first; this migration will not delete history."
        )
    op.drop_index(
        "uq_whatsapp_no_duplicate_dispatch",
        table_name="whatsapp_messages",
        postgresql_where=sa.text(
            "kind = 'order_dispatch' AND status IN ('sending', 'sent', 'unknown')"
        ),
    )
    op.drop_constraint("ck_whatsapp_message_target", "whatsapp_messages", type_="check")
    op.drop_constraint("fk_whatsapp_messages_vendor_id", "whatsapp_messages", type_="foreignkey")
    op.drop_constraint("fk_whatsapp_messages_order_id", "whatsapp_messages", type_="foreignkey")
    op.alter_column(
        "whatsapp_messages", "sourcing_request_id", existing_type=sa.UUID(), nullable=False
    )
    op.drop_column("whatsapp_messages", "provider_status")
    op.drop_column("whatsapp_messages", "allocation_ids")
    op.drop_column("whatsapp_messages", "vendor_id")
    op.drop_column("whatsapp_messages", "order_id")
    op.drop_column("whatsapp_messages", "kind")
