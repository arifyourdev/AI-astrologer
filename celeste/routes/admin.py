"""Admin dashboard. Everyone who isn't an admin gets "page not found"."""
import secrets

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from .. import manage, settings, stats
from ..db import get_db
from ..models import STATUSES, AdminLog, Astrologer, Conversation, Message, Report, User
from ..security import admin_user, hash_password, reset_token
from ..web import render
from .desk import LANGUAGES, TOPICS, ProfileForm, new_slug

router = APIRouter(prefix="/admin")
PAGE = 25
DONE = {
    "saved": "Saved.", "added": "Astrologer added.", "deleted": "Deleted.", "ended": "Chat ended.", "closed": "Report closed.",
    "hidden": "Removed from the site. People who chatted with them keep their chat history.", "suspended": "Account suspended and logged out.",
    "restored": "Account restored.",
}


def page(request: Request, template: str, admin: User, db: Session, status_code: int = 200, **ctx):
    counts = {
        "pending": db.query(Astrologer).filter_by(status="pending").count(),
        "reports": db.query(Report).filter_by(is_open=True).count(),
        "waiting": db.query(Conversation).filter_by(status="requested").count(),
    }
    return render(request, f"admin/{template}.html", admin, status_code, counts=counts,
                  done=DONE.get(request.query_params.get("done", "")), **ctx)


def paged(query, number: int) -> dict:
    number = max(number, 1)
    rows = query.offset((number - 1) * PAGE).limit(PAGE + 1).all()
    return {"rows": rows[:PAGE], "number": number, "more": len(rows) > PAGE, "total": query.order_by(None).count()}


def found(row):
    if not row:
        raise HTTPException(404)
    return row


def changeable(admin: User, person: User) -> bool:
    """Admins manage ordinary accounts and their own. Only the owner manages admins, and nobody else can touch an owner."""
    return person.id == admin.id or not (person.is_owner or person.is_admin and not admin.is_owner)


def back(path: str, done: str) -> RedirectResponse:
    return RedirectResponse(f"/admin{path}?done={done}", 303)


@router.get("")
def overview(request: Request, days: int = 30, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    days = days if days in (7, 30, 90) else 30
    online = db.query(Astrologer).filter_by(kind="human", status="approved", is_online=True).order_by(Astrologer.name).all()
    newest = db.query(User).order_by(User.id.desc()).limit(6).all()
    return page(request, "overview", admin, db, days=days, online=online, newest=newest, users=db.query(User).count(), **stats.overview(db, days))


# ---------- Users ----------

@router.get("/users")
def users(request: Request, q: str = "", show: str = "", number: int = 1, admin: User = Depends(admin_user),
          db: Session = Depends(get_db)):
    last = db.query(Conversation.user_id, func.count().label("chats"), func.max(Conversation.updated_at).label("last")
                    ).group_by(Conversation.user_id).subquery()
    rows = db.query(User, last.c.chats, last.c.last).outerjoin(last, last.c.user_id == User.id)
    if q.strip():
        like = func.lower(q.strip())
        rows = rows.filter(or_(func.instr(func.lower(User.name), like) > 0, func.instr(User.email, like) > 0))
    if show == "suspended":
        rows = rows.filter(User.is_suspended)
    elif show == "admins":
        rows = rows.filter(User.is_admin)
    elif show == "astrologers":
        rows = rows.filter(User.astrologer.has())
    return page(request, "users", admin, db, q=q, show=show, **paged(rows.order_by(User.id.desc()), number))


def user_page(request, admin, db, person, status_code=200, **ctx):
    chats = db.query(Conversation).filter_by(user_id=person.id).order_by(Conversation.updated_at.desc()).limit(20).all()
    return page(request, "user", admin, db, status_code, person=person, chats=chats, changeable=changeable(admin, person), **ctx)


def person_to_change(db: Session, admin: User, user_id: int) -> User:
    person = found(db.get(User, user_id))
    if not changeable(admin, person):
        raise HTTPException(403, "Only the owner can change admin accounts.")
    return person


@router.get("/users/{user_id}")
def user(request: Request, user_id: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    return user_page(request, admin, db, found(db.get(User, user_id)))


@router.post("/users/{user_id}")
def save_user(request: Request, user_id: int, name: str = Form(..., max_length=80), email: str = Form(..., max_length=254),
              ai_limit: str = Form(""), is_admin: bool = Form(False), admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    person = person_to_change(db, admin, user_id)
    if not admin.is_owner:
        is_admin = person.is_admin  # only the owner decides who is an admin
    name, email, ai_limit = name.strip(), email.strip().lower(), ai_limit.strip()
    error = None
    if not name or "@" not in email:
        error = "Enter a name and a valid email address."
    elif db.query(User).filter(User.email == email, User.id != person.id).first():
        error = "Another account already uses that email."
    elif ai_limit and not (ai_limit.isdecimal() and int(ai_limit) <= 10_000):
        error = "The message limit must be a whole number up to 10,000, or empty."
    elif person.id == admin.id and not is_admin:
        error = "You can't remove your own admin access."
    if error:
        return user_page(request, admin, db, person, 422, error=error)
    if person.is_admin != is_admin:
        manage.log(db, admin, f"{'Gave' if is_admin else 'Removed'} admin access: {email}")
    manage.log(db, admin, f"Edited account {email}")
    person.name, person.email, person.is_admin, person.ai_limit = name, email, is_admin, int(ai_limit) if ai_limit else None
    db.commit()
    return back(f"/users/{person.id}", "saved")


@router.post("/users/{user_id}/reset")
def reset_link(request: Request, user_id: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    person = person_to_change(db, admin, user_id)
    link = f"{request.url.scheme}://{request.url.netloc}/reset/{reset_token(db, person)}"
    manage.log(db, admin, f"Created a password link for {person.email}")
    db.commit()
    return user_page(request, admin, db, person, link=link)


@router.post("/users/{user_id}/{action}")
async def user_action(user_id: int, action: str, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    person = person_to_change(db, admin, user_id)
    if person.id == admin.id or action not in ("suspend", "restore", "delete"):
        raise HTTPException(400, "You can't do that to your own account.")
    manage.log(db, admin, f"{action.title()}{'d' if action[-1] == 'e' else 'ed'} account {person.email}")
    if action == "restore":
        person.is_suspended = False
        db.commit()
        return back(f"/users/{user_id}", "restored")
    if action == "suspend":
        await manage.suspend(db, person)
        return back(f"/users/{user_id}", "suspended")
    await manage.delete_user(db, person)
    return back("/users", "deleted")


# ---------- Astrologers ----------

@router.get("/astrologers")
def astrologers(request: Request, status: str = "", kind: str = "", number: int = 1, admin: User = Depends(admin_user),
                db: Session = Depends(get_db)):
    rows = db.query(Astrologer)
    rows = rows.filter_by(status=status) if status in STATUSES else rows.filter(Astrologer.status != "removed")
    if kind in ("ai", "human"):
        rows = rows.filter_by(kind=kind)
    chats = dict(db.query(Conversation.astrologer_id, func.count()).group_by(Conversation.astrologer_id).all())
    by_status = dict(db.query(Astrologer.status, func.count()).group_by(Astrologer.status).all())
    order = (Astrologer.status != "pending", Astrologer.featured.desc(), Astrologer.id)
    return page(request, "astrologers", admin, db, status=status, kind=kind, by_status=by_status, chats=chats,
                **paged(rows.order_by(*order), number))


def edit_page(request, admin, db, a, status_code=200, **ctx):
    extra = {"stats": None, "chats": []}
    if a.id:
        extra = {"stats": stats.for_astrologer(db, a), "chats":
                 db.query(Conversation).filter_by(astrologer_id=a.id).order_by(Conversation.updated_at.desc()).limit(20).all()}
    return page(request, "astrologer", admin, db, status_code, a=a, topics=TOPICS, all_languages=LANGUAGES, **extra, **ctx)


def blank(kind: str) -> Astrologer:
    return Astrologer(kind=kind, name="", tagline="", bio="", symbol="☉" if kind == "ai" else "", specialties=[], languages=[],
                      styles=[], experience_years=0, price_per_min=0, persona="", photo="", featured=False, status="approved")


@router.get("/astrologers/new")
def new_astrologer(request: Request, kind: str = "human", admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    return edit_page(request, admin, db, blank("ai" if kind == "ai" else "human"), email="")


def fill(a: Astrologer, form: ProfileForm, persona: str, symbol: str, featured: bool) -> str | None:
    a.featured = featured
    if a.kind == "ai":
        a.persona, a.symbol = persona.strip(), symbol.strip()[:2] or "☉"
        if not a.persona:
            form.photo, form.remove_photo = None, False  # nothing will be saved
            return form.apply(a) or "Describe how this AI astrologer should talk and what it focuses on."
    return form.apply(a)


@router.post("/astrologers/new")
def add_astrologer(request: Request, kind: str = Form("human", pattern="^(ai|human)$"), email: str = Form("", max_length=254),
                   persona: str = Form("", max_length=4000), symbol: str = Form(""), featured: bool = Form(False),
                   form: ProfileForm = Depends(), admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    a, email = blank(kind), email.strip().lower()
    error = fill(a, form, persona, symbol, featured)
    owner = db.query(User).filter_by(email=email).first() if kind == "human" else None
    if not error and kind == "human":
        if "@" not in email:
            error = "Enter the astrologer's email address. They log in with it to answer chats."
        elif owner and owner.astrologer:
            error = "That account already has an astrologer profile."
        elif owner and owner.is_owner:
            error = "The owner account can't log in on the website, so it can't answer chats. Use a different email."
        elif owner and owner.is_suspended:
            error = "That account is suspended. Restore it first."
    if error:
        form.discard(a)
        return edit_page(request, admin, db, a, 422, email=email, error=error)
    link = None
    if kind == "human":
        if not owner:
            owner = User(name=a.name, email=email, password_hash=hash_password(secrets.token_urlsafe(32)))
            db.add(owner)
            db.flush()
            link = f"{request.url.scheme}://{request.url.netloc}/reset/{reset_token(db, owner)}"
        a.user_id = owner.id
    a.slug = new_slug(a.name)
    db.add(a)
    manage.log(db, admin, f"Added {kind} astrologer {a.name}")
    db.commit()
    return edit_page(request, admin, db, a, link=link) if link else back(f"/astrologers/{a.id}", "added")


@router.get("/astrologers/{a_id}")
def edit_astrologer(request: Request, a_id: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    return edit_page(request, admin, db, found(db.get(Astrologer, a_id)))


@router.post("/astrologers/{a_id}")
def save_astrologer(request: Request, a_id: int, persona: str = Form("", max_length=4000), symbol: str = Form(""),
                    featured: bool = Form(False), form: ProfileForm = Depends(), admin: User = Depends(admin_user),
                    db: Session = Depends(get_db)):
    a = found(db.get(Astrologer, a_id))
    if a.status == "removed":
        raise HTTPException(404)
    with db.no_autoflush:
        error = fill(a, form, persona, symbol, featured)
        if error:
            db.expunge(a)  # show what was typed without saving it
            return page(request, "astrologer", admin, db, 422, a=a, topics=TOPICS, all_languages=LANGUAGES, error=error,
                        stats=None, chats=[])
    manage.log(db, admin, f"Edited astrologer {a.name}")
    db.commit()
    return back(f"/astrologers/{a.id}", "saved")


@router.post("/astrologers/{a_id}/status")
async def astrologer_status(a_id: int, status: str = Form(..., pattern="^(approved|paused|rejected)$"),
                            admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    a = found(db.get(Astrologer, a_id))
    if a.kind == "human" and (not a.user or a.user.is_suspended) and status == "approved":
        raise HTTPException(400, "This astrologer has no active account, so they couldn't answer chats.")
    manage.log(db, admin, f"Set astrologer {a.name} to {status}")
    await manage.set_astrologer_status(db, a, status)
    return back(f"/astrologers/{a_id}", "saved")


@router.post("/astrologers/{a_id}/offline")
def set_offline(a_id: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    a = found(db.get(Astrologer, a_id))
    a.is_online = False
    manage.log(db, admin, f"Set astrologer {a.name} offline")
    db.commit()
    return back(f"/astrologers/{a_id}", "saved")


@router.post("/astrologers/{a_id}/delete")
async def delete_astrologer(a_id: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    a = found(db.get(Astrologer, a_id))
    manage.log(db, admin, f"Deleted astrologer {a.name}")
    return back("/astrologers", "deleted" if await manage.remove_astrologer(db, a) else "hidden")


# ---------- Chats and reports ----------

@router.get("/chats")
def chats(request: Request, status: str = "", kind: str = "", number: int = 1, admin: User = Depends(admin_user),
          db: Session = Depends(get_db)):
    rows = db.query(Conversation).join(Astrologer)
    if status:
        rows = rows.filter(Conversation.status == status)
    if kind in ("ai", "human"):
        rows = rows.filter(Astrologer.kind == kind)
    shown = paged(rows.order_by(Conversation.updated_at.desc()), number)
    ids = [c.id for c in shown["rows"]]
    counts = dict(db.query(Message.conversation_id, func.count()).filter(Message.conversation_id.in_(ids))
                  .group_by(Message.conversation_id).all())
    return page(request, "chats", admin, db, status=status, kind=kind, messages=counts, **shown)


@router.post("/chats/{conv_id}/end")
async def end_chat(conv_id: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    conv = found(db.get(Conversation, conv_id))
    if await manage.end_chats(db, [conv]):
        manage.log(db, admin, f"Ended chat {conv.id} between {conv.user.name} and {conv.astrologer.name}")
        db.commit()
    return back("/chats", "ended")


@router.get("/reports")
def reports(request: Request, closed: bool = False, number: int = 1, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    rows = db.query(Report).filter_by(is_open=not closed).order_by(Report.id.desc())
    return page(request, "reports", admin, db, closed=closed, **paged(rows, number))


@router.get("/reports/{report_id}")
def report(request: Request, report_id: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    """The only place an admin can read a chat, and only because someone in it asked."""
    r = found(db.get(Report, report_id))
    manage.log(db, admin, f"Read reported chat {r.conversation_id}")
    db.commit()
    messages = db.query(Message).filter_by(conversation_id=r.conversation_id).order_by(Message.id).all()
    return page(request, "report", admin, db, r=r, messages=messages)


@router.post("/reports/{report_id}/close")
def close_report(report_id: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    r = found(db.get(Report, report_id))
    r.is_open = False
    manage.log(db, admin, f"Closed report {r.id}")
    db.commit()
    return back("/reports", "closed")


# ---------- Settings and log ----------

@router.get("/settings")
def settings_page(request: Request, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    return page(request, "settings", admin, db)


@router.post("/settings")
def save_settings(free_ai_messages: int = Form(..., ge=0, le=10_000), ai_enabled: bool = Form(False), signups_open: bool = Form(False),
                  site_notice: str = Form("", max_length=300), desk_notice: str = Form("", max_length=300),
                  admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    changed = settings.save(db, {"free_ai_messages": free_ai_messages, "ai_enabled": ai_enabled, "signups_open": signups_open,
                                 "site_notice": site_notice.strip(), "desk_notice": desk_notice.strip()})
    for key in changed:
        manage.log(db, admin, f"Changed setting {key.replace('_', ' ')} to {settings.get(key)!r}")
    db.commit()
    return back("/settings", "saved")


@router.get("/log")
def activity(request: Request, number: int = 1, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    return page(request, "log", admin, db, **paged(db.query(AdminLog).order_by(AdminLog.id.desc()), number))
