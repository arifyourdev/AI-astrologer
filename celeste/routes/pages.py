"""Public pages, free tools and the account page."""
import logging
import math
import threading
from collections import defaultdict
from datetime import date, timedelta
from functools import lru_cache

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import ai, astro, geo, settings
from ..db import get_db
from ..models import Astrologer, Conversation, Horoscope, User
from ..security import client_ip, current_user, page_user, tools_limiter
from ..web import render

router = APIRouter()
log = logging.getLogger("celeste.pages")


def approved(db: Session) -> list[Astrologer]:
    """Available first; among those, featured, then people, then AI."""
    rows = db.query(Astrologer).filter_by(status="approved").order_by(Astrologer.id).all()
    return sorted(rows, key=lambda a: (not a.available, not a.featured, a.kind == "ai"))


TOPIC_CARDS = [  # topic, icon, hue; each has at least one AI astrologer behind it
    ("Love", "heart", 345), ("Marriage", "rings", 32), ("Career", "briefcase", 160), ("Finance", "chart", 195),
    ("Family", "home", 12), ("Kundli", "kundli", 255), ("Compatibility", "scale", 320), ("Education", "book", 215),
    ("Self-growth", "sprout", 135), ("Numerology", "hash", 24), ("Tarot", "cards", 280), ("Remedies", "lamp", 45),
]


def hero_scenes(everyone: list[Astrologer]) -> list[tuple[str, Astrologer | None]]:
    """The three pictures lead to their own astrologer, or to someone else if an admin has removed them."""
    by_slug = {a.slug: a for a in everyone}
    wanted = [("moon", "luna"), ("sun", "celeste"), ("saturn", "vedant")]
    spare = iter([a for a in everyone if a.slug not in {s for _, s in wanted}])
    return [(scene, by_slug.get(slug) or next(spare, None)) for scene, slug in wanted]


@lru_cache(maxsize=2)
def sky_on(day: date) -> dict:
    """Where the planets really are, for the strip on the home page."""
    planets = astro.compute_chart(day.isoformat(), "", 0, 0, "UTC", "western")["planets"]
    by_name = {p["name"]: p for p in planets}
    angle = (by_name["Moon"]["lon"] - by_name["Sun"]["lon"]) % 360
    phases = ["New Moon", "Waxing crescent", "First quarter", "Waxing gibbous", "Full Moon", "Waning gibbous",
              "Last quarter", "Waning crescent"]
    return {"planets": [p for p in planets if p["name"] != "North Node"], "sun_sign": by_name["Sun"]["sign"],
            "phase": phases[round(angle / 45) % 8], "lit": round((1 - math.cos(math.radians(angle))) * 50)}


@router.get("/")
def home(request: Request, user: User | None = Depends(current_user), db: Session = Depends(get_db)):
    everyone, sky = approved(db), sky_on(ai.site_today())
    chart = ai.user_chart(user, user.preferred_style) if user else None
    name = (chart["moon_sign"] if user.preferred_style == "vedic" else chart["sun_sign"]) if chart else sky["sun_sign"]
    sign = next(s for s in astro.SIGNS if s[0] == name)
    # Shown at once if it's already written; otherwise the page asks for it after loading.
    return render(request, "home.html", user, astrologers=everyone[:8], available=sum(a.available for a in everyone),
                  languages=len({s for a in everyone for s in a.languages}), free=settings.get("free_ai_messages"),
                  topics=[t for t in TOPIC_CARDS if any(t[0] in a.specialties for a in everyone)],
                  scenes=hero_scenes(everyone), sky=sky, **reading(db, sign, "today", write=False))


@router.get("/astrologers")
def astrologers(request: Request, kind: str = "", style: str = "", topic: str = "", language: str = "",
                online: bool = False, user: User | None = Depends(current_user), db: Session = Depends(get_db)):
    everyone = approved(db)
    shown = [a for a in everyone
             if (not kind or a.kind == kind) and (not style or style in a.styles)
             and (not topic or topic in a.specialties) and (not language or language in a.languages)
             and (not online or a.available)]
    return render(
        request, "astrologers.html", user, astrologers=shown,
        topics=sorted({s for a in everyone for s in a.specialties}),
        languages=sorted({s for a in everyone for s in a.languages}),
        f={"kind": kind, "style": style, "topic": topic, "language": language, "online": online})


@router.get("/astrologers/{slug}")
def astrologer(request: Request, slug: str, notice: str = "", user: User | None = Depends(current_user),
               db: Session = Depends(get_db)):
    row = db.query(Astrologer).filter_by(slug=slug, status="approved").first()
    if not row:
        raise HTTPException(404)
    return render(request, "astrologer.html", user, a=row, notice=notice)


@router.get("/kundli")
def kundli(request: Request, user: User | None = Depends(current_user)):
    return render(request, "chart.html", user, system="vedic")


@router.get("/birth-chart")
def birth_chart(request: Request, user: User | None = Depends(current_user)):
    return render(request, "chart.html", user, system="western")


@router.get("/api/places")
def places(request: Request, q: str = ""):
    if tools_limiter.blocked(f"places:{client_ip(request)}"):
        raise HTTPException(429, "Too many searches. Wait a moment.")
    return geo.search(q[:80])


class ChartRequest(BaseModel):
    birth_date: date
    birth_time: str = Field("", pattern=r"^(([01]\d|2[0-3]):[0-5]\d)?$")
    place: str = Field(min_length=2, max_length=200)
    system: str = Field("vedic", pattern="^(vedic|western)$")


def find_place(label: str) -> dict | None:
    found = geo.search(label.strip()[:200])
    return next((p for p in found if p["label"] == label), found[0] if found else None)


@router.post("/api/chart")
def chart(req: ChartRequest, request: Request):
    if tools_limiter.blocked(f"chart:{client_ip(request)}"):
        raise HTTPException(429, "Too many charts at once. Wait a moment.")
    place = find_place(req.place)
    if not place:
        raise HTTPException(422, "We couldn't find that place. Try the nearest larger town.")
    try:
        result = astro.compute_chart(req.birth_date.isoformat(), req.birth_time, place["lat"], place["lon"],
                                     place["tz"], req.system)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return result | {"place": place["label"]}


PERIODS = ["today", "tomorrow", "week", "month"]
_writing: dict[str, threading.Lock] = defaultdict(threading.Lock)


def period_dates(period: str) -> tuple[str, str, date, date]:
    """(database key, label, first day, last day)"""
    day = ai.site_today()
    if period == "week":
        start = day - timedelta(days=day.weekday())
        year, week, _ = day.isocalendar()
        return f"{year}-W{week:02d}", f"Week of {start.day} {start:%B %Y}", start, start + timedelta(days=6)
    if period == "month":
        start = day.replace(day=1)
        return f"{day:%Y-%m}", f"{day:%B %Y}", start, (start + timedelta(days=31)).replace(day=1) - timedelta(days=1)
    if period == "tomorrow":
        day += timedelta(days=1)
    return day.isoformat(), f"{day:%A}, {day.day} {day:%B %Y}", day, day


def reading(db: Session, sign: tuple, period: str, write: bool = True) -> dict:
    key, label, start, end = period_dates(period)
    find = lambda: db.query(Horoscope).filter_by(sign=sign[0], period_key=key).first()
    row = find()
    if not row and write:
        with _writing[sign[0] + key]:  # one request writes it, the rest wait and reuse it
            row = find()
            if not row and settings.get("ai_enabled") and not tools_limiter.blocked("horoscope-writes"):
                try:
                    row = Horoscope(sign=sign[0], period_key=key, content=ai.write_horoscope(sign[0], label, start, end))
                    db.add(row)
                    db.commit()
                except IntegrityError:
                    db.rollback()
                    row = find()
                except Exception:
                    log.exception("Could not write horoscope for %s %s", sign[0], key)
                    row = None
    return {"sign": sign, "period": period, "periods": PERIODS, "label": label, "reading": row.content if row else None,
            "pending": not row and not write}


@router.get("/horoscope")
def horoscopes():
    name = sky_on(ai.site_today())["sun_sign"].lower()
    return RedirectResponse(f"/horoscope/{name}", 307)


@router.get("/horoscope/{slug}")
def horoscope(request: Request, slug: str, period: str = "today", part: bool = False,
              user: User | None = Depends(current_user), db: Session = Depends(get_db)):
    sign = next((s for s in astro.SIGNS if s[0].lower() == slug.lower()), None)
    if not sign or period not in PERIODS:
        raise HTTPException(404)
    return render(request, "reader.html" if part else "horoscope.html", user, **reading(db, sign, period))


@router.get("/account")
def account(request: Request, saved: bool = False, user: User = Depends(page_user), db: Session = Depends(get_db)):
    chats = (db.query(Conversation).filter_by(user_id=user.id).order_by(Conversation.updated_at.desc()).limit(30).all())
    return render(request, "account.html", user, chats=chats, saved=saved, error=None)


@router.post("/account")
def save_account(request: Request, name: str = Form(..., min_length=1, max_length=80), birth_date: str = Form(""),
                 birth_time: str = Form(""), birth_place: str = Form("", max_length=200),
                 preferred_style: str = Form("vedic", pattern="^(vedic|western)$"),
                 user: User = Depends(page_user), db: Session = Depends(get_db)):
    error, place = None, None
    if birth_place.strip():
        place = find_place(birth_place)
        if not place:
            error = "We couldn't find that birth place. Pick one from the list, or try the nearest larger town."
    if birth_date and not error:
        try:
            where = place or {"lat": 0, "lon": 0, "tz": "UTC"}
            astro.compute_chart(birth_date, birth_time, where["lat"], where["lon"], where["tz"])
        except ValueError as e:
            error = str(e)
    if error:
        chats = db.query(Conversation).filter_by(user_id=user.id).order_by(Conversation.updated_at.desc()).limit(30).all()
        return render(request, "account.html", user, 422, chats=chats, saved=False, error=error)
    user.name, user.birth_date, user.birth_time = name.strip() or user.name, birth_date, birth_time
    user.birth_place = place["label"] if place else ""
    user.birth_lat, user.birth_lon = (place["lat"], place["lon"]) if place else (None, None)
    user.birth_tz = place["tz"] if place else ""
    user.preferred_style = preferred_style
    db.commit()
    return RedirectResponse("/account?saved=1", 303)
