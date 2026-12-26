from datetime import datetime
from uuid import uuid4

from sqlalchemy import DateTime, ForeignKey
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def identifier():
    return uuid4().hex


class Base(DeclarativeBase):
    type_annotation_map = {dict: JSONB, datetime: DateTime(timezone=True)}


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    email: Mapped[str | None] = mapped_column(unique=True)
    password_hash: Mapped[str | None]
    profile: Mapped[dict]
    cart: Mapped[dict]
    preview: Mapped[dict | None]
    preferences: Mapped[dict | None]
    conversation: Mapped[dict] = mapped_column(default=dict)
    cursor: Mapped[int] = mapped_column(default=0)


class Credential(Base):
    __tablename__ = "credentials"
    digest: Mapped[str] = mapped_column(primary_key=True)
    id: Mapped[str] = mapped_column(unique=True, default=identifier)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str]
    expires: Mapped[datetime]
    parent: Mapped[str | None] = mapped_column(
        ForeignKey("credentials.digest", ondelete="CASCADE")
    )


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    confirmation: Mapped[str] = mapped_column(unique=True)
    channel: Mapped[str]
    quote: Mapped[dict]
    created: Mapped[datetime]
    timeline: Mapped[dict]
    due: Mapped[datetime | None] = mapped_column(index=True)


class Receipt(Base):
    __tablename__ = "receipts"
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    key: Mapped[str] = mapped_column(primary_key=True)
    fingerprint: Mapped[str]
    result: Mapped[dict]


class Event(Base):
    __tablename__ = "events"
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    cursor: Mapped[int] = mapped_column(primary_key=True)
    payload: Mapped[dict]


class Restaurant(Base):
    __tablename__ = "restaurants"
    id: Mapped[str] = mapped_column(primary_key=True)
    city: Mapped[str] = mapped_column(index=True)
    data: Mapped[dict]


class Dish(Base):
    __tablename__ = "dishes"
    id: Mapped[str] = mapped_column(primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    data: Mapped[dict]


class Quota(Base):
    __tablename__ = "quotas"
    bucket: Mapped[str] = mapped_column(primary_key=True)
    window: Mapped[int]
    count: Mapped[int]


class Proposal(Base):
    __tablename__ = "proposals"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    version: Mapped[int]
    expires: Mapped[datetime] = mapped_column(index=True)
    snapshot: Mapped[dict]


class Draft(Base):
    __tablename__ = "group_drafts"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    restaurant: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    expires: Mapped[datetime]
    version: Mapped[int] = mapped_column(default=0)
    frozen: Mapped[bool] = mapped_column(default=False)
    data: Mapped[dict]


class Invitation(Base):
    __tablename__ = "invites"
    digest: Mapped[str] = mapped_column(primary_key=True)
    id: Mapped[str] = mapped_column(default=identifier, unique=True)
    draft: Mapped[str] = mapped_column(ForeignKey("group_drafts.id"), index=True)
    expires: Mapped[datetime]
    remaining: Mapped[int]


class Message(Base):
    __tablename__ = "chat_messages"
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    thread: Mapped[str] = mapped_column(primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    data: Mapped[dict]


class TurnTrace(Base):
    __tablename__ = "turn_traces"
    id: Mapped[str] = mapped_column(primary_key=True, default=identifier)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    thread: Mapped[str] = mapped_column(index=True)
    turn_id: Mapped[str] = mapped_column(unique=True)
    created: Mapped[datetime] = mapped_column(index=True)
    latency_ms: Mapped[int] = mapped_column(default=0)
    llm_calls: Mapped[int] = mapped_column(default=0)
    prompt_tokens: Mapped[int] = mapped_column(default=0)
    completion_tokens: Mapped[int] = mapped_column(default=0)
    cost_usd: Mapped[float] = mapped_column(default=0.0)
    tool_failures: Mapped[int] = mapped_column(default=0)
    cutoff_hit: Mapped[bool] = mapped_column(default=False)
    feedback: Mapped[str | None] = mapped_column(default=None)
    data: Mapped[dict] = mapped_column(default=dict)
