"""Numbers for the admin overview and the astrologers' desk. Days follow the site's time zone."""
from datetime import datetime, time, timedelta, timezone
from statistics import median
from zoneinfo import ZoneInfo

from sqlalchemy import case, distinct, func
from sqlalchemy.orm import Session

from . import config
from .models import Astrologer, Conversation, Message, User, utcnow


def day_start(days_back: int) -> datetime:
    """Local midnight that many days ago, as naive UTC."""
    zone = ZoneInfo(config.SITE_TZ)
    day = datetime.now(zone).date() - timedelta(days=days_back)
    return datetime.combine(day, time(), zone).astimezone(timezone.utc).replace(tzinfo=None)


def _local_day(column):
    minutes = int(datetime.now(ZoneInfo(config.SITE_TZ)).utcoffset().total_seconds() // 60)
    return func.date(column, f"{minutes:+d} minutes")


def _requests(rows) -> dict:
    """Answer rate and typical wait for (created, started, status) of human chats. Open requests don't count yet."""
    settled = [r for r in rows if r.status != "requested"]
    waits = [(r.started_at - r.created_at).total_seconds() for r in settled if r.started_at]
    return {"requests": len(rows), "answered": len(waits),
            "answer_rate": round(100 * len(waits) / len(settled)) if settled else None,
            "wait": duration(median(waits)) if waits else None}


def duration(seconds: float) -> str:
    if seconds < 90:
        return f"{round(seconds)} sec"
    return f"{round(seconds / 60)} min" if seconds < 5400 else f"{seconds / 3600:.1f} hours"


def _period(db: Session, start: datetime, end: datetime) -> dict:
    sent = (db.query(Message).join(Conversation, Message.conversation_id == Conversation.id)
            .filter(Message.sender == "user", Message.created_at >= start, Message.created_at < end))
    human = (db.query(Conversation.created_at, Conversation.started_at, Conversation.status).join(Astrologer)
             .filter(Astrologer.kind == "human", Conversation.created_at >= start, Conversation.created_at < end).all())
    return {
        "signups": db.query(User).filter(User.created_at >= start, User.created_at < end).count(),
        "active": sent.with_entities(func.count(distinct(Conversation.user_id))).scalar(),
        "messages": sent.count(), **_requests(human),
    }


def overview(db: Session, days: int) -> dict:
    start, end = day_start(days - 1), utcnow() + timedelta(seconds=1)
    now, before = _period(db, start, end), _period(db, start - (end - start), start)
    change = {k: round(100 * (now[k] - before[k]) / before[k]) if before[k] else None
              for k in ("signups", "active", "messages", "requests")}

    day = _local_day(Message.created_at)
    by_kind = {(d, kind): n for d, kind, n in
               db.query(day, Astrologer.kind, func.count()).select_from(Message)
               .join(Conversation, Message.conversation_id == Conversation.id).join(Astrologer)
               .filter(Message.sender == "user", Message.created_at >= start).group_by(day, Astrologer.kind)}
    joined = dict(db.query(_local_day(User.created_at), func.count()).filter(User.created_at >= start)
                  .group_by(_local_day(User.created_at)).all())
    today = datetime.now(ZoneInfo(config.SITE_TZ)).date()
    dates = [(today - timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]

    top = (db.query(Astrologer, func.count(distinct(Conversation.id)), func.count(distinct(Conversation.user_id)),
                    func.sum(case((Message.sender == "user", 1), else_=0)))
           .select_from(Message).join(Conversation, Message.conversation_id == Conversation.id).join(Astrologer)
           .filter(Message.created_at >= start).group_by(Astrologer.id)
           .order_by(func.count(distinct(Conversation.user_id)).desc(), func.count(distinct(Conversation.id)).desc())
           .limit(10).all())
    return {
        "now": now, "change": change, "top": top,
        "charts": {
            "messages": {"dates": dates, "series": [
                {"name": "AI astrologers", "key": "ai", "values": [by_kind.get((d, "ai"), 0) for d in dates]},
                {"name": "Human astrologers", "key": "human", "values": [by_kind.get((d, "human"), 0) for d in dates]}]},
            "signups": {"dates": dates, "series": [{"name": "Sign-ups", "key": "ai", "values": [joined.get(d, 0) for d in dates]}]},
        },
    }


def for_astrologer(db: Session, a: Astrologer, days: int = 30) -> dict:
    rows = (db.query(Conversation.created_at, Conversation.started_at, Conversation.status, Conversation.user_id)
            .filter(Conversation.astrologer_id == a.id, Conversation.created_at >= day_start(days - 1)).all())
    served = [r for r in rows if a.kind == "ai" or r.started_at]
    return {**_requests(rows), "chats": len(served), "people": len({r.user_id for r in served}), "days": days}
