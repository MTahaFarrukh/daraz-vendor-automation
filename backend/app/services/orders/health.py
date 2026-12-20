"""Short, actionable integration alerts for the dashboard (no secrets, no raw errors)."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.daraz import DarazChannel, DarazSyncRun
from app.models.enums import DarazChannelStatus, SyncRunStatus
from app.models.inventory import InventorySource, InventorySyncRun
from app.services.whatsapp.client import WhatsAppClient


async def integration_alerts(
    session: AsyncSession, settings: Settings, client: WhatsAppClient | None
) -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = []

    def add(area: str, severity: str, message: str, href: str) -> None:
        alerts.append({"area": area, "severity": severity, "message": message, "href": href})

    channels = (
        await session.scalars(select(DarazChannel).where(DarazChannel.active.is_(True)))
    ).all()
    if not channels:
        add("Daraz", "warning", "No Daraz store is connected yet", "/integrations/daraz")
    now = datetime.now(UTC)
    for ch in channels:
        if ch.status is not DarazChannelStatus.ACTIVE:
            add(
                "Daraz",
                "error",
                f"{ch.name}: connection needs attention ({ch.status.value})",
                "/integrations/daraz",
            )
        elif ch.refresh_expires_at is not None and ch.refresh_expires_at < now:
            add(
                "Daraz",
                "error",
                f"{ch.name}: authorization expired. Reconnect Daraz",
                "/integrations/daraz",
            )
        last = await session.scalar(
            select(DarazSyncRun)
            .where(DarazSyncRun.channel_id == ch.id)
            .order_by(DarazSyncRun.started_at.desc())
            .limit(1)
        )
        if last is not None and last.status is SyncRunStatus.FAILED:
            add("Daraz", "error", f"{ch.name}: the last order sync failed", "/integrations/daraz")

    for src in (
        await session.scalars(select(InventorySource).where(InventorySource.active.is_(True)))
    ).all():
        run = await session.scalar(
            select(InventorySyncRun)
            .where(InventorySyncRun.source_id == src.id)
            .order_by(InventorySyncRun.started_at.desc())
            .limit(1)
        )
        if run is None:
            add(
                "Google Sheets",
                "warning",
                f"{src.name} has never been synced",
                "/integrations/sheets",
            )
        elif run.status is SyncRunStatus.FAILED:
            add(
                "Google Sheets",
                "error",
                f"{src.name}: the last sync failed",
                "/integrations/sheets",
            )

    if client is None:
        add("WhatsApp", "warning", "The WhatsApp service is not configured", "/whatsapp")
    else:
        status = await client.status()
        if not status.get("reachable"):
            add("WhatsApp", "error", "The WhatsApp service is not reachable", "/whatsapp")
        elif not status.get("connected"):
            add("WhatsApp", "error", "WhatsApp is not connected. Pair the phone again", "/whatsapp")
    return alerts
