import asyncio
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://daraz:daraz_local_only@127.0.0.1:55432/daraz_vendor_test",
)
FIXTURE_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "sheets"
DARAZ_FIXTURE_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "daraz"

os.environ.setdefault("DATABASE_URL", TEST_DATABASE_URL)
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("SESSION_SECRET", "test-session-secret-" + "x" * 32)
os.environ.setdefault("TOKEN_ENCRYPTION_KEY", "test-token-encryption-key-" + "y" * 32)
os.environ.setdefault("API_INTERNAL_TOKEN", "test-internal-token")
os.environ.setdefault("SHEETS_DATA_MODE", "fixtures")
os.environ.setdefault("SHEETS_FIXTURE_DIR", str(FIXTURE_DIR))
os.environ.setdefault("DARAZ_DATA_MODE", "fixtures")
os.environ.setdefault("DARAZ_FIXTURE_DIR", str(DARAZ_FIXTURE_DIR))
os.environ.setdefault("CORS_ORIGINS", "http://localhost:3000")
os.environ.setdefault("COOKIE_SECURE", "false")

from app.core.config import AppEnvironment, DarazDataMode, Settings, SheetsDataMode  # noqa: E402
from app.db.base import Base  # noqa: E402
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
    OrderStatusHistory,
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
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        await seed_reference_data(session)
        await session.commit()


async def _reset(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.execute(
            text(
                "TRUNCATE TABLE daraz_oauth_states, order_status_history, daraz_order_items, "
                "daraz_orders, daraz_sync_runs, daraz_channels, job_runs, audit_logs, "
                "inventory_stock_levels, inventory_aliases, "
                "inventory_items, inventory_sync_runs RESTART IDENTITY CASCADE"
            )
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
