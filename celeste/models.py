from datetime import datetime, timezone

from sqlalchemy import JSON, ForeignKey, Index, String, Text, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from . import settings
from .db import Base


def utcnow() -> datetime:
    """Naive UTC, which is what SQLite stores."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(80))
    password_hash: Mapped[str] = mapped_column(String(200))
    is_admin: Mapped[bool] = mapped_column(default=False)
    is_owner: Mapped[bool] = mapped_column(default=False, server_default=false())  # an admin that other admins can't change
    is_suspended: Mapped[bool] = mapped_column(default=False, server_default=false())
    ai_limit: Mapped[int | None]  # free AI messages a day; empty means the site setting
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    # Birth details (optional)
    birth_date: Mapped[str] = mapped_column(String(10), default="")
    birth_time: Mapped[str] = mapped_column(String(5), default="")
    birth_place: Mapped[str] = mapped_column(String(200), default="")
    birth_lat: Mapped[float | None]
    birth_lon: Mapped[float | None]
    birth_tz: Mapped[str] = mapped_column(String(64), default="")
    preferred_style: Mapped[str] = mapped_column(String(10), default="vedic")

    astrologer: Mapped["Astrologer | None"] = relationship(back_populates="user")


class SessionToken(Base):
    __tablename__ = "session_tokens"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    expires_at: Mapped[datetime]
    for_admin: Mapped[bool] = mapped_column(default=False, server_default=false())  # opens the admin app, not the website


# removed: deleted, but kept because people still have chats with them
STATUSES = ["pending", "approved", "paused", "rejected", "removed"]


class Astrologer(Base):
    __tablename__ = "astrologers"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))  # "ai" or "human"
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), unique=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(80))
    tagline: Mapped[str] = mapped_column(String(140), default="")
    bio: Mapped[str] = mapped_column(Text, default="")
    symbol: Mapped[str] = mapped_column(String(8), default="")  # avatar glyph; initials when empty
    specialties: Mapped[list] = mapped_column(JSON, default=list)
    languages: Mapped[list] = mapped_column(JSON, default=list)
    styles: Mapped[list] = mapped_column(JSON, default=list)  # "vedic", "western"
    experience_years: Mapped[int] = mapped_column(default=0)
    price_per_min: Mapped[int] = mapped_column(default=0)  # INR; not charged yet
    status: Mapped[str] = mapped_column(String(10), default="pending")  # see STATUSES
    featured: Mapped[bool] = mapped_column(default=False, server_default=false())  # listed first
    photo: Mapped[str] = mapped_column(String(40), default="", server_default="")
    is_online: Mapped[bool] = mapped_column(default=False)
    persona: Mapped[str] = mapped_column(Text, default="")  # AI only
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    user: Mapped[User | None] = relationship(back_populates="astrologer")

    @property
    def available(self) -> bool:
        return settings.get("ai_enabled") if self.kind == "ai" else self.is_online

    @property
    def initials(self) -> str:
        return "".join(w[0] for w in self.name.split()[:2]).upper()


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (Index("ix_conv_user", "user_id"), Index("ix_conv_astrologer", "astrologer_id", "status"))
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    astrologer_id: Mapped[int] = mapped_column(ForeignKey("astrologers.id"))
    # AI chats go straight to active. Human chats: requested -> active -> ended, or declined.
    status: Mapped[str] = mapped_column(String(10), default="active")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    started_at: Mapped[datetime | None]
    ended_at: Mapped[datetime | None]
    updated_at: Mapped[datetime] = mapped_column(default=utcnow)

    user: Mapped[User] = relationship()
    astrologer: Mapped[Astrologer] = relationship()


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (Index("ix_msg_conv", "conversation_id", "id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    sender: Mapped[str] = mapped_column(String(10))  # "user" or "astrologer"
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Horoscope(Base):
    """One generated horoscope per sign and period, shared by all visitors."""
    __tablename__ = "sign_horoscopes"
    __table_args__ = (UniqueConstraint("sign", "period_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    sign: Mapped[str] = mapped_column(String(12))
    period_key: Mapped[str] = mapped_column(String(10))  # 2026-12-26, 2026-W52 or 2026-12
    content: Mapped[dict] = mapped_column(JSON)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[object] = mapped_column(JSON)


class PasswordReset(Base):
    """A one-time link that an admin creates and sends to the person."""
    __tablename__ = "password_resets"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    expires_at: Mapped[datetime]


class Report(Base):
    """Someone in a chat asked us to look at it. Only then can admins read it."""
    __tablename__ = "reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    sender: Mapped[str] = mapped_column(String(10))  # "user" or "astrologer"
    reason: Mapped[str] = mapped_column(String(40))
    details: Mapped[str] = mapped_column(Text, default="")
    is_open: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    conversation: Mapped[Conversation] = relationship()


class AdminLog(Base):
    __tablename__ = "admin_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    admin: Mapped[str] = mapped_column(String(254))  # email, kept even if the account is deleted
    action: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
