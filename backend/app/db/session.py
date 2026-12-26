from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.settings import settings

from .models import Event

engine = create_async_engine(
    settings.url(),
    pool_pre_ping=True,
    pool_timeout=5,
    connect_args={"connect_timeout": 5, "prepare_threshold": None},
    hide_parameters=True,
)
sessions = async_sessionmaker(engine, expire_on_commit=False)


def emit(db, user, kind, **data):
    user.cursor += 1
    db.add(Event(owner=user.id, cursor=user.cursor, payload={"type": kind, **data}))
