import asyncio
from contextlib import asynccontextmanager, suppress
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .api import chat, commerce, groups, health, identity, observability, preferences
from .api.limits import BodyLimit
from .commerce.errors import Rejected
from .commerce.orders import simulator
from .db.session import engine
from .mcp_server.server import authenticated_mcp, server
from .settings import WEB_DIST, settings


@asynccontextmanager
async def lifespan(app):
    async with server.session_manager.run():
        worker = asyncio.create_task(simulator())
        try:
            yield
        finally:
            if chat.running:
                _, unfinished = await asyncio.wait(tuple(chat.running), timeout=5)
                for task in unfinished:
                    task.cancel()
                await asyncio.gather(*unfinished, return_exceptions=True)
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker
            await engine.dispose()


app = FastAPI(title="Twiggy Genie", lifespan=lifespan, redirect_slashes=False)
app.add_middleware(BodyLimit)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["localhost", "127.0.0.1", urlsplit(settings.public_origin).hostname],
)
app.include_router(health.router)
app.include_router(identity.router)
app.include_router(commerce.router)
app.include_router(chat.router)
app.include_router(preferences.router)
app.include_router(groups.router)
app.include_router(observability.router)


@app.exception_handler(Rejected)
async def rejected(request, exc):
    return JSONResponse(
        exc.payload,
        exc.status,
        headers={"WWW-Authenticate": "Bearer"} if exc.status == 401 else None,
    )


@app.exception_handler(RequestValidationError)
@app.exception_handler(ValidationError)
async def invalid(request, exc):
    return JSONResponse(
        {
            "code": "INVALID_REQUEST",
            "fields": [list(err["loc"]) for err in exc.errors()],
        },
        422,
    )


@app.exception_handler(SQLAlchemyError)
async def unavailable(request, exc):
    return JSONResponse({"code": "DATABASE_UNAVAILABLE", "retryable": True}, 503)


@app.middleware("http")
async def guard(request: Request, call_next):
    if (
        request.method != "GET"
        and request.headers.get("origin", settings.public_origin) != settings.public_origin
    ):
        return JSONResponse({"code": "FORBIDDEN"}, 403)
    response = await call_next(request)
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    if request.url.path.startswith(("/api", "/mcp")):
        response.headers["Cache-Control"] = "no-store"
    return response


if (WEB_DIST / "index.html").is_file():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"))

    @app.get("/")
    @app.get("/app")
    @app.get("/app/{path:path}")
    def frontend():
        return FileResponse(WEB_DIST / "index.html")


app.mount("/", authenticated_mcp)
