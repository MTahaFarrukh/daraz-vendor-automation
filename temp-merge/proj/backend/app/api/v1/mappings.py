from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require_admin
from app.core.errors import NotFoundError
from app.db.session import get_session
from app.models.enums import MappingStatus
from app.models.matching import MappingAuditLog, ProductMapping
from app.models.operations import AppUser
from app.schemas.matching import (
    CorrectMappingIn,
    DeactivateMappingIn,
    MappingAuditLogOut,
    ProductMappingListOut,
    ProductMappingOut,
    UpdateKeywordsAliasesIn,
)
from app.services.matching.service import (
    correct_mapping,
    deactivate_mapping,
    update_mapping_keywords_aliases,
)

router = APIRouter(tags=["mappings"])


def _mapping_out(mapping: ProductMapping) -> ProductMappingOut:
    inv_name = mapping.inventory_item.normalized_name if mapping.inventory_item else None
    return ProductMappingOut(
        id=mapping.id,
        channel_id=mapping.channel_id,
        identity_key=mapping.identity_key,
        daraz_title=mapping.daraz_title,
        title_normalized=mapping.title_normalized,
        daraz_sku=mapping.daraz_sku,
        color_family_raw=mapping.color_family_raw,
        color_family_normalized=mapping.color_family_normalized,
        variation_key=mapping.variation_key,
        variation_label=mapping.variation_label,
        inventory_item_id=mapping.inventory_item_id,
        inventory_item_name=inv_name,
        inventory_source_id=mapping.inventory_source_id,
        owner_id=mapping.owner_id,
        is_personal=mapping.is_personal,
        inventory_color_raw=mapping.inventory_color_raw,
        inventory_color_normalized=mapping.inventory_color_normalized,
        color_match_mode=mapping.color_match_mode.value,
        keywords=list(mapping.keywords or []),
        aliases=list(mapping.aliases or []),
        confidence=mapping.confidence,
        confidence_breakdown=dict(mapping.confidence_breakdown or {}),
        source=mapping.source.value,
        status=mapping.status.value,
        version=mapping.version,
        supersedes_id=mapping.supersedes_id,
        superseded_by_id=mapping.superseded_by_id,
        created_by=mapping.created_by,
        confirmed_by=mapping.confirmed_by,
        confirmed_at=mapping.confirmed_at,
        last_used_at=mapping.last_used_at,
        use_count=mapping.use_count,
        created_at=mapping.created_at,
        updated_at=mapping.updated_at,
    )


@router.get("/mappings", response_model=ProductMappingListOut)
async def list_mappings(
    _: Annotated[AppUser, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
    status: Annotated[MappingStatus | None, Query()] = None,
    q: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=300)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ProductMappingListOut:
    stmt = (
        select(ProductMapping)
        .options(selectinload(ProductMapping.inventory_item))
        .order_by(ProductMapping.updated_at.desc())
    )
    count_stmt = select(func.count()).select_from(ProductMapping)

    if status is not None:
        stmt = stmt.where(ProductMapping.status == status)
        count_stmt = count_stmt.where(ProductMapping.status == status)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        cond = or_(
            ProductMapping.daraz_title.ilike(pattern),
            ProductMapping.color_family_raw.ilike(pattern),
            ProductMapping.identity_key.ilike(pattern),
            ProductMapping.daraz_sku.ilike(pattern),
        )
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    total = int((await session.scalar(count_stmt)) or 0)
    rows = (await session.scalars(stmt.offset(offset).limit(limit))).all()
    return ProductMappingListOut(items=[_mapping_out(r) for r in rows], total=total)


@router.get("/mappings/{mapping_id}", response_model=ProductMappingOut)
async def get_mapping(
    mapping_id: UUID,
    _: Annotated[AppUser, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ProductMappingOut:
    mapping = await session.scalar(
        select(ProductMapping)
        .options(selectinload(ProductMapping.inventory_item))
        .where(ProductMapping.id == mapping_id)
    )
    if mapping is None:
        raise NotFoundError("Product mapping not found")
    return _mapping_out(mapping)


@router.get("/mappings/{mapping_id}/audit", response_model=list[MappingAuditLogOut])
async def get_mapping_audit(
    mapping_id: UUID,
    _: Annotated[AppUser, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[MappingAuditLogOut]:
    exists = await session.scalar(select(ProductMapping.id).where(ProductMapping.id == mapping_id))
    if exists is None:
        raise NotFoundError("Product mapping not found")
    rows = (
        await session.scalars(
            select(MappingAuditLog)
            .where(MappingAuditLog.mapping_id == mapping_id)
            .order_by(MappingAuditLog.created_at.desc())
        )
    ).all()
    return [MappingAuditLogOut.model_validate(r) for r in rows]


@router.post("/mappings/{mapping_id}/correct", response_model=ProductMappingOut)
async def correct_mapping_endpoint(
    mapping_id: UUID,
    payload: CorrectMappingIn,
    admin: Annotated[AppUser, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ProductMappingOut:
    new_mapping = await correct_mapping(
        session,
        mapping_id,
        inventory_item_id=payload.inventory_item_id,
        color_match_mode=payload.color_match_mode,
        actor_id=admin.username,
        reason=payload.reason,
        keywords=payload.keywords,
        aliases=payload.aliases,
    )
    reloaded = await session.scalar(
        select(ProductMapping)
        .options(selectinload(ProductMapping.inventory_item))
        .where(ProductMapping.id == new_mapping.id)
    )
    assert reloaded is not None
    return _mapping_out(reloaded)


@router.post("/mappings/{mapping_id}/keywords", response_model=ProductMappingOut)
async def update_mapping_keywords(
    mapping_id: UUID,
    payload: UpdateKeywordsAliasesIn,
    admin: Annotated[AppUser, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ProductMappingOut:
    mapping = await update_mapping_keywords_aliases(
        session,
        mapping_id,
        actor_id=admin.username,
        keywords=payload.keywords,
        aliases=payload.aliases,
        reason=payload.reason,
    )
    reloaded = await session.scalar(
        select(ProductMapping)
        .options(selectinload(ProductMapping.inventory_item))
        .where(ProductMapping.id == mapping.id)
    )
    assert reloaded is not None
    return _mapping_out(reloaded)


@router.post("/mappings/{mapping_id}/aliases", response_model=ProductMappingOut)
async def update_mapping_aliases(
    mapping_id: UUID,
    payload: UpdateKeywordsAliasesIn,
    admin: Annotated[AppUser, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ProductMappingOut:
    mapping = await update_mapping_keywords_aliases(
        session,
        mapping_id,
        actor_id=admin.username,
        keywords=payload.keywords,
        aliases=payload.aliases,
        reason=payload.reason,
    )
    reloaded = await session.scalar(
        select(ProductMapping)
        .options(selectinload(ProductMapping.inventory_item))
        .where(ProductMapping.id == mapping.id)
    )
    assert reloaded is not None
    return _mapping_out(reloaded)


@router.post("/mappings/{mapping_id}/deactivate", response_model=ProductMappingOut)
async def deactivate_mapping_endpoint(
    mapping_id: UUID,
    payload: DeactivateMappingIn,
    admin: Annotated[AppUser, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ProductMappingOut:
    mapping = await deactivate_mapping(
        session,
        mapping_id,
        actor_id=admin.username,
        reason=payload.reason,
    )
    reloaded = await session.scalar(
        select(ProductMapping)
        .options(selectinload(ProductMapping.inventory_item))
        .where(ProductMapping.id == mapping.id)
    )
    assert reloaded is not None
    return _mapping_out(reloaded)


@router.get("/audit/mappings", response_model=list[MappingAuditLogOut])
async def list_mapping_audit_logs(
    _: Annotated[AppUser, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=300)] = 100,
) -> list[MappingAuditLogOut]:
    rows = (
        await session.scalars(
            select(MappingAuditLog).order_by(MappingAuditLog.created_at.desc()).limit(limit)
        )
    ).all()
    return [MappingAuditLogOut.model_validate(r) for r in rows]
