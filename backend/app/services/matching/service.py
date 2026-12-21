from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.db.locks import transaction_lock
from app.models.daraz import DarazOrderItem
from app.models.enums import (
    ColorExtractionStatus,
    ColorMatchMode,
    IdentityStatus,
    MappingSource,
    MappingStatus,
    MatchingReviewReason,
    MatchingReviewStatus,
    OrderItemMatchStatus,
)
from app.models.inventory import InventoryAlias, InventoryItem, InventorySource
from app.models.matching import (
    MappingAuditLog,
    MatchingReview,
    ProductMapping,
    SourceSelectionLearning,
)
from app.services.audit import record_audit
from app.services.finance.stock import reserved_by_item, reserved_by_pool
from app.services.matching.candidates import (
    SOURCE_PRIORITY_RANK,
    CandidateMatch,
    has_variation_conflicts,
    score_candidates,
    variation_compatible,
)
from app.services.matching.identity import (
    build_daraz_identity_key,
    normalize_title,
    normalize_variation_value,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _build_candidate_snapshot(
    candidates: list[CandidateMatch],
) -> list[dict[str, Any]]:
    return [c.as_dict() for c in candidates]


def _mapping_snapshot(mapping: ProductMapping) -> dict[str, object]:
    return {
        "id": str(mapping.id),
        "channel_id": str(mapping.channel_id),
        "identity_key": mapping.identity_key,
        "daraz_title": mapping.daraz_title,
        "color_family_raw": mapping.color_family_raw,
        "color_family_normalized": mapping.color_family_normalized,
        "variation_key": mapping.variation_key,
        "inventory_item_id": str(mapping.inventory_item_id),
        "inventory_source_id": str(mapping.inventory_source_id),
        "owner_id": str(mapping.owner_id) if mapping.owner_id else None,
        "is_personal": mapping.is_personal,
        "inventory_color_raw": mapping.inventory_color_raw,
        "inventory_color_normalized": mapping.inventory_color_normalized,
        "color_match_mode": mapping.color_match_mode.value,
        "keywords": list(mapping.keywords or []),
        "aliases": list(mapping.aliases or []),
        "confidence": float(mapping.confidence),
        "source": mapping.source.value,
        "status": mapping.status.value,
        "version": mapping.version,
        "supersedes_id": str(mapping.supersedes_id) if mapping.supersedes_id else None,
        "superseded_by_id": str(mapping.superseded_by_id) if mapping.superseded_by_id else None,
    }


def _color_issue_reason(status: ColorExtractionStatus) -> MatchingReviewReason:
    if status == ColorExtractionStatus.AMBIGUOUS:
        return MatchingReviewReason.COLOR_AMBIGUOUS
    return MatchingReviewReason.MISSING_COLOR


def _validate_inventory_identity(inv_item: InventoryItem) -> None:
    if inv_item.identity_status == IdentityStatus.DUPLICATE_UNRESOLVED:
        raise ConflictError(
            "Duplicate inventory identities cannot be confirmed until resolved in inventory"
        )
    if inv_item.identity_status != IdentityStatus.NORMAL:
        raise ConflictError("Inventory identity requires review before it can be used in a mapping")
    if inv_item.source is None or not inv_item.source.active:
        raise ValidationError("Cannot map an item from an inactive inventory source")


def _validate_inventory_target(
    inv_item: InventoryItem,
    *,
    order_color_raw: str | None,
    order_color_norm: str | None,
    color_match_mode: ColorMatchMode,
    reason: str | None,
) -> tuple[str | None, str | None]:
    if not inv_item.active:
        raise ValidationError("Cannot match to an inactive inventory item")
    _validate_inventory_identity(inv_item)

    inv_colors_raw = list(inv_item.color_values_raw or [])
    inv_colors_norm = list(inv_item.color_values_normalized or [])

    if color_match_mode == ColorMatchMode.EXACT:
        if not order_color_norm or order_color_norm not in inv_colors_norm:
            raise ValidationError(
                f"Order Color Family '{order_color_raw}' does not match inventory colors {inv_colors_raw}. "
                "Select an inventory item with the same Color Family, or use manual_override with a reason."
            )
        idx = inv_colors_norm.index(order_color_norm)
        matched_raw = inv_colors_raw[idx] if idx < len(inv_colors_raw) else order_color_raw
        return matched_raw, order_color_norm

    if color_match_mode == ColorMatchMode.INVENTORY_COLOR_NOT_LISTED:
        if inv_colors_norm:
            raise ValidationError(
                "Inventory item already has listed colors; use exact or manual_override with a reason."
            )
        return None, None

    if color_match_mode == ColorMatchMode.MANUAL_OVERRIDE:
        if not reason or not reason.strip():
            raise ValidationError(
                "A non-empty reason is required when using manual_override color matching."
            )
        if inv_colors_norm:
            if order_color_norm not in inv_colors_norm:
                raise ValidationError("The inventory row lists a different Color Family")
            index = inv_colors_norm.index(order_color_norm)
            return inv_colors_raw[index], order_color_norm
        return None, None

    raise ValidationError(f"Unsupported color_match_mode: {color_match_mode}")


async def _load_active_inventory_items(session: AsyncSession) -> list[InventoryItem]:
    stmt = (
        select(InventoryItem)
        .options(
            selectinload(InventoryItem.aliases),
            selectinload(InventoryItem.source),
            selectinload(InventoryItem.owner),
            selectinload(InventoryItem.stock_levels),
        )
        .where(
            InventoryItem.active.is_(True),
            InventoryItem.source.has(InventorySource.active.is_(True)),
        )
    )
    return list((await session.scalars(stmt)).all())


async def _score_all_sources(
    session: AsyncSession,
    order_item: DarazOrderItem,
    inventory_items: list[InventoryItem],
) -> list[CandidateMatch]:
    identity_key = build_daraz_identity_key(order_item.title, order_item.variation_key)
    decision_rows = await session.execute(
        select(
            SourceSelectionLearning.inventory_source_id,
            func.count(SourceSelectionLearning.id),
        )
        .where(
            SourceSelectionLearning.channel_id == order_item.channel_id,
            SourceSelectionLearning.identity_key == identity_key,
            SourceSelectionLearning.decision.in_(("confirmed", "corrected")),
        )
        .group_by(SourceSelectionLearning.inventory_source_id)
    )
    decision_counts = {source_id: int(count) for source_id, count in decision_rows}
    reserved_totals = reserved_by_item(
        await reserved_by_pool(session, None, exclude_order_item_id=order_item.id)
    )

    candidates: list[CandidateMatch] = []
    sources_by_id = {item.source_id: item.source for item in inventory_items}
    for source_id, _source in sorted(
        sources_by_id.items(),
        key=lambda pair: (
            SOURCE_PRIORITY_RANK.get(pair[1].key, 2),
            pair[1].key,
        ),
    ):
        source_items = [item for item in inventory_items if item.source_id == source_id]
        candidates.extend(
            score_candidates(
                order_item,
                source_items,
                prior_source_decisions=decision_counts,
                reserved_qty=reserved_totals,
            )
        )

    candidates.sort(
        key=lambda candidate: (
            candidate.payable_eligible
            and candidate.stock_sufficient
            and not candidate.duplicate_inventory_identity
            and bool(candidate.confidence_breakdown["color_exact_match"])
            and bool(candidate.confidence_breakdown["variation_compatible"]),
            bool(candidate.confidence_breakdown["color_exact_match"]),
            bool(candidate.confidence_breakdown["variation_compatible"]),
            not candidate.duplicate_inventory_identity,
            -int(candidate.confidence_breakdown["source_priority"]),
            candidate.confidence,
        ),
        reverse=True,
    )
    recommended = next(
        (
            candidate
            for candidate in candidates
            if candidate.payable_eligible
            and candidate.stock_sufficient
            and not candidate.duplicate_inventory_identity
            and candidate.confidence_breakdown["color_exact_match"]
            and candidate.confidence_breakdown["variation_compatible"]
        ),
        None,
    )
    if recommended is not None:
        recommended.confidence_breakdown["source_recommended"] = True
    return candidates


async def _record_source_selection(
    session: AsyncSession,
    *,
    order_item: DarazOrderItem | None,
    mapping: ProductMapping | None,
    inventory_item: InventoryItem,
    actor_id: str,
    decision: str,
    reason: str | None,
    suggested_source_id: uuid.UUID | None = None,
) -> None:
    identity_key = (
        mapping.identity_key
        if mapping is not None
        else build_daraz_identity_key(order_item.title, order_item.variation_key)
        if order_item is not None
        else None
    )
    if identity_key is None:
        raise ValidationError("A source decision requires a mapping or order item identity")
    if order_item is not None:
        channel_id = order_item.channel_id
    elif mapping is not None:
        channel_id = mapping.channel_id
    else:
        raise ValidationError("A source decision requires a channel mapping")

    session.add(
        SourceSelectionLearning(
            channel_id=channel_id,
            identity_key=identity_key,
            inventory_source_id=inventory_item.source_id,
            inventory_item_id=inventory_item.id,
            mapping_id=mapping.id if mapping is not None else None,
            order_item_id=order_item.id if order_item is not None else None,
            suggested_source_id=suggested_source_id,
            decision=decision,
            selected_by=actor_id,
            reason=reason.strip() if reason and reason.strip() else None,
        )
    )
    if mapping is not None:
        session.add(
            MappingAuditLog(
                mapping_id=mapping.id,
                action="source_selected",
                actor_type="admin",
                actor_id=actor_id,
                before_state=None,
                after_state={
                    "inventory_source_id": str(inventory_item.source_id),
                    "inventory_item_id": str(inventory_item.id),
                    "order_item_id": str(order_item.id) if order_item is not None else None,
                    "suggested_source_id": (
                        str(suggested_source_id) if suggested_source_id is not None else None
                    ),
                    "decision": decision,
                },
                reason=reason.strip() if reason and reason.strip() else None,
            )
        )
    else:
        record_audit(
            session,
            actor=actor_id,
            action="matching_source.selected_manual_only",
            entity_type="daraz_order_item",
            entity_id=str(order_item.id) if order_item is not None else None,
            after_state={
                "inventory_source_id": str(inventory_item.source_id),
                "inventory_item_id": str(inventory_item.id),
                "decision": decision,
            },
        )


def _review_suggested_source_id(review: MatchingReview) -> uuid.UUID | None:
    candidates = review.candidate_snapshot
    if not isinstance(candidates, list):
        return None
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        breakdown = candidate.get("confidence_breakdown")
        source_id = candidate.get("source_id")
        if (
            isinstance(breakdown, dict)
            and breakdown.get("source_recommended") is True
            and isinstance(source_id, str)
        ):
            try:
                return uuid.UUID(source_id)
            except ValueError:
                return None
    return None


async def _open_or_update_review(
    session: AsyncSession,
    order_item: DarazOrderItem,
    reason: MatchingReviewReason,
    candidates: list[CandidateMatch],
) -> MatchingReview:
    stmt = select(MatchingReview).where(
        MatchingReview.order_item_id == order_item.id,
        MatchingReview.status == MatchingReviewStatus.OPEN,
    )
    existing = await session.scalar(stmt)
    snapshot = _build_candidate_snapshot(candidates)
    if existing is not None:
        existing.reason = reason
        existing.candidate_snapshot = snapshot
        return existing

    review = MatchingReview(
        order_item_id=order_item.id,
        reason=reason,
        candidate_snapshot=snapshot,
        status=MatchingReviewStatus.OPEN,
    )
    session.add(review)
    await session.flush()
    return review


async def _close_open_review_for_item(
    session: AsyncSession,
    order_item_id: uuid.UUID,
    *,
    mapping_id: uuid.UUID,
    resolved_by: str,
    notes: str,
) -> None:
    stmt = select(MatchingReview).where(
        MatchingReview.order_item_id == order_item_id,
        MatchingReview.status == MatchingReviewStatus.OPEN,
    )
    review = await session.scalar(stmt)
    if review is not None:
        review.status = MatchingReviewStatus.RESOLVED
        review.resolution_mapping_id = mapping_id
        review.resolved_by = resolved_by
        review.resolution_notes = notes
        review.resolved_at = _utcnow()


async def evaluate_order_item(
    session: AsyncSession,
    order_item: DarazOrderItem,
    *,
    inventory_source_id: uuid.UUID | None = None,
    inventory_items: list[InventoryItem] | None = None,
) -> OrderItemMatchStatus:
    """Evaluate a Daraz order item deterministically.

    Reuses ONLY previously confirmed exact product+variation+Color Family mappings
    in the explicitly supplied inventory source, pointing to active, non-duplicate
    inventory items. Without source context, the item always goes to manual review.
    Never auto-confirms fuzzy/AI candidates and never falls back across colors.
    """
    identity_key = build_daraz_identity_key(order_item.title, order_item.variation_key)

    if has_variation_conflicts(order_item.variation):
        inv_list = (
            inventory_items
            if inventory_items is not None
            else await _load_active_inventory_items(session)
        )
        candidates = await _score_all_sources(session, order_item, inv_list)
        await _open_or_update_review(
            session,
            order_item,
            MatchingReviewReason.VARIATION_AMBIGUOUS,
            candidates,
        )
        order_item.match_status = OrderItemMatchStatus.NEEDS_REVIEW
        order_item.matched_mapping_id = None
        return OrderItemMatchStatus.NEEDS_REVIEW

    # Missing or ambiguous Color Family must always go to manual review.
    if (
        order_item.color_extraction_status != ColorExtractionStatus.PRESENT
        or not order_item.color_family_normalized
        or not order_item.color_family_raw
    ):
        inv_list = (
            inventory_items
            if inventory_items is not None
            else await _load_active_inventory_items(session)
        )
        candidates = await _score_all_sources(session, order_item, inv_list)
        reason = _color_issue_reason(order_item.color_extraction_status)
        await _open_or_update_review(session, order_item, reason, candidates)
        order_item.match_status = OrderItemMatchStatus.NEEDS_REVIEW
        order_item.matched_mapping_id = None
        return OrderItemMatchStatus.NEEDS_REVIEW

    color_norm = order_item.color_family_normalized

    if inventory_source_id is None:
        inv_list = (
            inventory_items
            if inventory_items is not None
            else await _load_active_inventory_items(session)
        )
        candidates = await _score_all_sources(session, order_item, inv_list)
        await _open_or_update_review(
            session,
            order_item,
            MatchingReviewReason.SOURCE_UNSPECIFIED,
            candidates,
        )
        order_item.match_status = OrderItemMatchStatus.NEEDS_REVIEW
        order_item.matched_mapping_id = None
        return OrderItemMatchStatus.NEEDS_REVIEW

    source_exists = await session.scalar(
        select(InventorySource.id).where(
            InventorySource.id == inventory_source_id,
            InventorySource.active.is_(True),
        )
    )
    if source_exists is None:
        raise NotFoundError("Inventory source not found")

    # Check for an existing confirmed mapping for (channel_id, inventory_source_id, identity_key).
    confirmed_stmt = (
        select(ProductMapping)
        .options(
            selectinload(ProductMapping.inventory_item).selectinload(InventoryItem.source),
            selectinload(ProductMapping.inventory_item).selectinload(InventoryItem.stock_levels),
        )
        .where(
            ProductMapping.channel_id == order_item.channel_id,
            ProductMapping.inventory_source_id == inventory_source_id,
            ProductMapping.identity_key == identity_key,
            ProductMapping.status == MappingStatus.CONFIRMED,
        )
    )
    confirmed = await session.scalar(confirmed_stmt)
    if confirmed is not None:
        inv_item = confirmed.inventory_item
        color_ok = confirmed.color_family_normalized == color_norm
        source_ok = (
            inv_item is not None
            and confirmed.inventory_source_id == inventory_source_id
            and inv_item.source_id == inventory_source_id
            and inv_item.source is not None
            and inv_item.source.active
        )
        identity_ok = inv_item is not None and inv_item.identity_status == IdentityStatus.NORMAL
        inventory_color_ok = inv_item is not None and (
            confirmed.color_match_mode != ColorMatchMode.EXACT
            or color_norm in (inv_item.color_values_normalized or [])
        )
        reserved_totals = (
            reserved_by_item(
                await reserved_by_pool(session, [inv_item.id], exclude_order_item_id=order_item.id)
            )
            if inv_item is not None
            else {}
        )
        stock_sufficient = (
            inv_item is not None
            and max(
                sum(level.qty for level in inv_item.stock_levels)
                - reserved_totals.get(inv_item.id, 0),
                0,
            )
            >= order_item.qty
        )
        payable_eligible = inv_item is not None and inv_item.payable_eligible
        variation_ok = inv_item is not None and variation_compatible(order_item, inv_item)
        inv_ok = (
            source_ok
            and identity_ok
            and inv_item is not None
            and inv_item.active
            and payable_eligible
            and stock_sufficient
            and inventory_color_ok
            and variation_ok
        )

        if color_ok and inv_ok:
            confirmed.use_count += 1
            confirmed.last_used_at = _utcnow()
            order_item.match_status = OrderItemMatchStatus.MATCHED_CONFIRMED
            order_item.matched_mapping_id = confirmed.id
            await _close_open_review_for_item(
                session,
                order_item.id,
                mapping_id=confirmed.id,
                resolved_by="system",
                notes="Auto-matched via confirmed mapping",
            )
            return OrderItemMatchStatus.MATCHED_CONFIRMED

        inv_list = (
            inventory_items
            if inventory_items is not None
            else await _load_active_inventory_items(session)
        )
        candidates = await _score_all_sources(session, order_item, inv_list)
        if not color_ok or not inventory_color_ok:
            conflict_reason = MatchingReviewReason.COLOR_CONFLICT
        elif not variation_ok:
            conflict_reason = MatchingReviewReason.VARIATION_AMBIGUOUS
        elif not identity_ok or not source_ok:
            conflict_reason = MatchingReviewReason.MAPPING_CONFLICT
        elif not payable_eligible:
            conflict_reason = MatchingReviewReason.MISSING_RATE
        elif not stock_sufficient:
            conflict_reason = MatchingReviewReason.NO_MATCH
        else:
            conflict_reason = MatchingReviewReason.MAPPING_CONFLICT
        await _open_or_update_review(session, order_item, conflict_reason, candidates)
        order_item.match_status = OrderItemMatchStatus.NEEDS_REVIEW
        order_item.matched_mapping_id = None
        return OrderItemMatchStatus.NEEDS_REVIEW

    # Check if there is an explicit conflict mapping recorded for this identity.
    conflict_stmt = select(ProductMapping.id).where(
        ProductMapping.channel_id == order_item.channel_id,
        ProductMapping.inventory_source_id == inventory_source_id,
        ProductMapping.identity_key == identity_key,
        ProductMapping.status == MappingStatus.CONFLICT,
    )
    has_conflict = (await session.scalar(conflict_stmt)) is not None

    inv_list = (
        inventory_items
        if inventory_items is not None
        else await _load_active_inventory_items(session)
    )
    candidates = await _score_all_sources(session, order_item, inv_list)

    if has_conflict:
        reason = MatchingReviewReason.MAPPING_CONFLICT
    elif not candidates:
        reason = MatchingReviewReason.NO_MATCH
    elif candidates[0].duplicate_inventory_identity:
        reason = MatchingReviewReason.VARIATION_AMBIGUOUS
    elif not bool(candidates[0].confidence_breakdown.get("variation_compatible")):
        reason = MatchingReviewReason.VARIATION_AMBIGUOUS
    elif not bool(candidates[0].confidence_breakdown.get("color_exact_match")):
        reason = MatchingReviewReason.COLOR_CONFLICT
    else:
        reason = MatchingReviewReason.LOW_CONFIDENCE

    await _open_or_update_review(session, order_item, reason, candidates)
    order_item.match_status = OrderItemMatchStatus.NEEDS_REVIEW
    order_item.matched_mapping_id = None
    return OrderItemMatchStatus.NEEDS_REVIEW


async def evaluate_unmatched_items(
    session: AsyncSession,
    *,
    channel_id: uuid.UUID | None = None,
    inventory_source_id: uuid.UUID | None = None,
    limit: int = 200,
) -> dict[str, int]:
    async with transaction_lock(session, "matching:write"):
        if inventory_source_id is not None:
            source_exists = await session.scalar(
                select(InventorySource.id).where(InventorySource.id == inventory_source_id)
            )
            if source_exists is None:
                raise NotFoundError("Inventory source not found")

        stmt = (
            select(DarazOrderItem)
            .where(
                DarazOrderItem.match_status.in_(
                    [OrderItemMatchStatus.UNMATCHED, OrderItemMatchStatus.NEEDS_REVIEW]
                )
            )
            .order_by(DarazOrderItem.created_at.desc())
            .limit(limit)
        )
        if channel_id is not None:
            stmt = stmt.where(DarazOrderItem.channel_id == channel_id)

        items = list((await session.scalars(stmt)).all())
        inv_list = await _load_active_inventory_items(session)
        matched = 0
        needs_review = 0
        for item in items:
            status = await evaluate_order_item(
                session,
                item,
                inventory_source_id=inventory_source_id,
                inventory_items=inv_list,
            )
            if status == OrderItemMatchStatus.MATCHED_CONFIRMED:
                matched += 1
            else:
                needs_review += 1
        await session.commit()
        return {
            "evaluated": len(items),
            "matched": matched,
            "needs_review": needs_review,
        }


async def confirm_review(
    session: AsyncSession,
    review_id: uuid.UUID,
    *,
    inventory_item_id: uuid.UUID,
    inventory_source_id: uuid.UUID,
    color_match_mode: ColorMatchMode,
    actor_id: str,
    reason: str | None = None,
    notes: str | None = None,
    keywords: list[str] | None = None,
    aliases: list[str] | None = None,
    save_inventory_alias: bool = False,
) -> tuple[MatchingReview, ProductMapping | None]:
    async with transaction_lock(session, "matching:write"):
        review = await session.scalar(
            select(MatchingReview)
            .options(selectinload(MatchingReview.order_item))
            .where(MatchingReview.id == review_id)
        )
        if review is None:
            raise NotFoundError("Matching review not found")
        if review.status != MatchingReviewStatus.OPEN:
            raise ConflictError("Matching review is already closed")

        order_item = review.order_item
        inv_item = await session.scalar(
            select(InventoryItem)
            .options(
                selectinload(InventoryItem.source),
                selectinload(InventoryItem.owner),
                selectinload(InventoryItem.aliases),
            )
            .where(InventoryItem.id == inventory_item_id)
        )
        if inv_item is None:
            raise NotFoundError("Inventory item not found")
        if inv_item.source_id != inventory_source_id:
            raise ValidationError("Selected inventory item does not belong to the selected source")

        # Missing/ambiguous Color Family can be manually resolved for this single item,
        # but must NEVER create a reusable confirmed ProductMapping keyed on empty/ambiguous color.
        has_variation_conflict = has_variation_conflicts(order_item.variation)
        if (
            order_item.color_extraction_status != ColorExtractionStatus.PRESENT
            or not order_item.color_family_normalized
            or not order_item.color_family_raw
            or has_variation_conflict
        ):
            if not inv_item.active:
                raise ValidationError("Cannot match to an inactive inventory item")
            _validate_inventory_identity(inv_item)
            if (
                has_variation_conflict
                and order_item.color_extraction_status == ColorExtractionStatus.PRESENT
                and order_item.color_family_normalized
                and order_item.color_family_raw
            ):
                _validate_inventory_target(
                    inv_item,
                    order_color_raw=order_item.color_family_raw,
                    order_color_norm=order_item.color_family_normalized,
                    color_match_mode=color_match_mode,
                    reason=reason,
                )
            review.status = MatchingReviewStatus.RESOLVED
            review.resolution_mapping_id = None
            review.resolved_by = actor_id
            review.resolution_notes = (
                notes
                or reason
                or "Resolved manually for single order item (missing/ambiguous Color Family; no reusable mapping created)"
            )
            review.resolved_at = _utcnow()
            order_item.match_status = OrderItemMatchStatus.RESOLVED_MANUAL_ONLY
            order_item.matched_mapping_id = None
            await _record_source_selection(
                session,
                order_item=order_item,
                mapping=None,
                inventory_item=inv_item,
                actor_id=actor_id,
                decision="manual_only",
                reason=review.resolution_notes,
                suggested_source_id=_review_suggested_source_id(review),
            )
            record_audit(
                session,
                actor=actor_id,
                action="matching_review.resolved_manual_only",
                entity_type="matching_review",
                entity_id=str(review.id),
                after_state={
                    "order_item_id": str(order_item.id),
                    "inventory_item_id": str(inv_item.id),
                    "color_extraction_status": order_item.color_extraction_status.value,
                    "variation_conflicts": (
                        order_item.variation.get("variation_conflicts", [])
                        if isinstance(order_item.variation, dict)
                        else []
                    ),
                    "notes": review.resolution_notes,
                },
            )
            await session.commit()
            await session.refresh(review)
            return review, None

        inv_color_raw, inv_color_norm = _validate_inventory_target(
            inv_item,
            order_color_raw=order_item.color_family_raw,
            order_color_norm=order_item.color_family_normalized,
            color_match_mode=color_match_mode,
            reason=reason,
        )

        identity_key = build_daraz_identity_key(order_item.title, order_item.variation_key)

        existing = await session.scalar(
            select(ProductMapping).where(
                ProductMapping.channel_id == order_item.channel_id,
                ProductMapping.inventory_source_id == inv_item.source_id,
                ProductMapping.identity_key == identity_key,
                ProductMapping.status == MappingStatus.CONFIRMED,
            )
        )
        if existing is not None:
            if (
                existing.inventory_item_id == inv_item.id
                and existing.inventory_source_id == inv_item.source_id
                and existing.color_match_mode == color_match_mode
            ):
                existing.use_count += 1
                existing.last_used_at = _utcnow()
                review.status = MatchingReviewStatus.RESOLVED
                review.resolution_mapping_id = existing.id
                review.resolved_by = actor_id
                review.resolution_notes = notes or reason or "Linked to existing confirmed mapping"
                review.resolved_at = _utcnow()
                order_item.match_status = OrderItemMatchStatus.MATCHED_CONFIRMED
                order_item.matched_mapping_id = existing.id
                await _record_source_selection(
                    session,
                    order_item=order_item,
                    mapping=existing,
                    inventory_item=inv_item,
                    actor_id=actor_id,
                    decision="confirmed",
                    reason=notes or reason,
                    suggested_source_id=_review_suggested_source_id(review),
                )
                await session.commit()
                await session.refresh(review)
                await session.refresh(existing)
                return review, existing
            raise ConflictError(
                "A different confirmed mapping already exists for this Daraz identity. "
                "Use the mapping correction workflow to supersede it."
            )

        is_personal = bool(inv_item.owner.is_personal) if inv_item.owner is not None else False
        clean_keywords = [k.strip() for k in (keywords or []) if k.strip()]
        clean_aliases = [a.strip() for a in (aliases or []) if a.strip()]

        mapping = ProductMapping(
            channel_id=order_item.channel_id,
            identity_key=identity_key,
            daraz_title=order_item.title,
            title_normalized=normalize_title(order_item.title),
            daraz_sku=order_item.seller_sku,
            color_family_raw=order_item.color_family_raw,
            color_family_normalized=order_item.color_family_normalized,
            variation_key=order_item.variation_key or "",
            variation_label=(
                str(order_item.variation.get("raw_text"))
                if isinstance(order_item.variation, dict) and order_item.variation.get("raw_text")
                else None
            ),
            inventory_item_id=inv_item.id,
            inventory_source_id=inv_item.source_id,
            owner_id=inv_item.owner_id,
            is_personal=is_personal,
            inventory_color_raw=inv_color_raw,
            inventory_color_normalized=inv_color_norm,
            color_match_mode=color_match_mode,
            inventory_variation_snapshot={
                "normalized_name": inv_item.normalized_name,
                "variation_text_raw": inv_item.variation_text_raw,
                "parsed_variations": inv_item.parsed_variations,
                "color_values_raw": inv_item.color_values_raw,
                "color_values_normalized": inv_item.color_values_normalized,
                "identity_status": inv_item.identity_status.value,
            },
            keywords=clean_keywords,
            aliases=clean_aliases,
            confidence=Decimal("1.000"),
            confidence_breakdown={
                "method": "manual_confirmation",
                "color_match_mode": color_match_mode.value,
            },
            source=MappingSource.MANUAL_CONFIRMATION,
            status=MappingStatus.CONFIRMED,
            version=1,
            created_by=actor_id,
            confirmed_by=actor_id,
            confirmed_at=_utcnow(),
            last_used_at=_utcnow(),
            use_count=1,
        )
        session.add(mapping)
        await session.flush()

        session.add(
            MappingAuditLog(
                mapping_id=mapping.id,
                action="confirmed",
                actor_type="admin",
                actor_id=actor_id,
                before_state=None,
                after_state=_mapping_snapshot(mapping),
                reason=reason or notes,
            )
        )
        await _record_source_selection(
            session,
            order_item=order_item,
            mapping=mapping,
            inventory_item=inv_item,
            actor_id=actor_id,
            decision="confirmed",
            reason=reason or notes,
            suggested_source_id=_review_suggested_source_id(review),
        )

        if save_inventory_alias and order_item.title.strip():
            norm_alias = normalize_variation_value(order_item.title)
            existing_alias = next(
                (a for a in (inv_item.aliases or []) if a.normalized_alias == norm_alias),
                None,
            )
            if existing_alias is None:
                session.add(
                    InventoryAlias(
                        inventory_item_id=inv_item.id,
                        alias=order_item.title.strip()[:255],
                        normalized_alias=norm_alias,
                        source="daraz_confirmed",
                    )
                )

        review.status = MatchingReviewStatus.RESOLVED
        review.resolution_mapping_id = mapping.id
        review.resolved_by = actor_id
        review.resolution_notes = notes or reason
        review.resolved_at = _utcnow()
        order_item.match_status = OrderItemMatchStatus.MATCHED_CONFIRMED
        order_item.matched_mapping_id = mapping.id

        await session.commit()
        await session.refresh(review)
        await session.refresh(mapping)
        return review, mapping


async def dismiss_review(
    session: AsyncSession,
    review_id: uuid.UUID,
    *,
    actor_id: str,
    notes: str | None = None,
) -> MatchingReview:
    async with transaction_lock(session, "matching:write"):
        review = await session.scalar(
            select(MatchingReview)
            .options(selectinload(MatchingReview.order_item))
            .where(MatchingReview.id == review_id)
        )
        if review is None:
            raise NotFoundError("Matching review not found")
        if review.status != MatchingReviewStatus.OPEN:
            raise ConflictError("Matching review is already closed")

        review.status = MatchingReviewStatus.DISMISSED
        review.resolved_by = actor_id
        review.resolution_notes = notes
        review.resolved_at = _utcnow()
        review.order_item.match_status = OrderItemMatchStatus.DISMISSED
        review.order_item.matched_mapping_id = None

        record_audit(
            session,
            actor=actor_id,
            action="matching_review.dismissed",
            entity_type="matching_review",
            entity_id=str(review.id),
            after_state={"order_item_id": str(review.order_item_id), "notes": notes},
        )
        await session.commit()
        await session.refresh(review)
        return review


async def correct_mapping(
    session: AsyncSession,
    mapping_id: uuid.UUID,
    *,
    inventory_item_id: uuid.UUID,
    color_match_mode: ColorMatchMode,
    actor_id: str,
    reason: str,
    keywords: list[str] | None = None,
    aliases: list[str] | None = None,
) -> ProductMapping:
    if not reason or not reason.strip():
        raise ValidationError("A non-empty reason is required to correct a mapping")

    async with transaction_lock(session, "matching:write"):
        old_mapping = await session.scalar(
            select(ProductMapping).where(ProductMapping.id == mapping_id)
        )
        if old_mapping is None:
            raise NotFoundError("Product mapping not found")
        if old_mapping.status == MappingStatus.SUPERSEDED:
            raise ConflictError("Mapping has already been superseded")

        inv_item = await session.scalar(
            select(InventoryItem)
            .options(selectinload(InventoryItem.owner), selectinload(InventoryItem.source))
            .where(InventoryItem.id == inventory_item_id)
        )
        if inv_item is None:
            raise NotFoundError("Inventory item not found")

        conflicting_mapping = await session.scalar(
            select(ProductMapping.id).where(
                ProductMapping.id != old_mapping.id,
                ProductMapping.channel_id == old_mapping.channel_id,
                ProductMapping.inventory_source_id == inv_item.source_id,
                ProductMapping.identity_key == old_mapping.identity_key,
                ProductMapping.status == MappingStatus.CONFIRMED,
            )
        )
        if conflicting_mapping is not None:
            raise ConflictError(
                "A confirmed mapping already exists for this Daraz identity in the target "
                "inventory source."
            )

        inv_color_raw, inv_color_norm = _validate_inventory_target(
            inv_item,
            order_color_raw=old_mapping.color_family_raw,
            order_color_norm=old_mapping.color_family_normalized,
            color_match_mode=color_match_mode,
            reason=reason,
        )

        before_old = _mapping_snapshot(old_mapping)
        old_mapping.status = MappingStatus.SUPERSEDED

        is_personal = bool(inv_item.owner.is_personal) if inv_item.owner is not None else False
        clean_keywords = (
            [k.strip() for k in keywords if k.strip()]
            if keywords is not None
            else list(old_mapping.keywords or [])
        )
        clean_aliases = (
            [a.strip() for a in aliases if a.strip()]
            if aliases is not None
            else list(old_mapping.aliases or [])
        )

        new_mapping = ProductMapping(
            channel_id=old_mapping.channel_id,
            identity_key=old_mapping.identity_key,
            daraz_title=old_mapping.daraz_title,
            title_normalized=old_mapping.title_normalized,
            daraz_sku=old_mapping.daraz_sku,
            color_family_raw=old_mapping.color_family_raw,
            color_family_normalized=old_mapping.color_family_normalized,
            variation_key=old_mapping.variation_key,
            variation_label=old_mapping.variation_label,
            inventory_item_id=inv_item.id,
            inventory_source_id=inv_item.source_id,
            owner_id=inv_item.owner_id,
            is_personal=is_personal,
            inventory_color_raw=inv_color_raw,
            inventory_color_normalized=inv_color_norm,
            color_match_mode=color_match_mode,
            inventory_variation_snapshot={
                "normalized_name": inv_item.normalized_name,
                "variation_text_raw": inv_item.variation_text_raw,
                "parsed_variations": inv_item.parsed_variations,
                "color_values_raw": inv_item.color_values_raw,
                "color_values_normalized": inv_item.color_values_normalized,
                "identity_status": inv_item.identity_status.value,
            },
            keywords=clean_keywords,
            aliases=clean_aliases,
            confidence=Decimal("1.000"),
            confidence_breakdown={
                "method": "manual_correction",
                "supersedes_id": str(old_mapping.id),
                "color_match_mode": color_match_mode.value,
            },
            source=MappingSource.MANUAL_CONFIRMATION,
            status=MappingStatus.CONFIRMED,
            version=old_mapping.version + 1,
            supersedes_id=old_mapping.id,
            created_by=actor_id,
            confirmed_by=actor_id,
            confirmed_at=_utcnow(),
            last_used_at=_utcnow(),
            use_count=0,
        )
        session.add(new_mapping)
        await session.flush()

        old_mapping.superseded_by_id = new_mapping.id
        after_old = _mapping_snapshot(old_mapping)
        after_new = _mapping_snapshot(new_mapping)

        session.add(
            MappingAuditLog(
                mapping_id=old_mapping.id,
                action="superseded",
                actor_type="admin",
                actor_id=actor_id,
                before_state=before_old,
                after_state=after_old,
                reason=reason.strip(),
            )
        )
        session.add(
            MappingAuditLog(
                mapping_id=new_mapping.id,
                action="corrected_created",
                actor_type="admin",
                actor_id=actor_id,
                before_state=before_old,
                after_state=after_new,
                reason=reason.strip(),
            )
        )

        await _record_source_selection(
            session,
            order_item=None,
            mapping=new_mapping,
            inventory_item=inv_item,
            actor_id=actor_id,
            decision="corrected",
            reason=reason,
        )

        await session.commit()
        await session.refresh(new_mapping)
        return new_mapping


async def deactivate_mapping(
    session: AsyncSession,
    mapping_id: uuid.UUID,
    *,
    actor_id: str,
    reason: str | None = None,
) -> ProductMapping:
    async with transaction_lock(session, "matching:write"):
        mapping = await session.scalar(
            select(ProductMapping).where(ProductMapping.id == mapping_id)
        )
        if mapping is None:
            raise NotFoundError("Product mapping not found")
        if mapping.status in (MappingStatus.SUPERSEDED, MappingStatus.REJECTED):
            raise ConflictError(f"Mapping is already {mapping.status.value}")

        before_state = _mapping_snapshot(mapping)
        mapping.status = MappingStatus.REJECTED
        session.add(
            MappingAuditLog(
                mapping_id=mapping.id,
                action="deactivated",
                actor_type="admin",
                actor_id=actor_id,
                before_state=before_state,
                after_state=_mapping_snapshot(mapping),
                reason=reason.strip() if reason else None,
            )
        )
        await session.commit()
        await session.refresh(mapping)
        return mapping


async def update_mapping_keywords_aliases(
    session: AsyncSession,
    mapping_id: uuid.UUID,
    *,
    actor_id: str,
    keywords: list[str] | None = None,
    aliases: list[str] | None = None,
    reason: str | None = None,
) -> ProductMapping:
    async with transaction_lock(session, "matching:write"):
        mapping = await session.scalar(
            select(ProductMapping).where(ProductMapping.id == mapping_id)
        )
        if mapping is None:
            raise NotFoundError("Product mapping not found")

        before_state = _mapping_snapshot(mapping)
        if keywords is not None:
            mapping.keywords = [k.strip() for k in keywords if k.strip()]
        if aliases is not None:
            mapping.aliases = [a.strip() for a in aliases if a.strip()]

        session.add(
            MappingAuditLog(
                mapping_id=mapping.id,
                action="keywords_aliases_updated",
                actor_type="admin",
                actor_id=actor_id,
                before_state=before_state,
                after_state=_mapping_snapshot(mapping),
                reason=reason.strip() if reason else None,
            )
        )
        await session.commit()
        await session.refresh(mapping)
        return mapping
