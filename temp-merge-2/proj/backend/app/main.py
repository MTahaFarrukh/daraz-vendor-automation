import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import (
    auth,
    dashboard,
    finance,
    health,
    integrations,
    internal,
    inventory,
    mappings,
    matching,
    orders,
    sourcing,
    stock,
)
from app.core.config import Settings, get_settings
from app.core.errors import ApplicationError, RateLimitError
from app.core.logging import configure_logging, request_id_ctx
from app.db.session import dispose_engine

logger = logging.getLogger(__name__)

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _normalized_origin(origin: str) -> str:
    return origin.rstrip("/").lower()


def _allowed_origins(settings: Settings) -> set[str]:
    origins = {settings.app_base_url, *settings.cors_origin_list}
    if not settings.is_production:
        origins.update(
            {
                "http://localhost:3000",
                "http://127.0.0.1:3000",
                "http://localhost:8000",
                "http://127.0.0.1:8000",
            }
        )
    return {_normalized_origin(origin) for origin in origins if origin}


def create_app(settings: Settings | None = None) -> FastAPI:
    app_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        configure_logging(app_settings.log_level)
        yield
        await dispose_engine()

    app = FastAPI(
        title=app_settings.app_name,
        version="0.1.0",
        docs_url="/docs",
        redoc_url=None,
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = app_settings

    allowed_origins = _allowed_origins(app_settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(allowed_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=[
            "Content-Type",
            "Authorization",
            "X-Internal-Timestamp",
            "X-Internal-Signature",
            "X-Request-ID",
        ],
        expose_headers=["X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid4())
        request.state.request_id = request_id
        request_id_ctx.set(request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            logger.exception(
                "Unhandled request error",
                extra={"method": request.method, "path": request.url.path},
            )
            raise
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if request.url.path.startswith(("/api/", "/internal/")):
            response.headers["Cache-Control"] = "no-store"
        logger.info(
            "HTTP request",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        return response

    @app.middleware("http")
    async def enforce_origin(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if request.method.upper() not in SAFE_METHODS:
            origin = request.headers.get("Origin")
            if origin and _normalized_origin(origin) not in allowed_origins:
                return JSONResponse(
                    status_code=403,
                    content={
                        "error": {
                            "code": "origin_not_allowed",
                            "message": "Request origin is not allowed",
                        }
                    },
                )
        return await call_next(request)

    @app.exception_handler(ApplicationError)
    async def application_error_handler(request: Request, exc: ApplicationError) -> JSONResponse:
        headers = {"Retry-After": "300"} if isinstance(exc, RateLimitError) else None
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "request_id": getattr(request.state, "request_id", None),
                }
            },
            headers=headers,
        )

    app.include_router(health.router)
    app.include_router(auth.router, prefix=app_settings.api_v1_prefix)
    app.include_router(inventory.router, prefix=app_settings.api_v1_prefix)
    app.include_router(orders.router, prefix=app_settings.api_v1_prefix)
    app.include_router(matching.router, prefix=app_settings.api_v1_prefix)
    app.include_router(mappings.router, prefix=app_settings.api_v1_prefix)
    app.include_router(integrations.router, prefix=app_settings.api_v1_prefix)
    app.include_router(finance.router, prefix=app_settings.api_v1_prefix)
    app.include_router(sourcing.router, prefix=app_settings.api_v1_prefix)
    app.include_router(dashboard.router, prefix=app_settings.api_v1_prefix)
    app.include_router(stock.router, prefix=app_settings.api_v1_prefix)
    app.include_router(internal.router)

    @app.get("/", include_in_schema=False)
    async def root() -> dict[str, str]:
        return {
            "app": app_settings.app_name,
            "status": "ok",
            "docs": "/docs",
            "health": "/health/live",
        }

    return app


app = create_app()
