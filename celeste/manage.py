"""Things done to accounts and astrologers that touch several tables."""
from sqlalchemy.orm import Session

from . import photos
from .hub import chat_group, desk_group, hub
from .models import AdminLog, Astrologer, Conversation, Message, Report, User, utcnow
from .security import end_all_sessions


def log(db: Session, admin: User, action: str) -> None:
    db.add(AdminLog(admin=admin.email, action=action[:300]))


async def end_chats(db: Session, chats: list[Conversation]) -> int:
    """End open human chats and tell everyone who is looking at them."""
    chats = [c for c in chats if c.astrologer.kind == "human" and c.status in ("requested", "active")]
    for c in chats:
        c.status, c.ended_at, c.updated_at = "ended", utcnow(), utcnow()
    db.commit()
    for c in chats:
        await hub.send(chat_group(c.id), {"type": "status", "status": "ended"})
        await hub.send(desk_group(c.astrologer_id), {"type": "changed", "id": c.id})
    return len(chats)


def open_chats(db: Session, **who) -> list[Conversation]:
    return db.query(Conversation).filter_by(**who).filter(Conversation.status.in_(["requested", "active"])).all()


async def set_astrologer_status(db: Session, a: Astrologer, status: str) -> None:
    a.status = status
    if status != "approved":
        a.is_online = False
    db.commit()
    if status != "approved":
        await end_chats(db, open_chats(db, astrologer_id=a.id))


async def remove_astrologer(db: Session, a: Astrologer) -> bool:
    """Delete an astrologer. If people have chats with them, hide them instead so those chats stay readable.

    Returns True if the record is gone completely.
    """
    await set_astrologer_status(db, a, "removed")
    photos.delete(a.photo)
    a.photo, a.user_id, a.featured = "", None, False
    gone = not db.query(Conversation).filter_by(astrologer_id=a.id).first()
    if gone:
        db.delete(a)
    db.commit()
    return gone


async def suspend(db: Session, user: User) -> None:
    user.is_suspended = True
    end_all_sessions(db, user)
    db.commit()
    await end_chats(db, open_chats(db, user_id=user.id))
    if user.astrologer and user.astrologer.status == "approved":
        await set_astrologer_status(db, user.astrologer, "paused")


async def delete_user(db: Session, user: User) -> None:
    """Delete an account with its birth details and all chats it started."""
    await end_chats(db, open_chats(db, user_id=user.id))
    if user.astrologer:
        await remove_astrologer(db, user.astrologer)
        db.refresh(user)
    ids = [i for (i,) in db.query(Conversation.id).filter_by(user_id=user.id)]
    for start in range(0, len(ids), 500):
        part = ids[start:start + 500]
        for model in (Report, Message):
            db.query(model).filter(model.conversation_id.in_(part)).delete()
        db.query(Conversation).filter(Conversation.id.in_(part)).delete()
    db.delete(user)
    db.commit()
