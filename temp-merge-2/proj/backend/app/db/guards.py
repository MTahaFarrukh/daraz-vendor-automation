"""PostgreSQL triggers that enforce financial-history safety rules in the database.

Shared by the Alembic migration and the test-database bootstrap so tests exercise the
exact same guards that run in production.
"""

GUARD_STATEMENTS_UP: tuple[str, ...] = (
    """
    CREATE OR REPLACE FUNCTION ledger_entries_append_only() RETURNS trigger AS $$
    BEGIN
        RAISE EXCEPTION
            'ledger_entries is append-only (% rejected); post a linked reversal entry instead',
            TG_OP USING ERRCODE = 'integrity_constraint_violation';
    END;
    $$ LANGUAGE plpgsql
    """,
    """
    CREATE TRIGGER trg_ledger_entries_no_update_delete
    BEFORE UPDATE OR DELETE ON ledger_entries
    FOR EACH ROW EXECUTE FUNCTION ledger_entries_append_only()
    """,
    """
    CREATE TRIGGER trg_ledger_entries_no_truncate
    BEFORE TRUNCATE ON ledger_entries
    FOR EACH STATEMENT EXECUTE FUNCTION ledger_entries_append_only()
    """,
    """
    CREATE OR REPLACE FUNCTION ledger_entries_block_personal_vendor() RETURNS trigger AS $$
    DECLARE v_personal boolean;
    BEGIN
        SELECT is_personal INTO v_personal FROM vendors WHERE id = NEW.vendor_id;
        IF v_personal THEN
            RAISE EXCEPTION
                'personal inventory vendors (e.g. MTF) can never have ledger entries'
                USING ERRCODE = 'integrity_constraint_violation';
        END IF;
        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql
    """,
    """
    CREATE TRIGGER trg_ledger_entries_no_personal_vendor
    BEFORE INSERT ON ledger_entries
    FOR EACH ROW EXECUTE FUNCTION ledger_entries_block_personal_vendor()
    """,
    """
    CREATE OR REPLACE FUNCTION allocations_immutable_snapshot() RETURNS trigger AS $$
    BEGIN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'order_item_allocations rows cannot be deleted; reverse them instead'
                USING ERRCODE = 'integrity_constraint_violation';
        END IF;
        IF OLD.status = 'reversed' THEN
            RAISE EXCEPTION 'a reversed allocation can no longer be modified'
                USING ERRCODE = 'integrity_constraint_violation';
        END IF;
        IF NEW.order_id IS DISTINCT FROM OLD.order_id
           OR NEW.order_item_id IS DISTINCT FROM OLD.order_item_id
           OR NEW.kind IS DISTINCT FROM OLD.kind
           OR NEW.inventory_item_id IS DISTINCT FROM OLD.inventory_item_id
           OR NEW.inventory_source_id IS DISTINCT FROM OLD.inventory_source_id
           OR NEW.vendor_id IS DISTINCT FROM OLD.vendor_id
           OR NEW.is_personal IS DISTINCT FROM OLD.is_personal
           OR NEW.qty IS DISTINCT FROM OLD.qty
           OR NEW.unit_vendor_price IS DISTINCT FROM OLD.unit_vendor_price
           OR NEW.payable_amount IS DISTINCT FROM OLD.payable_amount
           OR NEW.currency IS DISTINCT FROM OLD.currency
           OR NEW.product_snapshot IS DISTINCT FROM OLD.product_snapshot
           OR NEW.created_by IS DISTINCT FROM OLD.created_by
           OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION 'allocation quantity, price and snapshot are immutable'
                USING ERRCODE = 'integrity_constraint_violation';
        END IF;
        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql
    """,
    """
    CREATE TRIGGER trg_allocations_immutable
    BEFORE UPDATE OR DELETE ON order_item_allocations
    FOR EACH ROW EXECUTE FUNCTION allocations_immutable_snapshot()
    """,
)

STOCK_GUARD_UP: tuple[str, ...] = (
    """
    CREATE OR REPLACE FUNCTION stock_history_append_only() RETURNS trigger AS $$
    BEGIN
        RAISE EXCEPTION
            '% is append-only (% rejected); record a new reconciliation decision instead',
            TG_TABLE_NAME, TG_OP USING ERRCODE = 'integrity_constraint_violation';
    END;
    $$ LANGUAGE plpgsql
    """,
    """
    CREATE TRIGGER trg_stock_events_append_only
    BEFORE UPDATE OR DELETE ON stock_reconciliation_events
    FOR EACH ROW EXECUTE FUNCTION stock_history_append_only()
    """,
    """
    CREATE TRIGGER trg_stock_reflected_append_only
    BEFORE UPDATE OR DELETE ON stock_reflected_allocations
    FOR EACH ROW EXECUTE FUNCTION stock_history_append_only()
    """,
)

STOCK_GUARD_DOWN: tuple[str, ...] = (
    "DROP TRIGGER IF EXISTS trg_stock_reflected_append_only ON stock_reflected_allocations",
    "DROP TRIGGER IF EXISTS trg_stock_events_append_only ON stock_reconciliation_events",
    "DROP FUNCTION IF EXISTS stock_history_append_only()",
)

GUARD_STATEMENTS_DOWN: tuple[str, ...] = (
    "DROP TRIGGER IF EXISTS trg_allocations_immutable ON order_item_allocations",
    "DROP FUNCTION IF EXISTS allocations_immutable_snapshot()",
    "DROP TRIGGER IF EXISTS trg_ledger_entries_no_personal_vendor ON ledger_entries",
    "DROP FUNCTION IF EXISTS ledger_entries_block_personal_vendor()",
    "DROP TRIGGER IF EXISTS trg_ledger_entries_no_truncate ON ledger_entries",
    "DROP TRIGGER IF EXISTS trg_ledger_entries_no_update_delete ON ledger_entries",
    "DROP FUNCTION IF EXISTS ledger_entries_append_only()",
)
