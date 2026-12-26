import secrets
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from fastapi import Request
from sqlalchemy import select

from app.commerce.errors import require
from app.db.models import Credential, User
from app.db.session import sessions
from app.settings import settings


def digest(token):
    return sha256(token.encode()).hexdigest()


def issue(db, user, kind, parent=None):
    token = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(seconds=90 if parent else 86400)
    credential = Credential(
        owner=user.id, kind=kind, digest=digest(token), expires=expires, parent=parent
    )
    db.add(credential)
    return token, credential


async def authenticate(db, key, lock=False):
    stmt = (
        select(User, Credential)
        .join(Credential, User.id == Credential.owner)
        .where(Credential.digest == key, Credential.expires > datetime.now(UTC))
    )
    if lock:
        stmt = stmt.with_for_update(of=User)
    pair = (await db.execute(stmt)).one_or_none()
    require(pair, "UNAUTHORIZED", 401)
    user, current = pair
    if lock:
        # An earlier transaction could have revoked this credential while we waited.
        valid = await db.scalar(
            select(Credential.id).where(
                Credential.digest == key, Credential.expires > datetime.now(UTC)
            )
        )
        require(valid, "UNAUTHORIZED", 401)
    if current.parent:
        parent = await db.get(Credential, current.parent)
        require(
            parent and parent.owner == user.id and parent.expires > datetime.now(UTC),
            "UNAUTHORIZED",
            401,
        )
    return user, current


async def principal(request: Request):
    header = request.headers.get("authorization", "")
    token = (
        header[7:]
        if header.lower().startswith("bearer ")
        else request.cookies.get("session", "")
    )
    async with sessions() as db:
        cred = await db.get(Credential, digest(token))
        require(cred and cred.expires > datetime.now(UTC), "UNAUTHORIZED", 401)
        require(
            (cred.kind == "session") == (not header) and cred.kind != "genie",
            "FORBIDDEN",
            403,
        )
        if cred.kind == "session" and request.method != "GET":
            require(
                request.headers.get("origin") == settings.public_origin
                and request.headers.get("x-csrf-token") == cred.id,
                "CSRF",
                403,
            )
        return cred.digest
