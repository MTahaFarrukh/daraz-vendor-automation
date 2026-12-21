import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.core.config import Settings, SheetsDataMode
from app.core.errors import ApplicationError, ConfigurationError, ConflictError
from app.models.enums import SyncRunStatus
from app.models.inventory import (
    InventoryItem,
    InventorySource,
    InventoryStockLevel,
    InventorySyncRun,
)
from app.models.vendor import Vendor
from app.services.finance.stock import ensure_source_baselines
from app.services.sheets.config import SOURCE_SPECS, configured_tab, source_config_from_model
from app.services.sheets.factory import resolve_spreadsheet_id
from app.services.sheets.parser import ParsedWorkbook, ParseWarning, parse_workbook
from app.services.sheets.read_only import SheetReadRequest, SheetsReadOnlyAdapter

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SyncRunResult:
    id: UUID
    source_key: str
    source_name: str
    status: SyncRunStatus
    rows_read: int
    items_created: int
    items_updated: int
    items_deactivated: int
    category_rows_skipped: int
    warnings_count: int
    error_summary: str | None
    started_at: datetime
    finished_at: datetime | None


class InventorySyncService:
    def __init__(
        self,
        reader: SheetsReadOnlyAdapter,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
    ) -> None:
        self._reader = reader
        self._session_factory = session_factory
        self._settings = settings

    async def sync_all(self, triggered_by: str = "manual") -> list[SyncRunResult]:
        self._validate_source_configuration()
        async with self._session_factory() as session:
            sources = (
                await session.scalars(
                    select(InventorySource)
                    .where(InventorySource.active.is_(True))
                    .order_by(InventorySource.key)
                )
            ).all()
        if not sources:
            raise ConfigurationError(
                "Inventory sources are not seeded. Run python -m app.scripts.seed_reference_data."
            )
        found_keys = {source.key for source in sources}
        expected_keys = set(SOURCE_SPECS)
        if found_keys != expected_keys:
            missing = ", ".join(sorted(expected_keys - found_keys))
            raise ConfigurationError(
                f"Inventory source reference data is incomplete; missing: {missing}. "
                "Run python -m app.scripts.seed_reference_data."
            )
        results: list[SyncRunResult] = []
        for source in sources:
            results.append(await self._sync_source(source.id, triggered_by))
        return results

    def _validate_source_configuration(self) -> None:
        if self._settings.sheets_data_mode is SheetsDataMode.FIXTURES:
            return
        missing = []
        if not self._settings.google_service_account_file:
            missing.append("GOOGLE_SERVICE_ACCOUNT_FILE")
        if not self._settings.google_sheet_sarlz_spreadsheet_id:
            missing.append("GOOGLE_SHEET_SARLZ_SPREADSHEET_ID")
        if not self._settings.google_sheet_evomtf_spreadsheet_id:
            missing.append("GOOGLE_SHEET_EVOMTF_SPREADSHEET_ID")
        if missing:
            raise ConfigurationError(
                "Google Sheets is not configured. Missing: "
                + ", ".join(missing)
                + ". Configure the service-account JSON and both spreadsheet IDs; "
                "share each spreadsheet with the service-account email as Viewer."
            )

    async def _create_run(self, source_id: UUID) -> tuple[UUID, datetime, str, str]:
        async with self._session_factory() as session:
            source = await session.get(InventorySource, source_id)
            if source is None:
                raise ConfigurationError("Inventory source no longer exists")
            if not source.read_only:
                raise ConfigurationError(f"Inventory source {source.key} is not read-only")
            run = InventorySyncRun(source_id=source.id, status=SyncRunStatus.RUNNING)
            session.add(run)
            await session.flush()
            run_id = run.id
            started_at = run.started_at or datetime.now(UTC)
            source_key = source.key
            source_name = source.name
            await session.commit()
        return run_id, started_at, source_key, source_name

    async def _sync_source(self, source_id: UUID, triggered_by: str) -> SyncRunResult:
        run_id, started_at, source_key, source_name = await self._create_run(source_id)
        try:
            async with self._session_factory() as session:
                source = await self._load_source(session, source_id)
                config = source_config_from_model(source)
                spreadsheet_id = resolve_spreadsheet_id(self._settings, config)
                request = SheetReadRequest(
                    source_key=config.key,
                    spreadsheet_id=spreadsheet_id,
                    tab_name=configured_tab(source, self._settings),
                )
            values = await asyncio.to_thread(self._reader.read_values, request)
            parsed = parse_workbook(values, config)
        except Exception as exc:
            await self._mark_failed(run_id, exc)
            logger.error(
                "Inventory sync failed for source %s: %s",
                source_name,
                _safe_error(exc),
            )
            return SyncRunResult(
                id=run_id,
                source_key=source_key,
                source_name=source_name,
                status=SyncRunStatus.FAILED,
                rows_read=0,
                items_created=0,
                items_updated=0,
                items_deactivated=0,
                category_rows_skipped=0,
                warnings_count=0,
                error_summary=_safe_error(exc),
                started_at=started_at,
                finished_at=datetime.now(UTC),
            )

        try:
            async with self._session_factory() as session:
                run = await session.get(InventorySyncRun, run_id)
                locked_source = await session.get(InventorySource, source_id, with_for_update=True)
                if run is None:
                    raise ConfigurationError("Inventory sync run no longer exists")
                if locked_source is None or not locked_source.active:
                    raise ConfigurationError("Inventory source is no longer active")
                if locked_source.last_sync_run_id:
                    latest = await session.get(InventorySyncRun, locked_source.last_sync_run_id)
                    if latest is not None and latest.started_at > run.started_at:
                        raise ConflictError("A newer sheet import was already applied")
                result = await self._persist(session, run, locked_source, parsed)
                await session.commit()
        except Exception as exc:
            await self._mark_failed(run_id, exc)
            logger.error(
                "Inventory sync persistence failed for %s: %s", source_name, _safe_error(exc)
            )
            return SyncRunResult(
                id=run_id,
                source_key=source_key,
                source_name=source_name,
                status=SyncRunStatus.FAILED,
                rows_read=parsed.rows_read,
                items_created=0,
                items_updated=0,
                items_deactivated=0,
                category_rows_skipped=parsed.category_rows_skipped,
                warnings_count=len(parsed.warnings),
                error_summary=_safe_error(exc),
                started_at=started_at,
                finished_at=datetime.now(UTC),
            )

        logger.info(
            "Inventory sync %s completed for %s: created=%s updated=%s deactivated=%s warnings=%s",
            run_id,
            source_name,
            result.items_created,
            result.items_updated,
            result.items_deactivated,
            result.warnings_count,
        )
        return result

    async def _load_source(self, session: AsyncSession, source_id: UUID) -> InventorySource:
        source = await session.scalar(
            select(InventorySource)
            .where(InventorySource.id == source_id)
            .options(selectinload(InventorySource.default_owner))
        )
        if source is None:
            raise ConfigurationError("Inventory source no longer exists")
        return source

    async def _persist(
        self,
        session: AsyncSession,
        run: InventorySyncRun,
        source: InventorySource,
        parsed: ParsedWorkbook,
    ) -> SyncRunResult:
        config = parsed.source
        now = datetime.now(UTC)
        warnings: list[dict[str, Any]] = [warning.as_dict() for warning in parsed.warnings]
        if source.schema_signature and source.schema_signature != parsed.header_signature:
            warnings.append(
                ParseWarning(
                    code="schema_signature_changed",
                    message=(
                        "The source header layout changed since the previous sync. "
                        "Required headers were found, but the layout should be reviewed."
                    ),
                    row_number=parsed.header_row_number,
                ).as_dict()
            )

        vendors = (await session.scalars(select(Vendor))).all()
        vendor_ids = {vendor.code: vendor.id for vendor in vendors}
        missing_owners = {
            column.owner_code.value
            for column in config.quantity_columns
            if column.owner_code.value not in vendor_ids
        }
        if missing_owners:
            raise ConfigurationError(
                "Vendor reference data is incomplete for: " + ", ".join(sorted(missing_owners))
            )

        existing_items = (
            await session.scalars(
                select(InventoryItem)
                .where(InventoryItem.source_id == source.id)
                .order_by(InventoryItem.id)
                .with_for_update()
                .options(selectinload(InventoryItem.stock_levels))
            )
        ).all()
        items_by_key = {item.external_key: item for item in existing_items}
        seen_keys: set[str] = set()
        items_created = 0
        items_updated = 0

        distinct_owner_ids = {
            vendor_ids[column.owner_code.value] for column in config.quantity_columns
        }
        item_owner_id = next(iter(distinct_owner_ids)) if len(distinct_owner_ids) == 1 else None

        for parsed_row in parsed.rows:
            external_key = parsed_row.external_key
            if external_key in seen_keys:
                raise ConfigurationError(
                    f"Duplicate external key generated for source {source.key}: {external_key}"
                )
            seen_keys.add(external_key)
            item = items_by_key.get(external_key)
            if item is None:
                item = InventoryItem(
                    source_id=source.id,
                    external_key=external_key,
                    identity_fingerprint=parsed_row.fingerprint,
                    identity_status=parsed_row.identity_status,
                    source_row_number=parsed_row.source_row_number,
                    name=parsed_row.name,
                    normalized_name=parsed_row.normalized_name,
                    variation_text_raw=parsed_row.variation_text_raw,
                    variation_text_normalized=parsed_row.variation_text_normalized,
                    parsed_variations=parsed_row.parsed_variations,
                    color_values_raw=parsed_row.color_values_raw,
                    color_values_normalized=parsed_row.color_values_normalized,
                    category_path=parsed_row.category_path,
                    owner_id=item_owner_id,
                    purchase_rate=parsed_row.purchase_rate,
                    currency="PKR",
                    reported_total_quantity=parsed_row.reported_total_quantity,
                    total_quantity_validation=parsed_row.total_quantity_validation,
                    active=True,
                    raw_row=parsed_row.raw_row,
                    first_seen_sync_run_id=run.id,
                    last_seen_sync_run_id=run.id,
                    last_synced_at=now,
                    stock_levels=[],
                )
                session.add(item)
                items_by_key[external_key] = item
                items_created += 1
            else:
                item.identity_fingerprint = parsed_row.fingerprint
                item.identity_status = parsed_row.identity_status
                item.source_row_number = parsed_row.source_row_number
                item.name = parsed_row.name
                item.normalized_name = parsed_row.normalized_name
                item.variation_text_raw = parsed_row.variation_text_raw
                item.variation_text_normalized = parsed_row.variation_text_normalized
                item.parsed_variations = parsed_row.parsed_variations
                item.color_values_raw = parsed_row.color_values_raw
                item.color_values_normalized = parsed_row.color_values_normalized
                item.category_path = parsed_row.category_path
                item.owner_id = item_owner_id
                item.purchase_rate = parsed_row.purchase_rate
                item.reported_total_quantity = parsed_row.reported_total_quantity
                item.total_quantity_validation = parsed_row.total_quantity_validation
                item.active = True
                item.raw_row = parsed_row.raw_row
                item.last_seen_sync_run_id = run.id
                item.last_synced_at = now
                items_updated += 1

            await session.flush()
            existing_levels = {level.column_key: level for level in item.stock_levels}
            quantity_columns = {column.header: column for column in config.quantity_columns}
            for header, quantity in parsed_row.quantities.items():
                column = quantity_columns[header]
                owner_id = vendor_ids[column.owner_code.value]
                level = existing_levels.pop(header, None)
                if level is None:
                    level = InventoryStockLevel(
                        inventory_item_id=item.id,
                        column_key=header,
                        owner_id=owner_id,
                        qty=quantity,
                        sync_run_id=run.id,
                    )
                    session.add(level)
                else:
                    level.owner_id = owner_id
                    level.qty = quantity
                    level.sync_run_id = run.id
            for stale_level in existing_levels.values():
                await session.delete(stale_level)

        items_deactivated = 0
        for external_key, item in items_by_key.items():
            if external_key not in seen_keys and item.active:
                item.active = False
                items_deactivated += 1

        source.schema_signature = parsed.header_signature
        source.last_sync_run_id = run.id
        # Baselines for brand-new pools only; never touches reservations or accepted quantities.
        await ensure_source_baselines(
            session, source_id=source.id, source_key=source.key, sync_started_at=run.started_at
        )
        run.status = SyncRunStatus.SUCCEEDED
        run.finished_at = now
        run.rows_read = parsed.rows_read
        run.items_created = items_created
        run.items_updated = items_updated
        run.items_deactivated = items_deactivated
        run.category_rows_skipped = parsed.category_rows_skipped
        run.header_signature = parsed.header_signature
        run.warnings = warnings
        run.error_summary = None

        return SyncRunResult(
            id=run.id,
            source_key=source.key,
            source_name=source.name,
            status=run.status,
            rows_read=parsed.rows_read,
            items_created=items_created,
            items_updated=items_updated,
            items_deactivated=items_deactivated,
            category_rows_skipped=parsed.category_rows_skipped,
            warnings_count=len(warnings),
            error_summary=None,
            started_at=run.started_at,
            finished_at=run.finished_at,
        )

    async def _mark_failed(self, run_id: UUID, error: Exception) -> None:
        async with self._session_factory() as session:
            run = await session.get(InventorySyncRun, run_id)
            if run is None:
                return
            run.status = SyncRunStatus.FAILED
            run.finished_at = datetime.now(UTC)
            run.error_summary = _safe_error(error)[:1000]
            await session.commit()


def _safe_error(error: Exception) -> str:
    if isinstance(error, ApplicationError):
        return error.message
    return "Unexpected sync failure. Check server logs for the redacted error."
