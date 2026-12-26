"""For human astrologers: apply, photo, desk, going online."""
import asyncio
import re
import secrets
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy.orm import Session

from .. import photos, stats
from ..db import SessionLocal, get_db
from ..hub import desk_group, hub
from ..models import Astrologer, Conversation, User
from ..security import page_user, user_from_cookie
from ..web import render

router = APIRouter()
TOPICS = ["Birth chart", "Career", "Compatibility", "Dasha", "Education", "Family", "Finance", "Kundli", "Love",
          "Marriage", "Numerology", "Remedies", "Self-growth", "Tarot", "Transits", "Vastu"]
LANGUAGES = ["Bengali", "English", "Gujarati", "Hindi", "Kannada", "Malayalam", "Marathi", "Odia", "Punjabi", "Tamil",
             "Telugu", "Urdu"]
OFFLINE_AFTER = 20  # seconds without any open page; survives refreshes and moving between chats
_tasks: set[asyncio.Task] = set()


def desk_left(astrologer_id: int) -> None:
    """Set an astrologer offline if they don't come back shortly after closing their last page."""
    async def check():
        await asyncio.sleep(OFFLINE_AFTER)
        if not hub.connected(desk_group(astrologer_id)):
            with SessionLocal() as db:
                db.query(Astrologer).filter_by(id=astrologer_id).update({"is_online": False})
                db.commit()
    task = asyncio.create_task(check())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def new_slug(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "astrologer"
    return f"{base[:60]}-{secrets.token_hex(3)}"


class ProfileForm:
    """The public profile, filled in by astrologers themselves or by an admin."""

    def __init__(self, name: str = Form("", max_length=80), tagline: str = Form("", max_length=140),
                 bio: str = Form("", max_length=2000), specialties: list[str] = Form([]), languages: list[str] = Form([]),
                 styles: list[str] = Form([]), experience_years: int = Form(0, ge=0, le=70),
                 price_per_min: int = Form(0, ge=0, le=5000), photo: UploadFile | None = File(None),
                 remove_photo: bool = Form(False)):
        self.text = {"name": name.strip(), "tagline": tagline.strip(), "bio": bio.strip()}
        self.lists = {"specialties": [s for s in TOPICS if s in specialties], "languages": [s for s in LANGUAGES if s in languages],
                      "styles": [s for s in ("vedic", "western") if s in styles]}
        self.numbers = {"experience_years": experience_years, "price_per_min": price_per_min}
        self.photo, self.remove_photo = photo if photo and photo.filename else None, remove_photo

    def apply(self, a: Astrologer) -> str | None:
        """Copies everything to the astrologer. Returns a message if something is missing."""
        for key, value in {**self.text, **self.lists, **self.numbers}.items():
            setattr(a, key, value)
        if not all(self.text.values()) or not all(self.lists.values()):
            return "Fill in every field and pick at least one specialty, language and tradition."
        old = a.photo or ""
        if self.photo:
            try:
                a.photo = photos.save(self.photo)
            except photos.BadPhoto as e:
                return str(e)
        elif self.remove_photo:
            a.photo = ""
        if old and old != a.photo:
            photos.delete(old)
        return None

    def discard(self, a: Astrologer) -> None:
        """Drop a photo that was saved for a profile that wasn't."""
        photos.delete(a.photo)
        a.photo = ""


@router.get("/photos/{name}")
def photo(name: str):
    if not photos.NAME.fullmatch(name) or not (photos.FOLDER / name).is_file():
        raise HTTPException(404)
    return FileResponse(photos.FOLDER / name, media_type="image/webp", headers={"Cache-Control": "public, max-age=31536000, immutable"})


@router.get("/apply")
def apply_page(request: Request, user: User = Depends(page_user)):
    return render(request, "apply.html", user, a=user.astrologer, topics=TOPICS, all_languages=LANGUAGES, error=None)


@router.post("/apply")
def apply(request: Request, form: ProfileForm = Depends(), user: User = Depends(page_user), db: Session = Depends(get_db)):
    with db.no_autoflush:
        a = user.astrologer or Astrologer(kind="human", photo="")
        if error := form.apply(a):
            if a in db:
                db.expunge(a)  # show what was typed without saving it
            return render(request, "apply.html", user, 422, a=a, topics=TOPICS, all_languages=LANGUAGES, error=error)
    if not a.id:
        a.user_id, a.slug = user.id, new_slug(a.name)
        db.add(a)
    if a.status in (None, "rejected"):
        a.status = "pending"
    db.commit()
    return RedirectResponse("/desk", 303)


@router.get("/desk")
def desk(request: Request, user: User = Depends(page_user), db: Session = Depends(get_db)):
    if not user.astrologer:
        return RedirectResponse("/apply", 303)
    chats = (db.query(Conversation).filter_by(astrologer_id=user.astrologer.id)
             .order_by(Conversation.updated_at.desc()).limit(50).all())
    return render(request, "desk.html", user, a=user.astrologer, stats=stats.for_astrologer(db, user.astrologer),
                  waiting=[c for c in chats if c.status == "requested"],
                  active=[c for c in chats if c.status == "active"],
                  past=[c for c in chats if c.status in ("ended", "declined")][:20])


@router.post("/desk/online")
def set_online(online: bool = Form(...), user: User = Depends(page_user), db: Session = Depends(get_db)):
    if not user.astrologer or user.astrologer.status != "approved":
        raise HTTPException(403)
    user.astrologer.is_online = online
    db.commit()
    return RedirectResponse("/desk", 303)


@router.websocket("/ws/desk")
async def desk_socket(ws: WebSocket):
    with SessionLocal() as db:
        user = user_from_cookie(ws, db)
        a_id = user.astrologer.id if user and user.astrologer else None
    if not a_id or urlsplit(ws.headers.get("origin", "")).netloc != ws.headers.get("host"):
        await ws.close(4403)
        return
    await ws.accept()
    hub.join(desk_group(a_id), ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        hub.leave(desk_group(a_id), ws)
        desk_left(a_id)
