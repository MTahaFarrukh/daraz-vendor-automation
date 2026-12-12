from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import SourceKey, VendorCode
from app.models.inventory import InventorySource
from app.models.vendor import Vendor
from app.services.sheets.config import (
    EVO_MTF_SOURCE_CONFIG,
    HEADER_DETECTION_CONFIG,
    SARLZ_SOURCE_CONFIG,
    SOURCE_COLUMN_MAPS,
    SourceConfig,
)

SARLZ_VENDOR_ID = UUID("11111111-1111-4111-8111-111111111111")
EVO_VENDOR_ID = UUID("22222222-2222-4222-8222-222222222222")
MTF_VENDOR_ID = UUID("33333333-3333-4333-8333-333333333333")

SARLZ_SOURCE_ID = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
EVO_MTF_SOURCE_ID = UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")

VENDOR_REFERENCE = (
    {
        "id": SARLZ_VENDOR_ID,
        "code": VendorCode.SARLZ.value,
        "name": "SARLZ",
        "is_personal": False,
    },
    {
        "id": EVO_VENDOR_ID,
        "code": VendorCode.EVO.value,
        "name": "EVO",
        "is_personal": False,
    },
    {
        "id": MTF_VENDOR_ID,
        "code": VendorCode.MTF.value,
        "name": "Taha (Personal MTF)",
        "is_personal": True,
    },
)


def _source_payload(
    config: SourceConfig,
    source_id: UUID,
    default_owner_id: UUID | None,
) -> dict[str, object]:
    return {
        "id": source_id,
        "key": config.key,
        "name": config.name,
        "spreadsheet_id_env_ref": config.spreadsheet_id_env_ref,
        "tab_name": config.tab_name,
        "header_detection": HEADER_DETECTION_CONFIG,
        "column_map": SOURCE_COLUMN_MAPS[config.key],
        "category_headings": list(config.category_headings),
        "default_owner_id": default_owner_id,
        "read_only": True,
        "active": True,
    }


async def seed_reference_data(session: AsyncSession) -> None:
    vendors_by_code: dict[str, Vendor] = {}
    for payload in VENDOR_REFERENCE:
        vendor = await session.scalar(select(Vendor).where(Vendor.code == str(payload["code"])))
        if vendor is None:
            vendor = Vendor(**payload)
            session.add(vendor)
        else:
            vendor.name = str(payload["name"])
            vendor.is_personal = bool(payload["is_personal"])
            vendor.active = True
        vendors_by_code[vendor.code] = vendor

    source_payloads = (
        _source_payload(SARLZ_SOURCE_CONFIG, SARLZ_SOURCE_ID, SARLZ_VENDOR_ID),
        _source_payload(EVO_MTF_SOURCE_CONFIG, EVO_MTF_SOURCE_ID, None),
    )
    for payload in source_payloads:
        source = await session.scalar(
            select(InventorySource).where(InventorySource.key == str(payload["key"]))
        )
        if source is None:
            session.add(InventorySource(**payload))
        else:
            for key, value in payload.items():
                if key != "id":
                    setattr(source, key, value)
            source.read_only = True
            source.active = True

    if set(vendors_by_code) != {
        VendorCode.SARLZ.value,
        VendorCode.EVO.value,
        VendorCode.MTF.value,
    }:
        raise RuntimeError("Reference vendor seeding failed")
    if set(SOURCE_COLUMN_MAPS) != {SourceKey.SARLZ.value, SourceKey.EVO_MTF.value}:
        raise RuntimeError("Reference source seeding failed")
