"""Celeste: astrology chat with AI and human astrologers."""
from contextlib import asynccontextmanager
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from . import config, personas, settings
from .db import SessionLocal, upgrade
from .routes import admin, auth, chat, desk, pages
from .security import LoginRequired
from .web import render


MAX_UPLOAD = 6_000_000  # bytes; photos are the only large thing people send


@asynccontextmanager
async def lifespan(_app: FastAPI):
    upgrade()
    with SessionLocal() as db:
        settings.load(db)
        personas.seed(db)
    yield


app = FastAPI(title="Celeste", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=config.PKG_DIR / "static"), name="static")
for r in (pages, auth, chat, desk, admin):
    app.include_router(r.router)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.middleware("http")
async def security_headers(request: Request, call_next):
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > MAX_UPLOAD:
        return PlainTextResponse("That's too large.", 413)
    res = await call_next(request)
    res.headers["X-Content-Type-Options"] = "nosniff"
    res.headers["X-Frame-Options"] = "DENY"
    if request.url.path.startswith("/admin"):
        res.headers["Cache-Control"] = "no-store"  # the Back button shows nothing after logging out
    res.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return res


@app.exception_handler(LoginRequired)
def to_login(request: Request, _exc: LoginRequired):
    # After login, go back to the page. A submitted form can't be replayed, so return to where it was.
    admin = request.url.path.startswith("/admin")
    path = request.url.path if request.method == "GET" else "/admin" if admin else "/astrologers"
    return RedirectResponse(f"{'/admin' if admin else ''}/login?next={quote(path)}", 303)


@app.exception_handler(HTTPException)
async def errors(request: Request, exc: HTTPException):
    if request.url.path.startswith("/admin"):
        missing = exc.status_code == 404
        return render(request, "admin/error.html", None, exc.status_code, title="Page not found" if missing else "That can't be done",
                      message="It may have been deleted, or the address is wrong." if missing else exc.detail)
    if exc.status_code == 404 and not request.url.path.startswith(("/api/", "/static/")):
        return render(request, "404.html", None, 404)
    return await http_exception_handler(request, exc)
