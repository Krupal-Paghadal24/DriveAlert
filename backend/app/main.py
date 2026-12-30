from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import Settings, load_settings
from app.db import build_engine, build_session_factory, check_db_connection
from app.email_sender import BrevoEmailSender, EmailSender
from app.routes_auth import router as auth_router
from app.routes_drives import router as drives_router
from app.routes_profile import router as profile_router
from app.routes_reminders import router as reminders_router

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    email_sender: EmailSender | None = None,
) -> FastAPI:
    resolved_settings = settings if settings is not None else load_settings()
    engine = build_engine(resolved_settings)
    session_factory = build_session_factory(engine)
    resolved_sender = (
        email_sender if email_sender is not None else BrevoEmailSender(resolved_settings)
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            yield
        finally:
            app.state.engine.dispose()

    app = FastAPI(title="DriveAlert API", lifespan=lifespan)
    app.state.settings = resolved_settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.email_sender = resolved_sender

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved_settings.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
        logger.error("Unhandled server error (%s)", type(exc).__name__)
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    @app.get("/health")
    def health(request: Request) -> JSONResponse:
        if check_db_connection(request.app.state.engine):
            return JSONResponse(
                status_code=200,
                content={"status": "ok", "database": "ok"},
            )
        return JSONResponse(
            status_code=503,
            content={"status": "degraded", "database": "unreachable"},
        )

    app.include_router(auth_router)
    app.include_router(profile_router)
    app.include_router(drives_router)
    app.include_router(reminders_router)

    return app


app = create_app()
