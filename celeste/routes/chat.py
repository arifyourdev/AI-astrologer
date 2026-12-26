"""Conversations: streamed replies from AI astrologers, live WebSocket chat with human ones."""
import logging
from datetime import timedelta
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import PlainTextResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import ai, settings
from ..db import SessionLocal, get_db
from ..hub import chat_group, desk_group, hub
from ..models import Astrologer, Conversation, Message, Report, User, utcnow
from ..security import RateLimiter, api_user, chat_limiter, client_ip, page_user, user_from_cookie
from ..web import render
from .desk import desk_left

router = APIRouter()
log = logging.getLogger("celeste.chat")
live_limiter = RateLimiter(60)
MAX_CHARS = 4000


def role_in(conv: Conversation | None, user: User) -> str | None:
    if conv and conv.user_id == user.id:
        return "user"
    if conv and conv.astrologer.user_id == user.id:
        return "astrologer"
    return None


def as_json(m: Message) -> dict:
    return {"type": "message", "id": m.id, "sender": m.sender, "content": m.content}


@router.post("/chat/start")
async def start(slug: str = Form(...), new: bool = Form(False), user: User = Depends(page_user),
                db: Session = Depends(get_db)):
    a = db.query(Astrologer).filter_by(slug=slug, status="approved").first()
    if not a:
        raise HTTPException(404)
    if a.user_id == user.id:
        return RedirectResponse(f"/astrologers/{slug}?notice=self", 303)
    if not (a.kind == "ai" and new):
        open_chat = (db.query(Conversation).filter_by(user_id=user.id, astrologer_id=a.id)
                     .filter(Conversation.status.in_(["active", "requested"])).order_by(Conversation.id.desc()).first())
        if open_chat:
            return RedirectResponse(f"/chat/{open_chat.id}", 303)
    if not a.available:
        return RedirectResponse(f"/astrologers/{slug}?notice=offline", 303)
    conv = Conversation(user_id=user.id, astrologer_id=a.id, status="active" if a.kind == "ai" else "requested")
    db.add(conv)
    db.commit()
    if a.kind == "human":
        await hub.send(desk_group(a.id), {"type": "request", "id": conv.id, "name": user.name})
    return RedirectResponse(f"/chat/{conv.id}", 303)


@router.get("/chat/{conv_id}")
def chat_page(request: Request, conv_id: int, reported: bool = False, user: User = Depends(page_user), db: Session = Depends(get_db)):
    conv = db.get(Conversation, conv_id)
    role = role_in(conv, user)
    if not role:
        raise HTTPException(404)
    messages = db.query(Message).filter_by(conversation_id=conv.id).order_by(Message.id).all()
    chart = None
    if role == "astrologer":
        chart = ai.user_chart(conv.user, ai.reading_style(conv.astrologer, conv.user))
    return render(request, "chat.html", user, conv=conv, a=conv.astrologer, role=role, chart=chart, reasons=REASONS, reported=reported,
                  messages=[as_json(m) for m in messages])


class NewMessage(BaseModel):
    content: str = Field(min_length=1, max_length=MAX_CHARS)


@router.post("/api/conversations/{conv_id}/messages")
def ask_ai(conv_id: int, body: NewMessage, request: Request, user: User = Depends(api_user), db: Session = Depends(get_db)):
    conv = db.get(Conversation, conv_id)
    if role_in(conv, user) != "user" or conv.astrologer.kind != "ai":
        raise HTTPException(404)
    if conv.astrologer.status != "approved":
        return PlainTextResponse(f"{conv.astrologer.name} is no longer available. You can still read this chat, or start one with someone else.", 409)
    if not settings.get("ai_enabled"):
        return PlainTextResponse("AI astrologers are taking a break right now. Please try again later.", 409)
    if chat_limiter.blocked(client_ip(request)):
        return PlainTextResponse("Too many questions in a minute. Take a breath and try again shortly.", 429)
    used = (db.query(Message).join(Conversation, Message.conversation_id == Conversation.id)
            .join(Astrologer, Conversation.astrologer_id == Astrologer.id)
            .filter(Conversation.user_id == user.id, Astrologer.kind == "ai", Message.sender == "user",
                    Message.created_at > utcnow() - timedelta(days=1)).count())
    limit = settings.get("free_ai_messages") if user.ai_limit is None else user.ai_limit
    if used >= limit:
        return PlainTextResponse(f"You've used your {limit} free AI messages for the last 24 hours. "
                                 "Come back tomorrow, or chat with one of our human astrologers.", 429)
    db.add(Message(conversation_id=conv.id, sender="user", content=body.content))
    conv.updated_at = utcnow()
    db.commit()
    recent = db.query(Message).filter_by(conversation_id=conv.id).order_by(Message.id.desc()).limit(30).all()
    prompt = [{"role": "system", "content": ai.system_prompt(conv.astrologer, user)}]
    prompt += [{"role": "user" if m.sender == "user" else "assistant", "content": m.content} for m in reversed(recent)]

    def generate():
        reply = ""
        try:
            for piece in ai.stream_reply(prompt):
                reply += piece
                yield piece
        except Exception:  # details go to the log, never to the visitor
            log.exception("AI reply failed")
            yield "\n\n*The connection to the stars dropped. Please ask again in a moment.*"
        finally:  # also runs if the visitor closes the page halfway
            if reply:
                with SessionLocal() as s:
                    s.add(Message(conversation_id=conv_id, sender="astrologer", content=reply))
                    s.commit()

    return StreamingResponse(generate(), media_type="text/plain; charset=utf-8")


REASONS = ["Rude or abusive", "Asked for money or contact details", "Frightening or harmful advice", "Something else"]


@router.post("/chat/{conv_id}/report")
def report(conv_id: int, reason: str = Form(...), details: str = Form("", max_length=1000), user: User = Depends(page_user),
           db: Session = Depends(get_db)):
    conv = db.get(Conversation, conv_id)
    role = role_in(conv, user)
    if not role or reason not in REASONS:
        raise HTTPException(404)
    if not db.query(Report).filter_by(conversation_id=conv_id, sender=role, is_open=True).first():
        db.add(Report(conversation_id=conv_id, sender=role, reason=reason, details=details.strip()))
        db.commit()
    return RedirectResponse(f"/chat/{conv_id}?reported=1", 303)


# Who may move a human conversation from which states to which state.
ACTIONS = {
    "accept": ({"astrologer"}, {"requested"}, "active"),
    "decline": ({"astrologer"}, {"requested"}, "declined"),
    "end": ({"user", "astrologer"}, {"requested", "active"}, "ended"),
}


@router.post("/chat/{conv_id}/{action}")
async def change_status(conv_id: int, action: str, user: User = Depends(page_user), db: Session = Depends(get_db)):
    conv = db.get(Conversation, conv_id)
    role = role_in(conv, user)
    if not role or action not in ACTIONS or conv.astrologer.kind != "human":
        raise HTTPException(404)
    roles, before, after = ACTIONS[action]
    if role not in roles:
        raise HTTPException(403)
    if conv.status in before:
        conv.status, conv.updated_at = after, utcnow()
        if after == "active":
            conv.started_at = utcnow()
        else:
            conv.ended_at = utcnow()
        db.commit()
        await hub.send(chat_group(conv.id), {"type": "status", "status": after})
        await hub.send(desk_group(conv.astrologer_id), {"type": "changed", "id": conv.id})
    return RedirectResponse("/desk" if action == "decline" else f"/chat/{conv.id}", 303)


def same_origin(ws: WebSocket) -> bool:
    return urlsplit(ws.headers.get("origin", "")).netloc == ws.headers.get("host")


@router.websocket("/ws/chat/{conv_id}")
async def live_chat(ws: WebSocket, conv_id: int, after: int = 0):
    with SessionLocal() as db:
        user = user_from_cookie(ws, db)
        conv = db.get(Conversation, conv_id)
        role = role_in(conv, user) if user else None
        if not role or not same_origin(ws) or conv.astrologer.kind != "human":
            await ws.close(4403)
            return
        user_id, astrologer_id = user.id, conv.astrologer_id
    await ws.accept()
    room, desk = chat_group(conv_id), desk_group(astrologer_id)
    hub.join(room, ws)
    if role == "astrologer":  # being in a chat counts as being at the desk
        hub.join(desk, ws)
    try:
        # Catch up on anything sent while the page was loading or reconnecting.
        with SessionLocal() as db:
            missed = db.query(Message).filter(Message.conversation_id == conv_id, Message.id > after).order_by(Message.id).all()
            status = db.get(Conversation, conv_id).status
        for m in missed:
            await ws.send_json(as_json(m))
        await ws.send_json({"type": "status", "status": status})
        while True:
            data = await ws.receive_json()
            if not isinstance(data, dict):
                continue
            if data.get("type") == "typing":
                await hub.send(room, {"type": "typing", "sender": role}, skip=ws)
                continue
            text = data.get("content")
            if data.get("type") != "message" or not isinstance(text, str) or not text.strip():
                continue
            if len(text) > MAX_CHARS or live_limiter.blocked(f"user:{user_id}"):
                await ws.send_json({"type": "error", "text": "Message not sent: too long, or too many in a minute."})
                continue
            with SessionLocal() as db:
                conv = db.get(Conversation, conv_id)
                if not conv or db.get(User, user_id).is_suspended:
                    await ws.close(4403)
                    break
                # The person can write their question while waiting for the astrologer to accept.
                if conv.status != "active" and not (conv.status == "requested" and role == "user"):
                    await ws.send_json({"type": "status", "status": conv.status})
                    continue
                msg = Message(conversation_id=conv_id, sender=role, content=text.strip())
                db.add(msg)
                conv.updated_at = utcnow()
                db.commit()
            await hub.send(room, as_json(msg))
    except (WebSocketDisconnect, ValueError):  # ValueError: not JSON
        pass
    finally:
        hub.leave(room, ws)
        if role == "astrologer":
            hub.leave(desk, ws)
            desk_left(astrologer_id)
