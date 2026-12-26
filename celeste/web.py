"""Template rendering shared by all page routes."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from . import astro, config, settings
from .models import User, utcnow

templates = Jinja2Templates(directory=config.PKG_DIR / "templates")
templates.env.globals["SIGNS"] = astro.SIGNS
templates.env.globals["SIGN_DATES"] = dict(zip((s[0] for s in astro.SIGNS), [
    "21 Mar to 19 Apr", "20 Apr to 20 May", "21 May to 20 Jun", "21 Jun to 22 Jul", "23 Jul to 22 Aug", "23 Aug to 22 Sep",
    "23 Sep to 22 Oct", "23 Oct to 21 Nov", "22 Nov to 21 Dec", "22 Dec to 19 Jan", "20 Jan to 18 Feb", "19 Feb to 20 Mar"]))
templates.env.globals["setting"] = settings.get
templates.env.filters["pairs"] = lambda items: [(i, i) for i in items]  # <select> options
# Changes whenever a static file does, so browsers never keep a stale copy after a deploy.
templates.env.globals["asset_version"] = int(max(
    p.stat().st_mtime for p in (config.PKG_DIR / "static").rglob("*") if p.is_file()))


def local_time(value: datetime | None, fmt: str = "%d %b %Y, %H:%M") -> str:
    return value.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(config.SITE_TZ)).strftime(fmt) if value else ""


def ago(value: datetime | None) -> str:
    if not value:
        return "never"
    minutes = int((utcnow() - value).total_seconds() // 60)
    for size, unit in ((1440, "day"), (60, "hour"), (1, "minute")):
        if minutes >= size:
            n = minutes // size
            return f"{n} {unit}{'s' if n > 1 else ''} ago"
    return "just now"


templates.env.filters |= {"when": local_time, "ago": ago}


def render(request: Request, template: str, user: User | None, status_code: int = 200, /, **ctx) -> HTMLResponse:
    return templates.TemplateResponse(request, template, {"user": user, **ctx}, status_code=status_code)
