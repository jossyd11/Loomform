import logging
import threading
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .api import admin, auth, code, finish, jobs, parallax, props, tokens
from .config import Settings, get_settings
from .context import AppContext, build_context

log = logging.getLogger("loomform")
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
# three.js loads textures from blob: URLs; the page's own scripts and styles come from this site.
PAGE_CSP = ("default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; connect-src 'self' blob:; "
            "frame-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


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
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/sandbox/"):
            # The code-preview frame: it may run scripts (including generated code via new Function) but may not
            # load or send anything. It is embedded by this site only.
            response.headers["Content-Security-Policy"] = ("default-src 'none'; script-src 'self' 'unsafe-eval'; "
                                                           "style-src 'unsafe-inline'; img-src data: blob:; frame-ancestors 'self'")
            response.headers["X-Frame-Options"] = "SAMEORIGIN"
        else:
            response.headers.setdefault("X-Frame-Options", "DENY")
            if settings.static_dir and not request.url.path.startswith("/api"):
                response.headers.setdefault("Content-Security-Policy", PAGE_CSP)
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
    if settings.static_dir:
        _serve_web_app(app, Path(settings.static_dir))
    return app


def _serve_web_app(app: FastAPI, root: Path) -> None:
    """Serve the built web app, with index.html for any path the app handles itself."""
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles

    if not (root / "index.html").is_file():
        raise RuntimeError(f"LOOMFORM_STATIC_DIR={root} has no index.html. Build the web app first (npm run build).")
    root = root.resolve()
    app.mount("/assets", StaticFiles(directory=root / "assets"), name="assets")
    app.mount("/sandbox", StaticFiles(directory=root / "sandbox"), name="sandbox")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "Not found.")
        candidate = (root / path).resolve()
        if path and root in candidate.parents and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(root / "index.html")


def app_factory() -> FastAPI:  # uvicorn loomform.main:app_factory --factory
    return create_app()
