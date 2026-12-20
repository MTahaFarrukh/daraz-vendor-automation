from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import ConflictError, ValidationError
from app.models.daraz import DarazChannel, DarazOrder, DarazOrderItem
from app.models.enums import (
    ColorExtractionStatus,
    ColorMatchMode,
    DarazChannelStatus,
    IdentityStatus,
    MappingStatus,
    MatchingReviewReason,
    MatchingReviewStatus,
    NormalizedOrderStatus,
    OrderIngestSource,
    OrderItemMatchStatus,
)
from app.models.inventory import InventoryItem, InventorySource, InventoryStockLevel
from app.models.matching import MappingAuditLog, MatchingReview, SourceSelectionLearning
from app.models.vendor import Vendor
from app.services.daraz.normalize import extract_variation_and_color
from app.services.matching.identity import normalize_variation_value
from app.services.matching.service import (
    confirm_review,
    correct_mapping,
    evaluate_order_item,
)


async def _seed_channel_source_vendor(
    session: AsyncSession,
) -> tuple[DarazChannel, InventorySource, Vendor]:
    suffix = uuid.uuid4().hex[:6]
    channel = DarazChannel(
        code=f"ch-{suffix}",
        name="Test Store",
        base_url="https://api.daraz.pk",
        status=DarazChannelStatus.ACTIVE,
        active=True,
    )
    source = InventorySource(
        key=f"src-{suffix}",
        name="Test Inventory",
        spreadsheet_id_env_ref="SHEET_TEST",
        tab_name="Inventory",
        header_detection={},
        column_map={},
        category_headings=[],
        active=True,
    )
    vendor = Vendor(
        code=f"vnd-{suffix}",
        name="Test Vendor",
        is_personal=False,
        active=True,
    )
    session.add_all([channel, source, vendor])
    await session.flush()
    return channel, source, vendor


async def _make_source(session: AsyncSession, key: str, name: str) -> InventorySource:
    existing = await session.scalar(select(InventorySource).where(InventorySource.key == key))
    if existing is not None:
        return existing
    source = InventorySource(
        key=key,
        name=name,
        spreadsheet_id_env_ref=f"{key.upper()}_SHEET",
        tab_name="Inventory",
        header_detection={},
        column_map={},
        category_headings=[],
        active=True,
    )
    session.add(source)
    await session.flush()
    return source


async def _make_inventory_item(
    session: AsyncSession,
    source: InventorySource,
    vendor: Vendor,
    *,
    name: str,
    colors_raw: list[str],
    identity_status: IdentityStatus = IdentityStatus.NORMAL,
    purchase_rate: Decimal | None = Decimal("450.00"),
) -> InventoryItem:
    item = InventoryItem(
        source_id=source.id,
        owner_id=vendor.id,
        external_key=uuid.uuid4().hex,
        identity_fingerprint=uuid.uuid4().hex * 2,
        identity_status=identity_status,
        source_row_number=1,
        name=name,
        normalized_name=normalize_variation_value(name),
        variation_text_raw=", ".join(colors_raw) if colors_raw else None,
        parsed_variations=[],
        color_values_raw=colors_raw,
        color_values_normalized=[normalize_variation_value(c) for c in colors_raw],
        purchase_rate=purchase_rate,
        active=True,
        raw_row={},
    )
    session.add(item)
    await session.flush()
    return item


async def _set_stock(
    session: AsyncSession,
    item: InventoryItem,
    vendor: Vendor,
    quantity: int,
) -> None:
    session.add(
        InventoryStockLevel(
            inventory_item_id=item.id,
            column_key=f"qty-{uuid.uuid4().hex[:6]}",
            owner_id=vendor.id,
            qty=quantity,
        )
    )
    await session.flush()


async def _make_order_item(
    session: AsyncSession,
    channel: DarazChannel,
    *,
    title: str,
    variation_key: str | None = "color_family=pink",
    color_raw: str | None = "Pink",
    color_status: ColorExtractionStatus = ColorExtractionStatus.PRESENT,
    variation: dict[str, object] | None = None,
    qty: int = 1,
) -> DarazOrderItem:
    order = DarazOrder(
        channel_id=channel.id,
        platform_order_id=f"ORD-{uuid.uuid4().hex[:10]}",
        platform_status="pending",
        normalized_status=NormalizedOrderStatus.PENDING,
        platform_statuses=["pending"],
        ingest_source=OrderIngestSource.POLL,
        first_seen_at=datetime.now(UTC),
        last_synced_at=datetime.now(UTC),
        raw_payload={},
    )
    session.add(order)
    await session.flush()
    item = DarazOrderItem(
        order_id=order.id,
        channel_id=channel.id,
        platform_order_item_id=f"ITM-{uuid.uuid4().hex[:10]}",
        title=title,
        variation=(
            variation if variation is not None else {"Color Family": color_raw} if color_raw else {}
        ),
        variation_key=variation_key,
        color_family_raw=color_raw,
        color_family_normalized=normalize_variation_value(color_raw) if color_raw else None,
        color_extraction_status=color_status,
        qty=qty,
        raw_payload={},
    )
    session.add(item)
    await session.flush()
    return item


async def test_evaluate_queues_unseen_item_never_auto_confirms_fuzzy(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        channel, source, vendor = await _seed_channel_source_vendor(session)
        inv = await _make_inventory_item(
            session, source, vendor, name="Silicone Phone Case", colors_raw=["Pink"]
        )
        order_item = await _make_order_item(
            session, channel, title="Silicone Phone Case", color_raw="Pink"
        )
        status = await evaluate_order_item(session, order_item)
        await session.commit()

        assert status == OrderItemMatchStatus.NEEDS_REVIEW
        assert order_item.matched_mapping_id is None
        review = await session.scalar(
            select(MatchingReview).where(MatchingReview.order_item_id == order_item.id)
        )
        assert review is not None
        assert review.status == MatchingReviewStatus.OPEN
        cands = review.candidate_snapshot
        assert len(cands) >= 1
        assert cands[0]["inventory_item_id"] == str(inv.id)
        assert cands[0]["confidence_breakdown"]["color_exact_match"] is True


async def test_confirm_mapping_persists_and_auto_reuses_exact_color_only(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        channel, source, vendor = await _seed_channel_source_vendor(session)
        inv_pink = await _make_inventory_item(
            session, source, vendor, name="Matte Back Cover", colors_raw=["Pink"]
        )
        await _set_stock(session, inv_pink, vendor, 10)
        await _make_inventory_item(
            session, source, vendor, name="Matte Back Cover", colors_raw=["Light Pink"]
        )
        item1 = await _make_order_item(
            session,
            channel,
            title="Matte Back Cover",
            variation_key="color_family=pink",
            color_raw="Pink",
        )
        await evaluate_order_item(session, item1)
        await session.commit()

        review1 = await session.scalar(
            select(MatchingReview).where(MatchingReview.order_item_id == item1.id)
        )
        assert review1 is not None

    # Second session: confirm review1
    async with session_factory() as session:
        resolved_review, mapping = await confirm_review(
            session,
            review1.id,
            inventory_item_id=inv_pink.id,
            inventory_source_id=source.id,
            color_match_mode=ColorMatchMode.EXACT,
            actor_id="admin",
            keywords=["matte", "cover"],
        )
        assert resolved_review.status == MatchingReviewStatus.RESOLVED
        assert mapping is not None
        assert mapping.status == MappingStatus.CONFIRMED
        assert mapping.color_family_raw == "Pink"

    # Third session: exact same product + variation + whitespace-normalized "  pink " auto-matches,
    # while "Light Pink" MUST go to manual review (no fallback across colors!).
    async with session_factory() as session:
        item_same = await _make_order_item(
            session,
            channel,
            title="Matte   Back Cover",
            variation_key="color_family=pink",
            color_raw="  pink ",
        )
        item_light_pink = await _make_order_item(
            session,
            channel,
            title="Matte Back Cover",
            variation_key="color_family=light pink",
            color_raw="Light Pink",
        )
        s_same = await evaluate_order_item(session, item_same, inventory_source_id=source.id)
        s_light = await evaluate_order_item(session, item_light_pink, inventory_source_id=source.id)
        await session.commit()

        assert s_same == OrderItemMatchStatus.MATCHED_CONFIRMED
        assert item_same.matched_mapping_id == mapping.id
        assert s_light == OrderItemMatchStatus.NEEDS_REVIEW
        assert item_light_pink.matched_mapping_id is None


async def test_mappings_are_independent_per_inventory_source(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        channel, source_sarlz, vendor = await _seed_channel_source_vendor(session)
        source_evo_mtf = await _make_source(session, "evo_mtf", "EVO & MTF")
        inv_sarlz = await _make_inventory_item(
            session, source_sarlz, vendor, name="Phone Case", colors_raw=["Black"]
        )
        await _set_stock(session, inv_sarlz, vendor, 10)
        inv_evo_mtf = await _make_inventory_item(
            session, source_evo_mtf, vendor, name="Phone Case", colors_raw=["Black"]
        )
        await _set_stock(session, inv_evo_mtf, vendor, 10)
        first_order = await _make_order_item(
            session,
            channel,
            title="Phone Case",
            variation_key="color_family=black",
            color_raw="Black",
        )
        review_status = await evaluate_order_item(session, first_order)
        assert review_status == OrderItemMatchStatus.NEEDS_REVIEW
        assert first_order.matched_mapping_id is None
        await session.commit()
        first_review = await session.scalar(
            select(MatchingReview).where(MatchingReview.order_item_id == first_order.id)
        )
        assert first_review is not None
        assert first_review.reason == MatchingReviewReason.SOURCE_UNSPECIFIED

        _, sarlz_mapping = await confirm_review(
            session,
            first_review.id,
            inventory_item_id=inv_sarlz.id,
            inventory_source_id=source_sarlz.id,
            color_match_mode=ColorMatchMode.EXACT,
            actor_id="admin",
        )
        assert sarlz_mapping is not None
        assert sarlz_mapping.inventory_source_id == source_sarlz.id

        second_order = await _make_order_item(
            session,
            channel,
            title="Phone Case",
            variation_key="color_family=black",
            color_raw="Black",
        )
        second_status = await evaluate_order_item(
            session, second_order, inventory_source_id=source_evo_mtf.id
        )
        assert second_status == OrderItemMatchStatus.NEEDS_REVIEW
        assert second_order.matched_mapping_id is None
        await session.commit()
        second_review = await session.scalar(
            select(MatchingReview).where(MatchingReview.order_item_id == second_order.id)
        )
        assert second_review is not None

        _, evo_mapping = await confirm_review(
            session,
            second_review.id,
            inventory_item_id=inv_evo_mtf.id,
            inventory_source_id=source_evo_mtf.id,
            color_match_mode=ColorMatchMode.EXACT,
            actor_id="admin",
        )
        assert evo_mapping is not None
        assert evo_mapping.inventory_source_id == source_evo_mtf.id
        assert evo_mapping.identity_key == sarlz_mapping.identity_key
        assert evo_mapping.id != sarlz_mapping.id

        sarlz_order = await _make_order_item(
            session,
            channel,
            title="Phone Case",
            variation_key="color_family=black",
            color_raw="Black",
        )
        evo_order = await _make_order_item(
            session,
            channel,
            title="Phone Case",
            variation_key="color_family=black",
            color_raw="Black",
        )
        sarlz_status = await evaluate_order_item(
            session, sarlz_order, inventory_source_id=source_sarlz.id
        )
        evo_status = await evaluate_order_item(
            session, evo_order, inventory_source_id=source_evo_mtf.id
        )
        assert sarlz_status == OrderItemMatchStatus.MATCHED_CONFIRMED
        assert sarlz_order.matched_mapping_id == sarlz_mapping.id
        assert evo_status == OrderItemMatchStatus.MATCHED_CONFIRMED
        assert evo_order.matched_mapping_id == evo_mapping.id

        learning_order = await _make_order_item(
            session,
            channel,
            title="Phone Case",
            variation_key="color_family=black",
            color_raw="Black",
        )
        await evaluate_order_item(session, learning_order)
        await session.commit()
        learning_review = await session.scalar(
            select(MatchingReview).where(MatchingReview.order_item_id == learning_order.id)
        )
        assert learning_review is not None
        learned_counts = {
            entry["source_id"]: entry["prior_source_decisions"]
            for entry in learning_review.candidate_snapshot
        }
        assert learned_counts[str(source_sarlz.id)] >= 1
        assert learned_counts[str(source_evo_mtf.id)] >= 1


async def test_both_eligible_sources_recommend_evo_for_multi_unit_order(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        channel, _, vendor = await _seed_channel_source_vendor(session)
        source_sarlz = await _make_source(session, "sarlz", "SARLZ")
        source_evo = await _make_source(session, "evo_mtf", "EVO & MTF")
        sarlz_item = await _make_inventory_item(
            session, source_sarlz, vendor, name="Shared Charger", colors_raw=["Black"]
        )
        evo_item = await _make_inventory_item(
            session, source_evo, vendor, name="Shared Charger", colors_raw=["Black"]
        )
        await _set_stock(session, sarlz_item, vendor, 3)
        await _set_stock(session, evo_item, vendor, 4)
        order_item = await _make_order_item(
            session,
            channel,
            title="Shared Charger",
            variation_key="color_family=black",
            color_raw="Black",
            qty=3,
        )

        await evaluate_order_item(session, order_item)
        await session.commit()

        review = await session.scalar(
            select(MatchingReview).where(MatchingReview.order_item_id == order_item.id)
        )
        assert review is not None
        evo_candidate = next(
            candidate
            for candidate in review.candidate_snapshot
            if candidate["inventory_item_id"] == str(evo_item.id)
        )
        sarlz_candidate = next(
            candidate
            for candidate in review.candidate_snapshot
            if candidate["inventory_item_id"] == str(sarlz_item.id)
        )
        assert evo_candidate["stock_sufficient"] is True
        assert sarlz_candidate["stock_sufficient"] is True
        assert evo_candidate["confidence_breakdown"]["source_recommended"] is True
        assert sarlz_candidate["confidence_breakdown"].get("source_recommended") is not True


async def test_shared_source_candidates_fall_back_to_stocked_sarlz(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        channel, _, vendor = await _seed_channel_source_vendor(session)
        source_sarlz = await _make_source(session, "sarlz", "SARLZ")
        source_evo = await _make_source(session, "evo_mtf", "EVO & MTF")
        sarlz_item = await _make_inventory_item(
            session, source_sarlz, vendor, name="Shared Charger", colors_raw=["Black"]
        )
        evo_item = await _make_inventory_item(
            session, source_evo, vendor, name="Shared Charger", colors_raw=["Black"]
        )
        await _set_stock(session, sarlz_item, vendor, 5)
        await _set_stock(session, evo_item, vendor, 1)
        order_item = await _make_order_item(
            session,
            channel,
            title="Shared Charger",
            variation_key="color_family=black",
            color_raw="Black",
            qty=2,
        )

        status = await evaluate_order_item(session, order_item)
        await session.commit()

        review = await session.scalar(
            select(MatchingReview).where(MatchingReview.order_item_id == order_item.id)
        )
        assert status == OrderItemMatchStatus.NEEDS_REVIEW
        assert order_item.matched_mapping_id is None
        assert review is not None
        candidates = review.candidate_snapshot
        assert {candidate["source_id"] for candidate in candidates} == {
            str(source_sarlz.id),
            str(source_evo.id),
        }
        assert candidates[0]["inventory_item_id"] == str(sarlz_item.id)
        assert candidates[0]["confidence_breakdown"]["source_recommended"] is True
        assert candidates[0]["stock_sufficient"] is True
        assert (
            next(
                candidate
                for candidate in candidates
                if candidate["inventory_item_id"] == str(evo_item.id)
            )["stock_sufficient"]
            is False
        )


async def test_missing_vendor_price_makes_evo_ineligible_for_payable_fallback(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        channel, _, vendor = await _seed_channel_source_vendor(session)
        source_sarlz = await _make_source(session, "sarlz", "SARLZ")
        source_evo = await _make_source(session, "evo_mtf", "EVO & MTF")
        sarlz_item = await _make_inventory_item(
            session, source_sarlz, vendor, name="Shared Kettle", colors_raw=["White"]
        )
        evo_item = await _make_inventory_item(
            session,
            source_evo,
            vendor,
            name="Shared Kettle",
            colors_raw=["White"],
            purchase_rate=None,
        )
        await _set_stock(session, sarlz_item, vendor, 4)
        await _set_stock(session, evo_item, vendor, 4)
        order_item = await _make_order_item(
            session,
            channel,
            title="Shared Kettle",
            variation_key="color_family=white",
            color_raw="White",
        )

        await evaluate_order_item(session, order_item)
        await session.commit()

        review = await session.scalar(
            select(MatchingReview).where(MatchingReview.order_item_id == order_item.id)
        )
        assert review is not None
        evo_candidate = next(
            candidate
            for candidate in review.candidate_snapshot
            if candidate["inventory_item_id"] == str(evo_item.id)
        )
        sarlz_candidate = next(
            candidate
            for candidate in review.candidate_snapshot
            if candidate["inventory_item_id"] == str(sarlz_item.id)
        )
        assert evo_candidate["payable_eligible"] is False
        assert evo_candidate["confidence_breakdown"].get("source_recommended") is not True
        assert sarlz_candidate["confidence_breakdown"]["source_recommended"] is True

        evo_item.purchase_rate = Decimal("0")
        assert evo_item.rate_available is False
        assert evo_item.payable_eligible is False


async def test_exact_color_does_not_bypass_low_product_identity_confidence(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        channel, source, vendor = await _seed_channel_source_vendor(session)
        await _make_inventory_item(
            session,
            source,
            vendor,
            name="zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz",
            colors_raw=["Blue"],
        )
        order_item = await _make_order_item(
            session,
            channel,
            title="Q",
            variation_key="color_family=blue",
            color_raw="Blue",
        )

        await evaluate_order_item(session, order_item)
        await session.commit()

        review = await session.scalar(
            select(MatchingReview).where(MatchingReview.order_item_id == order_item.id)
        )
        assert review is not None
        assert review.candidate_snapshot == []


async def test_conflicting_non_color_variations_require_manual_only_review(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        channel, source, vendor = await _seed_channel_source_vendor(session)
        inv_item = await _make_inventory_item(
            session, source, vendor, name="Cotton Shirt", colors_raw=["Blue"]
        )
        extracted = extract_variation_and_color(
            {
                "name": "Cotton Shirt",
                "variation": "Color Family: Blue; Size: M; Size: L",
            }
        )
        assert extracted.variation_payload is not None
        assert extracted.variation_payload["variation_conflicts"] == [
            {"name": "Size", "values": ["M", "L"]}
        ]
        assert extracted.variation_key == "Color Family=blue;Size=__ambiguous__"

        order_item = await _make_order_item(
            session,
            channel,
            title="Cotton Shirt",
            variation_key=extracted.variation_key,
            color_raw=extracted.color_family_raw,
            color_status=extracted.color_extraction_status,
            variation=extracted.variation_payload,
        )
        status = await evaluate_order_item(session, order_item)
        await session.commit()

        review = await session.scalar(
            select(MatchingReview).where(MatchingReview.order_item_id == order_item.id)
        )
        assert status == OrderItemMatchStatus.NEEDS_REVIEW
        assert review is not None
        assert review.reason == MatchingReviewReason.VARIATION_AMBIGUOUS
        assert review.candidate_snapshot[0]["confidence_breakdown"]["variation_compatible"] is False

        resolved, mapping = await confirm_review(
            session,
            review.id,
            inventory_item_id=inv_item.id,
            inventory_source_id=source.id,
            color_match_mode=ColorMatchMode.EXACT,
            actor_id="admin",
            notes="Verified size manually for this order only",
        )
        assert mapping is None
        assert resolved.resolution_mapping_id is None
        await session.refresh(order_item)
        assert order_item.match_status == OrderItemMatchStatus.RESOLVED_MANUAL_ONLY


async def test_confirmed_mapping_with_insufficient_stock_suggests_sarlz(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        channel, _, vendor = await _seed_channel_source_vendor(session)
        source_sarlz = await _make_source(session, "sarlz", "SARLZ")
        source_evo = await _make_source(session, "evo_mtf", "EVO & MTF")
        sarlz_item = await _make_inventory_item(
            session, source_sarlz, vendor, name="Shared Fan", colors_raw=["Blue"]
        )
        evo_item = await _make_inventory_item(
            session, source_evo, vendor, name="Shared Fan", colors_raw=["Blue"]
        )
        await _set_stock(session, sarlz_item, vendor, 5)
        await _set_stock(session, evo_item, vendor, 1)
        first_order = await _make_order_item(
            session,
            channel,
            title="Shared Fan",
            variation_key="color_family=blue",
            color_raw="Blue",
        )
        await evaluate_order_item(session, first_order)
        await session.commit()
        first_review = await session.scalar(
            select(MatchingReview).where(MatchingReview.order_item_id == first_order.id)
        )
        assert first_review is not None

        _, mapping = await confirm_review(
            session,
            first_review.id,
            inventory_item_id=evo_item.id,
            inventory_source_id=source_evo.id,
            color_match_mode=ColorMatchMode.EXACT,
            actor_id="admin",
        )
        assert mapping is not None
        evo_stock = await session.scalar(
            select(InventoryStockLevel).where(InventoryStockLevel.inventory_item_id == evo_item.id)
        )
        assert evo_stock is not None
        evo_stock.qty = 1

        next_order = await _make_order_item(
            session,
            channel,
            title="Shared Fan",
            variation_key="color_family=blue",
            color_raw="Blue",
            qty=2,
        )
        status = await evaluate_order_item(session, next_order, inventory_source_id=source_evo.id)
        await session.commit()

        review = await session.scalar(
            select(MatchingReview).where(MatchingReview.order_item_id == next_order.id)
        )
        assert status == OrderItemMatchStatus.NEEDS_REVIEW
        assert next_order.matched_mapping_id is None
        assert review is not None
        assert review.reason == MatchingReviewReason.NO_MATCH
        assert (
            next(
                candidate
                for candidate in review.candidate_snapshot
                if candidate["inventory_item_id"] == str(sarlz_item.id)
            )["confidence_breakdown"]["source_recommended"]
            is True
        )


async def test_review_required_identity_cannot_be_confirmed(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        channel, source, vendor = await _seed_channel_source_vendor(session)
        item = await _make_inventory_item(
            session,
            source,
            vendor,
            name="Travel Bottle",
            colors_raw=["Green"],
            identity_status=IdentityStatus.REVIEW_REQUIRED,
        )
        order_item = await _make_order_item(
            session,
            channel,
            title="Travel Bottle",
            variation_key="color_family=green",
            color_raw="Green",
        )
        await evaluate_order_item(session, order_item)
        await session.commit()
        review = await session.scalar(
            select(MatchingReview).where(MatchingReview.order_item_id == order_item.id)
        )
        assert review is not None

        with pytest.raises(ConflictError, match="requires review"):
            await confirm_review(
                session,
                review.id,
                inventory_item_id=item.id,
                inventory_source_id=source.id,
                color_match_mode=ColorMatchMode.EXACT,
                actor_id="admin",
            )


async def test_review_required_identity_invalidates_confirmed_mapping_reuse(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        channel, source, vendor = await _seed_channel_source_vendor(session)
        item = await _make_inventory_item(
            session, source, vendor, name="Travel Bottle", colors_raw=["Green"]
        )
        await _set_stock(session, item, vendor, 5)
        first_order = await _make_order_item(
            session,
            channel,
            title="Travel Bottle",
            variation_key="color_family=green",
            color_raw="Green",
        )
        await evaluate_order_item(session, first_order)
        await session.commit()
        first_review = await session.scalar(
            select(MatchingReview).where(MatchingReview.order_item_id == first_order.id)
        )
        assert first_review is not None
        _, mapping = await confirm_review(
            session,
            first_review.id,
            inventory_item_id=item.id,
            inventory_source_id=source.id,
            color_match_mode=ColorMatchMode.EXACT,
            actor_id="admin",
        )
        assert mapping is not None

        item.identity_status = IdentityStatus.REVIEW_REQUIRED
        second_order = await _make_order_item(
            session,
            channel,
            title="Travel Bottle",
            variation_key="color_family=green",
            color_raw="Green",
        )
        status = await evaluate_order_item(session, second_order, inventory_source_id=source.id)
        await session.commit()
        second_review = await session.scalar(
            select(MatchingReview).where(MatchingReview.order_item_id == second_order.id)
        )
        assert status == OrderItemMatchStatus.NEEDS_REVIEW
        assert second_order.matched_mapping_id is None
        assert second_review is not None


async def test_source_only_candidate_without_vendor_price_is_not_payable(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        channel, source, vendor = await _seed_channel_source_vendor(session)
        item = await _make_inventory_item(
            session,
            source,
            vendor,
            name="SARLZ Only Item",
            colors_raw=["Blue"],
            purchase_rate=None,
        )
        await _set_stock(session, item, vendor, 10)
        order_item = await _make_order_item(
            session,
            channel,
            title="SARLZ Only Item",
            variation_key="color_family=blue",
            color_raw="Blue",
        )

        status = await evaluate_order_item(session, order_item)
        await session.commit()

        review = await session.scalar(
            select(MatchingReview).where(MatchingReview.order_item_id == order_item.id)
        )
        assert status == OrderItemMatchStatus.NEEDS_REVIEW
        assert order_item.matched_mapping_id is None
        assert review is not None
        assert len(review.candidate_snapshot) == 1
        candidate = review.candidate_snapshot[0]
        assert candidate["source_id"] == str(source.id)
        assert candidate["payable_eligible"] is False
        assert candidate["confidence_breakdown"].get("source_recommended") is not True


async def test_missing_and_ambiguous_color_family_resolve_manual_only(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        channel, source, vendor = await _seed_channel_source_vendor(session)
        inv = await _make_inventory_item(
            session, source, vendor, name="USB-C Cable", colors_raw=["Black"]
        )
        missing_item = await _make_order_item(
            session,
            channel,
            title="USB-C Cable",
            variation_key=None,
            color_raw=None,
            color_status=ColorExtractionStatus.MISSING,
        )
        ambig_item = await _make_order_item(
            session,
            channel,
            title="USB-C Cable",
            variation_key="color=black|white",
            color_raw=None,
            color_status=ColorExtractionStatus.AMBIGUOUS,
        )
        await evaluate_order_item(session, missing_item)
        await evaluate_order_item(session, ambig_item)
        await session.commit()

        r_missing = await session.scalar(
            select(MatchingReview).where(MatchingReview.order_item_id == missing_item.id)
        )
        r_ambig = await session.scalar(
            select(MatchingReview).where(MatchingReview.order_item_id == ambig_item.id)
        )
        assert r_missing is not None and r_missing.reason == MatchingReviewReason.MISSING_COLOR
        assert r_ambig is not None and r_ambig.reason == MatchingReviewReason.COLOR_AMBIGUOUS

        resolved, created_mapping = await confirm_review(
            session,
            r_missing.id,
            inventory_item_id=inv.id,
            inventory_source_id=source.id,
            color_match_mode=ColorMatchMode.EXACT,
            actor_id="admin",
            notes="Verified Black cable in warehouse",
        )
        assert resolved.status == MatchingReviewStatus.RESOLVED
        assert created_mapping is None
        await session.refresh(missing_item)
        assert missing_item.match_status == OrderItemMatchStatus.RESOLVED_MANUAL_ONLY
        assert missing_item.matched_mapping_id is None


async def test_duplicate_inventory_and_color_override_guards(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        channel, source, vendor = await _seed_channel_source_vendor(session)
        other_source = await _make_source(session, "wrong-source", "Wrong Source")
        dup_inv = await _make_inventory_item(
            session,
            source,
            vendor,
            name="Ring Light",
            colors_raw=["White"],
            identity_status=IdentityStatus.DUPLICATE_UNRESOLVED,
        )
        blue_inv = await _make_inventory_item(
            session, source, vendor, name="Ring Light", colors_raw=["Blue"]
        )
        order_item = await _make_order_item(
            session, channel, title="Ring Light", variation_key="color=white", color_raw="White"
        )
        await evaluate_order_item(session, order_item, inventory_source_id=source.id)
        await session.commit()

        review = await session.scalar(
            select(MatchingReview).where(MatchingReview.order_item_id == order_item.id)
        )
        assert review is not None

        with pytest.raises(ValidationError, match="does not belong"):
            await confirm_review(
                session,
                review.id,
                inventory_item_id=blue_inv.id,
                inventory_source_id=other_source.id,
                color_match_mode=ColorMatchMode.EXACT,
                actor_id="admin",
            )

        with pytest.raises(ConflictError):
            await confirm_review(
                session,
                review.id,
                inventory_item_id=dup_inv.id,
                inventory_source_id=source.id,
                color_match_mode=ColorMatchMode.EXACT,
                actor_id="admin",
            )

        with pytest.raises(ValidationError):
            await confirm_review(
                session,
                review.id,
                inventory_item_id=blue_inv.id,
                inventory_source_id=source.id,
                color_match_mode=ColorMatchMode.EXACT,
                actor_id="admin",
            )

        with pytest.raises(ValidationError):
            await confirm_review(
                session,
                review.id,
                inventory_item_id=blue_inv.id,
                inventory_source_id=source.id,
                color_match_mode=ColorMatchMode.MANUAL_OVERRIDE,
                actor_id="admin",
                reason="   ",
            )

        resolved, mapping = await confirm_review(
            session,
            review.id,
            inventory_item_id=blue_inv.id,
            inventory_source_id=source.id,
            color_match_mode=ColorMatchMode.MANUAL_OVERRIDE,
            actor_id="admin",
            reason="Vendor labels cool-white ring light as Blue in sheet",
        )
        assert resolved.status == MatchingReviewStatus.RESOLVED
        assert mapping is not None
        assert mapping.color_match_mode == ColorMatchMode.MANUAL_OVERRIDE


async def test_correct_mapping_supersedes_old_version_with_audit_trail(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        channel, source, vendor = await _seed_channel_source_vendor(session)
        other_source = await _make_source(session, "correction", "Correction Inventory")
        inv_a = await _make_inventory_item(
            session, source, vendor, name="Stand A", colors_raw=["Black"]
        )
        inv_b = await _make_inventory_item(
            session, other_source, vendor, name="Stand B", colors_raw=["Black"]
        )
        item = await _make_order_item(
            session, channel, title="Foldable Stand", variation_key="color=black", color_raw="Black"
        )
        await evaluate_order_item(session, item)
        await session.commit()
        review = await session.scalar(
            select(MatchingReview).where(MatchingReview.order_item_id == item.id)
        )
        assert review is not None
        _, m1 = await confirm_review(
            session,
            review.id,
            inventory_item_id=inv_a.id,
            inventory_source_id=source.id,
            color_match_mode=ColorMatchMode.EXACT,
            actor_id="admin",
        )
        assert m1 is not None

        m2 = await correct_mapping(
            session,
            m1.id,
            inventory_item_id=inv_b.id,
            color_match_mode=ColorMatchMode.EXACT,
            actor_id="admin",
            reason="Corrected to Stand B after warehouse check",
        )
        await session.refresh(m1)

        assert m1.status == MappingStatus.SUPERSEDED
        assert m1.inventory_item_id == inv_a.id
        assert m1.inventory_source_id == source.id
        assert m1.superseded_by_id == m2.id
        assert m2.status == MappingStatus.CONFIRMED
        assert m2.inventory_source_id == other_source.id
        assert m2.version == 2
        assert m2.supersedes_id == m1.id
        assert m2.inventory_item_id == inv_b.id

        logs_old = (
            await session.scalars(
                select(MappingAuditLog).where(MappingAuditLog.mapping_id == m1.id)
            )
        ).all()
        logs_new = (
            await session.scalars(
                select(MappingAuditLog).where(MappingAuditLog.mapping_id == m2.id)
            )
        ).all()
        source_decisions = (
            await session.scalars(
                select(SourceSelectionLearning).where(SourceSelectionLearning.mapping_id == m2.id)
            )
        ).all()
        assert {log_entry.action for log_entry in logs_old} >= {"confirmed", "superseded"}
        assert any(
            log_entry.action == "corrected_created" and "Stand B" in (log_entry.reason or "")
            for log_entry in logs_new
        )
        assert len(source_decisions) == 1
        assert source_decisions[0].decision == "corrected"
        assert source_decisions[0].inventory_source_id == other_source.id
