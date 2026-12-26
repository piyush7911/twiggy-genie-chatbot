import time

from fastapi import Request
from sqlalchemy import case
from sqlalchemy.dialects.postgresql import insert

from app.commerce.errors import require
from app.db.models import Quota
from app.db.session import sessions

from .security import digest


async def reserve(db, bucket, maximum, seconds):
    window = int(time.time()) // seconds
    statement = insert(Quota).values(bucket=bucket, window=window, count=1)
    updated = statement.on_conflict_do_update(
        index_elements=["bucket"],
        set_={
            "window": window,
            "count": case((Quota.window == window, Quota.count + 1), else_=1),
        },
    ).returning(Quota.count)
    require(await db.scalar(updated) <= maximum, "RATE_LIMITED", 429)


async def limit_identity(request: Request):
    address = request.client.host if request.client else "unknown"
    async with sessions.begin() as db:
        await reserve(db, "identity:" + digest(address), 120, 60)
        await reserve(db, "identity:global", 1200, 60)
