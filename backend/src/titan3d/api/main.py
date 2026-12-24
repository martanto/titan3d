"""FastAPI application factory.

``create_app()`` wires settings, logging, the configured database, the job dispatcher and the routers. When ``frontend/dist`` exists it is served
at ``/``, so ``uv run titan3d serve`` runs the whole app on one port.
"""

import base64
import secrets
from pathlib import Path
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

from loguru import logger
from fastapi import FastAPI, Request, HTTPException
from starlette.types import ASGIApp
from fastapi.responses import Response, FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.middleware.trustedhost import TrustedHostMiddleware

from titan3d.api import API_PREFIX, API_VERSION
from titan3d.config import Settings, get_settings
from titan3d.logging import setup_logging
from titan3d.version import package_version
from titan3d.api.errors import AppError
from titan3d.api.routes import (
    dems,
    queue,
    health,
    system,
    scenarios,
    simulations,
    capabilities,
)
from titan3d.db.database import Database
from titan3d.db.migration import prepare
from titan3d.api.workers.dispatcher import Dispatcher
from titan3d.api.controllers.dem_controller import DemController
from titan3d.api.controllers.system_controller import SystemController
from titan3d.api.controllers.scenario_controller import ScenarioController
from titan3d.api.controllers.simulation_controller import SimulationController


OPEN_PATHS = {f"{API_PREFIX}/health", f"{API_PREFIX}/health/ready"}

DESCRIPTION = """
Titan2D-style depth-averaged granular-flow simulations (block-and-ash flows,
debris avalanches) on uploaded DEMs.

Typical flow: upload or pick a DEM (`/dems`), submit a scenario
(`POST /simulations`), poll its progress (`GET /simulations/{id}`), then load
the viewer bundle (`/simulations/{id}/result`) and GIS artifacts.
"""


class BasicAuthMiddleware(BaseHTTPMiddleware):
    """HTTP basic auth for every path except the health check."""

    def __init__(self, app: ASGIApp, user: str, password: str):
        super().__init__(app)
        self.user, self.password = user.encode(), password.encode()

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        """Reject requests without valid credentials."""
        if request.url.path in OPEN_PATHS or request.method == "OPTIONS":
            return await call_next(request)
        header = request.headers.get("authorization", "")
        if header.lower().startswith("basic "):
            try:
                user, _, pwd = base64.b64decode(header[6:]).partition(b":")
            except ValueError:
                user, pwd = b"", b""
            if secrets.compare_digest(user, self.user) and secrets.compare_digest(
                pwd, self.password
            ):
                return await call_next(request)
        return Response(
            "Authentication required",
            status_code=401,
            headers={"WWW-Authenticate": 'Basic realm="titan3d"'},
        )


def _mount_frontend(app: FastAPI, dist: Path) -> None:
    index = dist / "index.html"
    if not index.is_file():
        logger.info("frontend build not found at {} — serving API only", dist)
        return
    logger.info("serving frontend from {}", dist)
    root = dist.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        target = (root / path).resolve()
        if path and target.is_file() and target.is_relative_to(root):
            # Vite emits content-hashed file names under assets/: cache them forever
            immutable = target.parent.name == "assets"
            cache = "public, max-age=31536000, immutable" if immutable else "no-cache"
            return FileResponse(target, headers={"Cache-Control": cache})
        # index.html must revalidate so a rebuilt frontend is picked up immediately
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


def create_app(
    settings: Settings | None = None, *, serve_frontend: bool = True
) -> FastAPI:
    """Build the FastAPI application."""
    settings = settings or get_settings()
    frontend_mounted = (
        serve_frontend and (settings.frontend_dist / "index.html").is_file()
    )
    settings.ensure_dirs()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        database = Database(settings)
        try:
            with database.exclusive():
                prepare(database, settings)
                setup_logging(settings.log_level, settings.logs_dir / "titan3d.log")
                dispatcher = Dispatcher(settings, database=database)
                dems_ctl = DemController(settings, database)
                app.state.settings = settings
                app.state.dems = dems_ctl
                app.state.dispatcher = dispatcher
                app.state.simulations = SimulationController(
                    settings, dems_ctl, dispatcher
                )
                app.state.scenarios = ScenarioController()
                app.state.system = SystemController(
                    settings, dispatcher, frontend_mounted=frontend_mounted
                )
                dispatcher.recover()
                dems_ctl.retire_builtin()
                dispatcher.start()
                logger.info(
                    "titan3d {} ready (output: {})",
                    package_version(),
                    settings.output_dir,
                )
                try:
                    yield
                finally:
                    await dispatcher.stop()
                    dems_ctl.shutdown()
        finally:
            database.dispose()

    app = FastAPI(
        title="titan3d",
        debug=settings.app_debug,
        version=API_VERSION,
        description=DESCRIPTION,
        lifespan=lifespan,
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url=f"{API_PREFIX}/docs",
        swagger_ui_oauth2_redirect_url=f"{API_PREFIX}/docs/oauth2-redirect",
        redoc_url=None,
    )

    @app.exception_handler(AppError)
    async def app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

    app.add_middleware(GZipMiddleware, minimum_size=2048)
    if settings.basic_auth_enabled:
        app.add_middleware(
            BasicAuthMiddleware,
            user=settings.basic_auth_user or "",
            password=settings.basic_auth_password or "",
        )
        logger.info("HTTP basic auth enabled")

    @app.middleware("http")
    async def versioned_api(
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        path = request.url.path
        if (path == "/api" or path.startswith("/api/")) and not (
            path == API_PREFIX or path.startswith(f"{API_PREFIX}/")
        ):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        return await call_next(request)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.app_cors_origin,
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=False,
    )
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=settings.trusted_hosts, www_redirect=False
    )

    for r in (
        health.router,
        queue.router,
        capabilities.router,
        dems.router,
        simulations.router,
        scenarios.router,
        system.router,
    ):
        app.include_router(r, prefix=API_PREFIX)
    if serve_frontend:
        _mount_frontend(app, settings.frontend_dist)
    return app


def create_api_app(settings: Settings | None = None) -> FastAPI:
    """Build an API-only application, even when a frontend build exists."""
    return create_app(settings, serve_frontend=False)
