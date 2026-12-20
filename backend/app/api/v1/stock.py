from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_admin
from app.db.session import get_session
from app.models.operations import AppUser
from app.schemas.finance import ReconcileConfirm, StockAdjustment
from app.services.finance import reconcile

router = APIRouter(tags=["stock"], dependencies=[Depends(require_admin)])
Session = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[AppUser, Depends(require_admin)]


@router.get("/stock/pools")
async def list_pools(
    session: Session,
    view: Annotated[str, Query(pattern="^(attention|reserved|all)$")] = "attention",
    source: Annotated[str | None, Query(max_length=40)] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    return await reconcile.pool_report(
        session, view=view, source_key=source, q=q, limit=limit, offset=offset
    )


@router.get("/stock/pools/{item_id}/{vendor_id}")
async def pool_detail(item_id: UUID, vendor_id: UUID, session: Session) -> dict[str, Any]:
    return await reconcile.pool_detail(session, item_id, vendor_id)


@router.get("/stock/events")
async def list_events(
    session: Session,
    item_id: UUID | None = None,
    vendor_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[dict[str, Any]]:
    return await reconcile.list_events(
        session, item_id=item_id, vendor_id=vendor_id, limit=limit, offset=offset
    )


@router.post("/stock/reconcile")
async def confirm(body: ReconcileConfirm, session: Session, admin: Admin) -> dict[str, Any]:
    event, created = await reconcile.confirm_reconciliation(
        session,
        item_id=body.inventory_item_id,
        vendor_id=body.vendor_id,
        actor=admin.username,
        expected_imported_qty=body.expected_imported_qty,
        accept_imported=body.accept_imported,
        reflected_allocation_ids=body.reflected_allocation_ids,
        acknowledge_difference=body.acknowledge_difference,
        note=body.note,
        idempotency_key=(f"recon:{body.client_request_id}" if body.client_request_id else None),
    )
    await session.commit()
    return {**reconcile.event_out(event), "created": created}


@router.post("/stock/adjustments", status_code=201)
async def adjust(body: StockAdjustment, session: Session, admin: Admin) -> dict[str, Any]:
    event, created = await reconcile.adjust_stock(
        session,
        item_id=body.inventory_item_id,
        vendor_id=body.vendor_id,
        qty=body.qty,
        note=body.note,
        actor=admin.username,
        idempotency_key=(f"adjust:{body.client_request_id}" if body.client_request_id else None),
    )
    await session.commit()
    return {**reconcile.event_out(event), "created": created}
