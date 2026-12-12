from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import AppEnvironment, Settings, get_settings
from app.db.session import get_session
from app.schemas.health import HealthOut

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live", response_model=HealthOut)
async def live(settings: Annotated[Settings, Depends(get_settings)]) -> HealthOut:
    return HealthOut(
        status="ok",
        app=settings.app_name,
        environment=settings.app_env.value,
        checks={"process": "ok"},
    )


@router.get("/ready", response_model=None)
async def ready(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> HealthOut | JSONResponse:
    try:
        await session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return JSONResponse(
            status_code=503,
            content={
                "status": "not_ready",
                "app": settings.app_name,
                "environment": settings.app_env.value,
                "checks": {"database": "unavailable"},
            },
        )
    return HealthOut(
        status="ok",
        app=settings.app_name,
        environment=settings.app_env.value,
        checks={
            "process": "ok",
            "database": "ok",
            "fixture_mode": (
                "ok"
                if settings.sheets_data_mode.value == "fixtures"
                or settings.app_env is not AppEnvironment.PRODUCTION
                else "production"
            ),
        },
    )


@router.get("", response_model=HealthOut, include_in_schema=False)
async def health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthOut:
    return await live(settings)
