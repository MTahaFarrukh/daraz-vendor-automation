from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require_admin
from app.core.errors import NotFoundError
from app.db.session import get_session
from app.models.daraz import DarazOrderItem
from app.models.enums import MatchingReviewReason, MatchingReviewStatus
from app.models.matching import MatchingReview, ProductMapping
from app.models.operations import AppUser
from app.schemas.matching import (
    DismissMatchingReviewIn,
    EvaluateMatchingOut,
    MatchingCandidateOut,
    MatchingReviewListOut,
    MatchingReviewOut,
    ProductMappingOut,
    ResolveMatchingReviewIn,
    ResolveReviewOut,
)
from app.services.matching.service import (
    confirm_review,
    dismiss_review,
    evaluate_unmatched_items,
)

router = APIRouter(prefix="/matching", tags=["matching"])


def _review_out(review: MatchingReview) -> MatchingReviewOut:
    item = review.order_item
    order = item.order
    raw_candidates: list[dict[str, Any]] = (
        review.candidate_snapshot if isinstance(review.candidate_snapshot, list) else []
    )
    candidates: list[MatchingCandidateOut] = []
    for raw in raw_candidates:
        if isinstance(raw, dict):
            candidates.append(MatchingCandidateOut.model_validate(raw))
    return MatchingReviewOut(
        id=review.id,
        order_item_id=review.order_item_id,
        order_id=order.id,
        platform_order_id=order.platform_order_id,
        channel_id=item.channel_id,
        title=item.title,
        requested_quantity=item.qty,
        seller_sku=item.seller_sku,
        variation_key=item.variation_key,
        color_family_raw=item.color_family_raw,
        color_family_normalized=item.color_family_normalized,
        color_extraction_status=item.color_extraction_status.value,
        match_status=item.match_status.value,
        reason=review.reason.value,
        status=review.status.value,
        candidates=candidates,
        resolution_mapping_id=review.resolution_mapping_id,
        resolved_by=review.resolved_by,
        resolution_notes=review.resolution_notes,
        created_at=review.created_at,
        resolved_at=review.resolved_at,
    )


def _mapping_out(mapping: ProductMapping, item_name: str | None = None) -> ProductMappingOut:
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
        inventory_item_name=item_name,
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


@router.get("/reviews", response_model=MatchingReviewListOut)
async def list_matching_reviews(
    _: Annotated[AppUser, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
    status: Annotated[MatchingReviewStatus | None, Query()] = MatchingReviewStatus.OPEN,
    reason: Annotated[MatchingReviewReason | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=300)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> MatchingReviewListOut:
    stmt = (
        select(MatchingReview)
        .options(selectinload(MatchingReview.order_item).selectinload(DarazOrderItem.order))
        .order_by(MatchingReview.created_at.desc())
    )
    count_stmt = select(func.count()).select_from(MatchingReview)
    if status is not None:
        stmt = stmt.where(MatchingReview.status == status)
        count_stmt = count_stmt.where(MatchingReview.status == status)
    if reason is not None:
        stmt = stmt.where(MatchingReview.reason == reason)
        count_stmt = count_stmt.where(MatchingReview.reason == reason)

    total = int((await session.scalar(count_stmt)) or 0)
    rows = (await session.scalars(stmt.offset(offset).limit(limit))).all()
    return MatchingReviewListOut(items=[_review_out(r) for r in rows], total=total)


@router.get("/reviews/{review_id}", response_model=MatchingReviewOut)
async def get_matching_review(
    review_id: UUID,
    _: Annotated[AppUser, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> MatchingReviewOut:
    review = await session.scalar(
        select(MatchingReview)
        .options(selectinload(MatchingReview.order_item).selectinload(DarazOrderItem.order))
        .where(MatchingReview.id == review_id)
    )
    if review is None:
        raise NotFoundError("Matching review not found")
    return _review_out(review)


@router.post("/reviews/{review_id}/resolve", response_model=ResolveReviewOut)
async def resolve_matching_review(
    review_id: UUID,
    payload: ResolveMatchingReviewIn,
    admin: Annotated[AppUser, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ResolveReviewOut:
    review, mapping = await confirm_review(
        session,
        review_id,
        inventory_item_id=payload.inventory_item_id,
        inventory_source_id=payload.inventory_source_id,
        color_match_mode=payload.color_match_mode,
        actor_id=admin.username,
        reason=payload.reason,
        notes=payload.notes,
        keywords=payload.keywords,
        aliases=payload.aliases,
        save_inventory_alias=payload.save_inventory_alias,
    )
    reloaded = await session.scalar(
        select(MatchingReview)
        .options(selectinload(MatchingReview.order_item).selectinload(DarazOrderItem.order))
        .where(MatchingReview.id == review.id)
    )
    assert reloaded is not None
    mapping_out: ProductMappingOut | None = None
    if mapping is not None:
        reloaded_mapping = await session.scalar(
            select(ProductMapping)
            .options(selectinload(ProductMapping.inventory_item))
            .where(ProductMapping.id == mapping.id)
        )
        if reloaded_mapping is not None:
            inv_name = (
                reloaded_mapping.inventory_item.normalized_name
                if reloaded_mapping.inventory_item
                else None
            )
            mapping_out = _mapping_out(reloaded_mapping, item_name=inv_name)
    return ResolveReviewOut(review=_review_out(reloaded), mapping=mapping_out)


@router.post("/reviews/{review_id}/dismiss", response_model=MatchingReviewOut)
async def dismiss_matching_review(
    review_id: UUID,
    payload: DismissMatchingReviewIn,
    admin: Annotated[AppUser, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> MatchingReviewOut:
    review = await dismiss_review(
        session,
        review_id,
        actor_id=admin.username,
        notes=payload.notes,
    )
    reloaded = await session.scalar(
        select(MatchingReview)
        .options(selectinload(MatchingReview.order_item).selectinload(DarazOrderItem.order))
        .where(MatchingReview.id == review.id)
    )
    assert reloaded is not None
    return _review_out(reloaded)


@router.post("/evaluate", response_model=EvaluateMatchingOut)
async def run_matching_evaluation(
    _: Annotated[AppUser, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
    channel_id: Annotated[UUID | None, Query()] = None,
    inventory_source_id: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> EvaluateMatchingOut:
    stats = await evaluate_unmatched_items(
        session,
        channel_id=channel_id,
        inventory_source_id=inventory_source_id,
        limit=limit,
    )
    return EvaluateMatchingOut(**stats)
