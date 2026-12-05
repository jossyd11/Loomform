import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .api import admin, auth, code, finish, jobs, parallax, props, tokens
from .config import Settings, get_settings
from .context import AppContext, build_context

log = logging.getLogger("loomform")
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


def create_app(settings: Settings | None = None, ctx: AppContext | None = None) -> FastAPI:
    settings = settings or get_settings()
    ctx = ctx or build_context(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        stop = threading.Event()
        thread = None
        if settings.embedded_worker:
            from .jobs.worker import loop
            thread = threading.Thread(target=loop, args=(ctx, stop), daemon=True)
            thread.start()
        yield
        stop.set()
        if thread:
            thread.join(timeout=5)

    app = FastAPI(title="Loomform API", version="0.1.0", lifespan=lifespan,
                  docs_url=None if settings.env == "prod" else "/api/docs",
                  redoc_url=None, openapi_url=None if settings.env == "prod" else "/api/openapi.json")
    app.state.ctx = ctx

    if settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
                           allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # CSRF: a browser form on another site cannot set this header.
        bearer = request.headers.get("authorization", "").lower().startswith("bearer ")
        if (request.method in UNSAFE and request.url.path.startswith("/api") and not bearer
                and request.headers.get("x-requested-with") != "loomform"):
            return JSONResponse({"detail": "Missing X-Requested-With header."}, status_code=403)
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    app.include_router(auth.router)
    app.include_router(jobs.router)
    app.include_router(finish.router)
    app.include_router(code.router)
    app.include_router(parallax.router)
    app.include_router(props.router)
    app.include_router(tokens.router)
    app.include_router(admin.router)
    return app


def app_factory() -> FastAPI:  # uvicorn loomform.main:app_factory --factory
    return create_app()
