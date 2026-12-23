"""FastAPI Application Factory for Tathvyn."""

import hmac
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from tathvyn.api.middleware import setup_error_handlers
from tathvyn.api.rate_limiter import RateLimitMiddleware
from tathvyn.api.v1.routes import router as v1_router
from tathvyn.application.service import VerificationApplicationService
from tathvyn.common.config import get_settings
from tathvyn.common.logging import get_logger

logger = get_logger("api_app")

MAX_BODY_SIZE = 64 * 1024  # 64 KB


class BodySizeLimitMiddleware:
    """Pure ASGI middleware enforcing 64KB body cap without buffering streaming responses."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        content_length = Headers(scope=scope).get("content-length")
        if content_length:
            try:
                parsed_length = int(content_length)
            except ValueError:
                parsed_length = -1
            if parsed_length < 0:
                resp = JSONResponse(
                    status_code=400,
                    content={"detail": "Invalid Content-Length header."},
                )
                await resp(scope, receive, send)
                return
            if parsed_length > MAX_BODY_SIZE:
                resp = JSONResponse(
                    status_code=413,
                    content={"detail": "Request body too large. Maximum allowed size is 64KB."},
                )
                await resp(scope, receive, send)
                return

        method = str(scope.get("method", "GET")).upper()
        if method not in ("POST", "PUT", "PATCH"):
            await self.app(scope, receive, send)
            return

        chunks: list[Message] = []
        total_bytes = 0
        while True:
            message = await receive()
            if message["type"] == "http.request":
                total_bytes += len(message.get("body", b""))
                if total_bytes > MAX_BODY_SIZE:
                    resp = JSONResponse(
                        status_code=413,
                        content={"detail": "Request body too large. Maximum allowed size is 64KB."},
                    )
                    await resp(scope, receive, send)
                    return
                chunks.append(message)
                if not message.get("more_body", False):
                    break
            else:
                chunks.append(message)
                if message["type"] == "http.disconnect":
                    break

        idx = 0

        async def replay_receive() -> Message:
            nonlocal idx
            if idx < len(chunks):
                msg = chunks[idx]
                idx += 1
                return msg
            return await receive()

        await self.app(scope, replay_receive, send)


class ApiKeyAuthMiddleware:
    """Optional Bearer token auth gate on verification routes when TATHVYN_API_KEY is set."""

    def __init__(self, app: ASGIApp, api_key: str) -> None:
        self.app = app
        self.api_key = api_key

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path", ""))
        method = str(scope.get("method", "GET")).upper()
        if (
            method != "OPTIONS"
            and path.startswith("/api/v1/")
            and not path.startswith("/api/v1/health")
        ):
            auth = Headers(scope=scope).get("authorization", "")
            token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
            if not token or not hmac.compare_digest(token, self.api_key):
                resp = JSONResponse(
                    status_code=401,
                    content={"detail": "Invalid or missing API key."},
                )
                await resp(scope, receive, send)
                return

        await self.app(scope, receive, send)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan context manager handling startup and shutdown hooks."""
    import asyncio

    logger.info("Initializing Tathvyn API server")
    # Initialize shared singletons on app.state
    from tathvyn.api.v1.routes import get_default_engine, get_default_job_queue
    from tathvyn.orchestration.degradation import get_degradation_controller
    from tathvyn.storage.cache import get_cache_manager

    if not getattr(app.state, "job_queue", None):
        app.state.job_queue = get_default_job_queue()
    if not getattr(app.state, "research_engine", None):
        app.state.research_engine = get_default_engine()
    if not getattr(app.state, "cache_manager", None):
        app.state.cache_manager = get_cache_manager()
    if not getattr(app.state, "degradation_controller", None):
        app.state.degradation_controller = get_degradation_controller()

    async def _warmup() -> None:
        try:
            from tathvyn.models.nli import DeBERTaNLIModel, probe_nli_model
            from tathvyn.models.reranker import BGERerankerModel

            nli = DeBERTaNLIModel()
            await nli.predict_batch([("Warmup premise.", "Warmup hypothesis.")])
            reranker = BGERerankerModel()
            await reranker.rerank("Warmup query", [("p1", "Warmup passage")])
            status = await asyncio.to_thread(probe_nli_model)
            if status.get("fallback"):
                logger.warning("ML model warmup completed in DEGRADED fallback state", nli=status)
            else:
                logger.info("ML models successfully warmed up in background", nli=status)
        except Exception as e:
            logger.warning("Model background warmup skipped or failed", error=str(e))

    warmup_task = asyncio.create_task(_warmup())
    yield
    if not warmup_task.done():
        warmup_task.cancel()
    logger.info("Shutting down Tathvyn API server")


def create_app() -> FastAPI:
    """Construct and configure the production FastAPI application."""
    settings = get_settings()

    # Disable interactive API docs in production to reduce attack surface
    _is_production = settings.environment == "production"

    app = FastAPI(
        title="Tathvyn API",
        description="Evidence-Grounded Automated Claim Verification & Adaptive Research Platform",
        version=settings.app_version,
        docs_url=None if _is_production else "/docs",
        redoc_url=None if _is_production else "/redoc",
        openapi_url=None if _is_production else "/openapi.json",
        lifespan=lifespan,
    )
    app.state.verification_service = VerificationApplicationService()

    # CORS configuration — restrict wildcard origins when credentials are enabled in production
    cors_origins = list(settings.cors_origins)
    if _is_production and "*" in cors_origins:
        logger.warning("Wildcard CORS origin disallowed in production with credentials; using domain whitelist")
        cors_origins = [o for o in cors_origins if o != "*"]
        if not cors_origins:
            cors_origins = [
                "https://tathvyn.web.app",
                "https://tathvyn-production.web.app",
                "https://tathvyn-production.firebaseapp.com",
            ]

    # Register Optional Bearer API Key Auth (before CORS so 401 responses get CORS headers)
    api_key = settings.api_key.get_secret_value().strip()
    if api_key:
        app.add_middleware(ApiKeyAuthMiddleware, api_key=api_key)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials="*" not in cors_origins,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    # Register Rate Limiting Middleware
    app.add_middleware(RateLimitMiddleware, max_requests=60, window_seconds=60)

    # Register Body Size Cap Middleware
    app.add_middleware(BodySizeLimitMiddleware)

    # Register RFC-7807 Problem Details Error Handlers
    setup_error_handlers(app)

    # Mount API Routers
    app.include_router(v1_router)

    # Locate web UI directory across development, container, and wheel installs
    candidate_paths = [
        os.path.join(os.getcwd(), "frontend", "dist"),
        os.path.join(os.getcwd(), "frontend"),
        os.path.join(os.getcwd(), "..", "frontend", "dist"),
        os.path.join(os.getcwd(), "..", "frontend"),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "frontend", "dist")),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "frontend")),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "frontend", "dist")),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "frontend")),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "dist")),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "frontend")),
        "/app/frontend/dist",
        "/app/frontend",
    ]
    web_dir = next((p for p in candidate_paths if os.path.isdir(p) and os.path.isfile(os.path.join(p, "index.html"))), None)
    if web_dir:
        app.mount("/", StaticFiles(directory=web_dir, html=True), name="web_ui")

    return app

