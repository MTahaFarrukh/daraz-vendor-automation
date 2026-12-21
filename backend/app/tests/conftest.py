import asyncio
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.dialects.postgresql.asyncpg import PGDialect_asyncpg
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

LOCAL_TEST_HOSTS = {"127.0.0.1", "localhost", "::1"}
TEST_DATABASE_NAME_PREFIX = "daraz_vendor_test"


def validate_test_database_url(value: str | None) -> str:
    if value is None or not value.strip():
        raise pytest.UsageError(
            "TEST_DATABASE_URL is required. Refusing to run destructive tests without an "
            "explicit isolated PostgreSQL test database."
        )

    url = value.strip()
    try:
        parsed = make_url(url)
    except (ArgumentError, TypeError, ValueError) as exc:
        raise pytest.UsageError("TEST_DATABASE_URL is malformed.") from exc

    if parsed.drivername != "postgresql+asyncpg":
        raise pytest.UsageError("TEST_DATABASE_URL must use the postgresql+asyncpg URL scheme.")

    try:
        args, connect_args = PGDialect_asyncpg().create_connect_args(parsed)
    except (ArgumentError, TypeError, ValueError) as exc:
        raise pytest.UsageError(
            "TEST_DATABASE_URL is malformed or has invalid connection settings."
        ) from exc

    if args:
        raise pytest.UsageError("TEST_DATABASE_URL cannot contain positional connection arguments.")

    effective_host = connect_args.get("host")
    if isinstance(effective_host, str):
        hostname = effective_host.lower()
        if "supabase.co" in hostname or "supabase.com" in hostname:
            raise pytest.UsageError(
                "TEST_DATABASE_URL cannot point to Supabase. Use an isolated local test database."
            )
    else:
        hostname = ""
    if hostname not in LOCAL_TEST_HOSTS:
        raise pytest.UsageError(
            "TEST_DATABASE_URL must resolve to a local test database host "
            "(127.0.0.1, localhost, or ::1); remote/shared hosts, multi-host, and socket hosts "
            "are forbidden."
        )

    effective_port = connect_args.get("port", 5432)
    if (
        isinstance(effective_port, bool)
        or not isinstance(effective_port, int)
        or not 1 <= effective_port <= 65535
    ):
        raise pytest.UsageError("TEST_DATABASE_URL must resolve to a valid local PostgreSQL port.")

    database_name = connect_args.get("database")
    if not isinstance(database_name, str):
        database_name = ""
    database_name = database_name.strip()
    if (
        not database_name
        or database_name != TEST_DATABASE_NAME_PREFIX
        and not database_name.startswith(f"{TEST_DATABASE_NAME_PREFIX}_")
    ):
        raise pytest.UsageError(
            "TEST_DATABASE_URL must use a dedicated database named daraz_vendor_test "
            "(or daraz_vendor_test_<suffix>)."
        )

    if parsed.query:
        raise pytest.UsageError(
            "TEST_DATABASE_URL query parameters are forbidden; connection options must not "
            "override the validated local destination."
        )

    allowed_connect_args = {"host", "database", "user", "password", "port"}
    unexpected_args = set(connect_args) - allowed_connect_args
    if unexpected_args:
        raise pytest.UsageError("TEST_DATABASE_URL contains unexpected connection options.")

    return url


TEST_DATABASE_URL = validate_test_database_url(os.environ.get("TEST_DATABASE_URL"))

# Force application configuration used by test fixtures and API dependencies onto
# the already validated test database. An existing DATABASE_URL cannot override it.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL

FIXTURE_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "sheets"
DARAZ_FIXTURE_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "daraz"

os.environ["APP_ENV"] = "test"
os.environ.setdefault("SESSION_SECRET", "test-session-secret-" + "x" * 32)
os.environ.setdefault("TOKEN_ENCRYPTION_KEY", "test-token-encryption-key-" + "y" * 32)
os.environ.setdefault("API_INTERNAL_TOKEN", "test-internal-token")
os.environ.update(
    SHEETS_DATA_MODE="fixtures",
    SHEETS_FIXTURE_DIR=str(FIXTURE_DIR),
    DARAZ_DATA_MODE="fixtures",
    DARAZ_FIXTURE_DIR=str(DARAZ_FIXTURE_DIR),
    WHATSAPP_SERVICE_URL="",
    WHATSAPP_INTERNAL_TOKEN="",
    WHATSAPP_DRY_RUN="true",
)
os.environ.setdefault("CORS_ORIGINS", "http://localhost:3000")
os.environ.setdefault("COOKIE_SECURE", "false")

from app.core.config import AppEnvironment, DarazDataMode, Settings, SheetsDataMode  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.guards import GUARD_STATEMENTS_UP, STOCK_GUARD_UP  # noqa: E402
from app.models import (  # noqa: E402,F401
    AppSetting,
    AppUser,
    AuditLog,
    DarazChannel,
    DarazOAuthState,
    DarazOrder,
    DarazOrderItem,
    DarazSyncRun,
    InventoryAlias,
    InventoryItem,
    InventorySource,
    InventoryStockLevel,
    InventorySyncRun,
    JobRun,
    MappingAuditLog,
    MatchingReview,
    OrderStatusHistory,
    ProductMapping,
    SourceSelectionLearning,
    Vendor,
)
from app.services.daraz.client import FixtureDarazClient  # noqa: E402
from app.services.daraz.sync import DarazOrderSyncService  # noqa: E402
from app.services.reference_data import seed_reference_data  # noqa: E402
from app.services.sheets.fixture import FixtureSheetsReader  # noqa: E402
from app.services.sheets.sync import InventorySyncService  # noqa: E402


async def _prepare(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
        # Install the same DB-level financial guards that the Alembic migration installs.
        for statement in (*GUARD_STATEMENTS_UP, *STOCK_GUARD_UP):
            await connection.execute(text(statement))
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        await seed_reference_data(session)
        await session.commit()


async def _reset(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        # The append-only guard also blocks TRUNCATE; lift it only for this test-reset.
        await connection.execute(
            text("ALTER TABLE ledger_entries DISABLE TRIGGER trg_ledger_entries_no_truncate")
        )
        await connection.execute(
            text(
                "TRUNCATE TABLE stock_reflected_allocations, stock_reconciliation_events, "
                "stock_pool_states, whatsapp_messages, sourcing_responses, ledger_entries, "
                "order_item_allocations, sourcing_requests, "
                "source_selection_learning, matching_reviews, mapping_audit_logs, product_mappings, "
                "daraz_oauth_states, app_users, app_settings, order_status_history, daraz_order_items, "
                "daraz_orders, daraz_sync_runs, daraz_channels, job_runs, audit_logs, "
                "inventory_stock_levels, inventory_aliases, "
                "inventory_items, inventory_sync_runs RESTART IDENTITY CASCADE"
            )
        )
        await connection.execute(
            text("ALTER TABLE ledger_entries ENABLE TRIGGER trg_ledger_entries_no_truncate")
        )
        # Tests may create throwaway vendors/sources; keep only the seeded reference rows.
        await connection.execute(
            text("DELETE FROM inventory_sources WHERE key NOT IN ('sarlz', 'evo_mtf')")
        )
        await connection.execute(
            text("DELETE FROM vendors WHERE code NOT IN ('SARLZ', 'EVO', 'MTF')")
        )
        await connection.execute(
            text("UPDATE inventory_sources SET last_sync_run_id = NULL, schema_signature = NULL")
        )


@pytest.fixture(scope="session")
def engine() -> Iterator[AsyncEngine]:
    async_engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    asyncio.run(_prepare(async_engine))
    yield async_engine
    asyncio.run(async_engine.dispose())


@pytest.fixture(autouse=True)
def reset_database(engine: AsyncEngine) -> None:
    asyncio.run(_reset(engine))


@pytest.fixture()
def session_factory(
    engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture()
def test_settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env=AppEnvironment.TEST,
        database_url=TEST_DATABASE_URL,
        session_secret="test-session-secret-" + "x" * 32,
        token_encryption_key="test-token-encryption-key-" + "y" * 32,
        sheets_data_mode=SheetsDataMode.FIXTURES,
        sheets_fixture_dir=FIXTURE_DIR,
        daraz_data_mode=DarazDataMode.FIXTURES,
        daraz_fixture_dir=DARAZ_FIXTURE_DIR,
    )


@pytest.fixture()
def fixture_reader() -> FixtureSheetsReader:
    return FixtureSheetsReader(FIXTURE_DIR)


@pytest.fixture()
def sync_service(
    fixture_reader: FixtureSheetsReader,
    session_factory: async_sessionmaker[AsyncSession],
    test_settings: Settings,
) -> InventorySyncService:
    return InventorySyncService(fixture_reader, session_factory, test_settings)


@pytest.fixture()
def daraz_fixture_client() -> FixtureDarazClient:
    return FixtureDarazClient(DARAZ_FIXTURE_DIR)


@pytest.fixture()
def daraz_sync_service(
    daraz_fixture_client: FixtureDarazClient,
    session_factory: async_sessionmaker[AsyncSession],
    test_settings: Settings,
) -> DarazOrderSyncService:
    return DarazOrderSyncService(daraz_fixture_client, session_factory, test_settings)
