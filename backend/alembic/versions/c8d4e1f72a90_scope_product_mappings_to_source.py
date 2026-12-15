"""Scope confirmed product mappings to their inventory source.

Revision ID: c8d4e1f72a90
Revises: a02bbc1c945d
"""

from collections.abc import Sequence
from uuid import uuid4

import sqlalchemy as sa

from alembic import op

revision: str = "c8d4e1f72a90"
down_revision: str | None = "a02bbc1c945d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


OLD_INDEX = "uq_product_mappings_confirmed_identity"
NEW_INDEX = "uq_product_mappings_confirmed_source_identity"
REVIEW_REASON_CONSTRAINT = "matching_review_reason"
REVIEW_REASONS = (
    "no_match",
    "low_confidence",
    "mapping_conflict",
    "variation_ambiguous",
    "missing_color",
    "unknown_color",
    "color_ambiguous",
    "color_conflict",
    "missing_rate",
    "ai_uncertain",
    "source_unspecified",
)


def upgrade() -> None:
    connection = op.get_bind()
    audit_logs = sa.table(
        "mapping_audit_logs",
        sa.column("id", sa.Uuid()),
        sa.column("mapping_id", sa.Uuid()),
        sa.column("action", sa.String()),
        sa.column("actor_type", sa.String()),
        sa.column("actor_id", sa.String()),
        sa.column("before_state", sa.JSON()),
        sa.column("after_state", sa.JSON()),
        sa.column("reason", sa.Text()),
    )

    mismatched_mappings = (
        connection.execute(
            sa.text(
                """
            SELECT pm.id, pm.inventory_source_id, ii.source_id AS item_source_id, pm.status
            FROM product_mappings AS pm
            JOIN inventory_items AS ii ON ii.id = pm.inventory_item_id
            WHERE pm.inventory_source_id <> ii.source_id
            """
            )
        )
        .mappings()
        .all()
    )

    for row in mismatched_mappings:
        before_state = {
            "inventory_source_id": str(row["inventory_source_id"]),
            "inventory_item_source_id": str(row["item_source_id"]),
            "status": row["status"],
        }
        after_status = "conflict" if row["status"] in {"confirmed", "proposed"} else row["status"]
        after_state = {
            **before_state,
            "status": after_status,
            "source_scope_review_required": True,
        }
        connection.execute(
            sa.insert(audit_logs).values(
                id=uuid4(),
                mapping_id=row["id"],
                action="source_scope_mismatch_flagged",
                actor_type="system",
                actor_id=f"migration:{revision}",
                before_state=before_state,
                after_state=after_state,
                reason=(
                    "Stored mapping source differs from the linked inventory item's source; "
                    "preserved for manual review."
                ),
            )
        )
        if row["status"] in {"confirmed", "proposed"}:
            connection.execute(
                sa.text("UPDATE product_mappings SET status = 'conflict' WHERE id = :mapping_id"),
                {"mapping_id": row["id"]},
            )

    op.drop_index(OLD_INDEX, table_name="product_mappings")
    op.create_index(
        NEW_INDEX,
        "product_mappings",
        ["channel_id", "inventory_source_id", "identity_key"],
        unique=True,
        postgresql_where=sa.text("status = 'confirmed'"),
        sqlite_where=sa.text("status = 'confirmed'"),
    )

    op.drop_constraint(REVIEW_REASON_CONSTRAINT, "matching_reviews", type_="check")
    op.create_check_constraint(
        REVIEW_REASON_CONSTRAINT,
        "matching_reviews",
        "reason IN (" + ", ".join(f"'{reason}'" for reason in REVIEW_REASONS) + ")",
    )


def downgrade() -> None:
    connection = op.get_bind()
    multi_source_confirmations = connection.scalar(
        sa.text(
            """
            SELECT 1
            FROM product_mappings
            WHERE status = 'confirmed'
            GROUP BY channel_id, identity_key
            HAVING count(DISTINCT inventory_source_id) > 1
            LIMIT 1
            """
        )
    )
    if multi_source_confirmations is not None:
        raise RuntimeError(
            "Cannot downgrade source-scoped mappings while confirmed mappings exist in "
            "multiple inventory sources for the same channel and identity."
        )

    op.drop_constraint(REVIEW_REASON_CONSTRAINT, "matching_reviews", type_="check")
    connection.execute(
        sa.text(
            "UPDATE matching_reviews SET reason = 'mapping_conflict' "
            "WHERE reason = 'source_unspecified'"
        )
    )
    op.create_check_constraint(
        REVIEW_REASON_CONSTRAINT,
        "matching_reviews",
        "reason IN ("
        + ", ".join(f"'{reason}'" for reason in REVIEW_REASONS if reason != "source_unspecified")
        + ")",
    )

    op.drop_index(NEW_INDEX, table_name="product_mappings")
    op.create_index(
        OLD_INDEX,
        "product_mappings",
        ["channel_id", "identity_key"],
        unique=True,
        postgresql_where=sa.text("status = 'confirmed'"),
        sqlite_where=sa.text("status = 'confirmed'"),
    )
