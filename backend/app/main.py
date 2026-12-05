"""FastAPI application entrypoint for TablePulse AI."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from .auth import LoginRateLimiter, decode_access_token
from .config import Settings, get_settings
from .routers.analytics_router import router as analytics_router
from .routers.auth_router import router as auth_router
from .routers.cameras_router import router as cameras_router
from .routers.cv_ingest_router import router as cv_ingest_router
from .routers.demo_router import router as demo_router
from .routers.intelligence_router import router as intelligence_router
from .routers.notifications_router import router as notifications_router
from .routers.reservations_router import router as reservations_router
from .routers.settings_router import router as settings_router
from .routers.tables_router import router as tables_router
from .routers.video_test_router import router as video_test_router
from .routers.waitlist_router import router as waitlist_router
from .services.crypto import CredentialVault
from .services.cv_runner import CVRunnerService
from .services.demo_svc import DemoService
from .services.state_manager import StateManager, to_notification_public, to_table_public
from .services.video_testing_svc import VideoTestingService
from .services.ws_manager import WebSocketManager
from .storage.firestore_store import FirestoreStorage
from .storage.sqlite_store import SQLiteStorage


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    cfg.ensure_runtime_keys()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if cfg.db_backend.lower() == "firestore":
            store = FirestoreStorage(cfg.firebase_project_id, cfg.google_application_credentials)
        else:
            store = SQLiteStorage(cfg.sqlite_path)
        store.initialize()

        ws_manager = WebSocketManager()
        ws_manager.set_loop(asyncio.get_running_loop())
        state_manager = StateManager(store, ws_manager)

        vault = CredentialVault(cfg.credential_encryption_key)
        cv_runner = CVRunnerService(store, vault, state_manager, cfg)
        demo_service = DemoService(store, vault, state_manager, ws_manager)
        video_testing = VideoTestingService(ws_manager)

        app.state.settings = cfg
        app.state.store = store
        app.state.login_rate_limiter = LoginRateLimiter()
        app.state.vault = vault
        app.state.ws_manager = ws_manager
        app.state.state_manager = state_manager
        app.state.cv_runner = cv_runner
        app.state.demo_service = demo_service
        app.state.video_testing = video_testing
        try:
            yield
        finally:
            demo_service.stop_auto_cycle()
            video_testing.stop_all()
            cv_runner.stop_all()
            if hasattr(store, "close"):
                store.close()

    app = FastAPI(
        title=cfg.app_name,
        version="0.2.0",
        description="AI-Powered Restaurant Table Occupancy & Management Platform",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    class SecurityHeadersMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next):
            response = await call_next(request)
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("X-Frame-Options", "DENY")
            response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
            response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data: blob:; connect-src 'self' ws: wss:; frame-ancestors 'none'; object-src 'none'; base-uri 'self'",
            )
            if request.url.scheme == "https" and cfg.app_env.lower() == "production":
                response.headers.setdefault(
                    "Strict-Transport-Security",
                    "max-age=31536000; includeSubDomains",
                )
            return response

    app.add_middleware(SecurityHeadersMiddleware)
    if cfg.trusted_proxy_list:
        app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=cfg.trusted_proxy_list)

    app.include_router(auth_router)
    app.include_router(settings_router)
    app.include_router(cameras_router)
    app.include_router(tables_router)
    app.include_router(waitlist_router)
    app.include_router(reservations_router)
    app.include_router(notifications_router)
    app.include_router(analytics_router)
    app.include_router(intelligence_router)
    app.include_router(demo_router)
    app.include_router(video_test_router)
    app.include_router(cv_ingest_router)

    if cfg.app_env.lower() == "production":
        _prod_logger = logging.getLogger(__name__)

        @app.exception_handler(Exception)
        async def _prod_exception_handler(request: Request, exc: Exception):
            _prod_logger.exception("Unhandled exception on %s %s", request.method, request.url.path, exc_info=exc)
            return JSONResponse(
                status_code=500,
                content={"detail": "Internal server error"},
            )

    @app.get("/api/health")
    async def health() -> dict:
        return {
            "status": "ok",
            "app": cfg.app_name,
            "db_backend": cfg.db_backend,
        }

    @app.websocket("/ws/live")
    async def websocket_live(websocket: WebSocket, token: str = Query(...)) -> None:
        try:
            payload = decode_access_token(token, settings=app.state.settings)
            jti = payload.get("jti", "")
            if jti and app.state.store.is_token_revoked(jti):
                await websocket.close(code=1008)
                return
            user_row = app.state.store.get_user_by_id(payload["sub"])
            restaurant_id = payload["restaurant_id"]
            if not user_row or not user_row["is_active"] or user_row["restaurant_id"] != restaurant_id:
                await websocket.close(code=1008)
                return
        except Exception:
            await websocket.close(code=1008)
            return

        ws_mgr: WebSocketManager = app.state.ws_manager
        await ws_mgr.connect(restaurant_id, websocket)
        try:
            tables = [to_table_public(r).model_dump() for r in app.state.store.list_tables(restaurant_id)]
            notifications = [
                to_notification_public(r).model_dump()
                for r in app.state.store.list_notifications(restaurant_id, limit=30)
            ]
            overview = app.state.state_manager.build_overview(restaurant_id).model_dump()
            await websocket.send_json(
                {
                    "type": "snapshot",
                    "data": {
                        "overview": overview,
                        "tables": tables,
                        "notifications": notifications,
                    },
                }
            )
            while True:
                msg = await websocket.receive_text()
                if msg == "ping":
                    await websocket.send_json({"type": "pong"})
        except WebSocketDisconnect:
            ws_mgr.disconnect(restaurant_id, websocket)
        except Exception:
            ws_mgr.disconnect(restaurant_id, websocket)

    return app


app = create_app()
